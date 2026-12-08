"""Fetching a pinned rule document: downloads once, checks its checksum, is idempotent.

A `file://` URL stands in for the network, so a real download path runs.
"""

import hashlib
from dataclasses import replace

import pytest

from backend.scripts.fetch_srd import ChecksumMismatch, fetch
from backend.system.dnd5e import RULE_DOCUMENTS

BODY = b"%PDF-1.7 synthetic"


@pytest.fixture
def doc(tmp_path):
    source = tmp_path / "source.pdf"
    source.write_bytes(BODY)
    return replace(RULE_DOCUMENTS["srd52"], url=source.as_uri(),
                   sha256=hashlib.sha256(BODY).hexdigest())


def test_it_downloads_and_verifies(doc, tmp_path):
    path = fetch(doc, tmp_path / "data")
    assert path.read_bytes() == BODY


def test_a_second_run_downloads_nothing(doc, tmp_path):
    dest = tmp_path / "data"
    path = fetch(doc, dest)
    stamp = path.stat().st_mtime_ns
    assert fetch(doc, dest) == path
    assert path.stat().st_mtime_ns == stamp


def test_a_wrong_checksum_is_refused_and_leaves_no_file(doc, tmp_path):
    bad = replace(doc, sha256="0" * 64)
    with pytest.raises(ChecksumMismatch):
        fetch(bad, tmp_path / "data")
    assert not (tmp_path / "data" / bad.filename).exists()


def test_a_damaged_copy_on_disk_is_replaced(doc, tmp_path):
    dest = tmp_path / "data"
    dest.mkdir()
    (dest / doc.filename).write_bytes(b"truncated")
    assert fetch(doc, dest).read_bytes() == BODY
