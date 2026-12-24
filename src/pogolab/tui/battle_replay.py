"""Deterministic battle recording, team generation, and display helpers for the Battle Sim TUI."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from pogolab.battle import (
    DEFAULT_BOT_KEY,
    Action,
    BattleBot,
    BattleEngine,
    BattleState,
    Phase,
    Winner,
    create_engine,
    get_bot_spec,
    get_form_species_ids,
    to_team_data,
)
from pogolab.data import ChargedMove, GameData, Species, Type
from pogolab.pokemon import Pokemon
from pogolab.tui.helpers import TYPE_COLORS

GREAT_LEAGUE_META_IDS: tuple[str, ...] = (
    "azumarill",
    "altaria",
    "skarmory",
    "swampert",
    "registeel",
    "stunfisk_galarian",
    "medicham",
    "trevenant",
    "lickitung",
    "clodsire",
    "annihilape",
    "feraligatr",
    "gligar",
    "whiscash",
    "mandibuzz",
    "sableye",
    "talonflame",
    "venusaur",
    "poliwrath",
    "dewgong",
)

PLAYBACK_SPEEDS: tuple[float, ...] = (0.25, 0.5, 1.0, 2.0, 4.0)
BASE_TURN_SECONDS: float = 0.5


@dataclass(frozen=True, slots=True)
class PokemonSnapshot:
    """Immutable per-Pokémon state captured at a single battle step."""

    hp: int
    max_hp: int
    energy: int
    atk_stage: int
    def_stage: int
    is_alive: bool
    form_idx: int = 0


@dataclass(frozen=True, slots=True)
class TeamSnapshot:
    """Immutable per-team state captured at a single battle step."""

    active_idx: int
    shields: int
    switch_timer: float
    fast_move_cooldown: int
    pokemon: tuple[PokemonSnapshot, ...]

    @property
    def active(self) -> PokemonSnapshot:
        return self.pokemon[self.active_idx]

    def bench_indices(self) -> tuple[int, ...]:
        return tuple(idx for idx in range(len(self.pokemon)) if idx != self.active_idx)


@dataclass(frozen=True, slots=True)
class FastMoveProgress:
    """Fast move windup and impact state for one player on a recorded step."""

    elapsed: int = 0
    total: int = 0
    landed: bool = False

    @property
    def is_active(self) -> bool:
        return self.elapsed > 0 and self.total > 0

    @property
    def ratio(self) -> float:
        if self.total <= 0:
            return 0.0
        return max(0.0, min(1.0, self.elapsed / self.total))


@dataclass(frozen=True, slots=True)
class BattleSnapshot:
    """Immutable battle state snapshot + structured turn log for one game turn."""

    turn: int
    time: float
    phase: Phase
    is_charged_move: bool
    winner: Winner
    teams: tuple[TeamSnapshot, TeamSnapshot]
    actions: tuple[Action | None, Action | None]
    fast_move_used: tuple[bool, bool]
    fast_move_progress: tuple[FastMoveProgress, FastMoveProgress]
    charged_move_used: tuple[int | None, int | None]
    log_entries: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PokemonSlotConfig:
    """User-configurable Pokémon slot (species + moveset + Shadow/Mega options)."""

    species_id: str = ""
    fast_move_id: str = ""
    charged_move_ids: tuple[str, ...] = ()
    is_shadow: bool = False
    mega_level: int = 0

    @property
    def is_empty(self) -> bool:
        return not self.species_id


@dataclass(frozen=True, slots=True)
class BattleSetupConfig:
    """Complete 3v3 battle setup (two teams and each player's bot key)."""

    teams: tuple[tuple[PokemonSlotConfig, ...], tuple[PokemonSlotConfig, ...]]
    bot_keys: tuple[str, str] = (DEFAULT_BOT_KEY, DEFAULT_BOT_KEY)

    @classmethod
    def empty(
        cls,
        *,
        team_size: int = 3,
        bot_keys: tuple[str, str] = (DEFAULT_BOT_KEY, DEFAULT_BOT_KEY),
    ) -> BattleSetupConfig:
        empty_team = tuple(PokemonSlotConfig() for _ in range(team_size))
        return cls(teams=(empty_team, empty_team), bot_keys=bot_keys)


@dataclass(frozen=True, slots=True)
class BattleReplay:
    """Complete pre-recorded battle for instant deterministic scrubbing."""

    teams: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]]
    snapshots: tuple[BattleSnapshot, ...]
    seed: int
    max_time: float
    winner: Winner
    bot_keys: tuple[str, str] = (DEFAULT_BOT_KEY, DEFAULT_BOT_KEY)
    bot_names: tuple[str, str] = ("Greedy", "Greedy")
    form_ids: tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, ...], ...]] = ((), ())

    @property
    def total_turns(self) -> int:
        return self.snapshots[-1].turn if self.snapshots else 0

    def form_species_id(self, player: int, slot: int, form_idx: int) -> str:
        """Return the species ID for ``(player, slot)`` in ``form_idx``."""
        if (
            player < len(self.form_ids)
            and slot < len(self.form_ids[player])
            and 0 <= form_idx < len(self.form_ids[player][slot])
        ):
            return self.form_ids[player][slot][form_idx]
        return self.teams[player][slot].species.id


def _snapshot_state(state: BattleState) -> tuple[TeamSnapshot, TeamSnapshot]:
    team_snaps: list[TeamSnapshot] = []
    for player in (0, 1):
        team = state.teams[player]
        mons = tuple(
            PokemonSnapshot(
                hp=int(team.pokemon[i].hp),
                max_hp=int(team.pokemon[i].max_hp),
                energy=int(team.pokemon[i].energy),
                atk_stage=int(team.pokemon[i].atk_stage),
                def_stage=int(team.pokemon[i].def_stage),
                is_alive=bool(team.pokemon[i].is_alive),
                form_idx=int(team.pokemon[i].form_idx),
            )
            for i in range(team.team_size)
        )
        team_snaps.append(
            TeamSnapshot(
                active_idx=int(team.active_idx),
                shields=int(team.shields),
                switch_timer=float(team.switch_timer),
                fast_move_cooldown=int(team.fast_move_cooldown),
                pokemon=mons,
            )
        )
    return (team_snaps[0], team_snaps[1])


