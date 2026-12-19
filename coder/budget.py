"""Reserve the worst-case cost of a model call before it is sent."""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass

from coder.paths import KNOWLEDGE


@dataclass(frozen=True)
class Rates:
    model: str
    usd_per_million_input: float
    usd_per_million_output: float


class Budget:
    def __init__(self, ceiling_usd: float) -> None:
        self.ceiling_usd = ceiling_usd
        self.spent = 0.0
        self.reserved = 0.0
        self._lock = threading.Lock()

    def reserve(self, amount: float) -> bool:
        if amount < 0:
            raise ValueError("reserve amount must be non-negative")
        with self._lock:
            if self.spent + self.reserved + amount > self.ceiling_usd:
                return False
            self.reserved += amount
            return True

    def reconcile(self, reserved: float, actual: float) -> None:
        with self._lock:
            self.reserved = max(0.0, self.reserved - reserved)
            self.spent += max(0.0, actual)

    @property
    def snapshot(self) -> str:
        return f"spent={self.spent:.4f} reserved={self.reserved:.4f} ceiling={self.ceiling_usd:.2f}"


def load_pricing() -> dict:
    with (KNOWLEDGE / "pricing.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def ceiling_from_env(pricing: dict | None = None) -> float:
    pricing = pricing or load_pricing()
    hard_cap = float(pricing["hard_cap_usd"])
    raw = os.environ.get("ICD_BUDGET_USD", "").strip()
    if not raw:
        return min(float(pricing["ceiling_usd"]), hard_cap)
    try:
        requested = float(raw)
    except ValueError:
        return min(float(pricing["ceiling_usd"]), hard_cap)
    return min(max(requested, 0.0), hard_cap)


def rates_for(provider: str, pricing: dict | None = None) -> Rates:
    pricing = pricing or load_pricing()
    block = pricing[provider]
    model_env = "OPENAI_MODEL" if provider == "openai" else "ANTHROPIC_MODEL"
    model = os.environ.get(model_env, "").strip() or block["model"]
    return Rates(
        model=model,
        usd_per_million_input=float(block["usd_per_million_input"]),
        usd_per_million_output=float(block["usd_per_million_output"]),
    )


def reserve_amount(rates: Rates, pricing: dict | None = None) -> float:
    """Worst case for every allowed attempt, before any usage is known."""

    pricing = pricing or load_pricing()
    attempts = int(pricing["retries"])
    input_tokens = int(pricing["assumed_input_tokens"])
    output_tokens = int(pricing["max_output_tokens"])
    one = (
        input_tokens / 1_000_000 * rates.usd_per_million_input
        + output_tokens / 1_000_000 * rates.usd_per_million_output
    )
    return one * attempts


def cost_of(rates: Rates, input_tokens: int, output_tokens: int) -> float:
    return (
        max(0, input_tokens) / 1_000_000 * rates.usd_per_million_input
        + max(0, output_tokens) / 1_000_000 * rates.usd_per_million_output
    )
