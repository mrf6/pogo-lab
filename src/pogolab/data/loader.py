"""Loaders that construct typed Pokémon GO data objects from raw JSON files."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pogolab.data.classes import (
    BaseStats,
    ChargedMove,
    DamageMethod,
    FastMove,
    FormChange,
    FormChangeTrigger,
    GameData,
    MoveBuff,
    Species,
    Type,
    TypeChart,
)

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}, got {type(data).__name__}")
    return data


def load_type_chart(path: Path | None = None) -> TypeChart:
    """Load the 18x18 type effectiveness chart from JSON."""
    raw = _read_json(path or DEFAULT_DATA_DIR / "types.json")
    multipliers: dict[Type, dict[Type, float]] = {}
    for attack_key, matchups in raw.items():
        attack_type = Type(attack_key)
        multipliers[attack_type] = {
            Type(defender_key): float(value) for defender_key, value in matchups.items()
        }
    return TypeChart(multipliers=multipliers)


def load_fast_moves(path: Path | None = None) -> dict[str, FastMove]:
    """Load fast moves keyed by move ID."""
    raw = _read_json(path or DEFAULT_DATA_DIR / "fast_moves.json")
    moves: dict[str, FastMove] = {}
    for move_id, entry in raw.items():
        moves[move_id] = FastMove(
            id=move_id,
            name=str(entry["name"]),
            type=Type(entry["type"]),
            power=int(entry["power"]),
            energy_gain=int(entry["energy_gain"]),
            turns=int(entry["turns"]),
        )
    return moves


def load_charged_moves(path: Path | None = None) -> dict[str, ChargedMove]:
    """Load charged moves keyed by move ID."""
    raw = _read_json(path or DEFAULT_DATA_DIR / "charged_moves.json")
    moves: dict[str, ChargedMove] = {}
    for move_id, entry in raw.items():
        raw_buff = entry.get("buff")
        buff = (
            MoveBuff(
                user_attack=int(raw_buff["user_attack"]),
                user_defense=int(raw_buff["user_defense"]),
                opponent_attack=int(raw_buff["opponent_attack"]),
                opponent_defense=int(raw_buff["opponent_defense"]),
                probability=float(raw_buff["probability"]),
            )
            if raw_buff is not None
            else None
        )
        moves[move_id] = ChargedMove(
            id=move_id,
            name=str(entry["name"]),
            type=Type(entry["type"]),
            power=int(entry["power"]),
            energy_cost=int(entry["energy_cost"]),
            buff=buff,
            damage_method=DamageMethod(entry.get("damage_method", "standard")),
            is_mega_move=bool(entry.get("is_mega_move", False)),
        )
    return moves


def load_species(
    path: Path | None = None,
    *,
    fast_moves: Mapping[str, FastMove],
    charged_moves: Mapping[str, ChargedMove],
) -> dict[str, Species]:
    """Load Pokémon species keyed by species ID, resolving move references."""
    raw = _read_json(path or DEFAULT_DATA_DIR / "pokemon.json")
    species_map: dict[str, Species] = {}
    for species_id, entry in raw.items():
        raw_stats = entry["base_stats"]
        try:
            resolved_fast = tuple(fast_moves[move_id] for move_id in entry["fast_moves"])
        except KeyError as exc:
            raise KeyError(f"Unknown fast move {exc.args[0]!r} for species {species_id!r}") from exc
        try:
            resolved_charged = tuple(charged_moves[move_id] for move_id in entry["charged_moves"])
        except KeyError as exc:
            raise KeyError(
                f"Unknown charged move {exc.args[0]!r} for species {species_id!r}"
            ) from exc

        raw_fc = entry.get("form_change")
        form_change: FormChange | None = None
        if raw_fc is not None:
            counter_move_id = raw_fc.get("counter_move_id")
            if counter_move_id is not None and counter_move_id not in charged_moves:
                raise KeyError(
                    f"Unknown counter move {counter_move_id!r} for species {species_id!r}"
                )
            move_ids = tuple(str(m) for m in raw_fc.get("move_ids", ()))
            for m in move_ids:
                if m not in charged_moves:
                    raise KeyError(f"Unknown form change move {m!r} for species {species_id!r}")
            raw_threshold = raw_fc.get("hp_threshold")
            form_change = FormChange(
                trigger=FormChangeTrigger(raw_fc["trigger"]),
                target_form_id=raw_fc.get("target_form_id"),
                high_hp_form_id=raw_fc.get("high_hp_form_id"),
                low_hp_form_id=raw_fc.get("low_hp_form_id"),
                move_ids=move_ids,
                hp_threshold=float(raw_threshold) if raw_threshold is not None else None,
                blocks_unshielded_cm=bool(raw_fc.get("blocks_unshielded_cm", False)),
                counter_move_id=counter_move_id,
                switch_reset_form_id=raw_fc.get("switch_reset_form_id"),
                animation_time=float(raw_fc.get("animation_time", 0.0)),
            )

        raw_enter_stages = entry.get("on_enter_stat_stages")
        on_enter_stat_stages = (
            (int(raw_enter_stages[0]), int(raw_enter_stages[1]))
            if raw_enter_stages is not None
            else (0, 0)
        )

        raw_mega_cm = entry.get("mega_charged_move")
        mega_charged_move: ChargedMove | None = None
        if raw_mega_cm is not None:
            if raw_mega_cm not in charged_moves:
                raise KeyError(
                    f"Unknown mega charged move {raw_mega_cm!r} for species {species_id!r}"
                )
            mega_charged_move = charged_moves[raw_mega_cm]

        species_map[species_id] = Species(
            id=species_id,
            name=str(entry["name"]),
            types=tuple(Type(t) for t in entry["types"]),
            base_stats=BaseStats(
                attack=int(raw_stats["attack"]),
                defense=int(raw_stats["defense"]),
                hp=int(raw_stats["hp"]),
            ),
            fast_moves=resolved_fast,
            charged_moves=resolved_charged,
            form_change=form_change,
            on_enter_stat_stages=on_enter_stat_stages,
            battle_only_form=bool(entry.get("battle_only_form", False)),
            shadow_eligible=bool(entry.get("shadow_eligible", False)),
            max_mega_level=int(entry.get("max_mega_level", 0)),
            mega_charged_move=mega_charged_move,
        )

    for species_id, sp in species_map.items():
        if sp.form_change is None:
            continue
        for ref in (
            sp.form_change.target_form_id,
            sp.form_change.high_hp_form_id,
            sp.form_change.low_hp_form_id,
            sp.form_change.switch_reset_form_id,
        ):
            if ref is not None and ref not in species_map:
                raise KeyError(f"Unknown form target {ref!r} for species {species_id!r}")

    return species_map


def load_game_data(data_dir: Path | None = None) -> GameData:
    """Load type chart, fast moves, charged moves, and species from a data directory."""
    directory = data_dir or DEFAULT_DATA_DIR
    type_chart = load_type_chart(directory / "types.json")
    fast_moves = load_fast_moves(directory / "fast_moves.json")
    charged_moves = load_charged_moves(directory / "charged_moves.json")
    species = load_species(
        directory / "pokemon.json",
        fast_moves=fast_moves,
        charged_moves=charged_moves,
    )
    return GameData(
        type_chart=type_chart,
        fast_moves=fast_moves,
        charged_moves=charged_moves,
        species=species,
    )
