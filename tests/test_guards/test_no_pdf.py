"""No PDF may be committed: the SRD is fetched into gitignored data/, never stored."""

import subprocess
from pathlib import Path

from guard_no_pdf import find_pdfs, tracked_files

ROOT = Path(__file__).resolve().parents[2]


def test_a_committed_pdf_is_found_whatever_its_case_or_folder():
    files = ["a.py", "docs/SRD.PDF", "data/x.pdf", "web/report.Pdf", "notes.md"]
    assert find_pdfs(files) == ["data/x.pdf", "docs/SRD.PDF", "web/report.Pdf"]


def test_a_tree_with_no_pdf_is_clean():
    assert find_pdfs(["a.py", "README.md"]) == []


def test_this_repository_has_no_tracked_pdf():
    assert find_pdfs(tracked_files()) == [], "a .pdf is committed; remove it and fetch it instead"


def test_the_check_runs_as_a_script_and_exits_zero_on_a_clean_tree():
    assert subprocess.run(["python3", "tools/guards/guard_no_pdf.py"], cwd=ROOT).returncode == 0
