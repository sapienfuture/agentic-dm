"""load_graph must import on a fresh install: pandas has to be a declared dependency."""

from backend.load_graph import walk_yamls


def test_walk_yamls_reads_nodes_from_nested_yaml(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    (tmp_path / "a.yaml").write_text("- id: n1\n  label: Place\n")
    (sub / "b.yml").write_text("- id: n2\n  label: Person\n")

    df = walk_yamls(str(tmp_path))

    assert sorted(df["id"]) == ["n1", "n2"]
    assert sorted(df["label"]) == ["Person", "Place"]


def test_walk_yamls_empty_directory_gives_empty_frame(tmp_path):
    assert walk_yamls(str(tmp_path)).empty
