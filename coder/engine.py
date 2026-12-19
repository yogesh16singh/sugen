"""Offline ranking, with a model call only when no title is fully supported."""

from __future__ import annotations

import sys

from coder.budget import Budget, ceiling_from_env
from coder.catalogue import load_catalogue
from coder.llm import LLMRanker
from coder.noteproc import process_note
from coder.rank_local import LocalRanker


class Engine:
    def __init__(self) -> None:
        self.ranker = LocalRanker(load_catalogue())
        self.llm = LLMRanker(Budget(ceiling_from_env()))
        self.valid = set(self.ranker.by_code)

    def predict(self, text: str) -> list[str]:
        text = text if isinstance(text, str) else ""
        scored = self.ranker.rank_scored(text, k=12)
        grounded = [code for code, key in scored if key and code in self.valid]
        if grounded:
            return self._finish(_unique(grounded), text)
        note = process_note(text)
        ranked = self._ungrounded(note, k=12)
        local = ranked[:3]
        if not self.llm.available:
            return self._finish(local, text)
        candidates = self._candidate_payload(ranked)
        try:
            picked = self.llm.rerank(note, candidates)
        except Exception as exc:
            print(f"llm disabled for this note: {type(exc).__name__}", file=sys.stderr)
            return self._finish(local, text)
        if not picked:
            return self._finish(local, text)
        chosen = [code for code in picked if code in self.valid][:3]
        return self._finish(chosen or local, text)

    def _finish(self, codes: list[str], text: str) -> list[str]:
        chosen = [code for code in codes if code in self.valid][:3]
        if chosen:
            return chosen
        return self._char_guess(text)

    def _char_guess(self, text: str) -> list[str]:
        """Last resort when no title word overlaps the note. Still a catalogue code."""

        import re

        compact = re.sub(r"[^a-z0-9]", "", text.lower())
        grams = {compact[i : i + 4] for i in range(max(0, len(compact) - 3))}
        if not grams:
            return []
        best: list[tuple[int, int, str]] = []
        for item in self.ranker.categories:
            title = re.sub(r"[^a-z0-9]", "", item.title.lower())
            if len(title) < 4:
                continue
            hits = sum(1 for i in range(len(title) - 3) if title[i : i + 4] in grams)
            if hits:
                best.append((hits, item.depth, item.code))
        best.sort(reverse=True)
        return [code for _, _, code in best[:3]]

    def _ungrounded(self, note, k: int) -> list[str]:
        pools: list[list[str]] = []
        for query in note.queries:
            normalized = self.ranker.normalizer.normalize(
                query, expand_abbrev=True, context=note.original
            )
            tokens = self.ranker.normalizer.tokens(self.ranker.synonyms.expand(normalized))
            hits = [code for code, _ in self.ranker.bm25.search(tokens, k=20)]
            if hits:
                pools.append(hits)
        fused = [code for code in _rrf(pools) if code in self.valid] if pools else []
        if fused:
            return fused[:k]
        fallback = [
            code
            for code, _ in self.ranker.rank_scored(note.original, k=k)
            if code in self.valid
        ]
        return fallback[:k]

    def _candidate_payload(self, codes: list[str]) -> list[dict]:
        payload = []
        seen = set()
        for code in codes:
            if code in seen or code not in self.ranker.by_code:
                continue
            seen.add(code)
            item = self.ranker.by_code[code]
            parent = self.ranker.hierarchy.parent(code)
            parent_title = self.ranker.by_code[parent].title if parent else ""
            payload.append(
                {
                    "code": item.code,
                    "title": item.title,
                    "parent": parent_title,
                    "leaf": item.leaf,
                    "residual": item.residual,
                }
            )
            if len(payload) == 12:
                break
        return payload


def _unique(codes: list[str]) -> list[str]:
    out: list[str] = []
    for code in codes:
        if code not in out:
            out.append(code)
    return out


def _rrf(pools: list[list[str]], k: int = 60) -> list[str]:
    scores: dict[str, float] = {}
    for pool in pools:
        for rank, code in enumerate(pool, start=1):
            scores[code] = scores.get(code, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda code: scores[code], reverse=True)
