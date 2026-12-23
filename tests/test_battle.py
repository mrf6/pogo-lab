"""Comprehensive pytest suite for the C++20 Pokémon GO PvP battle engine."""

from __future__ import annotations

import math

import pytest

from pogolab.battle import (
    Action,
    BattleConfig,
    BattleEngine,
    ChargedMoveData,
    ElementType,
    FastMoveData,
    GreedyBot,
    MoveBuffData,
    Phase,
    PokemonData,
    PokemonState,
    RandomBot,
    TypeChartData,
    Winner,
    calculate_damage,
    create_engine,
    play_battle,
    stat_stage_multiplier,
    to_team_data,
)
from pogolab.data import load_game_data
from pogolab.pokemon import Pokemon


def _make_neutral_chart() -> TypeChartData:
    chart = TypeChartData()
    chart.set_multiplier(ElementType.WATER, ElementType.FIRE, 1.6)
    chart.set_multiplier(ElementType.FIRE, ElementType.WATER, 0.625)
    chart.set_multiplier(ElementType.FIGHTING, ElementType.NORMAL, 1.6)
    chart.set_multiplier(ElementType.FIGHTING, ElementType.GHOST, 0.390625)
    return chart


def _make_mon(
    *,
    attack: float = 120.0,
    defense: float = 120.0,
    max_hp: int = 150,
    types: tuple[ElementType, ElementType] = (ElementType.NORMAL, ElementType.NONE),
    is_shadow: bool = False,
    fast_power: int = 6,
    fast_energy: int = 7,
    fast_turns: int = 2,
    fast_type: ElementType = ElementType.NORMAL,
    charged: list[ChargedMoveData] | None = None,
) -> PokemonData:
    mon = PokemonData()
    mon.attack = attack
    mon.defense = defense
    mon.max_hp = max_hp
    mon.types = [types[0], types[1]]
    mon.is_shadow = is_shadow

    fm = FastMoveData()
    fm.type = fast_type
    fm.power = fast_power
    fm.energy_gain = fast_energy
    fm.turns = fast_turns
    mon.fast_move = fm

    cm_list = [ChargedMoveData(), ChargedMoveData(), ChargedMoveData()]
    if charged:
        for i, cm in enumerate(charged[:3]):
            cm_list[i] = cm
        mon.num_charged_moves = len(charged[:3])
    else:
        mon.num_charged_moves = 0
    mon.charged_moves = cm_list
    return mon


def _make_cm(
    *,
    power: int = 60,
    energy_cost: int = 35,
    move_type: ElementType = ElementType.NORMAL,
    user_atk: int = 0,
    user_def: int = 0,
    opp_atk: int = 0,
    opp_def: int = 0,
    buff_prob: float = 0.0,
) -> ChargedMoveData:
    cm = ChargedMoveData()
    cm.type = move_type
    cm.power = power
    cm.energy_cost = energy_cost
    buff = MoveBuffData()
    buff.user_attack = user_atk
    buff.user_defense = user_def
    buff.opponent_attack = opp_atk
    buff.opponent_defense = opp_def
    buff.probability = buff_prob
    cm.buff = buff
    return cm


# ---------------------------------------------------------------------------
# Damage & Mechanics
# ---------------------------------------------------------------------------


def test_stat_stage_multipliers() -> None:
    assert stat_stage_multiplier(0) == pytest.approx(1.0)
    assert stat_stage_multiplier(1) == pytest.approx(1.25)
    assert stat_stage_multiplier(2) == pytest.approx(1.5)
    assert stat_stage_multiplier(4) == pytest.approx(2.0)
    assert stat_stage_multiplier(10) == pytest.approx(2.0)  # clamped
    assert stat_stage_multiplier(-1) == pytest.approx(4.0 / 5.0)
    assert stat_stage_multiplier(-2) == pytest.approx(4.0 / 6.0)
    assert stat_stage_multiplier(-4) == pytest.approx(0.5)
    assert stat_stage_multiplier(-10) == pytest.approx(0.5)  # clamped


def test_damage_formula_stab_shadow_type_and_stages() -> None:
    chart = _make_neutral_chart()
    atk = _make_mon(
        attack=130.0,
        types=(ElementType.WATER, ElementType.NONE),
        is_shadow=True,
    )
    dfn = _make_mon(
        defense=110.0,
        types=(ElementType.FIRE, ElementType.NONE),
        is_shadow=True,
    )
    atk_state = PokemonState()
    atk_state.atk_stage = 1  # 1.25x
    def_state = PokemonState()
    def_state.def_stage = -1  # 0.8x

    dmg = calculate_damage(atk, atk_state, dfn, def_state, 80, ElementType.WATER, chart)

    eff_atk = 130.0 * 1.25 * 1.2
    eff_def = 110.0 * 0.8 * (5.0 / 6.0)
    expected = math.floor(0.5 * 80 * (eff_atk / eff_def) * 1.2 * 1.6 * 1.3) + 1
    assert dmg == expected

    # Minimum damage is always 1 even at 0 power.
    min_dmg = calculate_damage(atk, atk_state, dfn, def_state, 0, ElementType.NORMAL, chart)
    assert min_dmg == 1


# ---------------------------------------------------------------------------
# Fast Moves, Lockouts & Energy Cap
# ---------------------------------------------------------------------------


def test_fast_move_lockout_and_energy_cap() -> None:
    chart = _make_neutral_chart()
    engine = BattleEngine(chart)
    mon0 = _make_mon(fast_power=5, fast_energy=40, fast_turns=3, max_hp=200)
    mon1 = _make_mon(fast_power=1, fast_energy=1, fast_turns=1, max_hp=200)
    engine.reset([mon0], [mon1], seed=1)

    # Turn 0 -> starts 3-turn fast move; locked for turns 1 and 2.
    engine.step(Action.FAST_MOVE, Action.WAIT)
    assert engine.state().turn == 1
    assert engine.state().teams[0].fast_move_cooldown == 2
    assert engine.state().teams[0].active.energy == 0
    assert engine.legal_actions(0) == [Action.WAIT]

    engine.step(Action.WAIT, Action.WAIT)
    assert engine.state().teams[0].fast_move_cooldown == 1
    assert engine.state().teams[0].active.energy == 0

    # 3rd turn completes fast move: energy gained & damage applied.
    engine.step(Action.WAIT, Action.WAIT)
    assert engine.state().turn == 3
    assert engine.state().teams[0].fast_move_cooldown == 0
    assert engine.state().teams[0].active.energy == 40
    assert engine.state().teams[1].active.hp < 200

    # Two more 3-turn fast moves: 40 + 40 + 40 = 120 -> capped at 100.
    for _ in range(2):
        engine.step(Action.FAST_MOVE, Action.WAIT)
        engine.step(Action.WAIT, Action.WAIT)
        engine.step(Action.WAIT, Action.WAIT)
    assert engine.state().teams[0].active.energy == 100


