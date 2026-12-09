#!/usr/bin/env python3
"""The merge desk's mechanical steps: trial a batch, land it pinned, prove it, clean up.

The desk thread runs this; the rules it follows are in .claude/skills/dm-land/SKILL.md.

    uv run python tools/merge_desk.py trial 12:<40-hex sha> 15:<40-hex sha>
    uv run python tools/merge_desk.py status desk/trial-20261208-230000
    uv run python tools/merge_desk.py land desk/trial-20261208-230000 [--fix 12]
    uv run python tools/merge_desk.py solo desk/trial-20261208-230000
    uv run python tools/merge_desk.py after-red desk/trial-20261208-230000
    uv run python tools/merge_desk.py cleanup [desk/trial-... ...]

A tap is a PR number and the full commit Seth saw. The desk builds
desk/trial-<time> from main, squashes each tapped head into it (one single-parent
commit each, as GitHub will, in tap order), and pushes it; CI's push trigger runs
one check for the batch. Landing re-checks everything first (trial green, main unmoved
and green, every head still its tapped commit), merges each PR through the GitHub API
with sha=<tap>, then compares main's tree with the trial's. The desk never pushes to a PR
branch and only ever deletes desk/trial-* branches it made itself.

Exit codes: 0 done, 1 stopped or refused (the reason is printed), 2 bad usage.
"""

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")
TRIAL_BRANCH = re.compile(r"^desk/trial-[A-Za-z0-9._-]+$")
DEFAULT_REPO = "sapienfuture/agentic-dm"
MERGE_METHOD = "squash"


class DeskError(Exception):
    """A step the desk refuses or cannot do; the message says why."""


@dataclass
class Entry:
    number: int
    sha: str


@dataclass
class Trial:
    branch: str
    base: str
    trial_sha: str | None = None
    entries: list = field(default_factory=list)
    dropped: list = field(default_factory=list)
    held: list = field(default_factory=list)
    landing: str = ""  # "", "partial" (stopped mid-landing) or "landed"

    @classmethod
    def load(cls, data):
        t = cls(**data)
        t.entries = [Entry(**e) if isinstance(e, dict) else e for e in t.entries]
        t.dropped = [tuple(d) for d in t.dropped]
        t.held = [tuple(h) for h in t.held]
        return t


@dataclass
class LandResult:
    landed: list = field(default_factory=list)
    stopped: str = ""
    tree_matches: bool | None = None


@dataclass
class RedBatchPlan:
    land: Trial | None
    back_to_thread: list
    requeue: list
    dropped: list


def parse_pairs(args):
    """`12:<40-hex sha>` words to [(12, sha)]; anything unpinned is refused."""
    pairs = []
    for word in args:
        number, _, sha = word.partition(":")
        if not number.isdigit() or not SHA.match(sha):
            raise DeskError(f"{word!r} is not <PR number>:<full 40-character commit>")
        if int(number) in {n for n, _ in pairs}:
            raise DeskError(f"PR {number} is named twice")
        pairs.append((int(number), sha))
    return pairs


def _run(args, cwd=None):
    proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise DeskError(
            f"{' '.join(args[:4])} failed: {proc.stderr.strip() or proc.stdout.strip()}"
        )
    return proc.stdout


class GhClient:
    """GitHub through `gh api` (REST only). Every merge call carries sha=<tapped commit>."""

    def __init__(self, repo=DEFAULT_REPO, run=_run):
        self.repo = repo
        self.run = run

    def _get(self, path):
        return json.loads(self.run(["gh", "api", f"repos/{self.repo}/{path}"]) or "{}")

    def pr(self, number):
        data = self._get(f"pulls/{number}")
        return {
            "head_sha": data["head"]["sha"],
            "draft": data.get("draft", False),
            "state": data["state"],
            "base_ref": data["base"]["ref"],
        }

    def _conclusion(self, query):
        runs = self._get(f"actions/workflows/ci.yml/runs?{query}&event=push&per_page=5")
        runs = runs.get("workflow_runs", [])
        if not runs or runs[0].get("status") != "completed":
            return None
        return runs[0]["conclusion"]

    def run_conclusion(self, sha):
        """The newest CI push run on this commit: None while running or missing."""
        return self._conclusion(f"head_sha={sha}")

    def main_conclusion(self, sha):
        """Main's own CI run on exactly this commit: None while running or missing."""
        return self._conclusion(f"head_sha={sha}&branch=main")

    def merge(self, number, sha, method):
        if not SHA.match(sha):
            raise DeskError(f"refusing an unpinned merge of PR {number}")
        self.run(
            [
                "gh",
                "api",
                "-X",
                "PUT",
                f"repos/{self.repo}/pulls/{number}/merge",
                "-f",
                f"sha={sha}",
                "-f",
                f"merge_method={method}",
            ]
        )


