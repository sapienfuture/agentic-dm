"""What a call cost, estimated from a table a human has to keep honest.

The table is `pricing.yaml` beside this file. A model absent from it has no price,
reported rather than guessed. `last_verified` travels with every estimate so a
reader knows how old the rate is.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

DEFAULT_TABLE = Path(__file__).with_name("pricing.yaml")

#: Per million tokens, as vendors quote, so the file matches the vendor's page.
PER = 1_000_000


@dataclass(frozen=True)
class Usage:
    """Tokens one call consumed."""

    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def __add__(self, other: Usage) -> Usage:
        """Two calls' usage, summed: a turn may span several calls."""
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
        )

    @classmethod
    def from_response(cls, response: Any) -> Usage:
        """Read an OpenAI response's usage block, tolerating its absence.

        A streamed or mocked response may carry none; zeroes are the honest reading.
        """
        usage = getattr(response, "usage", None)
        if usage is None:
            return cls()
        return cls(
            input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
            output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        )


@dataclass(frozen=True)
class Cost:
    """An estimate, and everything needed to distrust it."""

    usd: float | None
    model: str
    last_verified: date | None
    #: True when the model is not in the table at all (not merely unverified).
    unpriced: bool = False

    @property
    def verified(self) -> bool:
        return self.last_verified is not None

    def as_dict(self) -> dict:
        return {
            "usd": self.usd,
            "model": self.model,
            "last_verified": self.last_verified.isoformat() if self.last_verified else None,
            "verified": self.verified,
            "unpriced": self.unpriced,
        }


def load_table(path: Path | str = DEFAULT_TABLE) -> dict[str, dict]:
    """The rate table, as written. No defaults are filled in."""
    data = yaml.safe_load(Path(path).read_text()) or {}
    return data.get("models", {}) or {}


def models(path: Path | str = DEFAULT_TABLE) -> list[dict]:
    """Every model the dashboard may offer, with its rates and their age.

    In file order (cheapest first), not alphabetical, so the expensive one isn't on top.
    """
    return [
        {
            "id": model_id,
            "label": entry.get("label", model_id),
            "note": entry.get("note", ""),
            "input_per_1m": entry.get("input_per_1m"),
            "output_per_1m": entry.get("output_per_1m"),
            "last_verified": _as_iso(entry.get("last_verified")),
        }
        for model_id, entry in load_table(path).items()
    ]


def estimate(model: str, usage: Usage, path: Path | str = DEFAULT_TABLE) -> Cost:
    """What that call probably cost, or an honest refusal to say.

    `usd=None` for an unlisted model: never another model's rate or zero.
    """
    entry = load_table(path).get(model)
    if entry is None:
        return Cost(usd=None, model=model, last_verified=None, unpriced=True)

    input_rate = entry.get("input_per_1m")
    output_rate = entry.get("output_per_1m")
    if input_rate is None or output_rate is None:
        return Cost(usd=None, model=model, last_verified=_as_date(entry.get("last_verified")),
                    unpriced=True)

    usd = (usage.input_tokens * float(input_rate) + usage.output_tokens * float(output_rate)) / PER
    return Cost(usd=usd, model=model, last_verified=_as_date(entry.get("last_verified")))


def _as_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        return date.fromisoformat(value)
    return None


def _as_iso(value: Any) -> str | None:
    parsed = _as_date(value)
    return parsed.isoformat() if parsed else None
