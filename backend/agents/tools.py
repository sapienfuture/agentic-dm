"""DM tools: NPC and encounter generation, and the canon questions."""

import random

from pydantic import BaseModel, Field

from backend.canon.lookup import CanonLookup


class NPCResult(BaseModel):
    """Generated NPC."""

    name: str
    role: str
    race: str
    personality: list[str] = Field(default_factory=list)
    motivations: list[str] = Field(default_factory=list)
    appearance: str = ""
    voice_notes: str = ""
    secret: str | None = None


class EncounterResult(BaseModel):
    """Generated encounter."""

    difficulty: str
    environment: str
    party_level: int
    monsters: list[dict] = Field(default_factory=list)
    total_xp: int = 0
    description: str = ""
    tactics: str = ""


class DMTools:
    """Tools for DM operations."""

    # CR to XP conversion table
    CR_XP_TABLE = {
        0: 10, 0.125: 25, 0.25: 50, 0.5: 100,
        1: 200, 2: 450, 3: 700, 4: 1100, 5: 1800,
        6: 2300, 7: 2900, 8: 3900, 9: 5000, 10: 5900,
        11: 7200, 12: 8400, 13: 10000, 14: 11500, 15: 13000,
        16: 15000, 17: 18000, 18: 20000, 19: 22000, 20: 25000,
    }

    # Difficulty XP thresholds per character level
    DIFFICULTY_THRESHOLDS = {
        1: {"easy": 25, "medium": 50, "hard": 75, "deadly": 100},
        2: {"easy": 50, "medium": 100, "hard": 150, "deadly": 200},
        3: {"easy": 75, "medium": 150, "hard": 225, "deadly": 400},
        4: {"easy": 125, "medium": 250, "hard": 375, "deadly": 500},
        5: {"easy": 250, "medium": 500, "hard": 750, "deadly": 1100},
        6: {"easy": 300, "medium": 600, "hard": 900, "deadly": 1400},
        7: {"easy": 350, "medium": 750, "hard": 1100, "deadly": 1700},
        8: {"easy": 450, "medium": 900, "hard": 1400, "deadly": 2100},
        9: {"easy": 550, "medium": 1100, "hard": 1600, "deadly": 2400},
        10: {"easy": 600, "medium": 1200, "hard": 1900, "deadly": 2800},
    }

    # Personality traits for NPC generation
    PERSONALITY_TRAITS = [
        "friendly", "suspicious", "nervous", "confident", "greedy",
        "generous", "scholarly", "superstitious", "pragmatic", "idealistic",
        "cynical", "optimistic", "cautious", "reckless", "patient",
        "impatient", "formal", "casual", "secretive", "talkative",
    ]

    NPC_MOTIVATIONS = [
        "wealth", "power", "knowledge", "revenge", "protection",
        "freedom", "love", "duty", "curiosity", "survival",
        "redemption", "legacy", "justice", "pleasure", "faith",
    ]

    FANTASY_NAMES = {
        "human": ["Aldric", "Beren", "Cedric", "Elara", "Fiona", "Gwendolyn",
                  "Helena", "Isolde", "Marcus", "Nora", "Roland", "Theron"],
        "elf": ["Aelindra", "Caelynn", "Elrond", "Faelyn", "Galadriel",
                "Legolas", "Miriel", "Silvan", "Thranduil", "Vanya"],
        "dwarf": ["Balin", "Dain", "Gimli", "Kili", "Thorin", "Bombur",
                  "Helga", "Brina", "Dagna", "Rurik"],
        "halfling": ["Bilbo", "Frodo", "Merry", "Pippin", "Rosie",
                     "Cora", "Nilo", "Tansy", "Wren", "Brandy"],
        "tiefling": ["Akta", "Damaia", "Kallista", "Mephistopheles",
                     "Nemeia", "Orianna", "Therai", "Zariel"],
    }

    def __init__(self, canon: CanonLookup | None = None):
        """`canon` opens no connection until asked, so generation never touches Neo4j."""
        self.canon = canon or CanonLookup()

    def where_is(self, name: str) -> dict:
        """Look up where the book places an entity, and where to read about it.

        `name` resolves through `:Alias` nodes (exact, case-insensitive,
        apostrophe-folded; a misspelling resolves to nothing). Returns `accepted`
        and `proposed` placements KEPT APART (proposed is model output, often
        wrong) plus `passages`; an empty answer carries `miss_reason`.
        """
        return self.canon.where_is(name)

    def whats_here(self, place: str) -> dict:
        """Look up what the book puts in or under a place.

        Resolved like `where_is`. Returns `accepted` and `proposed` occupants kept
        apart, plus `sections`, and `miss_reason` on an empty answer.
        """
        return self.canon.whats_here(place)

    def lookup_canon(self, name: str) -> dict:
        """Look an entity up: labels, rung, mentions with evidence, and edges.

        Resolved like `where_is`. A `None` rung means unclassified, not unknown;
        `accepted` and `proposed` edges are kept apart.

        `named_by_book` is false when no section of the book names the thing (it
        came from extraction), so there is no sentence to quote; the DM must be
        able to tell it from a thing the book prints.
        """
        return self.canon.lookup(name)

    def generate_npc(
        self,
        role: str,
        race: str | None = None,
        context: str | None = None,
    ) -> NPCResult:
        """Generate a random NPC.

        Args:
            role: NPC's role (merchant, guard, innkeeper, etc.).
            race: Optional race, random if not specified.
            context: Optional context for generation.

        Returns:
            NPCResult with generated NPC details.
        """
        if not race:
            race = random.choice(list(self.FANTASY_NAMES.keys()))

        name_pool = self.FANTASY_NAMES.get(race.lower(), self.FANTASY_NAMES["human"])
        name = random.choice(name_pool)

        traits = random.sample(self.PERSONALITY_TRAITS, 2)
        motivations = random.sample(self.NPC_MOTIVATIONS, 2)

        appearances = {
            "human": "average height, weathered features",
            "elf": "tall and graceful, pointed ears",
            "dwarf": "stocky, thick beard",
            "halfling": "short, cheerful face",
            "tiefling": "horns, unusual skin tone",
        }
        appearance = appearances.get(race.lower(), "unremarkable appearance")

        voice_notes = self._generate_voice_notes(traits)

        secrets = [
            "is secretly a member of a thieves guild",
            "knows the location of a hidden treasure",
            "is being blackmailed by a local noble",
            "has a gambling debt to pay off",
            "is hiding from their past",
            "has witnessed a murder",
            "knows a dangerous secret about the local lord",
            None,  # Some NPCs have no secrets
        ]
        secret = random.choice(secrets)

        return NPCResult(
            name=name,
            role=role,
            race=race,
            personality=traits,
            motivations=motivations,
            appearance=appearance,
            voice_notes=voice_notes,
            secret=secret,
        )

    def _generate_voice_notes(self, traits: list[str]) -> str:
        """Generate voice notes based on personality traits."""
        notes = []
        if "nervous" in traits:
            notes.append("speaks quickly, stammers")
        if "confident" in traits:
            notes.append("speaks slowly and deliberately")
        if "suspicious" in traits:
            notes.append("speaks in hushed tones, glances around")
        if "friendly" in traits:
            notes.append("warm, welcoming tone")
        if "formal" in traits:
            notes.append("proper speech, uses titles")
        if "casual" in traits:
            notes.append("uses slang, relaxed speech")
        if "scholarly" in traits:
            notes.append("uses complex vocabulary")

        return "; ".join(notes) if notes else "neutral tone"

    def generate_encounter(
        self,
        difficulty: str,
        environment: str,
        party_level: int,
        party_size: int = 4,
    ) -> EncounterResult:
        """Generate a balanced combat encounter.

        Args:
            difficulty: easy, medium, hard, or deadly.
            environment: dungeon, forest, urban, etc.
            party_level: Average party level.
            party_size: Number of party members.

        Returns:
            EncounterResult with monster selection.
        """
        level = min(party_level, 10)  # Cap at level 10 in our table
        thresholds = self.DIFFICULTY_THRESHOLDS.get(level, self.DIFFICULTY_THRESHOLDS[1])
        target_xp = thresholds.get(difficulty.lower(), thresholds["medium"])
        total_budget = target_xp * party_size

        env_monsters = self._get_environment_monsters(environment)

        selected = []
        remaining_xp = total_budget
        attempts = 0

        while remaining_xp > 50 and attempts < 10:
            valid_monsters = [
                m for m in env_monsters
                if self.CR_XP_TABLE.get(m["cr"], 0) <= remaining_xp
            ]
            if not valid_monsters:
                break

            monster = random.choice(valid_monsters)
            monster_xp = self.CR_XP_TABLE.get(monster["cr"], 0)
            selected.append(monster)
            remaining_xp -= monster_xp
            attempts += 1

        # Calculate actual XP (with multiplier for multiple monsters)
        total_xp = sum(self.CR_XP_TABLE.get(m["cr"], 0) for m in selected)
        if len(selected) > 1:
            multiplier = 1.5 if len(selected) <= 2 else 2.0 if len(selected) <= 6 else 2.5
            total_xp = int(total_xp * multiplier)

        description = self._generate_encounter_description(selected, environment)
        tactics = self._generate_tactics(selected)

        return EncounterResult(
            difficulty=difficulty,
            environment=environment,
            party_level=party_level,
            monsters=selected,
            total_xp=total_xp,
            description=description,
            tactics=tactics,
        )

    def _get_environment_monsters(self, environment: str) -> list[dict]:
        """Get monsters appropriate for an environment."""
        # Basic monster pool - in production, query from database
        monsters = {
            "dungeon": [
                {"name": "Goblin", "cr": 0.25, "type": "humanoid"},
                {"name": "Skeleton", "cr": 0.25, "type": "undead"},
                {"name": "Zombie", "cr": 0.25, "type": "undead"},
                {"name": "Hobgoblin", "cr": 0.5, "type": "humanoid"},
                {"name": "Ghoul", "cr": 1, "type": "undead"},
                {"name": "Bugbear", "cr": 1, "type": "humanoid"},
                {"name": "Ogre", "cr": 2, "type": "giant"},
                {"name": "Minotaur", "cr": 3, "type": "monstrosity"},
            ],
            "forest": [
                {"name": "Wolf", "cr": 0.25, "type": "beast"},
                {"name": "Giant Spider", "cr": 1, "type": "beast"},
                {"name": "Dire Wolf", "cr": 1, "type": "beast"},
                {"name": "Owlbear", "cr": 3, "type": "monstrosity"},
                {"name": "Green Hag", "cr": 3, "type": "fey"},
            ],
            "urban": [
                {"name": "Bandit", "cr": 0.125, "type": "humanoid"},
                {"name": "Thug", "cr": 0.5, "type": "humanoid"},
                {"name": "Spy", "cr": 1, "type": "humanoid"},
                {"name": "Assassin", "cr": 8, "type": "humanoid"},
            ],
            "underdark": [
                {"name": "Drow", "cr": 0.25, "type": "humanoid"},
                {"name": "Giant Spider", "cr": 1, "type": "beast"},
                {"name": "Drider", "cr": 6, "type": "monstrosity"},
            ],
        }

        return monsters.get(environment.lower(), monsters["dungeon"])

    def _generate_encounter_description(
        self,
        monsters: list[dict],
        environment: str,
    ) -> str:
        """Generate a brief encounter description."""
        if not monsters:
            return "An empty area."

        monster_names = [m["name"] for m in monsters]
        unique_monsters = list(set(monster_names))

        if len(unique_monsters) == 1:
            count = len(monsters)
            name = unique_monsters[0]
            return f"{count} {name}{'s' if count > 1 else ''} lurk in the {environment}."
        else:
            names = ", ".join(unique_monsters[:-1]) + f" and {unique_monsters[-1]}"
            return f"A group of {names} block your path."

    def _generate_tactics(self, monsters: list[dict]) -> str:
        """Generate basic combat tactics."""
        if not monsters:
            return "No combat expected."

        tactics = []
        types = set(m["type"] for m in monsters)

        if "undead" in types:
            tactics.append("Undead attack mindlessly, focusing nearest targets")
        if "humanoid" in types:
            tactics.append("Humanoids work together, flanking when possible")
        if "beast" in types:
            tactics.append("Beasts target isolated or wounded prey")
        if "monstrosity" in types:
            tactics.append("Use terrain and ambush tactics")

        return ". ".join(tactics) if tactics else "Standard combat tactics."