class Desk:
    def __init__(self, workdir, github, state_path=None, git=None, clock=None):
        self.workdir = Path(workdir)
        self.github = github
        self.state_path = Path(state_path or self.workdir / ".git" / "merge-desk.json")
        self.git = git or (lambda *a: _run(["git", *a], cwd=self.workdir))
        self.clock = clock or (lambda: datetime.now(UTC).strftime("%Y%m%d-%H%M%S"))
        self.state = {"made": [], "trials": {}}
        if self.state_path.exists():
            self.state.update(json.loads(self.state_path.read_text()))

    # -- state -------------------------------------------------------------

    def save_state(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(self.state, indent=2, sort_keys=True))

    def _record(self, trial):
        if trial.trial_sha and trial.branch not in self.state["made"]:
            self.state["made"].append(trial.branch)
        self.state["trials"][trial.branch] = asdict(trial)
        self.save_state()

    def recorded(self, branch):
        if branch not in self.state["trials"]:
            raise DeskError(f"no trial named {branch} in {self.state_path}")
        return Trial.load(self.state["trials"][branch])

    # -- git helpers -------------------------------------------------------

    def _main(self):
        self.git("fetch", "-q", "origin", "main")
        return self.git("rev-parse", "origin/main").strip()

    def _is_ancestor(self, older, newer):
        try:
            self.git("merge-base", "--is-ancestor", older, newer)
        except DeskError:
            return False
        return True

    def _fetch_head(self, number):
        self.git("fetch", "-q", "origin", f"refs/pull/{number}/head")
        return self.git("rev-parse", "FETCH_HEAD").strip()

    # -- trial -------------------------------------------------------------

    def _vet(self, number, sha):
        """None if the PR may join a trial, else ('drop' | 'hold', reason)."""
        pr = self.github.pr(number)
        if pr["state"] != "open":
            return "drop", f"PR {number} is {pr['state']}"
        if pr["draft"]:
            return "drop", f"PR {number} is a draft"
        if pr["head_sha"] != sha:
            return "drop", (
                f"PR {number} head is {pr['head_sha'][:7]}, not the tapped {sha[:7]}; "
                "it needs a new tap"
            )
        if pr["base_ref"] != "main":
            return "hold", (
                f"PR {number} is stacked on {pr['base_ref']}; it waits for its parent to land, "
                "then its thread points the PR at main as it is (no merge of main) "
                "and the trial tests it"
            )
        return None

    def _merge_into_trial(self, branch, number, sha):
        try:
            fetched = self._fetch_head(number)
        except DeskError as exc:
            return f"PR {number} could not be fetched ({exc})"
        if fetched != sha:
            return f"PR {number} moved while the trial was built; it needs a new tap"
        if self._is_ancestor(sha, "origin/main"):
            return f"PR {number} at {sha[:7]} is already in main; nothing to land"
        try:
            self.git("merge", "-q", "--squash", sha)
        except DeskError as exc:
            conflicted = self.git("diff", "--name-only", "--diff-filter=U").split()
            self.git("reset", "-q", "--hard", "HEAD")
            if conflicted:
                return (
                    f"PR {number} has a conflict with main or an earlier PR in the batch "
                    f"({', '.join(conflicted)})"
                )
            return f"PR {number} could not be merged into the trial ({exc})"
        if not self.git("diff", "--cached", "--name-only").strip():
            self.git("reset", "-q", "--hard", "HEAD")
            return f"PR {number} at {sha[:7]} adds nothing to main and the batch; nothing to land"
        try:
            self.git("commit", "-q", "-m", f"{branch}: PR {number} at {sha}")
        except DeskError as exc:
            self.git("reset", "-q", "--hard", "HEAD")
            return f"PR {number} could not be committed to the trial ({exc})"
        return None

    def trial(self, pairs, branch=None):
        """Build and push one trial branch from main holding each tapped head."""
        base = self._main()
        trial = Trial(branch=branch or f"desk/trial-{self.clock()}", base=base)
        if not TRIAL_BRANCH.fullmatch(trial.branch):
            raise DeskError(f"{trial.branch} is not a desk/trial-* branch")
        if self.git("status", "--porcelain").strip():
            raise DeskError("the desk's clone is not clean; run the desk from a clean clone")
        self.git("checkout", "-q", "--detach", base)
        for number, sha in pairs:
            verdict = self._vet(number, sha)
            if verdict:
                (trial.held if verdict[0] == "hold" else trial.dropped).append((number, verdict[1]))
                continue
            reason = self._merge_into_trial(trial.branch, number, sha)
            if reason:
                trial.dropped.append((number, reason))
            else:
                trial.entries.append(Entry(number, sha))
        if trial.entries:
            trial.trial_sha = self.git("rev-parse", "HEAD").strip()
            self.git("push", "-q", "origin", f"HEAD:refs/heads/{trial.branch}")
        self._record(trial)
        return trial

    def solo_trials(self, batch):
        """After a red batch: one trial per PR on today's main, all pushed at once.

        A batch of one already is its PR's solo trial."""
        if len(batch.entries) == 1:
            return [batch]
        return [
            self.trial([(e.number, e.sha)], branch=f"{batch.branch}-pr{e.number}")
            for e in batch.entries
        ]

    def after_red_batch(self, batch, solos):
        """Reds go back; the first PR green alone lands from its own trial; the rest requeue."""
        batch_run = self.github.run_conclusion(batch.trial_sha)
        if batch_run in (None, "success"):
            raise DeskError(f"{batch.branch} is not red ({batch_run or 'still running'})")
        plan = RedBatchPlan(land=None, back_to_thread=[], requeue=[], dropped=[])
        for solo in solos:
            if not solo.entries:
                plan.dropped.extend(solo.dropped + solo.held)
                continue
            conclusion = self.github.run_conclusion(solo.trial_sha)
            if conclusion is None:
                raise DeskError(f"{solo.branch} is still running; wait for it")
            entry = solo.entries[0]
            if conclusion != "success":
                plan.back_to_thread.append(entry.number)
            elif plan.land is None:
                plan.land = solo
            else:
                plan.requeue.append((entry.number, entry.sha))
        return plan

    # -- landing -----------------------------------------------------------

    def _blocker(self, trial, fix):
        """The reason landing must not start, or None."""
        if not trial.entries or not trial.trial_sha:
            return f"{trial.branch} holds no PR"
        conclusion = self.github.run_conclusion(trial.trial_sha)
        if conclusion is None:
            return f"the trial run for {trial.branch} is still running"
        if conclusion != "success":
            return f"the trial run for {trial.branch} is red ({conclusion}); nothing lands"
        now = self._main()
        if now != trial.base:
            moved = f"{trial.base[:7]} -> {now[:7]}"
            return f"main moved since the trial started ({moved}); build a new trial"
        main_run = self.github.main_conclusion(now)
        if main_run is None:
            return f"main's own check on {now[:7]} is still running; wait for it"
        is_fix = fix is not None and [e.number for e in trial.entries] == [fix]
        if main_run != "success" and not is_fix:
            return (
                f"main is red ({main_run}); nothing lands except the fix, alone, named with --fix"
            )
        for e in trial.entries:
            verdict = self._vet(e.number, e.sha)
            if verdict:
                return f"{verdict[1]}; nothing landed"
        return None

    def land(self, trial, fix=None):
        """Merge each PR pinned to its tapped commit, in tap order, then compare trees."""
        result = LandResult()
        result.stopped = self._blocker(trial, fix) or ""
        if result.stopped:
            return result
        expected = trial.base
        for e in trial.entries:
            if result.landed:
                now = self._main()
                if self.git("rev-parse", f"{now}^").strip() != expected:
                    result.stopped = (
                        f"main moved between the desk's merges (expected one commit on "
                        f"{expected[:7]}, found {now[:7]}); stop and report. "
                        "The rest need a new trial."
                    )
                    return result
                expected = now
            try:
                self.github.merge(e.number, e.sha, MERGE_METHOD)
            except DeskError as exc:
                result.stopped = (
                    f"GitHub refused PR {e.number}: {exc}. Report it once; try no other route."
                )
                return result
            result.landed.append(e.number)
            trial.landing = "partial"
            self._record(trial)
        trial.landing = "landed"
        self._record(trial)
        self._main()
        main_tree = self.git("rev-parse", "origin/main^{tree}").strip()
        trial_tree = self.git("rev-parse", f"{trial.trial_sha}^{{tree}}").strip()
        result.tree_matches = main_tree == trial_tree
        if not result.tree_matches:
            diff = self.git("diff", "--name-only", trial.trial_sha, "origin/main").split()
            result.stopped = (
                "main's tree differs from the trial's tree after landing; stop, report, "
                f"and wait for main's own check. Files that differ: {', '.join(diff)}"
            )
        return result

    # -- cleanup -----------------------------------------------------------

    def cleanup(self, branches=None):
        """Delete desk/trial-* branches this desk made (optionally only those named).

        A trial stopped part-way through landing is kept unless named: it is the
        record of what was tested while main holds only some of it."""
        deleted = []
        for b in list(self.state["made"]):
            if branches is not None and b not in branches:
                continue
            partial = b in self.state["trials"] and self.recorded(b).landing == "partial"
            if partial and branches is None:
                continue
            self.state["made"].remove(b)
            if not TRIAL_BRANCH.fullmatch(b):
                continue
            self.git("push", "-q", "origin", "--delete", b)
            self.state["trials"].pop(b, None)
            deleted.append(b)
        self.save_state()
        return deleted


