"""Unit and headless Textual Pilot tests for the pogolab TUI."""

from __future__ import annotations

import asyncio
import random

import pytest
from rich.text import Text
from textual.containers import Vertical
from textual.widgets import DataTable, Input, OptionList, Select, Static
from textual_image.widget import Image as TerminalImage

from pogolab import IVs, Pokemon, load_game_data
from pogolab.battle import BOT_SPECS, Action, GreedyBot, Phase, Winner, get_bot_spec
from pogolab.data.classes import ChargedMove, Type
from pogolab.tui import PogoLabApp
from pogolab.tui.app import HomeScreen, RankScreen
from pogolab.tui.battle_edit_screen import BattleEditScreen
from pogolab.tui.battle_replay import (
    GREAT_LEAGUE_META_IDS,
    PLAYBACK_SPEEDS,
    BattleSetupConfig,
    PokemonSlotConfig,
    darken_hex,
    generate_random_gl_teams,
    record_battle,
    record_battle_from_setup,
    render_charged_energy_bar,
    render_hp_bar,
    render_precise_bar,
    validate_battle_setup,
    validate_slot_config,
)
from pogolab.tui.battle_screen import BattleScreen, FastMoveMeter
from pogolab.tui.helpers import (
    LEAGUES,
    TYPE_COLORS,
    parse_lookup,
    rank_color,
    search_moves,
    search_species,
)
from pogolab.tui.sprites import load_sprites, sprite_to_pil


def test_search_species_prefix_only():
    game_data = load_game_data()

    matches = search_species("azum", game_data.species)
    assert matches
    assert matches[0].id == "azumarill"

    exact = search_species("abra", game_data.species)
    assert exact[0].id == "abra"

    # Substring-only queries should not match when autocomplete is prefix-only
    marill_matches = search_species("marill", game_data.species)
    assert marill_matches
    assert all(sp.name.lower().startswith("marill") for sp in marill_matches)
    assert search_species("zumar", game_data.species) == []
    assert search_species("   ", game_data.species) == []


def test_parse_lookup_ivs_and_rank():
    assert parse_lookup("") is None
    assert parse_lookup("0/15/15") == IVs(0, 15, 15)
    assert parse_lookup("1") == 1
    assert parse_lookup("123") == 123

    for invalid in ("0 15 15", "0,15,15", "0-15-15", "#1", "#0", "0", "16/15/15", "not-valid"):
        with pytest.raises(ValueError):
            parse_lookup(invalid)


def test_rank_color_scaling():
    assert rank_color(1, 4096) == "#22C55E"
    assert rank_color(109, 217) == "#EAB308"
    assert rank_color(216, 216) == "#EF4444"
    assert rank_color(1, 1) == "#22C55E"


def test_home_screen_and_league_cycling():
    game_data = load_game_data()

    async def run() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()

            assert app.ENABLE_COMMAND_PALETTE is False
            assert isinstance(app.screen, HomeScreen)
            assert app.screen.selected_index == 0

            # Up/Down arrows navigate menu; Enter on index 1 opens BattleEditScreen
            await pilot.press("down")
            await pilot.pause()
            assert app.screen.selected_index == 1
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, BattleEditScreen)

            # Esc returns to HomeScreen; pressing 2 also opens BattleEditScreen
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)
            await pilot.press("2")
            await pilot.pause()
            assert isinstance(app.screen, BattleEditScreen)
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

            # Up returns to Rank Checker (index 0)
            await pilot.press("up")
            await pilot.pause()
            assert app.screen.selected_index == 0

            # Pressing Enter (or 1) opens RankScreen
            await pilot.press("enter")
            await pilot.pause()
            assert isinstance(app.screen, RankScreen)

            rank_screen = app.screen
            assert rank_screen.league_index == 0
            assert rank_screen.selected_species_id == ""
            assert rank_screen.query_one("#species-input", Input).value == ""
            assert [league.label for league in LEAGUES] == [
                "Great League (1500 CP Limit)",
                "Ultra League (2500 CP Limit)",
                "Master League (No CP Limit)",
            ]
            table = rank_screen.query_one("#rank-table", DataTable)
            assert table.row_count == 0

            # Shift+Tab cycles Great -> Ultra -> Master -> Great
            await pilot.press("shift+tab")
            await pilot.pause()
            assert rank_screen.league_index == 1
            assert LEAGUES[rank_screen.league_index].cp_cap == 2500

            await pilot.press("shift+tab")
            await pilot.pause()
            assert rank_screen.league_index == 2
            assert LEAGUES[rank_screen.league_index].cp_cap is None

            await pilot.press("shift+tab")
            await pilot.pause()
            assert rank_screen.league_index == 0
            assert LEAGUES[rank_screen.league_index].cp_cap == 1500

            # Esc returns to HomeScreen when suggestions are closed
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run())


