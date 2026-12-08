"""Known-vulnerable packages (osv-scanner): today's are held on a shrink-only list.

Keys are lockfile::ecosystem::package::version, read from osv-scanner's JSON.
A package version that newly has advisories fails; one that no longer does
(upgraded, or the advisory withdrawn) is stale and fails until the list shrinks.
"""

import json

import guard_common as gc
import guard_osv


def report(root, *packages):
    """An osv-scanner v2 JSON report: packages are (lockfile, ecosystem, name, version)."""
    results = {}
    for lock, eco, name, version in packages:
        src = results.setdefault(
            lock, {"source": {"path": str(root / lock), "type": "lockfile"}, "packages": []}
        )
        src["packages"].append(
            {
                "package": {"name": name, "version": version, "ecosystem": eco},
                "vulnerabilities": [{"id": "GHSA-xxxx-yyyy-zzzz"}],
                "groups": [{"ids": ["GHSA-xxxx-yyyy-zzzz"]}],
            }
        )
    return {"results": list(results.values())}


def test_keys_are_relative_lockfile_ecosystem_package_version(tmp_path):
    rep = report(
        tmp_path,
        ("web/package-lock.json", "npm", "next", "16.3.1"),
        ("uv.lock", "PyPI", "mcp", "1.29.1"),
    )
    assert guard_osv.findings(rep, tmp_path) == [
        "uv.lock::PyPI::mcp::1.29.1",
        "web/package-lock.json::npm::next::16.3.1",
    ]


def test_an_empty_report_has_no_findings(tmp_path):
    assert guard_osv.findings({"results": []}, tmp_path) == []
    assert guard_osv.findings({}, tmp_path) == []


def test_a_newly_vulnerable_package_fails_and_a_fixed_one_is_stale(tmp_path):
    base = tmp_path / "osv.json"
    base.write_text(json.dumps(["uv.lock::PyPI::mcp::1.29.1"]))
    planted = guard_osv.findings(
        report(tmp_path, ("uv.lock", "PyPI", "mcp", "1.29.1"), ("uv.lock", "PyPI", "rsa", "4.0")),
        tmp_path,
    )
    problems = gc.ratchet("list", planted, base, lambda: None, "osv")
    assert any("NEW" in p and "rsa" in p for p in problems)

    fixed = guard_osv.findings({"results": []}, tmp_path)
    problems = gc.ratchet("list", fixed, base, lambda: None, "osv")
    assert any("STALE" in p and "mcp" in p for p in problems)

    clean = guard_osv.findings(report(tmp_path, ("uv.lock", "PyPI", "mcp", "1.29.1")), tmp_path)
    assert gc.ratchet("list", clean, base, lambda: None, "osv") == []


def test_main_exits_nonzero_on_new_and_zero_on_match(tmp_path, monkeypatch):
    base = tmp_path / "osv.json"
    base.write_text(json.dumps(["uv.lock::PyPI::mcp::1.29.1"]))
    out = tmp_path / "out.json"
    monkeypatch.setattr(guard_osv, "_main_baseline", lambda: None)

    out.write_text(json.dumps(report(tmp_path, ("uv.lock", "PyPI", "mcp", "1.29.1"))))
    assert guard_osv.main([str(out), "--root", str(tmp_path), "--baseline", str(base)]) == 0

    out.write_text(json.dumps(report(tmp_path, ("uv.lock", "PyPI", "rsa", "4.0"))))
    assert guard_osv.main([str(out), "--root", str(tmp_path), "--baseline", str(base)]) == 1


def test_the_repo_baseline_is_sorted_and_unique():
    held = json.loads((gc.BASELINES / "osv.json").read_text())
    assert held == sorted(set(held))
    assert all(k.count("::") == 3 for k in held)
