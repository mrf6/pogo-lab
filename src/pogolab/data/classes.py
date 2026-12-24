"""Core Pokémon GO data types."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum


class Type(StrEnum):
    """Elemental types in Pokémon GO."""

    NORMAL = "normal"
    FIRE = "fire"
    WATER = "water"
    GRASS = "grass"
    ELECTRIC = "electric"
    ICE = "ice"
    FIGHTING = "fighting"
    POISON = "poison"
    GROUND = "ground"
    FLYING = "flying"
    PSYCHIC = "psychic"
    BUG = "bug"
    ROCK = "rock"
    GHOST = "ghost"
    DRAGON = "dragon"
    DARK = "dark"
    STEEL = "steel"
    FAIRY = "fairy"


@dataclass(frozen=True, slots=True)
class TypeChart:
    """Type effectiveness multiplier matrix."""

    multipliers: Mapping[Type, Mapping[Type, float]]

    def effectiveness(self, attack_type: Type, defender_types: Sequence[Type]) -> float:
        """Return the combined damage multiplier against one or more defending types."""
        multiplier = 1.0
        attack_row = self.multipliers[attack_type]
        for defender_type in defender_types:
            multiplier *= attack_row[defender_type]
        return multiplier


@dataclass(frozen=True, slots=True)
class BaseStats:
    """Base attack, defense, and HP stats for a Pokémon species."""

    attack: int
    defense: int
    hp: int


@dataclass(frozen=True, slots=True)
class IVs:
    """Individual values (0-15) for a specific Pokémon instance."""

    attack: int
    defense: int
    hp: int

    def __post_init__(self) -> None:
        for name, value in (("attack", self.attack), ("defense", self.defense), ("hp", self.hp)):
            if not 0 <= value <= 15:
                raise ValueError(f"IV {name} must be between 0 and 15, got {value}")


@dataclass(frozen=True, slots=True)
class MoveBuff:
    """Stat-stage buff/debuff effect for a charged move."""

    user_attack: int
    user_defense: int
    opponent_attack: int
    opponent_defense: int
    probability: float


@dataclass(frozen=True, slots=True)
class FastMove:
    """A PvP fast move."""

    id: str
    name: str
    type: Type
    power: int
    energy_gain: int
    turns: int


class DamageMethod(StrEnum):
    """Damage calculation method for a charged move."""

    STANDARD = "standard"
    PERCENT_MAX_HP = "percent_max_hp"


class FormChangeTrigger(StrEnum):
    """Trigger condition for an in-battle form change."""

    BATTLE_START = "battle_start"
    BEFORE_CHARGED_MOVE = "before_charged_move"
    AFTER_CHARGED_MOVE = "after_charged_move"
    ON_SHIELD = "on_shield"
    ON_UNSHIELDED_CHARGED_HIT = "on_unshielded_charged_hit"
    BELOW_HP_THRESHOLD = "below_hp_threshold"


@dataclass(frozen=True, slots=True)
class FormChange:
    """In-battle form change configuration for a species."""

    trigger: FormChangeTrigger
    target_form_id: str | None = None
    high_hp_form_id: str | None = None
    low_hp_form_id: str | None = None
    move_ids: tuple[str, ...] = ()
    hp_threshold: float | None = None
    blocks_unshielded_cm: bool = False
    counter_move_id: str | None = None
    switch_reset_form_id: str | None = None
    animation_time: float = 0.0


@dataclass(frozen=True, slots=True)
class ChargedMove:
    """A PvP charged move."""

    id: str
    name: str
    type: Type
    power: int
    energy_cost: int
    buff: MoveBuff | None = None
    damage_method: DamageMethod = DamageMethod.STANDARD
    is_mega_move: bool = False


@dataclass(frozen=True, slots=True)
class Species:
    """Static definition of a Pokémon species and its learnable movepool."""

    id: str
    name: str
    types: tuple[Type, ...]
    base_stats: BaseStats
    fast_moves: tuple[FastMove, ...]
    charged_moves: tuple[ChargedMove, ...]
    form_change: FormChange | None = None
    on_enter_stat_stages: tuple[int, int] = (0, 0)
    battle_only_form: bool = False
    shadow_eligible: bool = False
    max_mega_level: int = 0
    mega_charged_move: ChargedMove | None = None

    @property
    def is_mega(self) -> bool:
        """Whether this species is a Mega or Primal evolution."""
        return self.max_mega_level > 0


@dataclass(frozen=True, slots=True)
class GameData:
    """Container for all loaded static Pokémon GO game data."""

    type_chart: TypeChart
    fast_moves: dict[str, FastMove]
    charged_moves: dict[str, ChargedMove]
    species: dict[str, Species]