# ---------------------------------------------------------------------------
# Normal 1-Turn Swap (Highest Priority) & Catching
# ---------------------------------------------------------------------------


def test_normal_swap_catches_4_turn_fast_move_after_3_turn_fast_move() -> None:
    chart = _make_neutral_chart()
    engine = BattleEngine(chart)

    lead0 = _make_mon(fast_power=3, fast_energy=5, fast_turns=3, max_hp=150)
    back0 = _make_mon(fast_power=3, fast_energy=5, fast_turns=2, max_hp=150)
    lead1 = _make_mon(fast_power=20, fast_energy=10, fast_turns=4, max_hp=150)

    engine.reset([lead0, back0], [lead1], seed=42)

    # Turns 0, 1, 2: P0 executes 3-turn move, P1 is 3 turns into 4-turn move.
    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)
    engine.step(Action.WAIT, Action.WAIT)
    engine.step(Action.WAIT, Action.WAIT)
    assert engine.state().teams[0].fast_move_cooldown == 0
    assert engine.state().teams[1].fast_move_cooldown == 1
    assert engine.state().teams[0].pokemon[0].hp == 150
    assert engine.state().teams[0].pokemon[1].hp == 150

    # Turn 3: P0 switches to slot 1 while P1's 4-turn fast move finishes -> lands on slot 1!
    engine.step(Action.SWITCH_1, Action.WAIT)
    st = engine.state()
    assert st.turn == 4
    assert st.time == pytest.approx(2.0)
    assert st.teams[0].active_idx == 1
    assert st.teams[0].switch_timer == pytest.approx(45.0)  # 45 seconds
    assert st.teams[0].pokemon[0].hp == 150  # original lead unharmed
    assert st.teams[0].pokemon[1].hp < 150  # switched-in Pokemon took the damage!


def test_normal_swap_catches_charged_move() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    engine = BattleEngine(chart, config)

    lead0 = _make_mon(fast_power=1, fast_energy=50, fast_turns=1, max_hp=200)
    back0 = _make_mon(fast_power=1, fast_energy=50, fast_turns=1, max_hp=200)
    nuke = _make_cm(power=100, energy_cost=35)
    lead1 = _make_mon(fast_power=1, fast_energy=50, fast_turns=1, max_hp=200, charged=[nuke])

    engine.reset([lead0, back0], [lead1], seed=7)
    engine.step(Action.WAIT, Action.FAST_MOVE)  # P1 now has 50 energy (dealt 1 fast-move dmg)
    lead0_hp_before = engine.state().teams[0].pokemon[0].hp

    # P0 switches on the exact turn P1 throws the Charged Move -> back0 catches it!
    engine.step(Action.SWITCH_1, Action.CHARGED_MOVE_0)
    st = engine.state()
    assert st.teams[0].active_idx == 1
    assert st.teams[0].pokemon[0].hp == lead0_hp_before
    assert st.teams[0].pokemon[1].hp < 200


# ---------------------------------------------------------------------------
# Self-Debuff Before In-Progress Fast Move & 0-Turn Post-CM Switch
# ---------------------------------------------------------------------------


def test_self_debuff_applies_before_in_progress_fast_move_and_zero_turn_post_cm_switch() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    engine = BattleEngine(chart, config)

    # Close-Combat-style self-debuff (-2 user defense, 100% prob).
    self_debuff_cm = _make_cm(power=40, energy_cost=35, user_def=-2, buff_prob=1.0)
    lead0 = _make_mon(
        attack=120.0,
        defense=120.0,
        max_hp=200,
        fast_power=1,
        fast_energy=50,
        fast_turns=1,
        charged=[self_debuff_cm],
    )
    back0 = _make_mon(max_hp=200)
    lead1 = _make_mon(
        attack=120.0,
        defense=120.0,
        max_hp=200,
        fast_power=20,
        fast_energy=10,
        fast_turns=3,
    )

    # Compute expected damage with 0 def stage vs -2 def stage.
    neutral_state = PokemonState()
    debuffed_state = PokemonState()
    debuffed_state.def_stage = -2
    dmg_neutral = calculate_damage(
        lead1, neutral_state, lead0, neutral_state, 20, ElementType.NORMAL, chart
    )
    dmg_debuffed = calculate_damage(
        lead1, neutral_state, lead0, debuffed_state, 20, ElementType.NORMAL, chart
    )
    assert dmg_debuffed > dmg_neutral

    engine.reset([lead0, back0], [lead1], seed=11)
    # Turn 0: P0 gains 50 energy (1-turn fast move); P1 starts 3-turn fast move.
    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)
    assert engine.state().teams[0].active.hp == 200
    assert engine.state().teams[1].pending_fast_move is True

    # Turn 1: P0 throws self-debuffing CM while P1's fast move is in progress.
    turn_before_cm = engine.state().turn
    time_before_cm = engine.state().time
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    st = engine.state()

    # 1. Self-debuff applied BEFORE P1's in-progress fast move landed on lead0!
    assert st.teams[0].pokemon[0].def_stage == -2
    assert st.teams[0].pokemon[0].hp == 200 - dmg_debuffed
    assert st.teams[0].pokemon[1].hp == 200  # back0 untouched

    # 2. Battle time advanced by charged_move_time (8.0s), while turn waits for PostChargedSwitch.
    assert st.time == pytest.approx(time_before_cm + config.charged_move_time)
    assert st.turn == turn_before_cm

    # 3. Engine offers 0-turn PostChargedSwitch within this same turn.
    assert st.phase == Phase.POST_CHARGED_SWITCH

    # P0 takes the 0-turn switch: no extra time, turn advances by 1, outgoing stages reset!
    engine.step(Action.SWITCH_1, Action.WAIT)
    st = engine.state()
    assert st.phase == Phase.TURN
    assert st.turn == turn_before_cm + 1  # CM + 0-turn switch = 1 turn total
    assert st.time == pytest.approx(time_before_cm + config.charged_move_time)  # still 8.0s
    assert st.teams[0].active_idx == 1
    assert st.teams[0].pokemon[0].def_stage == 0  # stat stages reset on switch
    assert st.teams[0].switch_timer == pytest.approx(config.switch_cooldown)


