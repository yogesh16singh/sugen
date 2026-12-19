"""Offline ranker.

A code is eligible when every informative word in its title is supported by
the assessment. Among those, the code that covers more of the stated
diagnosis wins. Unspecified leaves beat a non-leaf parent when the note does
not support a more specific child. Qualifiers the note contradicts
(uncomplicated versus exacerbation, left versus right) are dropped.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from coder.catalogue import Category, load_catalogue
from coder.hierarchy import Hierarchy
from coder.retrieve import BM25Index
from coder.sections import extract_assessment
from coder.synonyms import SynonymExpander, get_synonyms
from coder.textnorm import STOP, Normalizer, get_normalizer

# Words that describe a default or a severity axis. They add a bonus when the
# note supports them and a penalty when it does not. They do not, by themselves,
# make a title ineligible.
_OPTIONAL = frozenset(
    """
    acute chronic subacute severe mild moderate primary secondary viral
    bacterial infectious infective allergic clinical recurrent persistent
    essential acquired disease disorder diseases disorders condition conditions
    pattern associated related induced reaction episode uncomplicated
    complicating
    """.split()
)

_HEDGE_PHRASES = (
    "without specification whether primary or secondary",
    "without specification",
    "site and agent not specified",
    "site not specified",
    "organism unspecified",
    "agent not specified",
    "aetiology unspecified",
    "etiology unspecified",
    "not elsewhere classified",
    "not specified",
    "other specified",
    "unspecified",
)

_HEDGE_TOKENS = frozenset(
    """
    unspecified specified other nos site sites organism organisms agent agents
    form forms type types whether specification mention certain
    involvement context tm1 tm2
    """.split()
)

_COMPLICATION_ABSENT = re.compile(
    r"(?i)(?:\buncomplicated\b|\bno complications?\b|\bwithout complications?\b|"
    r"\blooks uncomplicated\b|\btestes normal\b|\btesticles normal\b|"
    r"\bno orchitis\b|\bno meningitis\b|\bno encephalitis\b|"
    r"\bno\b[^.\n]{0,40}\bneck stiffness\b)"
)
_BP = re.compile(r"\b(\d{2,3})\s*/\s*(\d{2,3})\b")
_AGE_YO = re.compile(
    r"(?i)\b(\d{1,3})\s*(?:yo|y/o|year old|years old|yr old|yrs old|yr|yrs)\b"
)
_AGE_MO = re.compile(r"(?i)\b(\d{1,2})\s*(?:mo|month old|months old|months)\b")
_AGE_SEX = re.compile(r"(?:^|[\s,;(])(\d{1,3})\s*([MFmf])\b")
_OR_PAIR = re.compile(
    r"\b([a-z0-9]+(?:\s+[a-z0-9]+){0,2})\s+or\s+([a-z0-9]+(?:\s+[a-z0-9]+){0,3})\b"
)
_PAREN = re.compile(r"\(([^)]*)\)")
_NOT_WORD = re.compile(r"(?i)\bnot\s+[a-z0-9\-]+")
_NO_CLAUSE = re.compile(r"(?i)\b(?:no|not)\b[^,;)]*")


@dataclass
class Profile:
    must: tuple[str, ...]
    optional: tuple[str, ...]
    alternatives: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]
    uncomplicated: bool
    exacerbation: bool
    absent: tuple[str, ...] = ()


@dataclass
class Evidence:
    tokens: set[str]
    uncomplicated: bool = False
    exacerbation: bool = False
    acute: bool = False
    chronic: bool = False
    text: str = ""
    source: str = ""


def clean_assessment(text: str) -> str:
    """Drop negated asides while keeping 'uncomplicated' and 'without complication'."""

    def _paren(match: re.Match[str]) -> str:
        inner = match.group(1)
        if re.search(r"(?i)uncomplicated|without complication", inner):
            inner = _NO_CLAUSE.sub(" ", inner)
            return inner
        if re.search(r"(?i)\b(?:no|not|excluded|ruled out)\b", inner):
            return " "
        return inner

    text = _PAREN.sub(_paren, text or "")
    text = _NOT_WORD.sub(" ", text)
    return re.sub(r"\s+", " ", text).strip(" .;,-")


def _infer_when_unlabelled(raw: str) -> str:
    if re.search(r"(?i)\bheart failure\b", raw) and re.search(r"(?i)\bcongest", raw):
        if re.search(r"(?i)\bheart failure is\b|\bthe heart failure\b", raw):
            return "congestive heart failure"
    if re.search(r"(?i)\bobesity\b|\bobese\b", raw):
        thyroid_ruled_out = re.search(
            r"(?i)\bnot the thyroid\b|\btsh\b[^.\n]{0,50}\bnormal\b", raw
        )
        if thyroid_ruled_out or re.search(r"(?i)\bobesity range\b", raw):
            return "obesity"
    return ""


def _age_years(raw: str) -> int | None:
    if _AGE_MO.search(raw):
        return 0
    match = _AGE_YO.search(raw)
    if match:
        return int(match.group(1))
    match = _AGE_SEX.search(raw)
    if match:
        return int(match.group(1))
    return None


def _paediatric(raw: str, age: int | None) -> bool:
    if age is not None:
        return age < 18
    return re.search(
        r"(?i)\b(infant|neonate|newborn|baby|toddler|child|children|boy|girl|school)\b",
        raw,
    ) is not None


def _bp_words(raw: str) -> str:
    pairs = []
    for sys_s, dia_s in _BP.findall(raw):
        systolic, diastolic = int(sys_s), int(dia_s)
        if 70 <= systolic <= 250 and 40 <= diastolic <= 150:
            pairs.append((systolic, diastolic))
    if not pairs:
        return ""
    systolic, diastolic = max(pairs, key=lambda pair: pair[0] + pair[1])
    if systolic >= 140 and diastolic >= 90:
        return "combined systolic diastolic"
    if systolic >= 140 and diastolic < 90:
        return "isolated systolic"
    if diastolic >= 90 and systolic < 140:
        return "isolated diastolic"
    return ""


def _extra_terms(normalized: str, raw: str) -> str:
    extra = []
    if "asthma" in normalized and re.search(r"\battack\b", normalized):
        extra.append("exacerbation")
    if "heart failure" in normalized and re.search(r"(?i)congest", raw):
        extra.append("congestive")
    pregnancy = bool(
        re.search(r"pregnan|antenatal|primigravida|gravida|gestation", normalized)
        or re.search(r"(?i)\b(anc|pregnan|gravida|gestation|/40)\b", raw)
    )
    if pregnancy:
        if re.search(r"(?i)primigravida|\bG1\b|\bG1P", raw) or "primigravida" in normalized:
            extra.append("first")
        if re.search(r"(?i)\blow risk\b", raw):
            extra.append("normal")
    if "hypertension" in normalized:
        words = _bp_words(raw)
        if words:
            extra.append(words)
    if any(word in normalized for word in ("obesity", "obese", "malnutrition")):
        if _paediatric(raw, _age_years(raw)):
            extra.append("children infants adolescents")
        else:
            extra.append("adults")
    if "hypothyroid" in normalized and re.search(r"(?i)adult", raw):
        extra.append("acquired")
    if "hypoglycaemia" in normalized and re.search(
        r"(?i)\b(diabet|t2dm|t1dm|\bdm\b|sugar disease)\b", raw
    ):
        extra.append("diabetes mellitus")
    if "tuberculosis" in normalized and "pulmonary" in normalized:
        extra.append("respiratory")
    if ("thrombosis" in normalized or "dvt" in normalized) and re.search(
        r"\bleg\b|\blimb\b", normalized
    ):
        extra.append("lower limb")
    if re.search(
        r"(?i)pregnan|antenatal|gravida|gestation|puerper|childbirth|\banc\b",
        raw,
    ):
        extra.append("obstetric")
    # An antenatal visit whose assessment is the pregnancy itself is
    # supervision of that pregnancy, even though the note never says so.
    if pregnancy and re.search(
        r"(?i)primigravida|\blow risk\b|intrauterine pregnancy", raw
    ):
        extra.append("supervision")
    sex = _sex_word(raw)
    if sex:
        extra.append(sex)
    return " ".join(extra)


def _sex_word(raw: str) -> str:
    if re.search(r"\b\d{1,3}\s*F\b", raw) or re.search(r"(?i)\b(female|woman|girl)\b", raw):
        return "female"
    if re.search(r"\b\d{1,3}\s*M\b", raw) or re.search(r"(?i)\b(male|man|boy)\b", raw):
        return "male"
    return ""


class LocalRanker:
    def __init__(
        self,
        categories: list[Category] | None = None,
        normalizer: Normalizer | None = None,
        synonyms: SynonymExpander | None = None,
    ) -> None:
        self.categories = categories or load_catalogue()
        self.normalizer = normalizer or get_normalizer()
        self.synonyms = synonyms or get_synonyms()
        self.hierarchy = Hierarchy(self.categories)
        self.profiles: dict[str, Profile] = {}
        tokenized: list[list[str]] = []
        codes: list[str] = []
        df: Counter[str] = Counter()
        for item in self.categories:
            title = self.normalizer.normalize(item.title, expand_abbrev=False)
            profile = _analyze(title)
            self.profiles[item.code] = profile
            for token in set(profile.must):
                df[token] += 1
            tokenized.append(list(profile.must))
            codes.append(item.code)
        total = len(self.categories)
        self.idf = {
            token: math.log((total + 1) / (count + 1)) + 1.0 for token, count in df.items()
        }
        self._default_idf = math.log(total + 1) + 1.0
        self.bm25 = BM25Index(tokenized, codes)
        self.by_code = {item.code: item for item in self.categories}

    def evidence(self, raw: str) -> Evidence:
        extracted = extract_assessment(raw)
        source = "assessment"
        text = clean_assessment(extracted.assessment)
        if not text:
            text = _infer_when_unlabelled(raw)
            source = "inferred" if text else "full_note"
        if not text:
            text = raw
        normalized = self.normalizer.normalize(text, expand_abbrev=True, context=raw)
        normalized = _drop_negated_objects(normalized)
        normalized = self.synonyms.expand(normalized)
        normalized = f"{normalized} {_extra_terms(normalized, raw)}".strip()
        tokens = {
            token
            for token in normalized.split()
            if token and not (token.isdigit() and len(token) > 2)
        }
        return Evidence(
            tokens=tokens,
            uncomplicated=bool(_COMPLICATION_ABSENT.search(raw) or "uncomplicated" in tokens),
            exacerbation=("exacerbation" in tokens) or ("status" in tokens and "asthmaticus" in tokens),
            acute="acute" in tokens,
            chronic="chronic" in tokens,
            text=normalized,
            source=source,
        )

    def rank_scored(self, raw: str, k: int = 3) -> list[tuple[str, tuple]]:
        """Ranked codes with the sort key. An empty key means BM25 fallback."""

        evidence = self.evidence(raw)
        scored: list[tuple[tuple, str]] = []
        for item in self.categories:
            profile = self.profiles[item.code]
            key = self._score(item, profile, evidence)
            if key is None:
                continue
            scored.append((key, item.code))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        chosen: list[tuple[str, tuple]] = []
        chosen_codes: list[str] = []
        for key, code in scored:
            if any(code in self.hierarchy.ancestors(earlier) for earlier in chosen_codes):
                continue
            chosen.append((code, key))
            chosen_codes.append(code)
            if len(chosen) >= k:
                break
        if chosen:
            return chosen
        fallback = [
            code for code, _ in self.bm25.search(self.normalizer.tokens(evidence.text), k=k)
        ]
        return [(code, tuple()) for code in fallback[:k]]

    def rank(self, raw: str, k: int = 3) -> list[str]:
        return [code for code, _ in self.rank_scored(raw, k=k)]

    def _score(self, item: Category, profile: Profile, evidence: Evidence) -> tuple | None:
        if not profile.must and not profile.alternatives:
            return None
        matched = _matched_tokens(profile, evidence.tokens)
        if not matched:
            return None
        if _contradicted(profile, evidence):
            return None
        optional_hit = sum(1 for token in profile.optional if _supports(token, evidence.tokens))
        optional_miss = len(profile.optional) - optional_hit
        flag_bonus = 0
        flag_penalty = 0
        if profile.uncomplicated:
            if evidence.uncomplicated:
                flag_bonus = 1
            elif evidence.exacerbation:
                return None
            else:
                flag_penalty = 1
        if profile.exacerbation and evidence.uncomplicated and not evidence.exacerbation:
            return None
        idf_sum = sum(self.idf.get(token, self._default_idf) for token in matched)
        other_specified = 1 if item.residual and item.code.endswith("Y") else 0
        absent_hit = 1 if any(token in evidence.tokens for token in profile.absent) else 0
        return (
            len(matched),
            -optional_miss,
            optional_hit,
            flag_bonus - flag_penalty,
            absent_hit,
            1 if item.leaf else 0,
            item.depth,
            idf_sum,
            -other_specified,
            item.code,
        )


def _supports(token: str, evidence: set[str]) -> bool:
    if token in evidence:
        return True
    # Short stems such as "node" must not match "nodes". Longer clinical
    # plurals ("infection" / "infections", "anaemia" / "anaemias") still do.
    if (
        token.endswith("s")
        and not token.endswith("ss")
        and len(token) > 6
        and token[:-1] in evidence
    ):
        return True
    if (token + "s") in evidence:
        return True
    return False


def _matched_tokens(profile: Profile, evidence: set[str]) -> list[str] | None:
    if any(not _supports(token, evidence) for token in profile.must):
        return None
    matched = list(profile.must)
    for left, right in profile.alternatives:
        if left and all(_supports(token, evidence) for token in left):
            matched.extend(left)
        elif right and all(_supports(token, evidence) for token in right):
            matched.extend(right)
        else:
            return None
    return matched or None


def _contradicted(profile: Profile, evidence: Evidence) -> bool:
    must = set(profile.must)
    titled = must | set(profile.optional)
    tokens = evidence.tokens
    if "left" in must and "right" in tokens and "left" not in tokens and "bilateral" not in tokens:
        return True
    if "right" in must and "left" in tokens and "right" not in tokens and "bilateral" not in tokens:
        return True
    if "chronic" in titled and evidence.acute and not evidence.chronic:
        return True
    if "acute" in titled and evidence.chronic and not evidence.acute:
        return True
    if "neonatal" in titled and "neonatal" not in tokens and "newborn" not in tokens:
        return True
    if "congenital" in titled and "congenital" not in tokens:
        return True
    if "viral" in must and "bacterial" in tokens and "viral" not in tokens:
        return True
    if "bacterial" in must and "viral" in tokens and "bacterial" not in tokens:
        return True
    if "children" in must and "adults" in tokens and "children" not in tokens:
        return True
    if "adults" in must and ("children" in tokens or "adolescents" in tokens) and "adults" not in tokens:
        return True
    return False


def _drop_negated_objects(text: str) -> str:
    """A negated object must not support a code that requires that object.

    'without complication' stays as the uncomplicated flag. A one-word
    'without aura' stays as its own token so the matching title can use it.
    Longer negated phrases are removed.
    """

    def _replace(match: re.Match[str]) -> str:
        phrase = match.group(0)
        if re.search(r"complication", phrase):
            return " uncomplicated "
        words = [word for word in phrase.split()[1:] if word not in STOP]
        if not words:
            return " "
        return " " + "-".join(["absent", *words]) + " "

    return re.sub(
        r"\b(?:without|no|not)\s+[a-z0-9]+(?:\s+[a-z0-9]+){0,3}",
        _replace,
        text,
    )


def _content_tokens(tokens: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        token
        for token in tokens
        if token not in _OPTIONAL and token not in _HEDGE_TOKENS
    )


def _analyze(title: str) -> Profile:
    text = title
    negated: list[str] = []
    for match in re.finditer(r"without mention of ([a-z0-9 ]+)", text):
        negated.extend(match.group(1).split())
        text = text.replace(match.group(0), " ")
    text = re.sub(
        r"\b(?:complicating |in )?pregnancy childbirth or (?:the )?puerperium\b",
        " obstetric ",
        text,
    )
    text = re.sub(r"\binfants children or adolescents\b", " children ", text)
    text = re.sub(r"\bin the context of\b", " ", text)
    text = re.sub(r"\bwithout specification of (?:the )?infectious agent\b", " ", text)
    uncomplicated = bool(re.search(r"without complications?|\buncomplicated\b", text))
    text = re.sub(r"without complications?", " ", text)
    text = re.sub(r"\buncomplicated\b", " ", text)
    absent: list[str] = []

    def _grab_without(match: re.Match[str]) -> str:
        words = [word for word in match.group(0).split()[1:] if word not in STOP and word != "or"]
        if words and not any(word.startswith("complication") for word in words):
            absent.append("-".join(["absent", *words]))
        return " "

    text = re.sub(r"\bwithout\b(?:\s+(?:or\s+)?[a-z0-9]+){1,6}", _grab_without, text)
    exacerbation = ("exacerbation" in text) or ("status asthmaticus" in text)
    for phrase in _HEDGE_PHRASES:
        text = text.replace(phrase, " ")
    text = re.sub(r"\bwithout [a-z0-9]+\b", " ", text)
    alternatives: list[tuple[tuple[str, ...], tuple[str, ...]]] = []

    def _or_repl(match: re.Match[str]) -> str:
        left = tuple(token for token in match.group(1).split() if token not in STOP)
        right = tuple(token for token in match.group(2).split() if token not in STOP)
        # "Acute or subacute hepatic failure" must not match every note that
        # says acute. Both sides need a content word, not only a modifier.
        if _content_tokens(left) and _content_tokens(right):
            alternatives.append((left, right))
            return " "
        return match.group(0)

    text = _OR_PAIR.sub(_or_repl, text)
    alt_tokens = {token for pair in alternatives for side in pair for token in side}
    must: list[str] = []
    optional: list[str] = []
    seen: set[str] = set()
    for token in text.split():
        if token in seen or token in STOP or token in _HEDGE_TOKENS or token in negated:
            continue
        if token in alt_tokens:
            continue
        if len(token) == 1 and not token.isdigit():
            continue
        seen.add(token)
        if token in _OPTIONAL:
            optional.append(token)
        else:
            must.append(token)
    return Profile(
        must=tuple(must),
        optional=tuple(optional),
        alternatives=tuple(alternatives),
        uncomplicated=uncomplicated,
        exacerbation=exacerbation,
        absent=tuple(absent),
    )
