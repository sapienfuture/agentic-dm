"""Dungeons & Dragons 5e: its rule documents, their editions, and the default edition.

The only game system today. A campaign will name its system; until a second one
exists this module is where every 5e-specific fact lives.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.canon.srd import SRD51, DocSpec, Spec

#: Stored on books and sections as the year of the rules, a plain string.
EDITION_2014 = "2014"
EDITION_2024 = "2024"
DEFAULT_EDITION = EDITION_2024

#: How an answer names an edition. "5.5e" is never used; change the wording here.
EDITION_LABELS = {EDITION_2014: "2014 rules", EDITION_2024: "2024 rules"}


def edition_label(edition: str) -> str:
    return EDITION_LABELS[edition]


@dataclass(frozen=True)
class RuleDocument:
    """One openly licensed rules PDF and how to read it."""

    key: str
    title: str
    #: Every id the loader writes starts `prefix:`; a reload clears only that.
    prefix: str
    edition: str
    licence: str
    attribution: str
    spec: DocSpec
    filename: str
    #: Where to download it, and the checksum it must have; None where not pinned.
    url: str | None = None
    sha256: str | None = None


#: Measured off the real PDF (364 pages): headings are `GillSans-SemiBold` at
#: 26 / 18 / 14 / 12; a stat block names itself in that face at 14.8; the page
#: number is that face at 11; the footer is `GillSans` at 11, body prose 9.5.
#: The face also sets table heads and labels, so only the page number is dropped.
SRD52 = DocSpec(
    ladder={26.0: 1, 18.0: 2, 14.0: 3, 12.0: 4},
    heading_font="GillSans-SemiBold",
    page_number_size=11.0,
    footer_fonts=("GillSans",),
    footer_size=11.0,
    statblock_font="GillSans-SemiBold",
    statblock_size=14.8,
    keep_other_heading_font=True,
    small_caps_marker="-SC",
    entries={
        "Spells": Spec("SPELL", under=("Spell Descriptions",), level=4),
        "Rules Glossary": Spec("RULE", under=("Rules Definitions",), level=4),
        "Feats": Spec("RULE", under=("Feat Descriptions",), level=4),
        "Magic Items": Spec("ITEM", under=("Magic Items A-Z",), level=4),
        "Monsters A-Z": Spec("MONSTER", statblock=True),
        "Animals": Spec("MONSTER", statblock=True),
    },
)

DOCUMENTS: dict[str, RuleDocument] = {
    "srd51": RuleDocument(
        key="srd51",
        title="System Reference Document 5.1",
        prefix="srd",
        edition=EDITION_2014,
        licence="Open Gaming License v1.0a",
        attribution=(
            "System Reference Document 5.1 Copyright 2023, Wizards of the Coast, LLC. "
            "Authors Mike Mearls, Jeremy Crawford, Chris Perkins, Rodney Thompson, "
            "Peter Lee, James Wyatt, Robert J. Schwalb, Bruce R. Cordell, "
            "Chris Sims, and Steve Townshend, based on original material by "
            "E. Gary Gygax and Dave Arneson."
        ),
        spec=SRD51,
        filename="SRD-OGL_V5.1.pdf",
    ),
    "srd52": RuleDocument(
        key="srd52",
        title="System Reference Document 5.2.1",
        prefix="srd52",
        edition=EDITION_2024,
        licence="CC-BY-4.0",
        attribution=(
            "This work includes material from the System Reference Document 5.2.1 "
            "(\"SRD 5.2.1\") by Wizards of the Coast LLC, available at "
            "https://www.dndbeyond.com/srd. The SRD 5.2.1 is licensed under the "
            "Creative Commons Attribution 4.0 International License, available at "
            "https://creativecommons.org/licenses/by/4.0/legalcode."
        ),
        spec=SRD52,
        filename="SRD_CC_v5.2.1.pdf",
        url="https://media.dndbeyond.com/compendium-images/srd/5.2/SRD_CC_v5.2.1.pdf",
        sha256="8974902d109d6e63672d7c490bde9ccf052410503d9cfa768237154fbc5e3d87",
    ),
}


#: How players say a rule, keyed by the word the rule is headed with in the glossary.
#: A question that holds every word of a phrase (any order) searches for the rule's word
#: too. Search words and the meaning query only: a phrase is a guess, never a name anchor.
#: Written from the glossary's own headings, small and general. Never add a phrase to fix
#: one eval question (docs/plans/rules-reader-free-fixes.md).
RULE_PHRASES: dict[str, tuple[str, ...]] = {
    "dehydration": ("run out of water", "no water", "without water", "nothing to drink"),
    "stable": ("stop rolling death saves", "stabilize", "stop dying", "stop bleeding out"),
    "influence": ("talk into", "persuade", "convince", "sweet talk"),
    "prone": ("knocked down", "fall over", "lying on the ground"),
    "unconscious": ("knocked out", "passed out", "out cold"),
    "frightened": ("scared", "terrified", "afraid"),
    "petrified": ("turned to stone", "turn to stone"),
    "deafened": ("can't hear", "cannot hear"),
    "blinded": ("can't see", "cannot see", "lose my sight"),
    "exhaustion": ("worn out", "too tired"),
    "long rest": ("sleep for the night", "full night's rest", "night's sleep"),
    "initiative": ("who goes first", "turn order"),
    "surprise": ("ambush", "caught off guard"),
    "critical hit": ("natural 20", "nat 20"),
    "concentration": ("stop concentrating", "break concentration", "lose focus on a spell"),
    "two-weapon fighting": ("dual wield", "fight with two weapons"),
    "mounted": ("ride a horse", "riding a horse", "on horseback"),
    "ready": ("hold my action", "delay my turn", "wait for a trigger"),
    "dodge": ("focus on defense", "defend myself"),
    "help": ("assist an ally", "lend a hand"),
    "hide": ("sneak past", "stay out of sight"),
}