def _charged_move_index(action: Action) -> int | None:
    if action == Action.CHARGED_MOVE_0:
        return 0
    if action == Action.CHARGED_MOVE_1:
        return 1
    if action == Action.CHARGED_MOVE_2:
        return 2
    return None


def _switch_target_index(action: Action) -> int | None:
    if action == Action.SWITCH_0:
        return 0
    if action == Action.SWITCH_1:
        return 1
    if action == Action.SWITCH_2:
        return 2
    return None


def _resolve_form_name(
    player: int,
    slot: int,
    form_idx: int,
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
    form_ids: tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, ...], ...]] | None,
    game_data: GameData | None,
) -> str:
    if (
        form_ids is not None
        and game_data is not None
        and player < len(form_ids)
        and slot < len(form_ids[player])
        and 0 <= form_idx < len(form_ids[player][slot])
    ):
        sid = form_ids[player][slot][form_idx]
        if sid in game_data.species:
            return game_data.species[sid].name
    return teams_meta[player][slot].species.name


def _append_outcome_logs(
    lines: list[str],
    prefix: str,
    prev_teams: tuple[TeamSnapshot, TeamSnapshot],
    next_teams: tuple[TeamSnapshot, TeamSnapshot],
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
    active_before: tuple[int, int],
    winner: Winner,
    *,
    form_ids: tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, ...], ...]] | None = None,
    game_data: GameData | None = None,
) -> None:
    """Append form changes, stat-stage changes, faints/auto-switches, and battle-end lines."""
    for player in (0, 1):
        p_idx = active_before[player]
        prev_mon = prev_teams[player].pokemon[p_idx]
        next_mon = next_teams[player].pokemon[p_idx]
        if next_teams[player].active_idx == p_idx and next_mon.form_idx != prev_mon.form_idx:
            prev_name = _resolve_form_name(
                player, p_idx, prev_mon.form_idx, teams_meta, form_ids, game_data
            )
            next_name = _resolve_form_name(
                player, p_idx, next_mon.form_idx, teams_meta, form_ids, game_data
            )
            lines.append(f"{prefix} P{player + 1} {prev_name} changed form to {next_name}!")

        p_name = _resolve_form_name(
            player, p_idx, next_mon.form_idx, teams_meta, form_ids, game_data
        )
        if next_teams[player].active_idx == p_idx:
            atk_diff = next_mon.atk_stage - prev_mon.atk_stage
            def_diff = next_mon.def_stage - prev_mon.def_stage
            if atk_diff != 0:
                sign = "+" if atk_diff > 0 else ""
                lines.append(f"{prefix} P{player + 1} {p_name} Atk {sign}{atk_diff}")
            if def_diff != 0:
                sign = "+" if def_diff > 0 else ""
                lines.append(f"{prefix} P{player + 1} {p_name} Def {sign}{def_diff}")

    for player in (0, 1):
        p_label = f"P{player + 1}"
        fainted_active = False
        for idx in range(len(teams_meta[player])):
            was_alive = prev_teams[player].pokemon[idx].is_alive
            now_alive = next_teams[player].pokemon[idx].is_alive
            if was_alive and not now_alive:
                fainted_name = teams_meta[player][idx].species.name
                lines.append(f"{prefix} {p_label} {fainted_name} fainted!")
                if idx == active_before[player]:
                    fainted_active = True
        if fainted_active and next_teams[player].active_idx != active_before[player]:
            incoming = teams_meta[player][next_teams[player].active_idx].species.name
            lines.append(f"{prefix} {p_label} sent out {incoming}")

    if winner == Winner.PLAYER_0:
        lines.append(f"{prefix} Battle finished — Player 1 wins!")
    elif winner == Winner.PLAYER_1:
        lines.append(f"{prefix} Battle finished — Player 2 wins!")
    elif winner == Winner.TIE:
        lines.append(f"{prefix} Battle finished — Tie!")


def _build_step_log(
    prev_turn: int,
    prev_phase: Phase,
    prev_teams: tuple[TeamSnapshot, TeamSnapshot],
    next_turn: int,
    next_phase: Phase,
    next_winner: Winner,
    next_teams: tuple[TeamSnapshot, TeamSnapshot],
    actions: tuple[Action, Action],
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
    *,
    display_turn: int | None = None,
    form_ids: tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, ...], ...]] | None = None,
    game_data: GameData | None = None,
) -> tuple[str, ...]:
    """Generate human-readable log lines describing what happened during a single engine step."""
    lines: list[str] = []
    prefix = f"T{(display_turn if display_turn is not None else next_turn):03d}"

    cm_resolved_immediately = (
        prev_phase == Phase.TURN
        and next_phase != Phase.SHIELD_DECISION
        and any(_charged_move_index(a) is not None for a in actions)
    )

    for player in (0, 1):
        action = actions[player]
        p_label = f"P{player + 1}"
        prev_team = prev_teams[player]
        active_mon = teams_meta[player][prev_team.active_idx]

        switch_idx = _switch_target_index(action)
        if switch_idx is not None and switch_idx < len(teams_meta[player]):
            incoming = teams_meta[player][switch_idx].species.name
            lines.append(f"{prefix} {p_label} switched in {incoming}")
        elif prev_phase == Phase.SHIELD_DECISION:
            if action == Action.SHIELD:
                lines.append(f"{prefix} {p_label} used a Shield!")
            elif action == Action.NO_SHIELD:
                lines.append(f"{prefix} {p_label} did not shield")
        else:
            cm_idx = _charged_move_index(action)
            if cm_idx is not None and cm_idx < len(active_mon.charged_moves):
                move_name = active_mon.charged_moves[cm_idx].name
                lines.append(f"{prefix} {p_label} {active_mon.species.name} threw {move_name}!")
            elif action == Action.FAST_MOVE and active_mon.fast_move is not None:
                fm_name = active_mon.fast_move.name
                lines.append(f"{prefix} {p_label} {active_mon.species.name} used {fm_name}")

    if prev_phase == Phase.SHIELD_DECISION or cm_resolved_immediately:
        for player in (0, 1):
            active_idx = prev_teams[player].active_idx
            prev_hp = prev_teams[player].pokemon[active_idx].hp
            next_hp = next_teams[player].pokemon[active_idx].hp
            if next_hp < prev_hp:
                active_name = teams_meta[player][active_idx].species.name
                lines.append(
                    f"{prefix} P{player + 1} {active_name} took {prev_hp - next_hp} damage"
                )

    _append_outcome_logs(
        lines,
        prefix,
        prev_teams,
        next_teams,
        teams_meta,
        (prev_teams[0].active_idx, prev_teams[1].active_idx),
        next_winner,
        form_ids=form_ids,
        game_data=game_data,
    )
    if not lines and next_turn != prev_turn:
        lines.append(f"{prefix} Turn advanced")

    return tuple(lines)