def test_tui_inline_preview_tab_autocomplete_and_lookup():
    game_data = load_game_data()

    async def run() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("1")
            await pilot.pause()

            rank_screen = app.screen
            assert isinstance(rank_screen, RankScreen)

            species_input = rank_screen.query_one("#species-input", Input)
            lookup_input = rank_screen.query_one("#lookup-input", Input)
            summary_card = rank_screen.query_one("#summary-card")
            table = rank_screen.query_one("#rank-table", DataTable)
            suggestions = rank_screen.query_one("#species-suggestions", OptionList)

            # Capture layout regions before suggestions open
            lookup_region_before = lookup_input.region
            summary_region_before = summary_card.region
            table_region_before = table.region

            # Typing a prefix shows inline suggestion preview and floating dropdown
            species_input.focus()
            species_input.value = "dragonit"
            await pilot.pause()
            assert suggestions.has_class("-visible")
            assert species_input._suggestion.lower() == "dragonite"

            # Suggestions show Pokémon names only (no types in parentheses)
            option_labels = [
                str(suggestions.get_option_at_index(i).prompt)
                for i in range(suggestions.option_count)
            ]
            assert option_labels == ["Dragonite", "Dragonite (Mega)"]

            # Dropdown overlays existing UI without resizing or shifting elements
            assert lookup_input.region == lookup_region_before
            assert summary_card.region == summary_region_before
            assert table.region == table_region_before
            assert suggestions.region.x == species_input.region.x
            assert suggestions.region.y == species_input.region.bottom
            assert suggestions.region.width == species_input.region.width

            # Pressing Tab completes the top prefix match in-place and populates table + sprite
            await pilot.press("tab")
            await pilot.pause()
            assert rank_screen.selected_species_id == "dragonite"
            assert species_input.value == "Dragonite"
            assert not suggestions.has_class("-visible")
            assert table.row_count == 100
            sprite_view = rank_screen.query_one("#summary-sprite", TerminalImage)
            assert sprite_view.has_class("-visible")
            assert sprite_view.image is not None

            # Lookup specific IV spread and toggle Best Buddy / IV floor
            lookup_input.value = "0/15/15"
            await pilot.pause()

            assert rank_screen.best_buddy is False
            await pilot.press("ctrl+b")
            await pilot.pause()
            assert rank_screen.best_buddy is True

            assert rank_screen.iv_floor_index == 0
            await pilot.press("ctrl+f")
            await pilot.pause()
            assert rank_screen.iv_floor_index == 1

            # Clearing the Pokémon input resets selection, empties rank table, and hides sprite
            species_input.value = ""
            await pilot.pause()
            assert rank_screen.selected_species_id == ""
            assert table.row_count == 0
            assert not sprite_view.has_class("-visible")

    asyncio.run(run())


def test_sprites_load_and_render():
    game_data = load_game_data()
    sprites = load_sprites()
    assert len(sprites) == len(game_data.species)

    azumarill = sprites["azumarill"]
    pil_img = sprite_to_pil(azumarill, scale=2)
    base_side = max(azumarill.width, azumarill.height)
    expected_side = (base_side + 2 * max(4, round(base_side * 0.09))) * 2
    assert pil_img.mode == "RGBA"
    assert pil_img.size == (expected_side, expected_side)

    unpadded = sprite_to_pil(azumarill, scale=1, square_pad=False)
    assert unpadded.size == (azumarill.width, azumarill.height)


def test_battle_replay_generation_and_modulo_energy_bar():
    game_data = load_game_data()
    sprites = load_sprites()

    assert len(GREAT_LEAGUE_META_IDS) == 20
    for species_id in GREAT_LEAGUE_META_IDS:
        assert species_id in game_data.species
        assert species_id in sprites

    team0, team1 = generate_random_gl_teams(game_data, rng=random.Random(42))
    assert len(team0) == 3
    assert len(team1) == 3
    assert len({mon.species.id for mon in (*team0, *team1)}) == 6
    for mon in (*team0, *team1):
        assert mon.cp <= 1500
        assert mon.fast_move is not None
        assert len(mon.charged_moves) == 2

    replay = record_battle(game_data, team0, team1, GreedyBot(), GreedyBot(), seed=99)
    assert len(replay.snapshots) > 5
    # Turns are non-decreasing, increment by at most 1, and only repeat on CM sub-frames
    for prev, curr in zip(replay.snapshots, replay.snapshots[1:]):
        assert curr.turn in (prev.turn, prev.turn + 1)
        if curr.turn == prev.turn:
            assert prev.is_charged_move and curr.is_charged_move
    assert replay.total_turns == replay.snapshots[-1].turn
    assert replay.winner in (Winner.PLAYER_0, Winner.PLAYER_1, Winner.TIE)
    assert replay.snapshots[-1].winner == replay.winner

    # Modulo energy bar shading across 1st, 2nd, and 3rd cycles for a 35-energy move
    cheap_move = ChargedMove(
        id="hydro_cannon",
        name="Hydro Cannon",
        type=Type.WATER,
        power=80,
        energy_cost=35,
    )
    base = TYPE_COLORS[Type.WATER]
    cycle2 = darken_hex(base, 0.72)
    cycle3 = darken_hex(base, 0.48)

    bar_cycle1 = render_charged_energy_bar(cheap_move, 20)
    assert base in bar_cycle1
    assert "×" not in bar_cycle1

    bar_cycle2 = render_charged_energy_bar(cheap_move, 50)
    assert cycle2 in bar_cycle2
    assert "1×" in bar_cycle2

    bar_cycle3 = render_charged_energy_bar(cheap_move, 100)
    assert cycle3 in bar_cycle3
    assert "2×" in bar_cycle3

    # Eighth-block sub-cell precision emits partial block glyphs for fractional fills
    half_cell = render_precise_bar(0.5 / 10, width=10, fg_color="#22C55E", bg_color="#2A2E37")
    assert "▌" in half_cell
    quarter_cell = render_precise_bar(0.25 / 10, width=10, fg_color="#22C55E", bg_color="#2A2E37")
    assert "▎" in quarter_cell

    # Fixed-width HP bar readout never changes visual width from 3 digits down to 1 digit
    widths = {len(Text.from_markup(render_hp_bar(hp, 150)).plain) for hp in (150, 99, 9, 0)}
    assert len(widths) == 1

    # All intra-turn sub-phases are folded so every snapshot is 1:1 with Turn
    assert all(snap.phase in (Phase.TURN, Phase.FINISHED) for snap in replay.snapshots)
    assert any(snap.is_charged_move for snap in replay.snapshots)


