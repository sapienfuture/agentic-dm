"""The security self-test's own logic, against stand-in scanners.

The real gitleaks and osv-scanner run only in CI (the `security` job runs the
self-test with the real, checksum-pinned binaries before the real scans).
These tests prove the self-test fails a scanner that misses a planted secret,
leaks the secret into its output, or passes a vulnerable lockfile.
"""

import stat

import pytest
import security_selftest as st

pytestmark = pytest.mark.ci_only

# A stand-in gitleaks: finds a planted secret by name in history, prints it redacted.
GOOD_GITLEAKS = """#!/bin/sh
for last; do :; done
if git -C "$last" log -p | grep -q 'ghp_'; then echo "Secret: REDACTED"; exit 1; fi
exit 0
"""
BLIND_GITLEAKS = "#!/bin/sh\nexit 0\n"
LEAKY_GITLEAKS = """#!/bin/sh
for last; do :; done
v=$(git -C "$last" log -p | grep -o 'ghp_[A-Za-z0-9]*' | head -1)
if [ -n "$v" ]; then echo "Secret: $v"; exit 1; fi
exit 0
"""
GOOD_OSV = """#!/bin/sh
for last; do :; done
if grep -q lodash "$last"; then echo "found 3 vulnerabilities"; exit 1; fi
exit 0
"""
BLIND_OSV = "#!/bin/sh\nexit 0\n"
ERRORING_OSV = "#!/bin/sh\nexit 127\n"


def script(tmp_path, name, body):
    p = tmp_path / name
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def test_good_scanners_pass(tmp_path):
    g = script(tmp_path, "g", GOOD_GITLEAKS)
    o = script(tmp_path, "o", GOOD_OSV)
    assert st.run_selftest(g, o) == []


def test_a_gitleaks_that_misses_the_planted_secret_fails(tmp_path):
    g = script(tmp_path, "g", BLIND_GITLEAKS)
    o = script(tmp_path, "o", GOOD_OSV)
    assert any("gitleaks" in p and "did not flag" in p for p in st.run_selftest(g, o))


def test_a_gitleaks_that_prints_the_secret_fails(tmp_path):
    g = script(tmp_path, "g", LEAKY_GITLEAKS)
    o = script(tmp_path, "o", GOOD_OSV)
    problems = st.run_selftest(g, o)
    assert any("printed the secret" in p for p in problems)
    assert not any("ghp_" in p for p in problems)  # and the self-test does not echo it either


def test_an_osv_scanner_that_misses_the_vulnerable_lockfile_fails(tmp_path):
    g = script(tmp_path, "g", GOOD_GITLEAKS)
    assert any("osv" in p for p in st.run_selftest(g, script(tmp_path, "o", BLIND_OSV)))


def test_an_osv_scanner_that_errors_is_not_mistaken_for_a_finding(tmp_path):
    g = script(tmp_path, "g", GOOD_GITLEAKS)
    assert st.run_selftest(g, script(tmp_path, "o", ERRORING_OSV))


def test_the_planted_secret_is_not_a_literal_in_this_repo():
    # Built at runtime by concatenation, so no scanner finds a key in the source.
    src = open(st.__file__).read()
    assert st.fake_github_token() not in src