def generate_random_gl_teams(
    game_data: GameData,
    *,
    rng: random.Random | None = None,
    species_pool: Sequence[str] = GREAT_LEAGUE_META_IDS,
    team_size: int = 3,
) -> tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]]:
    """Generate two random Great League teams with random movesets from ``species_pool``."""
    generator = rng if rng is not None else random.Random()

    eligible = [
        game_data.species[sid]
        for sid in species_pool
        if sid in game_data.species
        and not game_data.species[sid].battle_only_form
        and game_data.species[sid].fast_moves
        and len(game_data.species[sid].charged_moves) >= 1
    ]
    total_needed = team_size * 2
    if len(eligible) < total_needed:
        raise ValueError(f"Need at least {total_needed} eligible species, found {len(eligible)}")

    chosen_species = generator.sample(eligible, total_needed)
    built: list[Pokemon] = []
    for sp in chosen_species:
        fast_move = generator.choice(sp.fast_moves)
        num_charged = min(2, len(sp.charged_moves))
        charged = tuple(
            sorted(
                generator.sample(sp.charged_moves, num_charged),
                key=lambda mv: (mv.energy_cost, mv.name),
            )
        )
        built.append(
            Pokemon(
                sp,
                cp_cap=1500,
                fast_move=fast_move,
                charged_moves=charged,
            )
        )

    return (tuple(built[:team_size]), tuple(built[team_size:]))