def test_fast_move_loading_progress_aligns_with_damage():
    game_data = load_game_data()
    # Azumarill with Bubble (3-turn fast move) vs Altaria with Dragon Breath (1-turn fast move)
    azu_sp = game_data.species["azumarill"]
    alt_sp = game_data.species["altaria"]
    bubble = next(mv for mv in azu_sp.fast_moves if mv.turns == 3)
    dbreath = next(mv for mv in alt_sp.fast_moves if mv.turns == 1)

    team0 = (
        Pokemon(azu_sp, cp_cap=1500, fast_move=bubble, charged_moves=azu_sp.charged_moves[:2]),
    )
    team1 = (
        Pokemon(alt_sp, cp_cap=1500, fast_move=dbreath, charged_moves=alt_sp.charged_moves[:2]),
    )
    replay = record_battle(game_data, team0, team1, GreedyBot(), GreedyBot(), seed=7)

    # Step 0: idle
    assert replay.snapshots[0].fast_move_progress[0].elapsed == 0
    assert replay.snapshots[0].fast_move_progress[0].landed is False

    # Step 1: 3-turn Bubble is at 1/3 (charging, no damage yet); 1-turn Dragon Breath is 1/1 landed
    p0_t1 = replay.snapshots[1].fast_move_progress[0]
    p1_t1 = replay.snapshots[1].fast_move_progress[1]
    assert (p0_t1.elapsed, p0_t1.total, p0_t1.landed) == (1, 3, False)
    assert (p1_t1.elapsed, p1_t1.total, p1_t1.landed) == (1, 1, True)
    assert replay.snapshots[1].teams[1].active.hp == replay.snapshots[0].teams[1].active.hp

    # Step 2: Bubble is at 2/3 (still charging)
    p0_t2 = replay.snapshots[2].fast_move_progress[0]
    assert (p0_t2.elapsed, p0_t2.total, p0_t2.landed) == (2, 3, False)
    assert replay.snapshots[2].teams[1].active.hp == replay.snapshots[0].teams[1].active.hp

    # Step 3: Bubble reaches 3/3 (landed!) and damage + energy apply on this exact turn
    p0_t3 = replay.snapshots[3].fast_move_progress[0]
    assert (p0_t3.elapsed, p0_t3.total, p0_t3.landed) == (3, 3, True)
    assert replay.snapshots[3].teams[1].active.hp < replay.snapshots[0].teams[1].active.hp
    assert replay.snapshots[3].teams[0].active.energy == bubble.energy_gain

    # Charged-move damage is logged on the single CHARGED MOVE turn frame
    all_logs = [entry for snap in replay.snapshots for entry in snap.log_entries]
    assert any("took " in entry and "damage" in entry for entry in all_logs)

    # Each CM sub-frame advances time by 8.0s and keeps the same turn within a CM sequence.
    assert all(snap.phase in (Phase.TURN, Phase.FINISHED) for snap in replay.snapshots)
    cm_indices = [idx for idx, snap in enumerate(replay.snapshots) if snap.is_charged_move]
    assert cm_indices
    first_cm_idx = cm_indices[0]
    cm_prev = replay.snapshots[first_cm_idx - 1]
    cm_snap = replay.snapshots[first_cm_idx]
    assert cm_snap.turn == cm_prev.turn + 1
    assert cm_snap.time - cm_prev.time == pytest.approx(8.0)
    # Find the first non-CM turn after this CM sequence
    after_idx = first_cm_idx + 1
    while after_idx < len(replay.snapshots) and replay.snapshots[after_idx].turn == cm_snap.turn:
        after_idx += 1
    if after_idx < len(replay.snapshots) and replay.snapshots[after_idx].phase == Phase.TURN:
        following = replay.snapshots[after_idx]
        assert following.turn == cm_snap.turn + 1
        assert any(p.elapsed >= 1 for p in following.fast_move_progress)