def test_cmp_tie_with_simultaneous_zero_turn_post_cm_switches() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    engine = BattleEngine(chart, config)

    cm = _make_cm(power=30, energy_cost=35)
    lead0 = _make_mon(
        attack=125.0, max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm]
    )
    back0 = _make_mon(max_hp=200)
    lead1 = _make_mon(
        attack=120.0, max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm]
    )
    back1 = _make_mon(max_hp=200)

    engine.reset([lead0, back0], [lead1, back1], seed=17)
    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)
    turn_before = engine.state().turn
    time_before = engine.state().time

    # Both throw CM simultaneously (0 shields) -> both resolve (+16.0s), then offer 0-turn switch.
    engine.step(Action.CHARGED_MOVE_0, Action.CHARGED_MOVE_0)
    st = engine.state()
    assert st.phase == Phase.POST_CHARGED_SWITCH
    assert st.turn == turn_before
    assert st.time == pytest.approx(time_before + 2.0 * config.charged_move_time)

    # Both players simultaneously take the 0-turn switch -> +1 turn total, still +16.0s.
    engine.step(Action.SWITCH_1, Action.SWITCH_1)
    st = engine.state()
    assert st.phase == Phase.TURN
    assert st.turn == turn_before + 1
    assert st.time == pytest.approx(time_before + 2.0 * config.charged_move_time)
    assert st.teams[0].active_idx == 1
    assert st.teams[1].active_idx == 1
    assert st.teams[0].switch_timer == pytest.approx(config.switch_cooldown)
    assert st.teams[1].switch_timer == pytest.approx(config.switch_cooldown)


def test_switch_timer_expiring_during_cm_unlocks_zero_turn_switch() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    config.switch_cooldown = 8.0  # short cooldown so a single 8s CM expires it
    engine = BattleEngine(chart, config)

    cm = _make_cm(power=20, energy_cost=35)
    lead0 = _make_mon(max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm])
    back0 = _make_mon(max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm])
    lead1 = _make_mon(max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm])

    engine.reset([lead0, back0], [lead1], seed=21)
    # P0 switches (sets 8.0s switch timer), P1 charges energy.
    engine.step(Action.SWITCH_1, Action.FAST_MOVE)
    assert engine.state().teams[0].active_idx == 1
    assert engine.state().teams[0].switch_timer == pytest.approx(8.0)

    # P1 throws CM (8.0s) -> P0's switch timer drops 8.0s -> 0.0s, unlocking 0-turn switch!
    turn_before = engine.state().turn
    engine.step(Action.WAIT, Action.CHARGED_MOVE_0)
    st = engine.state()
    assert st.phase == Phase.POST_CHARGED_SWITCH
    assert st.teams[0].switch_timer == pytest.approx(0.0)
    assert Action.SWITCH_0 in engine.legal_actions(0)

    engine.step(Action.SWITCH_0, Action.WAIT)
    st = engine.state()
    assert st.phase == Phase.TURN
    assert st.turn == turn_before + 1
    assert st.teams[0].active_idx == 0
    assert st.teams[0].switch_timer == pytest.approx(config.switch_cooldown)


# ---------------------------------------------------------------------------
# CMP (Base Effective Attack Only — Ignores Shadow & Stat Stages)
# ---------------------------------------------------------------------------


def test_cmp_ignores_shadow_and_stat_stages() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    engine = BattleEngine(chart, config)

    # P0 has higher base Attack (125 vs 120) and is NOT shadow.
    # P1 is Shadow (effective damage Attack = 144 > 125) and gets +2 Atk buff,
    # yet P0 MUST still win CMP because CMP uses base Attack only.
    nuke = _make_cm(power=200, energy_cost=35)
    buff_cm = _make_cm(power=1, energy_cost=35, user_atk=2, buff_prob=1.0)
    mon0 = _make_mon(
        attack=125.0, max_hp=100, fast_power=1, fast_energy=50, fast_turns=1, charged=[nuke]
    )
    mon1 = _make_mon(
        attack=120.0,
        max_hp=100,
        is_shadow=True,
        fast_power=1,
        fast_energy=50,
        fast_turns=1,
        charged=[buff_cm, nuke],
    )

    engine.reset([mon0], [mon1], seed=99)
    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)  # Both at 50 energy
    engine.step(Action.WAIT, Action.CHARGED_MOVE_0)  # P1 gets +2 Atk stage
    assert engine.state().teams[1].active.atk_stage == 2

    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)  # P1 back to >= 50 energy
    # Simultaneous CMP: P0 wins CMP and KOs P1 before P1's nuke can fire!
    engine.step(Action.CHARGED_MOVE_0, Action.CHARGED_MOVE_1)
    assert engine.is_done
    assert engine.state().winner == Winner.PLAYER_0
    assert engine.state().teams[0].active.is_alive


def test_cmp_survivor_fires_queued_move_and_tie_is_seeded() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 1
    engine = BattleEngine(chart, config)

    cm = _make_cm(power=30, energy_cost=35)
    mon0 = _make_mon(
        attack=120.0, max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm]
    )
    mon1 = _make_mon(
        attack=120.0, max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[cm]
    )

    first_attackers = set()
    for seed in range(1, 20):
        engine.reset([mon0], [mon1], seed=seed)
        engine.step(Action.FAST_MOVE, Action.FAST_MOVE)
        engine.step(Action.CHARGED_MOVE_0, Action.CHARGED_MOVE_0)
        assert engine.state().phase == Phase.SHIELD_DECISION
        first = engine.state().cm_attacker
        first_attackers.add(first)

        # First CM is shielded -> queued second CM must immediately trigger ShieldDecision.
        turn_before = engine.state().turn
        time_before = engine.state().time
        if first == 0:
            engine.step(Action.WAIT, Action.SHIELD)
        else:
            engine.step(Action.SHIELD, Action.WAIT)
        assert engine.state().phase == Phase.SHIELD_DECISION
        assert engine.state().cm_attacker == 1 - first
        assert engine.state().turn == turn_before  # still inside the same CMP turn
        assert engine.state().time == pytest.approx(time_before + config.charged_move_time)

        # Second CM is also shielded -> CMP tie finishes: +1 turn, +16.0s total!
        if first == 0:
            engine.step(Action.SHIELD, Action.WAIT)
        else:
            engine.step(Action.WAIT, Action.SHIELD)
        assert engine.state().phase == Phase.TURN
        assert engine.state().turn == turn_before + 1
        assert engine.state().time == pytest.approx(time_before + 2.0 * config.charged_move_time)

    # Across 19 seeds, exact Attack tie should have produced both winners.
    assert first_attackers == {0, 1}