def random_moveset_for_species(
    species: Species,
    *,
    rng: random.Random | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Choose a random legal (fast_move_id, charged_move_ids) pair for ``species``."""
    generator = rng if rng is not None else random.Random()
    fast_id = generator.choice(species.fast_moves).id if species.fast_moves else ""
    num_charged = min(2, len(species.charged_moves))
    if num_charged > 0:
        chosen = sorted(
            generator.sample(species.charged_moves, num_charged),
            key=lambda mv: (mv.energy_cost, mv.name),
        )
        charged_list = [mv.id for mv in chosen]
    else:
        charged_list = []
    if species.mega_charged_move is not None:
        charged_list.append(species.mega_charged_move.id)
    return fast_id, tuple(charged_list)


def slot_from_pokemon(pokemon: Pokemon) -> PokemonSlotConfig:
    """Convert a configured ``Pokemon`` instance into a ``PokemonSlotConfig``."""
    return PokemonSlotConfig(
        species_id=pokemon.species.id,
        fast_move_id=pokemon.fast_move.id if pokemon.fast_move is not None else "",
        charged_move_ids=tuple(mv.id for mv in pokemon.charged_moves),
        is_shadow=pokemon.is_shadow,
        mega_level=pokemon.mega_level,
    )


def setup_config_from_replay(replay: BattleReplay) -> BattleSetupConfig:
    """Extract a ``BattleSetupConfig`` from an existing ``BattleReplay``."""
    return BattleSetupConfig(
        teams=(
            tuple(slot_from_pokemon(mon) for mon in replay.teams[0]),
            tuple(slot_from_pokemon(mon) for mon in replay.teams[1]),
        ),
        bot_keys=replay.bot_keys,
    )


def random_gl_team_slots(
    game_data: GameData,
    *,
    rng: random.Random | None = None,
    species_pool: Sequence[str] = GREAT_LEAGUE_META_IDS,
    team_size: int = 3,
) -> tuple[tuple[PokemonSlotConfig, ...], tuple[PokemonSlotConfig, ...]]:
    """Generate two random Great League teams as ``PokemonSlotConfig`` tuples."""
    team0, team1 = generate_random_gl_teams(
        game_data,
        rng=rng,
        species_pool=species_pool,
        team_size=team_size,
    )
    return (
        tuple(slot_from_pokemon(mon) for mon in team0),
        tuple(slot_from_pokemon(mon) for mon in team1),
    )


def validate_slot_config(game_data: GameData, slot: PokemonSlotConfig) -> str | None:
    """Return an error string if ``slot`` is incomplete or invalid, else ``None``."""
    if not slot.species_id:
        return "Pokémon required"
    species = game_data.species.get(slot.species_id)
    if species is None:
        return f"Unknown Pokémon: {slot.species_id}"
    if species.battle_only_form:
        return f"{species.name} is a battle-only form and cannot be selected"
    if slot.is_shadow and not species.shadow_eligible:
        return f"{species.name} is not eligible to be Shadow"
    if species.is_mega:
        if not 1 <= slot.mega_level <= species.max_mega_level:
            return f"{species.name} mega level must be 1-{species.max_mega_level}"
    elif slot.mega_level != 0:
        return f"{species.name} is not a Mega Pokémon"

    legal_fast = {mv.id for mv in species.fast_moves}
    if not slot.fast_move_id or slot.fast_move_id not in legal_fast:
        return f"{species.name} needs a valid fast move"

    legal_normal = {mv.id for mv in species.charged_moves}
    mega_cm_id = species.mega_charged_move.id if species.mega_charged_move is not None else None
    legal_charged = legal_normal | ({mega_cm_id} if mega_cm_id is not None else set())
    max_charged = 3 if mega_cm_id is not None else 2

    non_empty_cm = [cid for cid in slot.charged_move_ids if cid]
    if not non_empty_cm:
        return f"{species.name} needs at least 1 charged move"
    if len(non_empty_cm) > max_charged:
        return f"{species.name} can have at most {max_charged} charged moves"
    if len(set(non_empty_cm)) != len(non_empty_cm):
        return f"{species.name} cannot have duplicate charged moves"
    normal_count = 0
    for cid in non_empty_cm:
        if cid not in legal_charged:
            return f"Invalid charged move for {species.name}"
        if cid != mega_cm_id:
            normal_count += 1
    if normal_count < 1:
        return f"{species.name} needs at least 1 charged move"
    if normal_count > 2:
        return f"{species.name} can have at most 2 normal charged moves"
    return None


def build_pokemon_from_slot(
    game_data: GameData,
    slot: PokemonSlotConfig,
    *,
    cp_cap: int | None = 1500,
) -> Pokemon:
    """Construct a battle-ready ``Pokemon`` from a validated ``PokemonSlotConfig``."""
    error = validate_slot_config(game_data, slot)
    if error is not None:
        raise ValueError(error)

    species = game_data.species[slot.species_id]
    fast_by_id = {mv.id: mv for mv in species.fast_moves}
    charged_by_id = {mv.id: mv for mv in species.charged_moves}
    if species.mega_charged_move is not None:
        charged_by_id[species.mega_charged_move.id] = species.mega_charged_move
    fast_move = fast_by_id[slot.fast_move_id]
    charged_moves = tuple(charged_by_id[cid] for cid in slot.charged_move_ids if cid)
    return Pokemon(
        species,
        cp_cap=cp_cap,
        fast_move=fast_move,
        charged_moves=charged_moves,
        is_shadow=slot.is_shadow,
        mega_level=slot.mega_level if species.is_mega else None,
    )


def validate_battle_setup(game_data: GameData, config: BattleSetupConfig) -> str | None:
    """Validate a full 3v3 ``BattleSetupConfig``; return the first error message or ``None``."""
    for player in (0, 1):
        p_label = f"P{player + 1}"
        try:
            get_bot_spec(config.bot_keys[player])
        except ValueError as exc:
            return f"{p_label}: {exc}"
        team = config.teams[player]
        if len(team) != 3:
            return f"{p_label} must have 3 Pokémon"
        mega_count = 0
        for slot_idx, slot in enumerate(team):
            slot_label = "Lead" if slot_idx == 0 else f"Slot {slot_idx + 1}"
            err = validate_slot_config(game_data, slot)
            if err is not None:
                return f"{p_label} {slot_label}: {err}"
            sp = game_data.species[slot.species_id]
            if sp.is_mega:
                mega_count += 1
        if mega_count > 1:
            return f"{p_label} can have at most 1 Mega Pokémon"
    return None


def _compute_fast_move_progress(
    prev_phase: Phase,
    prev_team: TeamSnapshot,
    prev_pending: bool,
    next_team: TeamSnapshot,
    next_pending: bool,
    action: Action,
    team_meta: tuple[Pokemon, ...],
) -> FastMoveProgress:
    """Compute fast move windup (1..N-1) and impact (N/N) progress."""
    active_mon = team_meta[next_team.active_idx]
    prev_mon = team_meta[prev_team.active_idx]
    prev_turns = prev_mon.fast_move.turns if prev_mon.fast_move is not None else 0
    next_turns = active_mon.fast_move.turns if active_mon.fast_move is not None else 0

    if prev_phase == Phase.TURN and action == Action.FAST_MOVE and prev_turns > 0:
        if next_pending and next_team.fast_move_cooldown > 0:
            elapsed = max(1, prev_turns - next_team.fast_move_cooldown)
            return FastMoveProgress(elapsed=elapsed, total=prev_turns, landed=False)
        return FastMoveProgress(elapsed=prev_turns, total=prev_turns, landed=True)

    if prev_pending and prev_turns > 0:
        if next_pending and next_team.fast_move_cooldown > 0:
            elapsed = max(1, prev_turns - next_team.fast_move_cooldown)
            return FastMoveProgress(elapsed=elapsed, total=prev_turns, landed=False)
        if next_team.active_idx == prev_team.active_idx and next_team.fast_move_cooldown == 0:
            return FastMoveProgress(elapsed=prev_turns, total=prev_turns, landed=True)

    if next_pending and next_team.fast_move_cooldown > 0 and next_turns > 0:
        elapsed = max(1, next_turns - next_team.fast_move_cooldown)
        return FastMoveProgress(elapsed=elapsed, total=next_turns, landed=False)

    return FastMoveProgress(elapsed=0, total=next_turns, landed=False)


def _idle_fast_progress(
    teams_snap: tuple[TeamSnapshot, TeamSnapshot],
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
) -> tuple[FastMoveProgress, FastMoveProgress]:
    """Return idle fast-move progress matching each player's currently active Pokémon."""
    result: list[FastMoveProgress] = []
    for p_idx in (0, 1):
        fm = teams_meta[p_idx][teams_snap[p_idx].active_idx].fast_move
        result.append(FastMoveProgress(elapsed=0, total=fm.turns if fm else 0, landed=False))
    return (result[0], result[1])


def _turn_fast_progress(
    start_phase: Phase,
    start_teams: tuple[TeamSnapshot, TeamSnapshot],
    start_pending: tuple[bool, bool],
    next_teams: tuple[TeamSnapshot, TeamSnapshot],
    next_state: BattleState,
    actions: tuple[Action, Action],
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
) -> tuple[FastMoveProgress, FastMoveProgress]:
    """Compute per-player fast-move progress across a turn transition."""
    next_pending = (
        bool(next_state.teams[0].pending_fast_move),
        bool(next_state.teams[1].pending_fast_move),
    )
    fp: list[FastMoveProgress] = []
    for p_idx, action in ((0, actions[0]), (1, actions[1])):
        if next_teams[p_idx].active_idx != start_teams[p_idx].active_idx:
            new_fm = teams_meta[p_idx][next_teams[p_idx].active_idx].fast_move
            fp.append(
                FastMoveProgress(elapsed=0, total=new_fm.turns if new_fm else 0, landed=False)
            )
        else:
            fp.append(
                _compute_fast_move_progress(
                    start_phase,
                    start_teams[p_idx],
                    start_pending[p_idx],
                    next_teams[p_idx],
                    next_pending[p_idx],
                    action,
                    teams_meta[p_idx],
                )
            )
    return (fp[0], fp[1])


def _cm_highlight(attacker: int, move_idx: int) -> tuple[int | None, int | None]:
    return (move_idx, None) if attacker == 0 else (None, move_idx)


def _build_cm_subframe_log(
    *,
    display_turn: int,
    attacker: int,
    move_idx: int,
    prev_teams: tuple[TeamSnapshot, TeamSnapshot],
    next_teams: tuple[TeamSnapshot, TeamSnapshot],
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
    active_before_cm: tuple[int, int],
    shield_action: Action | None = None,
    prefix_lines: Sequence[str] = (),
    winner: Winner = Winner.NONE,
    form_ids: tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, ...], ...]] | None = None,
    game_data: GameData | None = None,
) -> list[str]:
    """Build turn-log lines for a single resolved Charged Move sub-frame."""
    prefix = f"T{display_turn:03d}"
    lines = list(prefix_lines)

    defender = 1 - attacker
    atk_mon = teams_meta[attacker][active_before_cm[attacker]]
    def_idx = active_before_cm[defender]
    def_mon = teams_meta[defender][def_idx]

    if 0 <= move_idx < len(atk_mon.charged_moves):
        cm_name = atk_mon.charged_moves[move_idx].name
        lines.append(f"{prefix} P{attacker + 1} {atk_mon.species.name} threw {cm_name}!")

    if shield_action == Action.SHIELD:
        lines.append(f"{prefix} P{defender + 1} used a Shield!")
    elif shield_action == Action.NO_SHIELD:
        lines.append(f"{prefix} P{defender + 1} did not shield")

    prev_def_hp = prev_teams[defender].pokemon[def_idx].hp
    next_def_hp = next_teams[defender].pokemon[def_idx].hp
    if next_def_hp < prev_def_hp:
        dmg = prev_def_hp - next_def_hp
        lines.append(f"{prefix} P{defender + 1} {def_mon.species.name} took {dmg} damage")

    _append_outcome_logs(
        lines,
        prefix,
        prev_teams,
        next_teams,
        teams_meta,
        active_before_cm,
        winner,
        form_ids=form_ids,
        game_data=game_data,
    )
    return lines


