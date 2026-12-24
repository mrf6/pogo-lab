"""Bridge utilities converting Python GameData and Pokemon models to C++ engine structs."""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

from pogolab.battle._core import (
    BattleConfig,
    BattleEngine,
    ChargedMoveData,
    ElementType,
    FastMoveData,
    FormData,
    MoveBuffData,
    PokemonData,
    TypeChartData,
)
from pogolab.battle._core import (
    DamageMethod as CppDamageMethod,
)
from pogolab.battle._core import (
    FormChangeTrigger as CppFormChangeTrigger,
)
from pogolab.data.classes import (
    ChargedMove,
    DamageMethod,
    FastMove,
    FormChangeTrigger,
    GameData,
    MoveBuff,
    Species,
    Type,
    TypeChart,
)
from pogolab.data.loader import load_game_data
from pogolab.pokemon import Pokemon
from pogolab.rank_checker.stats import calculate_stats, max_level_for_cp

_TYPE_MAP: dict[Type, ElementType] = {
    Type.NORMAL: ElementType.NORMAL,
    Type.FIRE: ElementType.FIRE,
    Type.WATER: ElementType.WATER,
    Type.GRASS: ElementType.GRASS,
    Type.ELECTRIC: ElementType.ELECTRIC,
    Type.ICE: ElementType.ICE,
    Type.FIGHTING: ElementType.FIGHTING,
    Type.POISON: ElementType.POISON,
    Type.GROUND: ElementType.GROUND,
    Type.FLYING: ElementType.FLYING,
    Type.PSYCHIC: ElementType.PSYCHIC,
    Type.BUG: ElementType.BUG,
    Type.ROCK: ElementType.ROCK,
    Type.GHOST: ElementType.GHOST,
    Type.DRAGON: ElementType.DRAGON,
    Type.DARK: ElementType.DARK,
    Type.STEEL: ElementType.STEEL,
    Type.FAIRY: ElementType.FAIRY,
}

_DAMAGE_METHOD_MAP: dict[DamageMethod, CppDamageMethod] = {
    DamageMethod.STANDARD: CppDamageMethod.STANDARD,
    DamageMethod.PERCENT_MAX_HP: CppDamageMethod.PERCENT_MAX_HP,
}

_FORM_TRIGGER_MAP: dict[FormChangeTrigger, CppFormChangeTrigger] = {
    FormChangeTrigger.BATTLE_START: CppFormChangeTrigger.BATTLE_START,
    FormChangeTrigger.BEFORE_CHARGED_MOVE: CppFormChangeTrigger.BEFORE_CHARGED_MOVE,
    FormChangeTrigger.AFTER_CHARGED_MOVE: CppFormChangeTrigger.AFTER_CHARGED_MOVE,
    FormChangeTrigger.ON_SHIELD: CppFormChangeTrigger.ON_SHIELD,
    FormChangeTrigger.ON_UNSHIELDED_CHARGED_HIT: CppFormChangeTrigger.ON_UNSHIELDED_CHARGED_HIT,
    FormChangeTrigger.BELOW_HP_THRESHOLD: CppFormChangeTrigger.BELOW_HP_THRESHOLD,
}

_FAST_MOVE_SWAPS: dict[str, dict[str, str]] = {
    "aegislash_blade": {
        "charging_air_slash": "air_slash",
        "charging_psycho_cut": "psycho_cut",
    },
    "aegislash_shield": {
        "air_slash": "charging_air_slash",
        "psycho_cut": "charging_psycho_cut",
    },
}

_CHARGED_MOVE_SWAPS: dict[str, dict[str, str]] = {
    "morpeko_full_belly": {
        "aura_wheel_dark": "aura_wheel_electric",
    },
    "morpeko_hangry": {
        "aura_wheel_electric": "aura_wheel_dark",
    },
}

# Mega Level 1..4 damage multipliers for Mega Moves (is_mega_move=True).
MEGA_DAMAGE_MULTIPLIERS: tuple[float, ...] = (1.0, 1.1, 1.2, 1.3)


@lru_cache(maxsize=1)
def _default_game_data() -> GameData:
    return load_game_data()


def get_form_species_ids(species: Species, game_data: GameData | None = None) -> tuple[str, ...]:
    """Return the ordered tuple of form species IDs reachable from ``species``.

    Index ``0`` is always ``species.id``. Returns a 1-tuple for species without form changes.
    """
    if species.form_change is None:
        return (species.id,)

    gd = game_data if game_data is not None else _default_game_data()
    ordered: list[str] = [species.id]
    seen: set[str] = {species.id}
    idx = 0
    while idx < len(ordered) and len(ordered) < 3:
        current = gd.species[ordered[idx]]
        fc = current.form_change
        if fc is not None:
            for candidate in (
                fc.target_form_id,
                fc.high_hp_form_id,
                fc.low_hp_form_id,
                fc.switch_reset_form_id,
            ):
                if candidate is not None and candidate not in seen and candidate in gd.species:
                    seen.add(candidate)
                    ordered.append(candidate)
        idx += 1
    return tuple(ordered)


