"""Record the searches the DM writes for rules questions, to score them for free.

    uv run python -m backend.scripts.record_rule_searches --set srd --label B --estimate
    uv run python -m backend.scripts.record_rule_searches --set srd --label B
    uv run python -m backend.scripts.record_rule_searches --set 13th-age --label A --wording legacy

For each question it asks the DM model once, with the real DM system prompt and
the real `lookup_rule` tool definition, to make its first lookup call. The call is
only recorded: no lookup runs, and the model never sees gold ids or book text.
The file keeps question ids and the model's searches (each cut to 12 words), so it
can be committed. `eval_retrieval --searches FILE` scores it, free and deterministic.

A paid pass: run `--estimate` first. It runs on the signed-in Claude plan
(`model_auth=subscription`) and stops on an API key unless `--allow-api`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

import yaml

from backend.agents import rules_tool
from backend.agents.prompts import SYSTEM_PROMPT
from backend.core.config import settings
from backend.core.pricing import Usage, estimate
from backend.model import front
from backend.model.text import Tool, TooManyTurns
from backend.system import get_system

logger = logging.getLogger(__name__)

#: set name -> (question file, game system).
SETS = {
    "srd": (Path("evals/rules-questions.yaml"), "dnd5e"),
    "practice": (Path("evals/rules-practice.yaml"), "dnd5e"),
    "13th-age": (Path("evals/rules-questions-13th-age.yaml"), "13th-age-2e"),
}
MAX_WORDS = 12
#: A guess for the estimate: a lookup call is short.
OUTPUT_TOKENS_PER_CALL = 80
CONCURRENCY = 4

#: The lookup tool as it was before `searches` (one `question`, no wording guidance),
#: frozen so pass A, "today's wording", can still be recorded after this change.
LEGACY_DESCRIPTION = (
    "Look up a rule in this campaign's {name} books. Use for EVERY rules "
    "question or ruling, before answering. Returns passages with a section id, "
    "book, edition and the book's exact words; cite the id in square brackets. "
    "If it finds nothing, the rule isn't in the player's books."
)
LEGACY_SCHEMA = {
    "type": "object",
    "properties": {
        "question": {"type": "string", "description": "The rule asked about, in plain words."}
    },
    "required": ["question"],
}


class NoLookup(RuntimeError):
    """The model answered a question without calling `lookup_rule`."""


def tool_for(system: str, wording: str) -> Tool:
    tool = rules_tool.lookup_rule(system)
    if wording == "legacy":
        name = get_system(system).NAME
        return replace(tool, description=LEGACY_DESCRIPTION.format(name=name),
                       schema=LEGACY_SCHEMA)
    return tool


def prompt_for(system: str) -> str:
    return f"{SYSTEM_PROMPT}\n\n{get_system(system).DM_PROMPT}"


def wording_hash(system: str, wording: str) -> str:
    tool = tool_for(system, wording)
    blob = json.dumps([prompt_for(system), tool.description, tool.schema], sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def _cut(search: str) -> str:
    return " ".join(str(search).split()[:MAX_WORDS])


async def _one(question: dict, system: str, wording: str) -> list[str]:
    calls: list[dict] = []
    real = tool_for(system, wording)

    def handler(arguments: dict) -> str:
        calls.append(dict(arguments))
        return json.dumps({"found": False, "message": "Recorded. Answer now."})

    try:
        await front.complete(
            "dm", system=prompt_for(system), tools=[replace(real, handler=handler)],
            messages=[{"role": "user", "content": question["question"]}],
            max_turns=2,
        )
    except TooManyTurns:
        logger.info("%s: the DM kept calling tools; its first call is kept", question["id"])
    if not calls:
        raise NoLookup(f"{question['id']}: the DM answered without calling lookup_rule")
    searches = rules_tool.clean_searches(calls[0])
    if not searches:
        raise NoLookup(f"{question['id']}: its lookup_rule call had no search")
    return [_cut(s) for s in searches]


async def record(
    questions: list[dict], *, system: str, wording: str = "new"
) -> dict[str, list[str]]:
    gate = asyncio.Semaphore(CONCURRENCY)

    async def run(q: dict) -> tuple[str, list[str]]:
        async with gate:
            return q["id"], await _one(q, system, wording)

    return dict(await asyncio.gather(*(run(q) for q in questions)))


def write(path: Path, *, set_name: str, label: str, wording: str,
          searches: dict[str, list[str]], system: str) -> None:
    payload = {
        "set": set_name,
        "label": label,
        "model": settings.model_dm,
        "auth": settings.model_auth,
        "wording": wording,
        "wording_hash": wording_hash(system, wording),
        "searches": searches,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True))


def require_plan_auth(*, allow_api: bool) -> None:
    print(f"model auth: {settings.model_auth}, model: {settings.model_dm}")
    if settings.model_auth == "api_key" and not allow_api:
        raise SystemExit(
            "model_auth is api_key, which bills per call. Sign in with the Claude plan "
            "(model_auth=subscription) or pass --allow-api.")


def estimate_cost(questions: list[dict], *, system: str, passes: int = 1,
                  wording: str = "new") -> dict:
    tool = tool_for(system, wording)
    fixed = len(prompt_for(system)) + len(tool.description) + len(json.dumps(tool.schema))
    per_call = (fixed + 0) // 4
    input_tokens = passes * sum(per_call + len(q["question"]) // 4 for q in questions)
    calls = passes * len(questions)
    usage = Usage(input_tokens=input_tokens, output_tokens=calls * OUTPUT_TOKENS_PER_CALL)
    cost = estimate(settings.model_dm, usage)
    return {"calls": calls, "input_tokens": input_tokens, "output_tokens": usage.output_tokens,
            "usd": cost.usd, "model": settings.model_dm, "last_verified": cost.last_verified}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", dest="set_name", choices=sorted(SETS), required=True)
    parser.add_argument("--label", required=True, help="the pass: A, B or C")
    parser.add_argument("--wording", choices=("new", "legacy"), default="new",
                        help="legacy = the lookup tool before `searches` (pass A)")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--estimate", action="store_true",
                        help="print the cost and spend nothing")
    parser.add_argument("--passes", type=int, default=1, help="for --estimate")
    parser.add_argument("--allow-api", action="store_true")
    args = parser.parse_args(argv)

    path, system = SETS[args.set_name]
    questions = yaml.safe_load(path.read_text())["questions"]
    if args.estimate:
        est = estimate_cost(questions, system=system, passes=args.passes,
                            wording=args.wording)
        usd = "unpriced" if est["usd"] is None else f"${est['usd']:.2f} by API"
        print(f"{args.set_name}: {est['calls']} calls on {est['model']}, "
              f"about {est['input_tokens']:,} input and {est['output_tokens']:,} "
              f"output tokens, {usd} (rate last verified {est['last_verified']}). "
              "On the plan this is no extra bill.")
        return 0
    require_plan_auth(allow_api=args.allow_api)
    try:
        searches = asyncio.run(record(questions, system=system, wording=args.wording))
    except NoLookup as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    out = args.out or Path("evals/rule-searches") / f"{args.set_name}-{args.label}.yaml"
    write(out, set_name=args.set_name, label=args.label, wording=args.wording,
          searches=searches, system=system)
    print(f"recorded {len(searches)} questions to {out}")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