def _fold_forced_switches(
    engine: BattleEngine,
    bot0: BattleBot,
    bot1: BattleBot,
    cur_teams: tuple[TeamSnapshot, TeamSnapshot],
    teams_meta: tuple[tuple[Pokemon, ...], tuple[Pokemon, ...]],
    display_turn: int,
    log_entries: list[str],
) -> tuple[BattleState, tuple[TeamSnapshot, TeamSnapshot]]:
    """Resolve any pending ForcedSwitch sub-steps and append their logs."""
    cur_state = engine.state()
    while not engine.is_done and cur_state.phase == Phase.FORCED_SWITCH:
        sub_prev_turn = int(cur_state.turn)
        sub_prev_phase = cur_state.phase
        sub_prev_teams = cur_teams

        sub_a0 = bot0.choose_action(engine, 0)
        sub_a1 = bot1.choose_action(engine, 1)
        engine.step(sub_a0, sub_a1)

        cur_state = engine.state()
        cur_teams = _snapshot_state(cur_state)
        log_entries.extend(
            _build_step_log(
                prev_turn=sub_prev_turn,
                prev_phase=sub_prev_phase,
                prev_teams=sub_prev_teams,
                next_turn=int(cur_state.turn),
                next_phase=cur_state.phase,
                next_winner=cur_state.winner,
                next_teams=cur_teams,
                actions=(sub_a0, sub_a1),
                teams_meta=teams_meta,
                display_turn=display_turn,
            )
        )
    return cur_state, cur_teams