# ---------------------------------------------------------------------------
# Shielding, Buffs on Shielded Moves, Faint Stall Clock & Timeout
# ---------------------------------------------------------------------------


def test_shield_deals_1_damage_and_still_applies_buffs() -> None:
    chart = _make_neutral_chart()
    engine = BattleEngine(chart)

    debuff_cm = _make_cm(power=100, energy_cost=35, opp_def=-2, buff_prob=1.0)
    mon0 = _make_mon(max_hp=150, fast_power=1, fast_energy=50, fast_turns=1, charged=[debuff_cm])
    mon1 = _make_mon(max_hp=150, fast_power=1, fast_energy=10, fast_turns=1)

    engine.reset([mon0], [mon1], seed=5)
    engine.step(Action.FAST_MOVE, Action.WAIT)
    hp_before_cm = engine.state().teams[1].active.hp
    turn_before_cm = engine.state().turn
    time_before_cm = engine.state().time
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    assert engine.state().phase == Phase.SHIELD_DECISION
    # Energy is not subtracted until the charged move resolves.
    assert engine.state().teams[0].active.energy == 50
    assert engine.state().turn == turn_before_cm

    engine.step(Action.WAIT, Action.SHIELD)
    st = engine.state()
    assert st.phase == Phase.TURN
    assert st.turn == turn_before_cm + 1
    assert st.time == pytest.approx(time_before_cm + engine.config().charged_move_time)
    assert st.teams[0].active.energy == 15  # 50 - 35 deducted atomically on resolution
    assert st.teams[1].shields == 1
    assert st.teams[1].active.hp == hp_before_cm - 1  # exactly 1 damage through shield
    assert st.teams[1].active.def_stage == -2  # buff applied through shield


def test_faint_auto_switches_last_pokemon() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    engine = BattleEngine(chart, config)

    lead0 = _make_mon(max_hp=10, fast_power=1, fast_energy=1, fast_turns=1)
    last0 = _make_mon(max_hp=150, fast_power=1, fast_energy=1, fast_turns=1)
    lead1 = _make_mon(max_hp=150, fast_power=50, fast_energy=1, fast_turns=1)

    engine.reset([lead0, last0], [lead1], seed=3)
    engine.step(Action.WAIT, Action.FAST_MOVE)
    st = engine.state()
    # Only 1 healthy bench Pokemon remains -> automatically switched in with no ForcedSwitch phase.
    assert st.phase == Phase.TURN
    assert st.turn == 1
    assert st.time == pytest.approx(0.5)
    assert st.teams[0].active_idx == 1
    assert st.teams[0].active.is_alive
    assert st.teams[0].switch_timer == pytest.approx(0.0)


def test_faint_switch_clock_stall_with_two_healthy_bench_pokemon() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.initial_shields = 0
    config.faint_switch_max_time = 12.0
    engine = BattleEngine(chart, config)

    # P0 has 2 healthy bench Pokemon so they get the 12-second faint-switch clock.
    lead0 = _make_mon(max_hp=10, fast_power=1, fast_energy=1, fast_turns=1)
    back0_a = _make_mon(max_hp=150, fast_power=1, fast_energy=1, fast_turns=1)
    back0_b = _make_mon(max_hp=150, fast_power=1, fast_energy=1, fast_turns=1)
    lead1 = _make_mon(max_hp=150, fast_power=50, fast_energy=1, fast_turns=1)

    engine.reset([lead0, back0_a, back0_b], [lead1], seed=3)
    engine.step(Action.WAIT, Action.FAST_MOVE)
    assert engine.state().phase == Phase.FORCED_SWITCH
    assert engine.state().turn == 1

    # P0 can WAIT up to 12.0s (24 x 0.5s); each WAIT advances time by 0.5s without advancing turn.
    start_turn = engine.state().turn
    start_time = engine.state().time
    for _ in range(24):
        assert Action.WAIT in engine.legal_actions(0)
        engine.step(Action.WAIT, Action.WAIT)

    assert engine.state().turn == start_turn
    assert engine.state().time == pytest.approx(start_time + 12.0)
    assert Action.WAIT not in engine.legal_actions(0)  # must switch now!
    assert engine.legal_actions(0) == [Action.SWITCH_1, Action.SWITCH_2]

    engine.step(Action.SWITCH_1, Action.WAIT)
    assert engine.state().phase == Phase.TURN
    assert engine.state().turn == start_turn  # forced switch does not advance turn
    assert engine.state().teams[0].switch_timer == pytest.approx(0.0)  # no switch cooldown


def test_timeout_tiebreaker_at_max_time() -> None:
    chart = _make_neutral_chart()
    config = BattleConfig()
    config.max_time = 5.0  # short clock (10 x 0.5s turns) for fast unit test
    engine = BattleEngine(chart, config)

    mon0 = _make_mon(max_hp=200, fast_power=5, fast_energy=1, fast_turns=1)
    mon1 = _make_mon(max_hp=200, fast_power=1, fast_energy=1, fast_turns=1)
    engine.reset([mon0], [mon1], seed=1)

    engine.step(Action.FAST_MOVE, Action.WAIT)  # P0 deals damage so P1 has lower HP%
    while not engine.is_done:
        engine.step(Action.WAIT, Action.WAIT)

    assert engine.state().turn == 10
    assert engine.state().time == pytest.approx(5.0)
    assert engine.state().winner == Winner.PLAYER_0


# ---------------------------------------------------------------------------
# Blind State Masking & Real GameData 3v3 Bot Battles
# ---------------------------------------------------------------------------