def get_form_moves(
    pokemon: Pokemon,
    form_species_id: str,
    game_data: GameData | None = None,
) -> tuple[FastMove | None, tuple[ChargedMove, ...]]:
    """Return ``(fast_move, charged_moves)`` adjusted for ``form_species_id``."""
    gd = game_data if game_data is not None else _default_game_data()

    fast = pokemon.fast_move
    if fast is not None:
        swapped_fast_id = _FAST_MOVE_SWAPS.get(form_species_id, {}).get(fast.id)
        if swapped_fast_id is not None and swapped_fast_id in gd.fast_moves:
            fast = gd.fast_moves[swapped_fast_id]

    cm_swaps = _CHARGED_MOVE_SWAPS.get(form_species_id, {})
    charged = tuple(
        gd.charged_moves[cm_swaps[m.id]]
        if m.id in cm_swaps and cm_swaps[m.id] in gd.charged_moves
        else m
        for m in pokemon.charged_moves
    )
    return fast, charged


def to_element_type(element: Type) -> ElementType:
    """Convert a Python ``Type`` enum to the C++ ``ElementType`` enum."""
    return _TYPE_MAP[element]


def to_type_chart_data(type_chart: TypeChart) -> TypeChartData:
    """Convert a Python ``TypeChart`` into the C++ ``TypeChartData`` matrix."""
    data = TypeChartData()
    for atk_type, row in type_chart.multipliers.items():
        cpp_atk = _TYPE_MAP[atk_type]
        for def_type, mult in row.items():
            data.set_multiplier(cpp_atk, _TYPE_MAP[def_type], float(mult))
    return data


def to_fast_move_data(move: FastMove) -> FastMoveData:
    """Convert a Python ``FastMove`` into a C++ ``FastMoveData``."""
    data = FastMoveData()
    data.type = _TYPE_MAP[move.type]
    data.power = move.power
    data.energy_gain = move.energy_gain
    data.turns = move.turns
    return data


def to_buff_data(buff: MoveBuff | None) -> MoveBuffData:
    """Convert an optional Python ``MoveBuff`` into a C++ ``MoveBuffData``."""
    data = MoveBuffData()
    if buff is not None:
        data.user_attack = buff.user_attack
        data.user_defense = buff.user_defense
        data.opponent_attack = buff.opponent_attack
        data.opponent_defense = buff.opponent_defense
        data.probability = float(buff.probability)
    return data


def to_charged_move_data(move: ChargedMove, *, mega_level: int = 0) -> ChargedMoveData:
    """Convert a Python ``ChargedMove`` into a C++ ``ChargedMoveData``."""
    data = ChargedMoveData()
    data.type = _TYPE_MAP[move.type]
    data.power = move.power
    data.energy_cost = move.energy_cost
    data.buff = to_buff_data(move.buff)
    data.damage_method = _DAMAGE_METHOD_MAP[move.damage_method]
    if move.is_mega_move and 1 <= mega_level <= len(MEGA_DAMAGE_MULTIPLIERS):
        data.damage_multiplier = MEGA_DAMAGE_MULTIPLIERS[mega_level - 1]
    else:
        data.damage_multiplier = 1.0
    return data


