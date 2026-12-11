"""The recorder: Claude's own searches per question id, and nothing else."""

import asyncio

import pytest
import yaml

from backend.agents import rules_tool
from backend.agents.prompts import SYSTEM_PROMPT
from backend.core.config import settings
from backend.model import fake
from backend.scripts import record_rule_searches as rec
from backend.system import get_system

QUESTIONS = [
    {"id": "q1", "question": "Can I hit him when he runs away?", "sections": ["srd52:x"]},
    {"id": "q2", "question": "What if I fall off a cliff?", "sections": ["srd52:y"]},
]


@pytest.fixture(autouse=True)
def fake_model(monkeypatch):
    monkeypatch.setattr(settings, "model_auth", "fake")
    fake.reset()
    yield
    fake.reset()


def record(questions=QUESTIONS, **kw):
    return asyncio.run(rec.record(questions, system="dnd5e", **kw))


class TestRecord:
    def test_it_keeps_the_searches_of_the_first_lookup_call(self):
        fake.script(
            fake.Reply("", calls=(("lookup_rule", {"question": "opportunity attack"}),)),
            fake.Reply("", calls=(("lookup_rule", {"searches": ["falling", "damage"]}),)),
        )
        got = record()
        assert got == {"q1": ["opportunity attack"], "q2": ["falling", "damage"]}

    def test_it_sends_the_real_prompt_and_tool_and_only_the_question(self):
        fake.answer_by_default(fake.Reply("", calls=(("lookup_rule", {"searches": ["a"]}),)))
        record(QUESTIONS[:1])
        [request] = fake.requests
        assert request.system.startswith(SYSTEM_PROMPT)
        assert get_system("dnd5e").DM_PROMPT in request.system
        real = rules_tool.lookup_rule("dnd5e")
        [tool] = request.tools
        assert (tool.name, tool.description, tool.schema) == (
            real.name, real.description, real.schema)
        assert [m["content"] for m in request.messages] == [QUESTIONS[0]["question"]]
        sent = request.system + str(request.messages) + tool.description
        assert "srd52:x" not in sent

    def test_it_never_runs_a_lookup(self):
        fake.answer_by_default(fake.Reply("", calls=(("lookup_rule", {"searches": ["a"]}),)))
        record(QUESTIONS[:1])  # no Neo4j is reachable in this test's model path

    def test_a_reply_with_no_lookup_call_fails_loudly(self):
        fake.script(fake.Reply("It is two squares."))
        with pytest.raises(rec.NoLookup, match="q1"):
            record()

    def test_each_search_is_cut_to_twelve_words_and_three_searches(self):
        long = " ".join(f"w{i}" for i in range(20))
        fake.answer_by_default(fake.Reply("", calls=(
            ("lookup_rule", {"searches": [long, "b", "c", "d"]}),)))
        [got] = record(QUESTIONS[:1]).values()
        assert len(got) == 3
        assert len(got[0].split()) == 12


class TestFile:
    def test_the_file_holds_ids_searches_model_and_a_wording_hash_only(self, tmp_path):
        fake.answer_by_default(fake.Reply("", calls=(("lookup_rule", {"searches": ["a"]}),)))
        out = tmp_path / "srd-B.yaml"
        rec.write(out, set_name="srd", label="B", searches=record(), system="dnd5e")
        saved = yaml.safe_load(out.read_text())
        assert set(saved) == {"set", "label", "model", "auth", "wording_hash", "searches"}
        assert saved["searches"] == {"q1": ["a"], "q2": ["a"]}
        assert saved["model"] == settings.model_dm
        for question in QUESTIONS:
            assert question["question"] not in out.read_text()

    def test_the_wording_hash_is_stable_and_not_the_wording_itself(self):
        digest = rec.wording_hash("dnd5e")
        assert digest == rec.wording_hash("dnd5e")
        assert digest != rec.wording_hash("13th-age-2e")
        assert len(digest) == 12
        assert all(c in "0123456789abcdef" for c in digest)


class TestAuthAndEstimate:
    def test_it_stops_on_an_api_key_unless_allowed(self, monkeypatch):
        monkeypatch.setattr(settings, "model_auth", "api_key")
        with pytest.raises(SystemExit):
            rec.require_plan_auth(allow_api=False)
        rec.require_plan_auth(allow_api=True)

    def test_the_plan_and_the_fake_pass(self, monkeypatch):
        for auth in ("subscription", "fake"):
            monkeypatch.setattr(settings, "model_auth", auth)
            rec.require_plan_auth(allow_api=False)

    def test_the_estimate_counts_calls_tokens_and_dollars(self):
        est = rec.estimate_cost(QUESTIONS, system="dnd5e", passes=3)
        assert est["calls"] == 6
        assert est["input_tokens"] > 3 * 2 * 500
        assert est["usd"] > 0
        assert est["model"] == settings.model_dm


class TestMain:
    def test_estimate_prints_the_cost_and_records_nothing(self, tmp_path, capsys):
        assert rec.main(["--set", "practice", "--label", "B", "--estimate",
                         "--passes", "3", "--out", str(tmp_path / "x.yaml")]) == 0
        assert "calls on" in capsys.readouterr().out
        assert not (tmp_path / "x.yaml").exists()
        assert fake.requests == []

    def test_a_pass_writes_the_file(self, tmp_path):
        fake.answer_by_default(fake.Reply("", calls=(("lookup_rule", {"searches": ["a"]}),)))
        out = tmp_path / "p.yaml"
        assert rec.main(["--set", "practice", "--label", "B", "--out", str(out)]) == 0
        saved = yaml.safe_load(out.read_text())
        assert saved["label"] == "B" and saved["searches"]

    def test_a_reply_without_a_lookup_ends_the_run_with_an_error(self, tmp_path, capsys):
        fake.answer_by_default(fake.Reply("two squares"))
        out = tmp_path / "p.yaml"
        assert rec.main(["--set", "practice", "--label", "B", "--out", str(out)]) == 1
        assert "FAILED" in capsys.readouterr().err
        assert not out.exists()

    def test_a_call_with_only_blank_searches_fails_loudly(self):
        fake.answer_by_default(fake.Reply("", calls=(("lookup_rule", {"searches": [" "]}),)))
        with pytest.raises(rec.NoLookup, match="no search"):
            record(QUESTIONS[:1])


class TestRecordedFiles:
    """CI scores the A files: they must come from the prompt and tool play uses now."""

    @pytest.mark.parametrize("name,system", [
        ("srd-A", "dnd5e"), ("practice-A", "dnd5e"), ("13th-age-A", "13th-age-2e")])
    def test_the_shipped_pass_was_recorded_under_todays_wording(self, name, system):
        from pathlib import Path

        saved = yaml.safe_load(Path(f"evals/rule-searches/{name}.yaml").read_text())
        assert saved["wording_hash"] == rec.wording_hash(system)