def test_battle_screen_controls_layout_and_scrubbing():
    game_data = load_game_data()

    async def run() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.pause()
            assert isinstance(app.screen, BattleEditScreen)

            # Randomize teams and start battle
            await pilot.press("ctrl+r")
            await pilot.pause()
            await pilot.press("ctrl+enter")
            await pilot.pause()

            screen = app.screen
            assert isinstance(screen, BattleScreen)
            assert screen.turn == 0
            assert screen.is_playing is False
            assert screen.playback_speed == 1.0
            assert screen.show_log is False

            # Mirrored layout: P0 moves left of P0 side; P1 moves right of P1 side
            p0_moves = screen.query_one("#p0-moves")
            p0_side = screen.query_one("#p0-side")
            p1_side = screen.query_one("#p1-side")
            p1_moves = screen.query_one("#p1-moves")
            assert p0_moves.region.x < p0_side.region.x
            assert p0_side.region.x < p1_side.region.x
            assert p1_side.region.x < p1_moves.region.x

            # Active and bench sprites render as square-padded PIL images
            for sprite_id in (
                "#p0-active-sprite",
                "#p1-active-sprite",
                "#p0-bench-sprite-0",
                "#p0-bench-sprite-1",
                "#p1-bench-sprite-0",
                "#p1-bench-sprite-1",
            ):
                img_widget = screen.query_one(sprite_id, TerminalImage)
                assert img_widget.image is not None
                assert img_widget.image.width == img_widget.image.height

            # Bench order: pokemon 1 | pokemon 2 | switch timer
            p0_b0 = screen.query_one("#p0-bench-0")
            p0_b1 = screen.query_one("#p0-bench-1")
            p0_sw = screen.query_one("#p0-switch-timer")
            assert p0_b0.region.x < p0_b1.region.x < p0_sw.region.x

            # Step forward/backward across turns with Right / Left arrows
            await pilot.press("right")
            await pilot.pause()
            assert screen.turn == 1
            # Turn 1 in Greedy vs Greedy starts fast moves on both sides
            assert screen.query_one("#p0-fast-move", FastMoveMeter).has_class("-active-move")
            assert screen.query_one("#p1-fast-move", FastMoveMeter).has_class("-active-move")

            await pilot.press("left")
            await pilot.pause()
            assert screen.turn == 0
            assert not screen.query_one("#p0-fast-move", FastMoveMeter).has_class("-active-move")

            # Speed controls Up / Down across PLAYBACK_SPEEDS
            await pilot.press("up")
            await pilot.pause()
            assert screen.playback_speed == 2.0
            await pilot.press("up")
            await pilot.pause()
            assert screen.playback_speed == 4.0
            await pilot.press("up")  # clamped at max
            await pilot.pause()
            assert screen.playback_speed == PLAYBACK_SPEEDS[-1]
            for _ in range(len(PLAYBACK_SPEEDS)):
                await pilot.press("down")
            await pilot.pause()
            assert screen.playback_speed == PLAYBACK_SPEEDS[0]

            # Play / Pause toggle with p
            await pilot.press("p")
            await pilot.pause()
            assert screen.is_playing is True
            await pilot.press("p")
            await pilot.pause()
            assert screen.is_playing is False

            # Tab toggles the battle turn log panel
            log_panel = screen.query_one("#battle-log-panel", Vertical)
            assert not log_panel.has_class("-visible")
            await pilot.press("tab")
            await pilot.pause()
            assert screen.show_log is True
            assert log_panel.has_class("-visible")
            await pilot.press("tab")
            await pilot.pause()
            assert screen.show_log is False
            assert not log_panel.has_class("-visible")

            # Pressing ctrl+n restarts battle with the SAME teams/bots and a fresh seed
            await pilot.press("right")
            await pilot.pause()
            assert screen.turn == 1
            first_seed = screen.replay.seed
            first_teams = (
                tuple(m.species.id for m in screen.replay.teams[0]),
                tuple(m.species.id for m in screen.replay.teams[1]),
            )
            await pilot.press("ctrl+n")
            await pilot.pause()
            assert screen.turn == 0
            assert screen.replay.seed != first_seed
            assert (
                tuple(m.species.id for m in screen.replay.teams[0]),
                tuple(m.species.id for m in screen.replay.teams[1]),
            ) == first_teams

            # Esc returns directly to HomeScreen
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run())


def test_search_moves_and_bot_registry():
    game_data = load_game_data()
    azu = game_data.species["azumarill"]

    # Prefix matching on moves
    matches = search_moves("bub", azu.fast_moves)
    assert matches
    assert matches[0].name == "Bubble"

    # Empty query returns all legal moves sorted alphabetically
    all_cm = search_moves("", azu.charged_moves, limit=20)
    assert len(all_cm) == len(azu.charged_moves)
    assert [m.name for m in all_cm] == sorted(m.name for m in azu.charged_moves)

    # Bot registry
    keys = [spec.key for spec in BOT_SPECS]
    assert "greedy" in keys
    assert "random" in keys
    assert get_bot_spec("greedy").name == "Greedy"
    assert get_bot_spec("random").name == "Random"
    with pytest.raises(ValueError):
        get_bot_spec("nonexistent")

    # Setup validation rejects empty config and accepts valid 3v3
    empty = BattleSetupConfig.empty()
    assert validate_battle_setup(game_data, empty) is not None

    alt = game_data.species["altaria"]
    ska = game_data.species["skarmory"]
    slot_a = PokemonSlotConfig(
        azu.id, azu.fast_moves[0].id, tuple(m.id for m in azu.charged_moves[:2])
    )
    slot_b = PokemonSlotConfig(
        alt.id, alt.fast_moves[0].id, tuple(m.id for m in alt.charged_moves[:2])
    )
    slot_c = PokemonSlotConfig(
        ska.id, ska.fast_moves[0].id, tuple(m.id for m in ska.charged_moves[:2])
    )
    valid = BattleSetupConfig(
        teams=((slot_a, slot_b, slot_c), (slot_c, slot_b, slot_a)),
        bot_keys=("greedy", "random"),
    )
    assert validate_battle_setup(game_data, valid) is None
    replay = record_battle_from_setup(game_data, valid, seed=123)
    assert replay.bot_keys == ("greedy", "random")
    assert replay.bot_names == ("Greedy", "Random")


