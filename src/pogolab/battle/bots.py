"""Simple baseline bots for testing, debugging, and benchmarking the battle engine."""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from pogolab.battle._core import Action, BattleEngine, Phase, Winner


class BattleBot(Protocol):
    """Protocol for a battle-playing agent."""

    def choose_action(self, engine: BattleEngine, player: int) -> Action:
        """Choose a legal ``Action`` for ``player`` given the current engine state."""
        ...


class RandomBot:
    """Selects uniformly at random among legal actions, avoiding WAIT when alternatives exist."""

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)

    def choose_action(self, engine: BattleEngine, player: int) -> Action:
        actions = engine.legal_actions(player)
        if engine.state().phase != Phase.POST_CHARGED_SWITCH:
            non_wait = [action for action in actions if action != Action.WAIT]
            if non_wait:
                actions = non_wait
        return self._rng.choice(actions)


class GreedyBot:
    """Simple heuristic bot: fires highest-power affordable charged move, shields if available."""

    def choose_action(self, engine: BattleEngine, player: int) -> Action:
        actions = engine.legal_actions(player)
        if len(actions) == 1:
            return actions[0]

        state = engine.state()
        phase = state.phase

        if phase == Phase.SHIELD_DECISION:
            return Action.SHIELD if Action.SHIELD in actions else Action.NO_SHIELD

        if phase == Phase.FORCED_SWITCH:
            for action in actions:
                if action in (Action.SWITCH_0, Action.SWITCH_1, Action.SWITCH_2):
                    return action
            return Action.WAIT

        if phase == Phase.POST_CHARGED_SWITCH:
            return Action.WAIT

        # Normal Turn: prefer highest-power affordable charged move, else fast move.
        active_idx = state.teams[player].active_idx
        mon_data = engine.pokemon_data(player, active_idx)
        form_idx = state.teams[player].active.form_idx
        charged_moves = (
            mon_data.forms[form_idx].charged_moves
            if mon_data.num_forms > 0 and 0 <= form_idx < mon_data.num_forms
            else mon_data.charged_moves
        )

        best_cm: Action | None = None
        best_power = -1.0
        for cm_idx, action in (
            (0, Action.CHARGED_MOVE_0),
            (1, Action.CHARGED_MOVE_1),
            (2, Action.CHARGED_MOVE_2),
        ):
            if action in actions:
                cm = charged_moves[cm_idx]
                eff_power = cm.power * cm.damage_multiplier
                if eff_power > best_power:
                    best_power = eff_power
                    best_cm = action
        if best_cm is not None:
            return best_cm

        if Action.FAST_MOVE in actions:
            return Action.FAST_MOVE
        return actions[0]


@dataclass(frozen=True, slots=True)
class BotSpec:
    """Metadata and factory for a selectable battle bot."""

    key: str
    name: str
    factory: Callable[[int | None], BattleBot]

    def create(self, *, seed: int | None = None) -> BattleBot:
        """Instantiate a fresh bot instance, optionally seeded."""
        return self.factory(seed)


BOT_SPECS: tuple[BotSpec, ...] = (
    BotSpec(key="greedy", name="Greedy", factory=lambda _seed: GreedyBot()),
    BotSpec(key="random", name="Random", factory=lambda seed: RandomBot(seed=seed)),
)

DEFAULT_BOT_KEY: str = BOT_SPECS[0].key
_BOT_SPECS_BY_KEY: dict[str, BotSpec] = {spec.key: spec for spec in BOT_SPECS}


def get_bot_spec(key: str) -> BotSpec:
    """Look up a registered bot specification by its key."""
    try:
        return _BOT_SPECS_BY_KEY[key]
    except KeyError as exc:
        valid = ", ".join(spec.key for spec in BOT_SPECS)
        raise ValueError(f"Unknown bot key {key!r}; expected one of: {valid}") from exc


def play_battle(
    engine: BattleEngine,
    bot0: BattleBot,
    bot1: BattleBot,
    *,
    max_steps: int = 5000,
) -> Winner:
    """Run a battle already initialized with ``engine.reset(...)`` to completion."""
    for _ in range(max_steps):
        if engine.is_done:
            return engine.state().winner
        a0 = bot0.choose_action(engine, 0)
        a1 = bot1.choose_action(engine, 1)
        engine.step(a0, a1)
    raise RuntimeError(f"Battle did not finish within {max_steps} decision steps")