def test_blind_state_masks_hidden_opponent_info() -> None:
    chart = _make_neutral_chart()
    engine = BattleEngine(chart)
    team0 = [_make_mon(max_hp=150, fast_energy=20, fast_turns=1), _make_mon(max_hp=140)]
    team1 = [_make_mon(max_hp=160, fast_energy=25, fast_turns=1), _make_mon(max_hp=130)]

    engine.reset(team0, team1, seed=1)
    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)

    blind0 = engine.blind_state(0)
    # Player 0 sees their own energy and backline HP.
    assert blind0.teams[0].pokemon[0].energy == 20
    assert blind0.teams[0].pokemon[1].hp == 140
    # Opponent's exact energy is hidden (-1), lead HP is visible, unrevealed backline is -1.
    assert blind0.teams[1].pokemon[0].energy == -1
    assert blind0.teams[1].pokemon[0].hp > 0
    assert blind0.teams[1].pokemon[1].revealed is False
    assert blind0.teams[1].pokemon[1].hp == -1
    assert blind0.teams[1].pokemon[1].max_hp == -1


def test_blind_state_masks_incoming_charged_move_before_shield_decision() -> None:
    chart = _make_neutral_chart()
    engine = BattleEngine(chart)

    bait = _make_cm(power=35, energy_cost=35)
    nuke = _make_cm(power=110, energy_cost=50)
    mon0 = _make_mon(
        attack=125.0, max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[bait, nuke]
    )
    mon1 = _make_mon(
        attack=120.0, max_hp=200, fast_power=1, fast_energy=50, fast_turns=1, charged=[bait, nuke]
    )

    engine.reset([mon0], [mon1], seed=1)
    engine.step(Action.FAST_MOVE, Action.FAST_MOVE)
    # CMP tie: P0 throws nuke (idx 1), P1 queues bait (idx 0).
    engine.step(Action.CHARGED_MOVE_1, Action.CHARGED_MOVE_0)
    assert engine.state().phase == Phase.SHIELD_DECISION
    assert engine.state().cm_attacker == 0
    assert engine.state().cm_move_idx == 1
    assert engine.state().cmp_queued_player == 1
    assert engine.state().cmp_queued_move_idx == 0

    # Defender (P1) must NOT see which move P0 threw, but still sees their own queued move.
    blind1 = engine.blind_state(1)
    assert blind1.cm_attacker == 0
    assert blind1.cm_move_idx == -1
    assert blind1.cmp_queued_player == 1
    assert blind1.cmp_queued_move_idx == 0

    # Attacker (P0) sees their own move, but must NOT see which move P1 queued on CMP.
    blind0 = engine.blind_state(0)
    assert blind0.cm_attacker == 0
    assert blind0.cm_move_idx == 1
    assert blind0.cmp_queued_player == 1
    assert blind0.cmp_queued_move_idx == -1


def test_real_game_data_3v3_deterministic_battles() -> None:
    game_data = load_game_data()

    def build_mon(species_id: str) -> Pokemon:
        sp = game_data.species[species_id]
        return Pokemon(
            sp,
            cp_cap=1500,
            fast_move=sp.fast_moves[0],
            charged_moves=sp.charged_moves[:2],
        )

    all_ids = [
        sid
        for sid, sp in game_data.species.items()
        if not sp.battle_only_form and sp.fast_moves and len(sp.charged_moves) >= 1
    ]
    team0 = to_team_data([build_mon(sid) for sid in all_ids[:3]])
    team1 = to_team_data([build_mon(sid) for sid in all_ids[3:6]])

    engine = create_engine(game_data)

    # GreedyBot vs RandomBot should finish cleanly and be 100% deterministic for a fixed seed.
    engine.reset(team0, team1, seed=12345)
    winner_a = play_battle(engine, GreedyBot(), RandomBot(seed=10))
    turn_a = engine.state().turn
    time_a = engine.state().time
    assert winner_a in (Winner.PLAYER_0, Winner.PLAYER_1, Winner.TIE)
    assert turn_a > 0
    assert 0.0 < time_a <= engine.config().max_time + engine.config().charged_move_time

    engine.reset(team0, team1, seed=12345)
    winner_b = play_battle(engine, GreedyBot(), RandomBot(seed=10))
    turn_b = engine.state().turn
    time_b = engine.state().time
    assert winner_a == winner_b
    assert turn_a == turn_b
    assert time_a == pytest.approx(time_b)


def test_random_bot_avoids_wait_when_alternatives_exist() -> None:
    chart = _make_neutral_chart()
    mon = _make_mon(fast_turns=2)
    engine = BattleEngine(chart)
    engine.reset([mon], [mon], seed=1)

    bot = RandomBot(seed=42)
    assert Action.WAIT in engine.legal_actions(0)
    assert Action.FAST_MOVE in engine.legal_actions(0)
    for _ in range(50):
        assert bot.choose_action(engine, 0) != Action.WAIT


# ---------------------------------------------------------------------------
# Form-Change Mechanics (Morpeko, Aegislash, Mimikyu, Cramorant, Minior)
# ---------------------------------------------------------------------------


def _build_species_mon(
    game_data,
    species_id: str,
    fast_id: str,
    charged_ids: tuple[str, ...],
) -> Pokemon:
    return Pokemon(
        species=game_data.species[species_id],
        cp_cap=1500,
        fast_move=game_data.fast_moves[fast_id],
        charged_moves=tuple(game_data.charged_moves[cid] for cid in charged_ids),
    )