def test_battle_edit_screen_flow_autocomplete_and_edit_mode():
    game_data = load_game_data()

    async def run() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.pause()

            edit = app.screen
            assert isinstance(edit, BattleEditScreen)

            # Empty template cannot start; Ctrl+Enter shows validation hint and stays
            await pilot.press("ctrl+enter")
            await pilot.pause()
            assert isinstance(app.screen, BattleEditScreen)
            validation = str(edit.query_one("#edit-validation", Static).render())
            assert "Pokémon required" in validation

            # Change P2 bot to Random before randomizing teams
            p2_bot_select = edit.query_one("#edit-bot-1", Select)
            p2_bot_select.value = "random"
            await pilot.pause()

            # Ctrl+R randomizes all 6 Pokémon while preserving selected bots
            await pilot.press("ctrl+r")
            await pilot.pause()
            cfg = edit.build_config()
            assert cfg.bot_keys == ("greedy", "random")
            assert all(not slot.is_empty for team in cfg.teams for slot in team)

            # Manually edit P1 Lead using species & move autocomplete
            edit.select_slot(0, 0)
            await pilot.pause()
            species_input = edit.query_one("#edit-species-input", Input)
            species_input.value = "azum"
            await pilot.pause()
            await pilot.press("tab")
            await pilot.pause()
            assert edit.current_slot_config.species_id == "azumarill"
            assert species_input.value == "Azumarill"

            fast_input = edit.query_one("#edit-fast-input", Input)
            fast_input.focus()
            fast_input.value = "bub"
            await pilot.pause()
            await pilot.press("tab")
            await pilot.pause()
            assert edit.current_slot_config.fast_move_id == "bubble"
            assert fast_input.value == "Bubble"

            cm0_input = edit.query_one("#edit-cm0-input", Input)
            cm0_input.focus()
            cm0_input.value = "ice b"
            await pilot.pause()
            await pilot.press("tab")
            await pilot.pause()
            assert edit.current_slot_config.charged_move_ids[0] == "ice_beam"
            assert cm0_input.value == "Ice Beam"

            # Ctrl+Enter launches BattleScreen with customized P1 Lead and Greedy vs Random
            await pilot.press("ctrl+enter")
            await pilot.pause()
            battle = app.screen
            assert isinstance(battle, BattleScreen)
            assert battle.replay.teams[0][0].species.id == "azumarill"
            assert battle.replay.teams[0][0].fast_move is not None
            assert battle.replay.teams[0][0].fast_move.id == "bubble"
            assert battle.replay.bot_names == ("Greedy", "Random")
            header_status = str(battle.query_one("#battle-status", Static).render())
            assert "Greedy vs Random" in header_status

            # Ctrl+E opens BattleEditScreen pre-filled; Esc cancels without changing battle
            original_seed = battle.replay.seed
            await pilot.press("ctrl+e")
            await pilot.pause()
            edit2 = app.screen
            assert isinstance(edit2, BattleEditScreen)
            assert edit2.mode == "edit"
            assert edit2.build_config().teams[0][0].species_id == "azumarill"
            assert edit2.build_config().bot_keys == ("greedy", "random")

            await pilot.press("escape")
            await pilot.pause()
            assert app.screen is battle
            assert battle.replay.seed == original_seed

            # Ctrl+E again, switch P2 bot back to Greedy, and apply with Ctrl+Enter
            await pilot.press("ctrl+e")
            await pilot.pause()
            edit3 = app.screen
            assert isinstance(edit3, BattleEditScreen)
            edit3.query_one("#edit-bot-1", Select).value = "greedy"
            await pilot.pause()
            await pilot.press("ctrl+enter")
            await pilot.pause()
            assert app.screen is battle
            assert battle.replay.bot_names == ("Greedy", "Greedy")
            assert battle.turn == 0

            # Esc from BattleScreen still goes straight back to HomeScreen
            await pilot.press("escape")
            await pilot.pause()
            assert isinstance(app.screen, HomeScreen)

    asyncio.run(run())


