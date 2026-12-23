"""Tests for static Pokémon GO data files, models, and loaders."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pogolab import Pokemon
from pogolab.data import (
    DamageMethod,
    FormChangeTrigger,
    IVs,
    Type,
    load_game_data,
    load_species,
)


def test_load_game_data_end_to_end():
    game_data = load_game_data()

    assert len(game_data.type_chart.multipliers) == 18
    assert "charging_air_slash" in game_data.fast_moves
    assert "charging_psycho_cut" in game_data.fast_moves
    for alt_id in (
        "aegislash_blade",
        "cramorant_gorging",
        "cramorant_gulping",
        "mimikyu_busted",
        "minior_meteor",
        "morpeko_hangry",
    ):
        assert alt_id in game_data.species
        assert game_data.species[alt_id].battle_only_form is True
        with pytest.raises(ValueError, match="battle-only form"):
            Pokemon(species=game_data.species[alt_id])
    for base_id in (
        "aegislash_shield",
        "cramorant",
        "mimikyu",
        "minior_core",
        "morpeko_full_belly",
    ):
        assert game_data.species[base_id].battle_only_form is False
    assert (
        game_data.fast_moves["charging_psycho_cut"]
        in game_data.species["aegislash_shield"].fast_moves
    )


def test_form_change_data_and_special_moves():
    game_data = load_game_data()

    # Cramorant Gulp Missile moves
    arrokuda = game_data.charged_moves["gulp_missile_arrokuda"]
    assert arrokuda.damage_method == DamageMethod.PERCENT_MAX_HP
    assert arrokuda.power == 15
    assert arrokuda.energy_cost == 0
    assert arrokuda.buff is not None
    assert arrokuda.buff.opponent_defense == -1

    pikachu = game_data.charged_moves["gulp_missile_pikachu"]
    assert pikachu.damage_method == DamageMethod.PERCENT_MAX_HP
    assert pikachu.buff is not None
    assert pikachu.buff.opponent_attack == -2

    # Morpeko toggle
    morpeko_fb = game_data.species["morpeko_full_belly"]
    assert morpeko_fb.form_change is not None
    assert morpeko_fb.form_change.trigger == FormChangeTrigger.AFTER_CHARGED_MOVE
    assert morpeko_fb.form_change.target_form_id == "morpeko_hangry"
    assert morpeko_fb.form_change.switch_reset_form_id == "morpeko_full_belly"

    # Aegislash Shield <-> Blade
    aegi_shield = game_data.species["aegislash_shield"]
    assert aegi_shield.form_change is not None
    assert aegi_shield.form_change.trigger == FormChangeTrigger.BEFORE_CHARGED_MOVE
    assert aegi_shield.form_change.target_form_id == "aegislash_blade"
    assert aegi_shield.form_change.switch_reset_form_id == "aegislash_shield"
    aegi_blade = game_data.species["aegislash_blade"]
    assert aegi_blade.form_change is not None
    assert aegi_blade.form_change.trigger == FormChangeTrigger.ON_SHIELD
    assert aegi_blade.form_change.target_form_id == "aegislash_shield"

    # Mimikyu Disguise -> Busted
    mimikyu = game_data.species["mimikyu"]
    assert mimikyu.form_change is not None
    assert mimikyu.form_change.trigger == FormChangeTrigger.ON_UNSHIELDED_CHARGED_HIT
    assert mimikyu.form_change.blocks_unshielded_cm is True
    assert mimikyu.form_change.target_form_id == "mimikyu_busted"
    assert mimikyu.form_change.switch_reset_form_id is None
    busted = game_data.species["mimikyu_busted"]
    assert busted.form_change is None
    assert busted.on_enter_stat_stages == (0, -1)

    # Cramorant Base -> Gulping/Gorging -> Base
    cram = game_data.species["cramorant"]
    assert cram.form_change is not None
    assert cram.form_change.trigger == FormChangeTrigger.AFTER_CHARGED_MOVE
    assert cram.form_change.move_ids == ("dive", "surf")
    assert cram.form_change.high_hp_form_id == "cramorant_gulping"
    assert cram.form_change.low_hp_form_id == "cramorant_gorging"
    assert cram.form_change.hp_threshold == pytest.approx(0.5)
    assert cram.form_change.switch_reset_form_id == "cramorant"
    gulping = game_data.species["cramorant_gulping"]
    gorging = game_data.species["cramorant_gorging"]
    assert gulping.form_change is not None
    assert gulping.form_change.trigger == FormChangeTrigger.ON_UNSHIELDED_CHARGED_HIT
    assert gulping.form_change.counter_move_id == "gulp_missile_arrokuda"
    assert gulping.form_change.animation_time == pytest.approx(3.0)
    assert gorging.form_change is not None
    assert gorging.form_change.trigger == FormChangeTrigger.ON_UNSHIELDED_CHARGED_HIT
    assert gorging.form_change.counter_move_id == "gulp_missile_pikachu"
    assert gorging.form_change.animation_time == pytest.approx(3.0)

    # Minior Core -> Meteor (battle start) -> Core (HP < 50%)
    minior_core = game_data.species["minior_core"]
    assert minior_core.form_change is not None
    assert minior_core.form_change.trigger == FormChangeTrigger.BATTLE_START
    assert minior_core.form_change.target_form_id == "minior_meteor"
    assert minior_core.form_change.switch_reset_form_id is None
    minior_meteor = game_data.species["minior_meteor"]
    assert minior_meteor.form_change is not None
    assert minior_meteor.form_change.trigger == FormChangeTrigger.BELOW_HP_THRESHOLD
    assert minior_meteor.form_change.hp_threshold == pytest.approx(0.5)
    assert minior_meteor.form_change.target_form_id == "minior_core"


def test_type_chart_effectiveness():
    chart = load_game_data().type_chart

    # Single-type matchups
    assert chart.effectiveness(Type.FIRE, (Type.GRASS,)) == pytest.approx(1.6)
    assert chart.effectiveness(Type.NORMAL, (Type.GHOST,)) == pytest.approx(0.390625)

    # Dual-type matchups (4x weak and immunity + resistance)
    assert chart.effectiveness(Type.GROUND, (Type.POISON, Type.STEEL)) == pytest.approx(1.6 * 1.6)
    assert chart.effectiveness(Type.WATER, (Type.FIRE, Type.GROUND)) == pytest.approx(1.6 * 1.6)
    assert chart.effectiveness(Type.FIRE, (Type.GRASS, Type.WATER)) == pytest.approx(1.6 * 0.625)


def test_charged_move_buffs():
    charged_moves = load_game_data().charged_moves

    # Opponent debuff
    acid_spray = charged_moves["acid_spray"]
    assert acid_spray.buff is not None
    assert acid_spray.buff.opponent_defense == -2
    assert acid_spray.buff.user_attack == 0
    assert acid_spray.buff.probability == pytest.approx(1.0)

    # Self buff
    aeroblast = charged_moves["aeroblast"]
    assert aeroblast.buff is not None
    assert aeroblast.buff.user_attack == 2
    assert aeroblast.buff.probability == pytest.approx(0.125)

    # Both self buff and opponent debuff (Obstruct)
    obstruct = charged_moves["obstruct"]
    assert obstruct.buff is not None
    assert obstruct.buff.user_defense == 1
    assert obstruct.buff.opponent_defense == -1
    assert obstruct.buff.probability == pytest.approx(1.0)

    # No buff
    assert charged_moves["acrobatics"].buff is None


def test_species_and_pokemon_instance():
    game_data = load_game_data()
    azumarill = game_data.species["azumarill"]

    assert azumarill.name == "Azumarill"
    assert azumarill.types == (Type.WATER, Type.FAIRY)
    assert azumarill.base_stats.hp == 225
    assert game_data.fast_moves["bubble"] in azumarill.fast_moves
    assert game_data.charged_moves["ice_beam"] in azumarill.charged_moves

    # Mono-type species should not contain "none"
    blastoise = game_data.species["blastoise"]
    assert blastoise.types == (Type.WATER,)

    mon = Pokemon(
        species=azumarill,
        ivs=IVs(attack=0, defense=15, hp=15),
        fast_move=game_data.fast_moves["bubble"],
        charged_moves=(
            game_data.charged_moves["ice_beam"],
            game_data.charged_moves["play_rough"],
        ),
    )
    assert mon.species.id == "azumarill"
    assert mon.level == 45.5
    assert mon.is_shadow is False


def test_validation_errors(tmp_path: Path):
    with pytest.raises(ValueError, match="IV attack"):
        IVs(attack=16, defense=10, hp=10)

    game_data = load_game_data()
    azumarill = game_data.species["azumarill"]

    with pytest.raises(ValueError, match="Level"):
        Pokemon(
            species=azumarill,
            max_level=45.25,
            ivs=IVs(0, 15, 15),
            fast_move=game_data.fast_moves["bubble"],
            charged_moves=(game_data.charged_moves["ice_beam"],),
        )

    with pytest.raises(ValueError, match="at most 2 charged moves"):
        Pokemon(
            species=azumarill,
            ivs=IVs(0, 15, 15),
            fast_move=game_data.fast_moves["bubble"],
            charged_moves=(
                game_data.charged_moves["ice_beam"],
                game_data.charged_moves["play_rough"],
                game_data.charged_moves["hydro_pump"],
            ),
        )

    bad_pokemon = tmp_path / "pokemon.json"
    bad_pokemon.write_text(
        json.dumps(
            {
                "testmon": {
                    "name": "Testmon",
                    "types": ["normal"],
                    "base_stats": {"attack": 100, "defense": 100, "hp": 100},
                    "fast_moves": ["nonexistent_move"],
                    "charged_moves": ["acrobatics"],
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(KeyError, match="nonexistent_move"):
        load_species(
            bad_pokemon,
            fast_moves=game_data.fast_moves,
            charged_moves=game_data.charged_moves,
        )
