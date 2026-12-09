"""The system registry: a campaign names a system by key, and the key is checked."""

import pytest

from backend.system import GameSystem, dnd5e, get_system, system_keys, thirteenth_age


class TestRegistry:
    def test_both_systems_are_registered(self):
        assert get_system("dnd5e") is dnd5e
        assert get_system("13th-age-2e") is thirteenth_age

    def test_the_keys_are_listed_in_one_place(self):
        assert set(system_keys()) == {"dnd5e", "13th-age-2e"}

    def test_an_unknown_key_says_what_is_known(self):
        with pytest.raises(ValueError, match="nope") as caught:
            get_system("nope")
        assert "13th-age-2e" in str(caught.value) and "dnd5e" in str(caught.value)

    @pytest.mark.parametrize("key", ["dnd5e", "13th-age-2e"])
    def test_every_system_conforms_to_the_protocol(self, key):
        system = get_system(key)
        assert isinstance(system, GameSystem)
        assert system.KEY == key
        assert system.NAME
        assert system.RULE_DOCUMENTS
        for edition in {d.edition for d in system.RULE_DOCUMENTS.values()}:
            assert system.edition_label(edition)

    def test_no_two_systems_share_a_rule_document_prefix(self):
        prefixes = [d.prefix for k in system_keys()
                    for d in get_system(k).RULE_DOCUMENTS.values()]
        assert len(set(prefixes)) == len(prefixes)


class TestFiveE:
    def test_it_keeps_its_key_and_srd_documents(self):
        assert dnd5e.KEY == "dnd5e"
        assert set(dnd5e.RULE_DOCUMENTS) == {"srd51", "srd52"}


class TestThirteenthAge:
    def test_it_is_the_2e_draft(self):
        assert thirteenth_age.KEY == "13th-age-2e"
        assert thirteenth_age.NAME == "13th Age 2nd Edition"
        assert thirteenth_age.EDITION == "2e-draft-2025-05"
        assert thirteenth_age.edition_label(thirteenth_age.EDITION)

    def test_it_names_the_two_books_without_a_download(self):
        docs = thirteenth_age.RULE_DOCUMENTS
        assert {d.prefix for d in docs.values()} == {"13a2hh", "13a2gmg"}
        for doc in docs.values():
            assert doc.url is None and doc.sha256 is None  # private files
            assert doc.filename.endswith(".pdf")
            assert doc.edition == thirteenth_age.EDITION

    def test_both_books_have_a_reader_spec(self):
        assert all(d.spec is not None for d in thirteenth_age.RULE_DOCUMENTS.values())