def test_morpeko_toggles_form_and_aura_wheel_type_and_resets_on_switch() -> None:
    game_data = load_game_data()
    morpeko = _build_species_mon(
        game_data, "morpeko_full_belly", "thunder_shock", ("aura_wheel_electric", "psychic_fangs")
    )
    partner = _build_species_mon(game_data, "azumarill", "bubble", ("ice_beam",))
    # Azumarill is Water/Fairy: weak to Electric (1.6x), resists Dark (0.625x)
    target = _build_species_mon(game_data, "azumarill", "bubble", ("ice_beam",))
    target2 = _build_species_mon(game_data, "blissey", "pound", ("hyper_beam",))

    config = BattleConfig()
    config.initial_shields = 0
    engine = create_engine(game_data, config)
    engine.reset(
        to_team_data([morpeko, partner], game_data=game_data),
        to_team_data([target, target2], game_data=game_data),
        seed=1,
    )

    assert engine.state().teams[0].active.form_idx == 0  # Full Belly

    # Farm enough energy for Aura Wheel (45e) using Thunder Shock (9e / 2 turns) -> 5 fast moves
    for _ in range(10):
        a0 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(0) else Action.WAIT
        engine.step(a0, Action.WAIT)
    assert engine.state().teams[0].active.energy == 45

    hp_before_electric = engine.state().teams[1].active.hp
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    # Resolve optional PostChargedSwitch with WAIT
    if engine.state().phase == Phase.POST_CHARGED_SWITCH:
        engine.step(Action.WAIT, Action.WAIT)

    dmg_electric = hp_before_electric - engine.state().teams[1].active.hp
    assert engine.state().teams[0].active.form_idx == 1  # Hangry
    assert engine.state().teams[0].active.atk_stage == 1  # Aura Wheel +1 Atk

    # Farm again and throw Aura Wheel (now Dark, resisted by Fairy)
    for _ in range(10):
        a0 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(0) else Action.WAIT
        engine.step(a0, Action.WAIT)
    hp_before_dark = engine.state().teams[1].active.hp
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    if engine.state().phase == Phase.POST_CHARGED_SWITCH:
        engine.step(Action.WAIT, Action.WAIT)

    dmg_dark = hp_before_dark - engine.state().teams[1].active.hp
    # Electric SE (1.6x) at +0 Atk still outdamages Dark resisted (0.625x) at +1 Atk
    assert dmg_electric > dmg_dark
    assert engine.state().teams[0].active.form_idx == 0  # Toggled back to Full Belly

    # Trigger Hangry again, then switch out -> must reset to Full Belly (0)
    for _ in range(10):
        a0 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(0) else Action.WAIT
        engine.step(a0, Action.WAIT)
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    assert engine.state().teams[0].active.form_idx == 1
    if engine.state().phase == Phase.POST_CHARGED_SWITCH:
        engine.step(Action.SWITCH_1, Action.WAIT)
    else:
        engine.step(Action.SWITCH_1, Action.WAIT)
    assert engine.state().teams[0].pokemon[0].form_idx == 0


def test_aegislash_shield_to_blade_on_charged_and_blade_to_shield_on_shield() -> None:
    game_data = load_game_data()
    aegi = _build_species_mon(
        game_data, "aegislash_shield", "charging_psycho_cut", ("shadow_ball",)
    )
    opp = _build_species_mon(game_data, "lickitung", "lick", ("body_slam",))

    config = BattleConfig()
    config.initial_shields = 1
    engine = create_engine(game_data, config)
    engine.reset(
        to_team_data([aegi], game_data=game_data),
        to_team_data([opp], game_data=game_data),
        seed=2,
    )

    assert engine.state().teams[0].active.form_idx == 0  # Shield
    hp_opp_start = engine.state().teams[1].active.hp

    # 1 fast move in Shield form: deals 1 damage and gains 6 energy (2 turns)
    engine.step(Action.FAST_MOVE, Action.WAIT)
    engine.step(Action.WAIT, Action.WAIT)
    assert engine.state().teams[1].active.hp == hp_opp_start - 1
    assert engine.state().teams[0].active.energy == 6

    # Farm to Shadow Ball (55e = 10 charging_psycho_cuts = 60e) while opp farms Body Slam (35e)
    for _ in range(20):
        a0 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(0) else Action.WAIT
        a1 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(1) else Action.WAIT
        engine.step(a0, a1)
    assert engine.state().teams[0].active.energy >= 55
    assert engine.state().teams[1].active.energy >= 35

    # Aegislash throws Shadow Ball -> transforms to Blade (1) BEFORE damage
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    assert engine.state().phase == Phase.SHIELD_DECISION
    engine.step(Action.WAIT, Action.NO_SHIELD)
    assert engine.state().teams[0].active.form_idx == 1  # Blade

    # Now opponent throws Body Slam and Aegislash shields -> reverts to Shield (0)!
    engine.step(Action.WAIT, Action.CHARGED_MOVE_0)
    assert engine.state().phase == Phase.SHIELD_DECISION
    engine.step(Action.SHIELD, Action.WAIT)
    assert engine.state().teams[0].active.form_idx == 0  # Shield


def test_mimikyu_disguise_blocks_first_unshielded_cm_and_stays_busted() -> None:
    game_data = load_game_data()
    mimikyu = _build_species_mon(game_data, "mimikyu", "shadow_claw", ("play_rough",))
    partner = _build_species_mon(game_data, "azumarill", "bubble", ("ice_beam",))
    attacker = _build_species_mon(game_data, "swampert", "mud_shot", ("hydro_cannon",))

    config = BattleConfig()
    config.initial_shields = 0
    engine = create_engine(game_data, config)
    engine.reset(
        to_team_data([mimikyu, partner], game_data=game_data),
        to_team_data([attacker], game_data=game_data),
        seed=3,
    )

    assert engine.state().teams[0].active.form_idx == 0  # Disguised

    # Swampert farms 40e for Hydro Cannon (5 Mud Shots = 45e, 10 turns)
    for _ in range(10):
        a1 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(1) else Action.WAIT
        engine.step(Action.WAIT, a1)

    hp_before_cm1 = engine.state().teams[0].active.hp
    engine.step(Action.WAIT, Action.CHARGED_MOVE_0)
    if engine.state().phase == Phase.POST_CHARGED_SWITCH:
        engine.step(Action.WAIT, Action.WAIT)

    # Disguise blocked Hydro Cannon to 1 damage, busted Mimikyu, and applied -1 Def!
    assert engine.state().teams[0].active.hp == hp_before_cm1 - 1
    assert engine.state().teams[0].active.form_idx == 1  # Busted
    assert engine.state().teams[0].active.def_stage == -1

    # Switching out does NOT restore Disguise (reset_on_switch = False)
    engine.step(Action.SWITCH_1, Action.WAIT)
    assert engine.state().teams[0].pokemon[0].form_idx == 1