def record_battle(
    game_data: GameData,
    team0: Sequence[Pokemon],
    team1: Sequence[Pokemon],
    bot0: BattleBot,
    bot1: BattleBot,
    *,
    seed: int = 0,
    max_turns: int = 5000,
    bot_keys: tuple[str, str] = (DEFAULT_BOT_KEY, DEFAULT_BOT_KEY),
    bot_names: tuple[str, str] | None = None,
) -> BattleReplay:
    """Simulate a full battle and record snapshots for scrubbing.

    Normal turns emit one snapshot. Charged-move turns keep the same turn number
    and ``CHARGED MOVE`` status across sub-frames: CM #1, optional CMP CM #2,
    and an optional single post-CM switch frame if either player switches.
    """
    engine = create_engine(game_data)
    engine.reset(
        to_team_data(team0, game_data=game_data),
        to_team_data(team1, game_data=game_data),
        seed=seed,
    )

    teams_tuple = (tuple(team0), tuple(team1))
    form_ids: tuple[tuple[tuple[str, ...], ...], tuple[tuple[str, ...], ...]] = (
        tuple(get_form_species_ids(mon.species, game_data) for mon in team0),
        tuple(get_form_species_ids(mon.species, game_data) for mon in team1),
    )
    state = engine.state()
    initial_teams = _snapshot_state(state)
    lead0 = _resolve_form_name(
        0,
        initial_teams[0].active_idx,
        initial_teams[0].active.form_idx,
        teams_tuple,
        form_ids,
        game_data,
    )
    lead1 = _resolve_form_name(
        1,
        initial_teams[1].active_idx,
        initial_teams[1].active.form_idx,
        teams_tuple,
        form_ids,
        game_data,
    )

    snapshots: list[BattleSnapshot] = [
        BattleSnapshot(
            turn=int(state.turn),
            time=float(state.time),
            phase=state.phase,
            is_charged_move=False,
            winner=state.winner,
            teams=initial_teams,
            actions=(None, None),
            fast_move_used=(False, False),
            fast_move_progress=_idle_fast_progress(initial_teams, teams_tuple),
            charged_move_used=(None, None),
            log_entries=(f"T000 Battle started: {lead0} vs {lead1}",),
        )
    ]

    for _ in range(1, max_turns + 1):
        if engine.is_done:
            break

        start_state = engine.state()
        start_turn = int(start_state.turn)
        start_phase = start_state.phase
        start_teams = snapshots[-1].teams
        start_pending = (
            bool(start_state.teams[0].pending_fast_move),
            bool(start_state.teams[1].pending_fast_move),
        )

        a0 = bot0.choose_action(engine, 0)
        a1 = bot1.choose_action(engine, 1)
        cm_used = (_charged_move_index(a0), _charged_move_index(a1))
        display_turn = start_turn + 1
        fast_used = (a0 == Action.FAST_MOVE, a1 == Action.FAST_MOVE)

        if cm_used == (None, None):
            engine.step(a0, a1)
            cur_state = engine.state()
            cur_teams = _snapshot_state(cur_state)
            log_entries = list(
                _build_step_log(
                    prev_turn=start_turn,
                    prev_phase=start_phase,
                    prev_teams=start_teams,
                    next_turn=int(cur_state.turn),
                    next_phase=cur_state.phase,
                    next_winner=cur_state.winner,
                    next_teams=cur_teams,
                    actions=(a0, a1),
                    teams_meta=teams_tuple,
                    display_turn=display_turn,
                    form_ids=form_ids,
                    game_data=game_data,
                )
            )
            cur_state, cur_teams = _fold_forced_switches(
                engine, bot0, bot1, cur_teams, teams_tuple, display_turn, log_entries
            )
            snapshots.append(
                BattleSnapshot(
                    turn=int(cur_state.turn),
                    time=float(cur_state.time),
                    phase=cur_state.phase,
                    is_charged_move=False,
                    winner=cur_state.winner,
                    teams=cur_teams,
                    actions=(a0, a1),
                    fast_move_used=fast_used,
                    fast_move_progress=_turn_fast_progress(
                        start_phase,
                        start_teams,
                        start_pending,
                        cur_teams,
                        cur_state,
                        (a0, a1),
                        teams_tuple,
                    ),
                    charged_move_used=(None, None),
                    log_entries=tuple(log_entries),
                )
            )
            continue

        # --- Charged Move turn: emit distinct sub-frames sharing display_turn ---
        prefix = f"T{display_turn:03d}"
        cm1_prefix_lines: list[str] = []
        active_before_cm1 = [start_teams[0].active_idx, start_teams[1].active_idx]
        for p_idx, action in ((0, a0), (1, a1)):
            sw_idx = _switch_target_index(action)
            if sw_idx is not None and sw_idx < len(teams_tuple[p_idx]):
                active_before_cm1[p_idx] = sw_idx
                incoming = teams_tuple[p_idx][sw_idx].species.name
                cm1_prefix_lines.append(f"{prefix} P{p_idx + 1} switched in {incoming}")
            elif action == Action.FAST_MOVE:
                fm = teams_tuple[p_idx][active_before_cm1[p_idx]].fast_move
                if fm is not None:
                    mon_name = teams_tuple[p_idx][active_before_cm1[p_idx]].species.name
                    cm1_prefix_lines.append(f"{prefix} P{p_idx + 1} {mon_name} used {fm.name}")
        active_before_cm1_tuple = (active_before_cm1[0], active_before_cm1[1])

        def _emit_cm_frame(
            *,
            attacker: int,
            move_idx: int,
            prev_teams: tuple[TeamSnapshot, TeamSnapshot],
            frame_state: BattleState,
            active_before: tuple[int, int],
            shield_action: Action | None = None,
            prefix_lines: Sequence[str] = (),
            is_first: bool = False,
            fold_forced: bool = True,
        ) -> tuple[BattleState, tuple[TeamSnapshot, TeamSnapshot]]:
            frame_teams = _snapshot_state(frame_state)
            logs = _build_cm_subframe_log(
                display_turn=display_turn,
                attacker=attacker,
                move_idx=move_idx,
                prev_teams=prev_teams,
                next_teams=frame_teams,
                teams_meta=teams_tuple,
                active_before_cm=active_before,
                shield_action=shield_action,
                prefix_lines=prefix_lines,
                winner=frame_state.winner,
                form_ids=form_ids,
                game_data=game_data,
            )
            if fold_forced and frame_state.phase == Phase.FORCED_SWITCH:
                frame_state, frame_teams = _fold_forced_switches(
                    engine, bot0, bot1, frame_teams, teams_tuple, display_turn, logs
                )
            fp = (
                _turn_fast_progress(
                    start_phase,
                    start_teams,
                    start_pending,
                    frame_teams,
                    frame_state,
                    (a0, a1),
                    teams_tuple,
                )
                if is_first
                else _idle_fast_progress(frame_teams, teams_tuple)
            )
            snapshots.append(
                BattleSnapshot(
                    turn=display_turn,
                    time=float(frame_state.time),
                    phase=Phase.FINISHED if frame_state.winner != Winner.NONE else Phase.TURN,
                    is_charged_move=True,
                    winner=frame_state.winner,
                    teams=frame_teams,
                    actions=(a0, a1),
                    fast_move_used=fast_used if is_first else (False, False),
                    fast_move_progress=fp,
                    charged_move_used=_cm_highlight(attacker, move_idx),
                    log_entries=tuple(logs),
                )
            )
            return frame_state, frame_teams

        # Step 1: Resolve CM #1 (with shield decision if defender #1 has shields)
        engine.step(a0, a1)
        cur_state = engine.state()
        mid_cmp = engine.last_mid_cmp_state()
        sh1_action: Action | None = None

        if cur_state.phase == Phase.SHIELD_DECISION and mid_cmp is None:
            atk1 = int(cur_state.cm_attacker)
            mv1 = int(cur_state.cm_move_idx)
            sh_a0, sh_a1 = bot0.choose_action(engine, 0), bot1.choose_action(engine, 1)
            sh1_action = sh_a1 if atk1 == 0 else sh_a0
            engine.step(sh_a0, sh_a1)
            cur_state = engine.state()
            mid_cmp = engine.last_mid_cmp_state()
        else:
            if mid_cmp is not None:
                atk1 = 1 - int(mid_cmp.cm_attacker)
            elif cur_state.phase == Phase.SHIELD_DECISION:
                atk1 = 1 - int(cur_state.cm_attacker)
            elif cm_used[0] is not None and cm_used[1] is None:
                atk1 = 0
            elif cm_used[1] is not None and cm_used[0] is None:
                atk1 = 1
            else:
                p0_idx = active_before_cm1_tuple[0]
                p0_spent = (
                    cur_state.teams[0].pokemon[p0_idx].energy
                    < start_teams[0].pokemon[p0_idx].energy
                )
                atk1 = 0 if p0_spent else 1
            mv1 = cm_used[atk1] if cm_used[atk1] is not None else 0

        if mid_cmp is not None:
            # CM #1 resolved and 0-shield CMP #2 auto-resolved in the same step
            _, mid_teams = _emit_cm_frame(
                attacker=atk1,
                move_idx=mv1,
                prev_teams=start_teams,
                frame_state=mid_cmp,
                active_before=active_before_cm1_tuple,
                shield_action=sh1_action,
                prefix_lines=cm1_prefix_lines,
                is_first=True,
                fold_forced=False,
            )
            cur_state, cur_teams = _emit_cm_frame(
                attacker=int(mid_cmp.cm_attacker),
                move_idx=int(mid_cmp.cm_move_idx),
                prev_teams=mid_teams,
                frame_state=cur_state,
                active_before=(mid_teams[0].active_idx, mid_teams[1].active_idx),
            )
        else:
            cur_state, cur_teams = _emit_cm_frame(
                attacker=atk1,
                move_idx=mv1,
                prev_teams=start_teams,
                frame_state=cur_state,
                active_before=active_before_cm1_tuple,
                shield_action=sh1_action,
                prefix_lines=cm1_prefix_lines,
                is_first=True,
            )

        # Step 2: If CMP #2 is waiting on a shield decision, resolve and emit Sub-frame 2
        if not engine.is_done and cur_state.phase == Phase.SHIELD_DECISION:
            atk2, mv2 = int(cur_state.cm_attacker), int(cur_state.cm_move_idx)
            sh2_a0, sh2_a1 = bot0.choose_action(engine, 0), bot1.choose_action(engine, 1)
            sh2_action = sh2_a1 if atk2 == 0 else sh2_a0
            engine.step(sh2_a0, sh2_a1)
            cur_state, cur_teams = _emit_cm_frame(
                attacker=atk2,
                move_idx=mv2,
                prev_teams=cur_teams,
                frame_state=engine.state(),
                active_before=(cur_teams[0].active_idx, cur_teams[1].active_idx),
                shield_action=sh2_action,
            )

        # Step 3: Post-charged switch — emit ONE combined sub-frame only if someone switches
        if not engine.is_done and cur_state.phase == Phase.POST_CHARGED_SWITCH:
            sw_prev_turn, sw_prev_phase, sw_prev_teams = (
                int(cur_state.turn),
                cur_state.phase,
                cur_teams,
            )
            sw_a0, sw_a1 = bot0.choose_action(engine, 0), bot1.choose_action(engine, 1)
            engine.step(sw_a0, sw_a1)
            cur_state = engine.state()
            cur_teams = _snapshot_state(cur_state)
            if _switch_target_index(sw_a0) is not None or _switch_target_index(sw_a1) is not None:
                sw_logs = _build_step_log(
                    prev_turn=sw_prev_turn,
                    prev_phase=sw_prev_phase,
                    prev_teams=sw_prev_teams,
                    next_turn=int(cur_state.turn),
                    next_phase=cur_state.phase,
                    next_winner=cur_state.winner,
                    next_teams=cur_teams,
                    actions=(sw_a0, sw_a1),
                    teams_meta=teams_tuple,
                    display_turn=display_turn,
                )
                snapshots.append(
                    BattleSnapshot(
                        turn=display_turn,
                        time=float(cur_state.time),
                        phase=cur_state.phase,
                        is_charged_move=True,
                        winner=cur_state.winner,
                        teams=cur_teams,
                        actions=(sw_a0, sw_a1),
                        fast_move_used=(False, False),
                        fast_move_progress=_idle_fast_progress(cur_teams, teams_tuple),
                        charged_move_used=(None, None),
                        log_entries=sw_logs,
                    )
                )

    final_state = engine.state()
    resolved_bot_names = (
        bot_names
        if bot_names is not None
        else (get_bot_spec(bot_keys[0]).name, get_bot_spec(bot_keys[1]).name)
    )
    return BattleReplay(
        teams=teams_tuple,
        snapshots=tuple(snapshots),
        seed=seed,
        max_time=float(engine.config().max_time),
        winner=final_state.winner,
        bot_keys=bot_keys,
        bot_names=resolved_bot_names,
        form_ids=form_ids,
    )


