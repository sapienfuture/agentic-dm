"""The 13th Age loader's command line: what it does with a missing or present folder."""

import sys

from backend.scripts import load_13th_age


def test_a_folder_without_the_pdfs_is_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["load_13th_age", "--dir", str(tmp_path)])
    assert load_13th_age.main() == 1
    assert "no such file" in capsys.readouterr().err


def test_without_apply_nothing_is_written(tmp_path, monkeypatch, capsys):
    for doc in load_13th_age.RULE_DOCUMENTS.values():
        (tmp_path / doc.filename).write_bytes(b"")
    seen = []
    monkeypatch.setattr(load_13th_age, "load",
                        lambda pdf, doc, apply: seen.append(apply) or {"entries": 3})
    monkeypatch.setattr(sys, "argv", ["load_13th_age", "--dir", str(tmp_path)])
    assert load_13th_age.main() == 0
    assert seen == [False, False]
    assert "nothing written" in capsys.readouterr().out