def test_cramorant_gulp_missile_gulping_and_gorging() -> None:
    game_data = load_game_data()
    cram = _build_species_mon(game_data, "cramorant", "water_gun", ("surf", "fly"))
    opp = _build_species_mon(game_data, "registeel", "lock_on", ("focus_blast",))

    config = BattleConfig()
    config.initial_shields = 0
    engine = create_engine(game_data, config)
    engine.reset(
        to_team_data([cram], game_data=game_data),
        to_team_data([opp], game_data=game_data),
        seed=4,
    )

    assert engine.state().teams[0].active.form_idx == 0  # Base Cramorant

    # Farm Surf (45e = 15 Water Guns) while Registeel farms Focus Blast (75e = 15 Lock-Ons)
    for _ in range(15):
        engine.step(Action.FAST_MOVE, Action.FAST_MOVE)
    assert engine.state().teams[0].active.hp * 2 > engine.state().teams[0].active.max_hp

    # Cramorant throws Surf at > 50% HP -> Gulping form (1)
    engine.step(Action.CHARGED_MOVE_0, Action.WAIT)
    assert engine.state().teams[0].active.form_idx == 1  # Gulping (Arrokuda)

    # Registeel throws unshielded Focus Blast -> Gulp Missile (Arrokuda) fires!
    opp_hp_before = engine.state().teams[1].active.hp
    opp_max_hp = engine.state().teams[1].active.max_hp
    time_before = engine.state().time
    expected_gm_dmg = int(0.15 * opp_max_hp) + 1

    engine.step(Action.WAIT, Action.CHARGED_MOVE_0)
    # Gulp Missile deals floor(15% max HP) + 1, applies -1 opp Def, +3s animation, reverts to Base
    assert engine.state().teams[1].active.hp == max(0, opp_hp_before - expected_gm_dmg)
    assert engine.state().teams[1].active.def_stage == -1
    assert engine.state().teams[0].active.form_idx == 0  # Reverted to Base
    assert engine.state().time == pytest.approx(
        time_before + engine.config().charged_move_time + 3.0
    )


def test_minior_starts_in_meteor_and_transforms_to_core_below_half_hp() -> None:
    game_data = load_game_data()
    minior = _build_species_mon(game_data, "minior_core", "rollout", ("power_gem",))
    opp = _build_species_mon(game_data, "bastiodon", "smack_down", ("stone_edge",))

    config = BattleConfig()
    config.initial_shields = 0
    engine = create_engine(game_data, config)
    engine.reset(
        to_team_data([minior], game_data=game_data),
        to_team_data([opp], game_data=game_data),
        seed=5,
    )

    # Minior (Core) starts battle in Meteor form (form_idx == 1) via BattleStart trigger
    assert engine.state().teams[0].active.form_idx == 1

    # Let Bastiodon chip Minior below 50% HP with Smack Down
    transformed = False
    for _ in range(40):
        if engine.is_done:
            break
        a1 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(1) else Action.WAIT
        engine.step(Action.WAIT, a1)
        st = engine.state().teams[0].active
        if st.is_alive and st.hp * 2 < st.max_hp:
            assert st.form_idx == 0  # Core!
            transformed = True
            break
    assert transformed


# ---------------------------------------------------------------------------
# Shadow Eligibility & Mega Pokémon (3rd Charged Move + Mega Level Scaling)
# ---------------------------------------------------------------------------


def test_shadow_eligibility_and_mega_validation() -> None:
    game_data = load_game_data()

    # Shadow-eligible base species works; non-eligible & Megas are rejected.
    swampert = game_data.species["swampert"]
    assert swampert.shadow_eligible is True
    shadow_swampert = Pokemon(
        swampert,
        fast_move=game_data.fast_moves["mud_shot"],
        charged_moves=(game_data.charged_moves["hydro_cannon"],),
        is_shadow=True,
    )
    assert shadow_swampert.is_shadow is True

    morpeko = game_data.species["morpeko_full_belly"]
    assert morpeko.shadow_eligible is False
    with pytest.raises(ValueError, match="not eligible to be Shadow"):
        Pokemon(morpeko, is_shadow=True)

    # Standard Mega (max_mega_level == 3, no 3rd charged move, cannot be Shadow).
    mega_venu = game_data.species["venusaur_mega"]
    assert mega_venu.is_mega is True
    assert mega_venu.max_mega_level == 3
    assert mega_venu.mega_charged_move is None
    assert mega_venu.shadow_eligible is False

    venu_mon = Pokemon(
        mega_venu,
        fast_move=game_data.fast_moves["vine_whip"],
        charged_moves=(
            game_data.charged_moves["frenzy_plant"],
            game_data.charged_moves["sludge_bomb"],
        ),
    )
    assert venu_mon.mega_level == 3

    with pytest.raises(ValueError, match="mega_level"):
        Pokemon(mega_venu, mega_level=4)
    with pytest.raises(ValueError, match="not eligible to be Shadow"):
        Pokemon(mega_venu, is_shadow=True)

    # Super Mega (max_mega_level == 4, has mega_charged_move, allows 3 charged moves).
    mega_bee = game_data.species["beedrill_mega"]
    assert mega_bee.is_mega is True
    assert mega_bee.max_mega_level == 4
    assert mega_bee.mega_charged_move is not None
    assert mega_bee.mega_charged_move.id == "fell_stinger_plus"
    assert mega_bee.mega_charged_move.is_mega_move is True

    bee_mon = Pokemon(
        mega_bee,
        fast_move=game_data.fast_moves["poison_jab"],
        charged_moves=(
            game_data.charged_moves["drill_run"],
            game_data.charged_moves["x_scissor"],
            mega_bee.mega_charged_move,
        ),
    )
    assert bee_mon.mega_level == 4
    assert len(bee_mon.charged_moves) == 3

    # Lv. 4 Super Mega unlocks Level 52 in Master League (cp_cap=None); Lv. 3 stays at 50.
    ml_bee_lv4 = Pokemon(mega_bee, cp_cap=None, mega_level=4)
    ml_bee_lv3 = Pokemon(mega_bee, cp_cap=None, mega_level=3)
    assert ml_bee_lv4.level == 52.0
    assert ml_bee_lv3.level == 50.0

    # Non-Mega cannot set mega_level or learn a mega '+' move.
    with pytest.raises(ValueError, match="not a Mega"):
        Pokemon(swampert, mega_level=1)
    with pytest.raises(ValueError, match="cannot learn mega charged move"):
        Pokemon(swampert, charged_moves=(mega_bee.mega_charged_move,))


