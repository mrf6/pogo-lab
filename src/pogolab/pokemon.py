"""Configured Pokémon instance model with CP-cap-aware spread resolution."""

from __future__ import annotations

from dataclasses import dataclass

from pogolab.data.classes import ChargedMove, FastMove, IVs, Species
from pogolab.rank_checker.ranking import get_spread_by_rank
from pogolab.rank_checker.stats import (
    EffectiveStats,
    calculate_cp,
    calculate_stats,
    max_level_for_cp,
    validate_level,
)


def _resolve_spread(
    species: Species,
    *,
    cp_cap: int | None,
    max_level: float,
    rank: int | None,
    ivs: IVs | None,
) -> tuple[float, IVs]:
    """Resolve ``(level, ivs)`` from ``rank`` (default 1) or ``ivs``.

    Uses ``cp_cap`` and ``max_level`` to select or bound the Pokémon's level.
    """
    validate_level(max_level)
    if rank is not None and ivs is not None:
        raise ValueError("Cannot specify both 'rank' and 'ivs'")

    if ivs is None:
        target_rank = 1 if rank is None else rank
        spread = get_spread_by_rank(
            species,
            target_rank,
            cp_cap=cp_cap,
            max_level=max_level,
        )
        return spread.level, spread.ivs

    resolved_level = max_level_for_cp(
        species.base_stats,
        ivs,
        cp_cap=cp_cap,
        max_level=max_level,
    )
    if resolved_level is None:
        raise ValueError(f"{species.id} with {ivs} exceeds cp_cap={cp_cap} even at level 1.0")
    return resolved_level, ivs


@dataclass(frozen=True, slots=True, init=False)
class Pokemon:
    """A configured Pokémon instance ready for battle simulation."""

    species: Species
    level: float
    ivs: IVs
    fast_move: FastMove | None
    charged_moves: tuple[ChargedMove, ...]
    is_shadow: bool
    mega_level: int
    cp_cap: int | None

    def __init__(
        self,
        species: Species,
        *,
        cp_cap: int | None = 1500,
        max_level: float | None = None,
        rank: int | None = None,
        ivs: IVs | None = None,
        fast_move: FastMove | None = None,
        charged_moves: tuple[ChargedMove, ...] = (),
        is_shadow: bool = False,
        mega_level: int | None = None,
    ) -> None:
        if species.battle_only_form:
            raise ValueError(
                f"{species.name} is a battle-only form; configure its base form instead"
            )
        if is_shadow and not species.shadow_eligible:
            raise ValueError(f"{species.name} is not eligible to be Shadow")

        if species.is_mega:
            resolved_mega_level = species.max_mega_level if mega_level is None else mega_level
            if not 1 <= resolved_mega_level <= species.max_mega_level:
                raise ValueError(
                    f"{species.name} mega_level must be between 1 and {species.max_mega_level}, "
                    f"got {resolved_mega_level}"
                )
        else:
            resolved_mega_level = 0 if mega_level is None else mega_level
            if resolved_mega_level != 0:
                raise ValueError(f"{species.name} is not a Mega Pokémon; mega_level must be 0")

        max_charged = 3 if species.mega_charged_move is not None else 2
        if len(charged_moves) > max_charged:
            raise ValueError(
                f"{species.name} can have at most {max_charged} charged moves, "
                f"got {len(charged_moves)}"
            )
        mega_moves = [m for m in charged_moves if m.is_mega_move]
        if len(mega_moves) > 1:
            raise ValueError(f"{species.name} can have at most 1 mega charged move")
        for m in mega_moves:
            if species.mega_charged_move is None or m.id != species.mega_charged_move.id:
                raise ValueError(f"{species.name} cannot learn mega charged move {m.name}")

        if max_level is None:
            resolved_max_level = 52.0 if resolved_mega_level == 4 and cp_cap is not None else 50.0
        else:
            resolved_max_level = max_level

        resolved_level, resolved_ivs = _resolve_spread(
            species,
            cp_cap=cp_cap,
            max_level=resolved_max_level,
            rank=rank,
            ivs=ivs,
        )
        object.__setattr__(self, "species", species)
        object.__setattr__(self, "level", resolved_level)
        object.__setattr__(self, "ivs", resolved_ivs)
        object.__setattr__(self, "fast_move", fast_move)
        object.__setattr__(self, "charged_moves", charged_moves)
        object.__setattr__(self, "is_shadow", is_shadow)
        object.__setattr__(self, "mega_level", resolved_mega_level)
        object.__setattr__(self, "cp_cap", cp_cap)

    @property
    def stats(self) -> EffectiveStats:
        """Effective attack, defense, stamina, and floored HP at this Pokémon's level and IVs."""
        return calculate_stats(self.species.base_stats, self.ivs, self.level)

    @property
    def cp(self) -> int:
        """Combat Power at this Pokémon's level and IVs."""
        return calculate_cp(self.species.base_stats, self.ivs, self.level)