def _build_form_data(
    pokemon: Pokemon,
    form_species: Species,
    form_index_by_id: dict[str, int],
    game_data: GameData,
) -> FormData:
    """Build a C++ ``FormData`` entry for one form of ``pokemon``."""
    if form_species.base_stats == pokemon.species.base_stats:
        form_stats = pokemon.stats
    else:
        alt_level = max_level_for_cp(
            form_species.base_stats,
            pokemon.ivs,
            cp_cap=pokemon.cp_cap,
            max_level=50.0,
        )
        form_level = alt_level if alt_level is not None else pokemon.level
        form_stats = calculate_stats(form_species.base_stats, pokemon.ivs, form_level)

    fast_move, charged_moves = get_form_moves(pokemon, form_species.id, game_data)
    assert fast_move is not None

    fd = FormData()
    fd.attack = float(form_stats.attack)
    fd.defense = float(form_stats.defense)
    t0 = _TYPE_MAP[form_species.types[0]] if len(form_species.types) >= 1 else ElementType.NONE
    t1 = _TYPE_MAP[form_species.types[1]] if len(form_species.types) >= 2 else ElementType.NONE
    fd.types = [t0, t1]
    fd.fast_move = to_fast_move_data(fast_move)

    cm_list = [ChargedMoveData(), ChargedMoveData(), ChargedMoveData()]
    for idx, move in enumerate(charged_moves):
        cm_list[idx] = to_charged_move_data(move, mega_level=pokemon.mega_level)
    fd.charged_moves = cm_list
    fd.num_charged_moves = len(charged_moves)

    fd.enter_atk_stage = form_species.on_enter_stat_stages[0]
    fd.enter_def_stage = form_species.on_enter_stat_stages[1]

    fc = form_species.form_change
    if fc is not None:
        fd.trigger = _FORM_TRIGGER_MAP[fc.trigger]
        fd.target_form = (
            form_index_by_id[fc.target_form_id]
            if fc.target_form_id is not None and fc.target_form_id in form_index_by_id
            else -1
        )
        fd.high_hp_form = (
            form_index_by_id[fc.high_hp_form_id]
            if fc.high_hp_form_id is not None and fc.high_hp_form_id in form_index_by_id
            else -1
        )
        fd.low_hp_form = (
            form_index_by_id[fc.low_hp_form_id]
            if fc.low_hp_form_id is not None and fc.low_hp_form_id in form_index_by_id
            else -1
        )
        if not fc.move_ids:
            fd.trigger_move_mask = 0x07
        else:
            mask = 0
            for idx, move in enumerate(charged_moves):
                if move.id in fc.move_ids:
                    mask |= 1 << idx
            fd.trigger_move_mask = mask
        fd.hp_threshold = float(fc.hp_threshold) if fc.hp_threshold is not None else 0.0
        fd.blocks_unshielded_cm = fc.blocks_unshielded_cm
        if fc.counter_move_id is not None:
            fd.has_counter_move = True
            fd.counter_move = to_charged_move_data(game_data.charged_moves[fc.counter_move_id])
        fd.switch_reset_form = (
            form_index_by_id[fc.switch_reset_form_id]
            if fc.switch_reset_form_id is not None and fc.switch_reset_form_id in form_index_by_id
            else -1
        )
        fd.animation_time = float(fc.animation_time)

    return fd


def to_pokemon_data(pokemon: Pokemon, game_data: GameData | None = None) -> PokemonData:
    """Convert a configured Python ``Pokemon`` into a C++ ``PokemonData``."""
    if pokemon.fast_move is None:
        raise ValueError(f"Pokemon '{pokemon.species.id}' must have a fast_move assigned")

    stats = pokemon.stats
    data = PokemonData()
    data.attack = float(stats.attack)
    data.defense = float(stats.defense)
    data.max_hp = int(stats.hp)
    data.is_shadow = pokemon.is_shadow

    types = pokemon.species.types
    t0 = _TYPE_MAP[types[0]] if len(types) >= 1 else ElementType.NONE
    t1 = _TYPE_MAP[types[1]] if len(types) >= 2 else ElementType.NONE
    data.types = [t0, t1]

    data.fast_move = to_fast_move_data(pokemon.fast_move)

    charged_list = [ChargedMoveData(), ChargedMoveData(), ChargedMoveData()]
    for idx, move in enumerate(pokemon.charged_moves):
        charged_list[idx] = to_charged_move_data(move, mega_level=pokemon.mega_level)
    data.charged_moves = charged_list
    data.num_charged_moves = len(pokemon.charged_moves)

    if pokemon.species.form_change is not None:
        gd = game_data if game_data is not None else _default_game_data()
        form_ids = get_form_species_ids(pokemon.species, gd)
        form_index_by_id = {fid: idx for idx, fid in enumerate(form_ids)}
        forms_list = [FormData(), FormData(), FormData()]
        for idx, fid in enumerate(form_ids):
            forms_list[idx] = _build_form_data(pokemon, gd.species[fid], form_index_by_id, gd)
        data.forms = forms_list
        data.num_forms = len(form_ids)

    return data


def to_team_data(
    team: Sequence[Pokemon],
    game_data: GameData | None = None,
) -> list[PokemonData]:
    """Convert a sequence of 1-3 configured ``Pokemon`` into C++ ``PokemonData`` objects."""
    return [to_pokemon_data(mon, game_data=game_data) for mon in team]


def create_engine(game_data: GameData, config: BattleConfig | None = None) -> BattleEngine:
    """Create a ``BattleEngine`` initialized with the project's ``GameData`` type chart."""
    chart = to_type_chart_data(game_data.type_chart)
    return BattleEngine(chart, config if config is not None else BattleConfig())