def record_battle_from_setup(
    game_data: GameData,
    config: BattleSetupConfig,
    *,
    seed: int = 0,
    max_turns: int = 5000,
) -> BattleReplay:
    """Validate ``config``, build teams and bots, and record a complete ``BattleReplay``."""
    error = validate_battle_setup(game_data, config)
    if error is not None:
        raise ValueError(error)

    team0 = tuple(build_pokemon_from_slot(game_data, slot) for slot in config.teams[0])
    team1 = tuple(build_pokemon_from_slot(game_data, slot) for slot in config.teams[1])
    spec0 = get_bot_spec(config.bot_keys[0])
    spec1 = get_bot_spec(config.bot_keys[1])
    # Derive deterministic independent per-bot seeds from the battle seed
    bot0 = spec0.create(seed=seed ^ 0x5A5A5A5A)
    bot1 = spec1.create(seed=seed ^ 0xA5A5A5A5)
    return record_battle(
        game_data,
        team0,
        team1,
        bot0,
        bot1,
        seed=seed,
        max_turns=max_turns,
        bot_keys=(spec0.key, spec1.key),
        bot_names=(spec0.name, spec1.name),
    )


def darken_hex(hex_color: str, factor: float) -> str:
    """Return a darker ``#RRGGBB`` color scaled by ``factor`` in ``[0, 1]``."""
    clamped = max(0.0, min(1.0, factor))
    r = round(int(hex_color[1:3], 16) * clamped)
    g = round(int(hex_color[3:5], 16) * clamped)
    b = round(int(hex_color[5:7], 16) * clamped)
    return f"#{r:02X}{g:02X}{b:02X}"