def test_mega_third_charged_move_and_damage_scaling_in_battle() -> None:
    game_data = load_game_data()
    mega_bee = game_data.species["beedrill_mega"]
    assert mega_bee.mega_charged_move is not None
    opp_sp = game_data.species["azumarill"]

    def run_mega_cm2(mega_level: int) -> int:
        bee = Pokemon(
            mega_bee,
            cp_cap=1500,
            rank=1,
            fast_move=game_data.fast_moves["poison_jab"],
            charged_moves=(
                game_data.charged_moves["drill_run"],
                game_data.charged_moves["x_scissor"],
                mega_bee.mega_charged_move,
            ),
            mega_level=mega_level,
        )
        opp = Pokemon(
            opp_sp,
            cp_cap=1500,
            rank=1,
            fast_move=game_data.fast_moves["bubble"],
            charged_moves=(game_data.charged_moves["ice_beam"],),
        )
        cfg = BattleConfig()
        cfg.initial_shields = 0
        engine = create_engine(game_data, cfg)
        engine.reset(
            to_team_data([bee], game_data=game_data),
            to_team_data([opp], game_data=game_data),
            seed=42,
        )

        # Farm 35+ energy for Fell Stinger+ (Poison Jab = 7e / 2 turns -> 5 fast moves = 35e)
        for _ in range(10):
            a0 = Action.FAST_MOVE if Action.FAST_MOVE in engine.legal_actions(0) else Action.WAIT
            engine.step(a0, Action.WAIT)

        assert Action.CHARGED_MOVE_2 in engine.legal_actions(0)
        hp_before = engine.state().teams[1].active.hp
        engine.step(Action.CHARGED_MOVE_2, Action.WAIT)
        assert engine.state().teams[0].active.revealed_charged[2] is True
        return hp_before - engine.state().teams[1].active.hp

    dmg_lvl1 = run_mega_cm2(mega_level=1)
    dmg_lvl4 = run_mega_cm2(mega_level=4)
    assert dmg_lvl4 > dmg_lvl1


# ---------------------------------------------------------------------------
# Observability: revealed_fast & StepEvents
# ---------------------------------------------------------------------------


def test_revealed_fast_and_blind_state_no_leak() -> None:
    chart = _make_neutral_chart()
    engine = BattleEngine(chart)
    mon0 = _make_mon(fast_turns=2, max_hp=200)
    mon1_lead = _make_mon(fast_turns=2, max_hp=200)
    mon1_bench = _make_mon(fast_turns=1, max_hp=200)
    engine.reset([mon0], [mon1_lead, mon1_bench], seed=10)

    # At Turn 0, lead is revealed, bench is not, and neither has revealed_fast yet.
    bs0 = engine.blind_state(0)
    assert bs0.teams[1].pokemon[0].revealed is True
    assert bs0.teams[1].pokemon[0].revealed_fast is False
    assert bs0.teams[1].pokemon[1].revealed is False
    assert bs0.teams[1].pokemon[1].revealed_fast is False

    # Opponent waits -> fast move still not revealed.
    engine.step(Action.WAIT, Action.WAIT)
    assert engine.blind_state(0).teams[1].pokemon[0].revealed_fast is False

    # Opponent starts a fast move -> revealed_fast flips to True immediately.
    engine.step(Action.WAIT, Action.FAST_MOVE)
    assert engine.blind_state(0).teams[1].pokemon[0].revealed_fast is True
    ev = engine.last_step_events()
    assert ev.fast_move_started == [False, True]
    assert ev.fast_move_landed == [False, False]

    # Finish opponent's 2-turn fast move -> fast_move_landed triggers with slot 0.
    engine.step(Action.WAIT, Action.WAIT)
    ev = engine.last_step_events()
    assert ev.fast_move_started == [False, False]
    assert ev.fast_move_landed == [False, True]
    assert ev.fast_move_slot == [-1, 0]

    # Opponent switches to bench slot 1 -> revealed is True, but revealed_fast is still False.
    engine.step(Action.WAIT, Action.SWITCH_1)
    ev = engine.last_step_events()
    assert ev.switched == [False, True]
    bs0 = engine.blind_state(0)
    assert bs0.teams[1].pokemon[1].revealed is True
    assert bs0.teams[1].pokemon[1].revealed_fast is False


def test_step_events_charged_moves_shield_and_cmp() -> None:
    chart = _make_neutral_chart()
    cm_bait = _make_cm(power=40, energy_cost=35)
    cm_nuke = _make_cm(power=90, energy_cost=50)

    # 1. With shields: ShieldDecision must NOT emit a resolved charged move before shielding.
    engine = BattleEngine(chart)
    mon0 = _make_mon(
        attack=140.0, fast_energy=25, fast_turns=1, max_hp=300, charged=[cm_bait, cm_nuke]
    )
    mon1 = _make_mon(
        attack=120.0, fast_energy=25, fast_turns=1, max_hp=300, charged=[cm_bait, cm_nuke]
    )
    engine.reset([mon0], [mon1], seed=11)

    for _ in range(2):
        engine.step(Action.FAST_MOVE, Action.FAST_MOVE)  # 50 energy each

    # Player 0 throws CM 1 (nuke) while Player 1 sneaks a fast move -> enters ShieldDecision.
    engine.step(Action.CHARGED_MOVE_1, Action.FAST_MOVE)
    assert engine.state().phase == Phase.SHIELD_DECISION
    ev = engine.last_step_events()
    assert ev.num_charged_moves == 0
    assert ev.fast_move_started == [False, True]
    assert engine.blind_state(1).cm_move_idx == -1

    # Player 1 shields -> resolved CM event recorded + sneaked fast move landed.
    engine.step(Action.WAIT, Action.SHIELD)
    ev = engine.last_step_events()
    assert ev.num_charged_moves == 1
    assert ev.charged_moves[0].attacker == 0
    assert ev.charged_moves[0].attacker_slot == 0
    assert ev.charged_moves[0].move_idx == 1
    assert ev.charged_moves[0].shielded is True
    assert ev.fast_move_landed == [False, True]
    assert ev.fast_move_slot == [-1, 0]

    # 2. Unshielded CMP tie: both charged moves resolve in one step and both are recorded.
    cfg = BattleConfig()
    cfg.initial_shields = 0
    cmp_engine = BattleEngine(chart, cfg)
    cmp_engine.reset([mon0], [mon1], seed=12)
    for _ in range(2):
        cmp_engine.step(Action.FAST_MOVE, Action.FAST_MOVE)  # 50 energy each

    cmp_engine.step(Action.CHARGED_MOVE_0, Action.CHARGED_MOVE_1)
    ev = cmp_engine.last_step_events()
    assert ev.num_charged_moves == 2
    assert ev.charged_moves[0].attacker == 0  # higher Attack wins CMP
    assert ev.charged_moves[0].move_idx == 0
    assert ev.charged_moves[0].shielded is False
    assert ev.charged_moves[1].attacker == 1
    assert ev.charged_moves[1].move_idx == 1
    assert ev.charged_moves[1].shielded is False