def test_charged_move_subframes_cmp_shields_zero_shields_post_switch_and_catch():
    game_data = load_game_data()
    azu_sp = game_data.species["azumarill"]
    alt_sp = game_data.species["altaria"]
    bubble = next(mv for mv in azu_sp.fast_moves if mv.id == "bubble")
    ice_beam = next(mv for mv in azu_sp.charged_moves if mv.id == "ice_beam")

    # 1. Mirror match: both Azumarills throw Ice Beam on the exact same turn (CMP tie),
    # both with shields (turns 1 & 2 of CMs) and later with 0 shields.
    azu = Pokemon(azu_sp, cp_cap=1500, fast_move=bubble, charged_moves=(ice_beam,))
    alt = Pokemon(
        alt_sp, cp_cap=1500, fast_move=alt_sp.fast_moves[0], charged_moves=alt_sp.charged_moves[:1]
    )

    replay = record_battle(
        game_data,
        (azu, azu, azu),
        (azu, azu, azu),
        GreedyBot(),
        GreedyBot(),
        seed=7,
    )

    # Group snapshots by turn to inspect multi-frame CMP turns
    by_turn: dict[int, list] = {}
    for snap in replay.snapshots:
        by_turn.setdefault(snap.turn, []).append(snap)

    cmp_turns = [frames for frames in by_turn.values() if len(frames) == 2]
    assert len(cmp_turns) >= 3  # includes shielded CMPs and 0-shield CMPs

    # First CMP turn (both players have 2 shields -> shields drop 2->1 on each sub-frame)
    first_cmp = cmp_turns[0]
    assert first_cmp[0].is_charged_move and first_cmp[1].is_charged_move
    assert first_cmp[0].turn == first_cmp[1].turn
    assert first_cmp[1].time - first_cmp[0].time == pytest.approx(8.0)
    # Exactly one player highlighted per CM sub-frame, and they are opposite players
    assert (first_cmp[0].charged_move_used[0] is None) != (
        first_cmp[0].charged_move_used[1] is None
    )
    assert (first_cmp[1].charged_move_used[0] is None) != (
        first_cmp[1].charged_move_used[1] is None
    )
    assert (first_cmp[0].charged_move_used[0] is not None) != (
        first_cmp[1].charged_move_used[0] is not None
    )

    # Verify a 0-shield CMP turn is also split into 2 distinct sub-frames (+8.0s each)
    zero_shield_cmps = [
        frames
        for frames in cmp_turns
        if frames[0].teams[0].shields == 0 and frames[0].teams[1].shields == 0
    ]
    assert zero_shield_cmps
    zs = zero_shield_cmps[0]
    assert zs[1].time - zs[0].time == pytest.approx(8.0)
    assert (zs[0].charged_move_used[0] is not None) != (zs[1].charged_move_used[0] is not None)

    # 2. Both players switch in PostChargedSwitch -> exactly ONE combined switch sub-frame
    class PostSwitchBot(GreedyBot):
        def __init__(self) -> None:
            self.switched = False

        def choose_action(self, engine, player: int) -> Action:
            if engine.state().phase == Phase.POST_CHARGED_SWITCH and not self.switched:
                actions = engine.legal_actions(player)
                if Action.SWITCH_1 in actions:
                    self.switched = True
                    return Action.SWITCH_1
            return super().choose_action(engine, player)

    sw_replay = record_battle(
        game_data,
        (azu, alt),
        (azu, alt),
        PostSwitchBot(),
        PostSwitchBot(),
        seed=7,
    )
    sw_by_turn: dict[int, list] = {}
    for snap in sw_replay.snapshots:
        sw_by_turn.setdefault(snap.turn, []).append(snap)

    # First CMP turn has 3 sub-frames: CM #1, CM #2, and 1 combined double-switch frame
    first_cm_turn = next(t for t, frames in sw_by_turn.items() if frames[0].is_charged_move)
    frames = sw_by_turn[first_cm_turn]
    assert len(frames) == 3
    assert frames[2].is_charged_move is True
    assert frames[2].charged_move_used == (None, None)
    assert frames[2].time == pytest.approx(frames[1].time)
    assert frames[2].teams[0].active_idx == 1
    assert frames[2].teams[1].active_idx == 1

    # 3. Catch / sac-swap: P1 switches on the same turn P2 throws a CM -> incoming mon is active
    # on the very first frame of the CM turn.
    class CatchBot(GreedyBot):
        def choose_action(self, engine, player: int) -> Action:
            if (
                player == 0
                and engine.state().phase == Phase.TURN
                and engine.state().teams[1].active.energy >= ice_beam.energy_cost
                and Action.SWITCH_1 in engine.legal_actions(0)
            ):
                return Action.SWITCH_1
            if player == 0 and engine.state().phase == Phase.TURN:
                return Action.WAIT
            return super().choose_action(engine, player)

    catch_replay = record_battle(
        game_data,
        (azu, alt),
        (azu, alt),
        CatchBot(),
        GreedyBot(),
        seed=7,
    )
    catch_cm = next(snap for snap in catch_replay.snapshots if snap.is_charged_move)
    assert catch_cm.teams[0].active_idx == 1  # Altaria caught the Ice Beam on frame 1 of CM turn
    assert any("switched in Altaria" in line for line in catch_cm.log_entries)

    # 4. BattleScreen Left/Right scrubbing across CM sub-frames keeps Turn flat then increments
    async def run_ui() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause()
            battle = BattleScreen(game_data, replay=sw_replay)
            app.push_screen(battle)
            await pilot.pause()

            # Jump to the frame right before the 3-frame CMP+switch turn
            first_idx = next(
                idx for idx, s in enumerate(sw_replay.snapshots) if s.turn == first_cm_turn
            )
            battle.frame_index = first_idx - 1
            await pilot.pause()
            assert battle.turn == first_cm_turn - 1

            # Step right through all 3 sub-frames: frame_index increments, turn stays flat
            for expected_offset in range(3):
                await pilot.press("right")
                await pilot.pause()
                assert battle.frame_index == first_idx + expected_offset
                assert battle.turn == first_cm_turn
                clock_text = str(battle.query_one("#battle-clock", Static).render())
                assert "CHARGED MOVE" in clock_text

            # One more Right advances to the next normal turn
            await pilot.press("right")
            await pilot.pause()
            assert battle.turn == first_cm_turn + 1

    asyncio.run(run_ui())