def hp_bar_color(hp: int, max_hp: int) -> str:
    """Return green / yellow / red hex color for an HP ratio."""
    ratio = (hp / max_hp) if max_hp > 0 else 0.0
    if ratio > 0.5:
        return "#22C55E"
    if ratio > 0.2:
        return "#EAB308"
    return "#EF4444"


_EIGHTH_BLOCKS: tuple[str, ...] = ("", "▏", "▎", "▍", "▌", "▋", "▊", "▉", "█")


def render_precise_bar(
    ratio: float,
    *,
    width: int,
    fg_color: str,
    bg_color: str,
    min_nonzero: bool = False,
) -> str:
    """Render a sub-cell precision horizontal bar using Unicode eighth-blocks."""
    clamped = max(0.0, min(1.0, ratio))
    total_eighths = round(clamped * width * 8)
    if min_nonzero and clamped > 0.0 and total_eighths == 0:
        total_eighths = 1

    full_cells = total_eighths // 8
    rem_eighths = total_eighths % 8
    empty_cells = width - full_cells - (1 if rem_eighths > 0 else 0)

    parts: list[str] = []
    if full_cells > 0:
        parts.append(f"[{fg_color} on {bg_color}]{'█' * full_cells}[/]")
    if rem_eighths > 0:
        parts.append(f"[{fg_color} on {bg_color}]{_EIGHTH_BLOCKS[rem_eighths]}[/]")
    if empty_cells > 0:
        parts.append(f"[on {bg_color}]{' ' * empty_cells}[/]")
    return "".join(parts)


def render_hp_bar(hp: int, max_hp: int, *, width: int = 18) -> str:
    """Render a high-precision Rich-markup HP bar with fixed-width numeric readout."""
    ratio = (hp / max_hp) if max_hp > 0 else 0.0
    color = hp_bar_color(hp, max_hp)
    bar = render_precise_bar(
        ratio,
        width=width,
        fg_color=color,
        bg_color="#2A2E37",
        min_nonzero=hp > 0,
    )
    hp_width = max(3, len(str(max_hp)))
    return f"{bar} {hp:>{hp_width}}/{max_hp:<{hp_width}}"


def render_compact_hp_bar(hp: int, max_hp: int, *, width: int = 9) -> str:
    """Render a compact high-precision Rich-markup HP bar for benched Pokémon."""
    ratio = (hp / max_hp) if max_hp > 0 else 0.0
    color = hp_bar_color(hp, max_hp) if hp > 0 else "#6B7280"
    return render_precise_bar(
        ratio,
        width=width,
        fg_color=color,
        bg_color="#2A2E37",
        min_nonzero=hp > 0,
    )


def render_charged_energy_bar(move: ChargedMove, energy: int, *, width: int = 14) -> str:
    """Render a sub-cell precision modulo-filling charged move energy bar.

    Cycle 1 (0..cost) fills in the move's type color over a dark track.
    Cycle 2 (cost..2*cost) fills in a darker shade over cycle 1's color.
    Cycle 3 (2*cost..100, when cost < 50) fills in an even darker shade over cycle 2's color.
    """
    cost = max(1, move.energy_cost)
    clamped_energy = max(0, min(100, energy))
    base_color = TYPE_COLORS.get(move.type, "#888888")
    cycle_colors = (
        base_color,
        darken_hex(base_color, 0.72),
        darken_hex(base_color, 0.48),
    )
    empty_color = "#2A2E37"

    full_charges = clamped_energy // cost
    remainder = clamped_energy % cost

    if clamped_energy == 0:
        ratio = 0.0
        fg_color = cycle_colors[0]
        bg_color = empty_color
    elif remainder == 0:
        cycle_idx = min(full_charges - 1, len(cycle_colors) - 1)
        ratio = 1.0
        fg_color = cycle_colors[cycle_idx]
        bg_color = cycle_colors[cycle_idx]
    else:
        cycle_idx = min(full_charges, len(cycle_colors) - 1)
        ratio = remainder / cost
        fg_color = cycle_colors[cycle_idx]
        if full_charges == 0:
            bg_color = empty_color
        else:
            bg_color = cycle_colors[min(full_charges - 1, len(cycle_colors) - 1)]

    bar = render_precise_bar(
        ratio,
        width=width,
        fg_color=fg_color,
        bg_color=bg_color,
        min_nonzero=clamped_energy > 0,
    )
    charge_tag = f" [bold]{full_charges}×[/]" if full_charges > 0 else ""
    return f"{bar}{charge_tag}"


def format_shields(shields: int, *, max_shields: int = 2) -> str:
    """Render remaining shields as visual icons."""
    used = max(0, max_shields - shields)
    parts = ["[bold #38BDF8]🛡[/]"] * shields + ["[dim #4B5563]◇[/]"] * used
    return " ".join(parts)


def format_stat_stages(atk_stage: int, def_stage: int) -> str:
    """Format non-zero attack/defense stat stage modifiers."""
    parts: list[str] = []
    if atk_stage != 0:
        color = "#22C55E" if atk_stage > 0 else "#EF4444"
        sign = "+" if atk_stage > 0 else ""
        parts.append(f"[{color}]Atk {sign}{atk_stage}[/]")
    if def_stage != 0:
        color = "#22C55E" if def_stage > 0 else "#EF4444"
        sign = "+" if def_stage > 0 else ""
        parts.append(f"[{color}]Def {sign}{def_stage}[/]")
    return "  ".join(parts) if parts else "[dim]Stages: 0/0[/dim]"


def format_type_badges(types: Sequence[Type]) -> str:
    """Format elemental types as colored Rich badges."""
    badges = []
    for pokemon_type in types:
        color = TYPE_COLORS.get(pokemon_type, "#888888")
        badges.append(f"[bold black on {color}] {pokemon_type.value.upper()} [/]")
    return " ".join(badges)