def _show(obj):
    print(json.dumps(asdict(obj) if hasattr(obj, "__dataclass_fields__") else obj, indent=2))


def _command(desk, args):
    """Run one sub-command; True means done, False means stopped."""
    if args.cmd == "trial":
        trial = desk.trial(parse_pairs(args.pairs))
        _show(trial)
        return bool(trial.entries)
    if args.cmd == "status":
        trial = desk.recorded(args.branch)
        _show({"branch": trial.branch, "conclusion": desk.github.run_conclusion(trial.trial_sha)})
        return True
    if args.cmd == "solo":
        _show([asdict(t) for t in desk.solo_trials(desk.recorded(args.branch))])
        return True
    if args.cmd == "after-red":
        batch = desk.recorded(args.branch)
        solos = [batch]
        if len(batch.entries) > 1:
            solos = [desk.recorded(f"{batch.branch}-pr{e.number}") for e in batch.entries]
        _show(desk.after_red_batch(batch, solos))
        return True
    if args.cmd == "land":
        result = desk.land(desk.recorded(args.branch), fix=args.fix)
        _show(result)
        return not result.stopped
    _show({"deleted": desk.cleanup(args.branches or None)})
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--workdir", default=".")
    parser.add_argument("--state", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("trial").add_argument("pairs", nargs="+")
    for name in ("status", "solo", "after-red"):
        sub.add_parser(name).add_argument("branch")
    land = sub.add_parser("land")
    land.add_argument("branch")
    land.add_argument("--fix", type=int, default=None)
    sub.add_parser("cleanup").add_argument("branches", nargs="*")
    args = parser.parse_args(argv)
    desk = Desk(args.workdir, GhClient(args.repo), state_path=args.state)
    try:
        return 0 if _command(desk, args) else 1
    except DeskError as exc:
        print(f"merge desk: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
