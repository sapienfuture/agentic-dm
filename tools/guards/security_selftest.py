#!/usr/bin/env python3
"""Prove the security scanners work before trusting their silence.

A scanner that crashed or was misconfigured also exits quietly, and "no
findings" from it means nothing. This plants a fake secret in a temporary git
repo and a known-vulnerable package in a temporary lockfile, and checks:

  gitleaks: exits non-zero on the planted secret AND never prints its value
            (`--redact`); exits zero on a clean repo.
  osv-scanner: exits 1 (findings) on the vulnerable lockfile; exits 0 on a
            clean one. Any other exit code is an error, not a finding.

The fake key is built at run time by concatenation, so no secret-shaped string
sits in this repository's history.

Usage: security_selftest.py --gitleaks PATH --osv PATH
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def fake_github_token():
    return "gh" + "p_" + "aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5"


def fake_aws_key():
    return "AK" + "IA" + "ZXCVBNMQWERTYUIO"


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def _repo(root, text):
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    (root / "config.txt").write_text(text)
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "c")
    return root


def _run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def _lock(packages):
    deps = {name: version for name, version in packages.items()}
    pk = {"": {"name": "selftest", "version": "1.0.0", "dependencies": deps}}
    for name, version in packages.items():
        pk[f"node_modules/{name}"] = {"version": version}
    return json.dumps(
        {
            "name": "selftest",
            "version": "1.0.0",
            "lockfileVersion": 3,
            "requires": True,
            "packages": pk,
        },
        indent=2,
    )


def run_selftest(gitleaks, osv):
    problems = []
    secrets = [fake_github_token(), fake_aws_key()]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        dirty = _repo(
            tmp / "dirty",
            f"token = {secrets[0]}\naws_access_key_id = {secrets[1]}\n",
        )
        clean = _repo(tmp / "clean", "name = hello\n")
        base = [gitleaks, "git", "--redact", "--no-banner"]
        rc, out = _run([*base, str(dirty)])
        if rc == 0:
            problems.append("gitleaks did not flag a planted fake secret (exit 0)")
        if any(s in out for s in secrets):
            problems.append("gitleaks printed the secret value: --redact is not working")
        rc, out = _run([*base, str(clean)])
        if rc != 0:
            problems.append(f"gitleaks flagged a clean repo (exit {rc})")

        # lodash 4.17.15 has published advisories; left-pad 1.3.0 has none.
        vuln = tmp / "vuln" / "package-lock.json"
        ok = tmp / "ok" / "package-lock.json"
        for path, pkgs in ((vuln, {"lodash": "4.17.15"}), (ok, {"left-pad": "1.3.0"})):
            path.parent.mkdir()
            path.write_text(_lock(pkgs))
        rc, out = _run([osv, "scan", "source", "--lockfile", str(vuln)])
        if rc != 1:
            problems.append(
                f"osv-scanner did not flag a known-vulnerable lockfile (exit {rc}, want 1)"
            )
        rc, out = _run([osv, "scan", "source", "--lockfile", str(ok)])
        if rc != 0:
            problems.append(f"osv-scanner did not pass a clean lockfile (exit {rc}, want 0)")
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--gitleaks", required=True)
    ap.add_argument("--osv", required=True)
    ns = ap.parse_args(argv)
    problems = run_selftest(ns.gitleaks, ns.osv)
    for p in problems:
        print(f"security self-test: {p}", file=sys.stderr)
    if not problems:
        print("security self-test: scanners flag planted violations and pass clean controls")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