def test_form_change_replay_tracks_form_species_and_logs():
    game_data = load_game_data()
    morpeko = Pokemon(
        species=game_data.species["morpeko_full_belly"],
        cp_cap=1500,
        fast_move=game_data.fast_moves["thunder_shock"],
        charged_moves=(game_data.charged_moves["aura_wheel_electric"],),
    )
    azumarill = Pokemon(
        species=game_data.species["azumarill"],
        cp_cap=1500,
        fast_move=game_data.fast_moves["bubble"],
        charged_moves=(game_data.charged_moves["ice_beam"],),
    )
    replay = record_battle(
        game_data,
        (morpeko,),
        (azumarill,),
        GreedyBot(),
        GreedyBot(),
        seed=7,
    )
    seen_forms = {
        replay.form_species_id(0, 0, snap.teams[0].pokemon[0].form_idx) for snap in replay.snapshots
    }
    assert "morpeko_full_belly" in seen_forms
    assert "morpeko_hangry" in seen_forms
    all_logs = "\n".join(line for snap in replay.snapshots for line in snap.log_entries)
    assert "changed form to Morpeko (Hangry)!" in all_logs


def test_battle_only_forms_excluded_from_search_and_slot_validation():
    game_data = load_game_data()

    for query, base_id, battle_only_id in (
        ("morpeko", "morpeko_full_belly", "morpeko_hangry"),
        ("aegislash", "aegislash_shield", "aegislash_blade"),
        ("cramorant", "cramorant", "cramorant_gulping"),
        ("mimikyu", "mimikyu", "mimikyu_busted"),
        ("minior", "minior_core", "minior_meteor"),
    ):
        ids = {sp.id for sp in search_species(query, game_data.species, limit=20)}
        assert base_id in ids
        assert battle_only_id not in ids

    err = validate_slot_config(
        game_data,
        PokemonSlotConfig(
            species_id="morpeko_hangry",
            fast_move_id="thunder_shock",
            charged_move_ids=("aura_wheel_dark",),
        ),
    )
    assert err is not None
    assert "battle-only form" in err


def test_tui_shadow_mega_level_and_third_charged_move():
    game_data = load_game_data()

    async def run() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.pause()

            edit = app.screen
            assert isinstance(edit, BattleEditScreen)

            # Randomize all 6 slots first so teams are valid
            await pilot.press("ctrl+r")
            await pilot.pause()

            shadow_label = edit.query_one("#edit-shadow-label", Static)
            shadow_box = edit.query_one("#edit-shadow-box", Static)
            mega_select = edit.query_one("#edit-mega-level-select", Select)
            mega_move_label = edit.query_one("#edit-mega-move-label", Static)
            species_input = edit.query_one("#edit-species-input", Input)

            # 1. Select Shadow-eligible Swampert on P1 Slot 2
            edit.select_slot(0, 1)
            await pilot.pause()
            species_input.value = "Swampert"
            await pilot.pause()
            assert edit.current_slot_config.species_id == "swampert"
            assert shadow_label.has_class("-visible")
            assert shadow_box.has_class("-visible")
            assert str(shadow_box.render()) == "[ ]"
            assert not mega_select.has_class("-visible")
            assert not mega_move_label.has_class("-visible")

            edit_sprite = edit.query_one("#edit-slot-sprite", TerminalImage)
            normal_size = edit_sprite.image.size if edit_sprite.image is not None else None
            normal_bytes = edit_sprite.image.tobytes() if edit_sprite.image is not None else None
            await pilot.click("#edit-shadow-box")
            await pilot.pause()
            assert edit.current_slot_config.is_shadow is True
            assert str(shadow_box.render()) == "[✓]"
            assert edit_sprite.image is not None
            assert edit_sprite.image.size == normal_size
            assert edit_sprite.image.tobytes() != normal_bytes

            # 2. Standard Level-3 Mega (Venusaur) -> no Shadow, no Mega Level dropdown
            edit.select_slot(0, 0)
            await pilot.pause()
            species_input.value = "Venusaur (Mega)"
            await pilot.pause()
            assert edit.current_slot_config.species_id == "venusaur_mega"
            assert not shadow_box.has_class("-visible")
            assert not mega_select.has_class("-visible")
            assert not mega_move_label.has_class("-visible")

            # 3. Super Mega Beedrill (Mega) on P1 Lead -> Mega Level selector + fixed 3rd move
            species_input.value = "Beedrill (Mega)"
            await pilot.pause()
            assert edit.current_slot_config.species_id == "beedrill_mega"
            assert edit.current_slot_config.mega_level == 4
            assert "fell_stinger_plus" in edit.current_slot_config.charged_move_ids
            assert len(edit.current_slot_config.charged_move_ids) == 3
            assert not shadow_box.has_class("-visible")
            assert mega_select.has_class("-visible")
            assert mega_select.value == 4
            assert mega_move_label.has_class("-visible")
            assert "Charged Move 3: Fell Stinger+  Damage Multiplier:" in str(
                mega_move_label.render()
            )
            lead_card = str(edit.query_one("#slot-card-0-0", Static).render())
            assert "/ Fell Stinger+" in lead_card
            assert "Lv." not in lead_card

            # Change Mega Level to 2 and back to 4
            mega_select.value = 2
            await pilot.pause()
            assert edit.current_slot_config.mega_level == 2
            assert "fell_stinger_plus" in edit.current_slot_config.charged_move_ids

            mega_select.value = 4
            await pilot.pause()
            assert edit.current_slot_config.mega_level == 4

            # 3. Start Battle -> BattleScreen renders 3rd charged move box for Beedrill (Mega)
            await pilot.press("ctrl+enter")
            await pilot.pause()
            battle = app.screen
            assert isinstance(battle, BattleScreen)
            assert battle.replay.teams[0][0].mega_level == 4
            assert len(battle.replay.teams[0][0].charged_moves) == 3
            assert battle.replay.teams[0][1].is_shadow is True
            cm2_box = battle.query_one("#p0-cm-2", Static)
            assert cm2_box.has_class("-visible")
            assert "Fell Stinger+" in str(cm2_box.render())

    asyncio.run(run())

    # Super Mega still requires at least 1 normal charged move (mega '+' move alone is invalid)
    mega_only_plus = PokemonSlotConfig(
        "beedrill_mega", "poison_jab", ("fell_stinger_plus",), mega_level=4
    )
    err = validate_slot_config(game_data, mega_only_plus)
    assert err is not None
    assert "at least 1 charged move" in err

    # Team validation rejects 2 Megas on the same team
    mega1 = PokemonSlotConfig("beedrill_mega", "poison_jab", ("drill_run",), mega_level=4)
    mega2 = PokemonSlotConfig("venusaur_mega", "vine_whip", ("frenzy_plant",), mega_level=3)
    normal = PokemonSlotConfig("azumarill", "bubble", ("ice_beam",))
    err = validate_battle_setup(
        game_data,
        BattleSetupConfig(teams=((mega1, mega2, normal), (normal, normal, normal))),
    )
    assert err is not None
    assert "at most 1 Mega" in err


def test_shadow_sprite_renders_purple_haze_and_clears_when_fainted():
    from pogolab.tui.sprites import load_sprites, sprite_to_pil

    sprites = load_sprites()
    swampert = sprites["swampert"]
    normal = sprite_to_pil(swampert, shadow=False, scale=2, square_pad=True)
    shadow = sprite_to_pil(swampert, shadow=True, scale=2, square_pad=True)
    fainted_shadow = sprite_to_pil(swampert, shadow=True, fainted=True, scale=2, square_pad=True)

    # Normal, Shadow, and Fainted share identical square dimensions (no size jump)
    assert shadow.width == shadow.height
    assert shadow.size == normal.size
    assert shadow.tobytes() != normal.tobytes()
    # Corners stay transparent while mid-aura ring has translucent purple (B > R > G)
    assert shadow.getpixel((0, 0))[3] == 0
    mid_ring_pixels = [
        shadow.getpixel((x, y))
        for x in range(shadow.width)
        for y in range(shadow.height)
        if 10 < shadow.getpixel((x, y))[3] < 240
    ]
    assert mid_ring_pixels
    assert any(b > r > g for r, g, b, _ in mid_ring_pixels)
    # Fainted shadow drops the aura so fainted state remains unmistakable
    assert fainted_shadow.size == normal.size
    assert (
        fainted_shadow.tobytes()
        == sprite_to_pil(swampert, shadow=False, fainted=True, scale=2, square_pad=True).tobytes()
    )


def test_edit_header_alignment_and_stable_footer_order():
    from pogolab.tui.footer import FooterItem

    game_data = load_game_data()

    async def run() -> None:
        app = PogoLabApp(game_data=game_data)
        async with app.run_test(size=(140, 42)) as pilot:
            await pilot.pause()
            await pilot.press("2")
            await pilot.pause()

            edit = app.screen
            assert isinstance(edit, BattleEditScreen)

            # Header has 3 rows of content + 1 border-bottom row; button fits unclipped
            # and title/validation/button all span the full 3-row content height centered on y == 1.
            header = edit.query_one("#edit-header")
            title = edit.query_one("#edit-title")
            validation = edit.query_one("#edit-validation")
            start_btn = edit.query_one("#start-battle-btn")
            assert header.region.height == 4
            assert header.content_region.height == 3
            assert start_btn.region.bottom <= header.content_region.bottom
            assert title.region.height == 3
            assert validation.region.height == 3
            assert start_btn.content_region.y == 1

            # Footer key order stays identical whether Mega Level dropdown is closed or open
            expected_keys = ["ctrl+r", "ctrl+enter", "escape", "ctrl+c"]
            initial_keys = [item.key for item in edit.query(FooterItem)]
            assert initial_keys == expected_keys

            edit._apply_species(game_data.species["beedrill_mega"])
            await pilot.pause()

            mega_select = edit.query_one("#edit-mega-level-select", Select)
            mega_select.focus()
            await pilot.pause()
            assert [item.key for item in edit.query(FooterItem)] == expected_keys

            mega_select.expanded = True
            await pilot.pause()
            assert [item.key for item in edit.query(FooterItem)] == expected_keys

            # Esc closes the open dropdown instead of leaving BattleEditScreen
            await pilot.press("escape")
            await pilot.pause()
            assert app.screen is edit
            assert mega_select.expanded is False

    asyncio.run(run())
