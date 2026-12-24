"""Battle customization / team editor screen for the pogolab TUI."""

from __future__ import annotations

import random
from collections.abc import Callable, Mapping, Sequence
from typing import Literal

from rich.markup import escape
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Center, Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import Screen
from textual.suggester import Suggester
from textual.widgets import Button, Input, OptionList, Select, Static
from textual.widgets.option_list import Option
from textual_image.widget import Image as TerminalImage

from pogolab.battle import BOT_SPECS
from pogolab.battle.bridge import MEGA_DAMAGE_MULTIPLIERS
from pogolab.data import ChargedMove, FastMove, GameData, Species
from pogolab.pokemon import Pokemon
from pogolab.tui.battle_replay import (
    BattleSetupConfig,
    PokemonSlotConfig,
    random_gl_team_slots,
    random_moveset_for_species,
    validate_battle_setup,
    validate_slot_config,
)
from pogolab.tui.footer import StableFooter
from pogolab.tui.helpers import search_moves, search_species
from pogolab.tui.sprites import SpriteData, load_sprites, sprite_to_pil

_SLOT_LABELS: tuple[str, str, str] = ("Lead", "Slot 2", "Slot 3")
_AUTOCOMPLETE_INPUT_IDS: tuple[str, ...] = (
    "edit-species-input",
    "edit-fast-input",
    "edit-cm0-input",
    "edit-cm1-input",
)


class SpeciesSuggester(Suggester):
    """Inline prefix suggester for Pokémon species names."""

    def __init__(self, species: Mapping[str, Species]) -> None:
        super().__init__(use_cache=False, case_sensitive=False)
        self._species = species

    async def get_suggestion(self, value: str) -> str | None:
        cleaned = value.strip()
        if not cleaned:
            return None
        matches = search_species(cleaned, self._species, limit=1)
        if not matches:
            return None
        top_name = matches[0].name
        if top_name.lower().startswith(cleaned.lower()):
            return value + top_name[len(cleaned) :]
        return None


class MoveSuggester(Suggester):
    """Inline prefix suggester for legal fast or charged moves of the active Pokémon."""

    def __init__(self, get_moves: Callable[[], Sequence[FastMove | ChargedMove]]) -> None:
        super().__init__(use_cache=False, case_sensitive=False)
        self._get_moves = get_moves

    async def get_suggestion(self, value: str) -> str | None:
        cleaned = value.strip()
        if not cleaned:
            return None
        matches = search_moves(cleaned, self._get_moves(), limit=1)
        if not matches:
            return None
        top_name = matches[0].name
        if top_name.lower().startswith(cleaned.lower()):
            return value + top_name[len(cleaned) :]
        return None


class BattleEditScreen(Screen[BattleSetupConfig | None]):
    """No-scroll 3v3 battle setup and team editor screen."""

    BINDINGS = [
        Binding("ctrl+r", "randomize_teams", "Random Teams", priority=True),
        Binding("ctrl+enter", "start_battle", "Start Battle", priority=True),
        Binding("escape", "cancel_or_dismiss", "Back", priority=True),
    ]

    selected_player: reactive[int] = reactive(0)
    selected_slot: reactive[int] = reactive(0)

    def __init__(
        self,
        game_data: GameData,
        *,
        initial_config: BattleSetupConfig | None = None,
        mode: Literal["new", "edit"] = "new",
        seed: int | None = None,
    ) -> None:
        super().__init__()
        self.game_data = game_data
        self.mode = mode
        self._rng = random.Random(seed)
        self._sprites: dict[str, SpriteData] = load_sprites()
        self._cp_cache: dict[str, int] = {}

        base = initial_config if initial_config is not None else BattleSetupConfig.empty()
        self._teams: list[list[PokemonSlotConfig]] = [
            list(base.teams[0]),
            list(base.teams[1]),
        ]
        self._bot_keys: list[str] = [base.bot_keys[0], base.bot_keys[1]]

        # Autocomplete state for the currently active input
        self._active_ac_input_id: str | None = None
        self._ac_candidates: list[tuple[str, str]] = []  # (id, display_name)

    def build_config(self) -> BattleSetupConfig:
        """Return an immutable ``BattleSetupConfig`` snapshot of the editor state."""
        return BattleSetupConfig(
            teams=(tuple(self._teams[0]), tuple(self._teams[1])),
            bot_keys=(self._bot_keys[0], self._bot_keys[1]),
        )

    @property
    def current_slot_config(self) -> PokemonSlotConfig:
        return self._teams[self.selected_player][self.selected_slot]

    @property
    def current_species(self) -> Species | None:
        sid = self.current_slot_config.species_id
        return self.game_data.species.get(sid) if sid else None

    def _legal_fast_moves(self) -> Sequence[FastMove]:
        sp = self.current_species
        return sp.fast_moves if sp is not None else ()

    def _legal_charged_moves(self, *, exclude_id: str = "") -> list[ChargedMove]:
        sp = self.current_species
        if sp is None:
            return []
        if not exclude_id:
            return list(sp.charged_moves)
        return [mv for mv in sp.charged_moves if mv.id != exclude_id]

    def _normal_cm_ids(self, slot: PokemonSlotConfig, species: Species | None) -> tuple[str, str]:
        """Return the ``(cm0_id, cm1_id)`` normal charged move slots, excluding mega '+' move."""
        mega_id = (
            species.mega_charged_move.id
            if species is not None and species.mega_charged_move is not None
            else None
        )
        normal = [cid for cid in slot.charged_move_ids if cid != mega_id]
        cm0 = normal[0] if len(normal) > 0 else ""
        cm1 = normal[1] if len(normal) > 1 else ""
        return cm0, cm1

    def _compose_cm_tuple(
        self,
        cm0: str,
        cm1: str,
        *,
        include_mega: bool,
        species: Species | None,
    ) -> tuple[str, ...]:
        result: list[str] = []
        if cm0:
            result.append(cm0)
        elif cm1:
            result.append("")
        if cm1:
            result.append(cm1)
        if include_mega and species is not None and species.mega_charged_move is not None:
            result.append(species.mega_charged_move.id)
        return tuple(result)

    def _legal_cm0_moves(self) -> Sequence[ChargedMove]:
        _, other_id = self._normal_cm_ids(self.current_slot_config, self.current_species)
        return self._legal_charged_moves(exclude_id=other_id)

    def _legal_cm1_moves(self) -> Sequence[ChargedMove]:
        other_id, _ = self._normal_cm_ids(self.current_slot_config, self.current_species)
        return self._legal_charged_moves(exclude_id=other_id)

    def _rank1_cp(self, species: Species) -> int:
        cached = self._cp_cache.get(species.id)
        if cached is None:
            cached = Pokemon(species, cp_cap=1500).cp
            self._cp_cache[species.id] = cached
        return cached

    def compose(self) -> ComposeResult:
        title = "Edit Battle" if self.mode == "edit" else "Battle Setup"
        btn_label = "Apply & Battle" if self.mode == "edit" else "Start Battle"
        bot_options = [(spec.name, spec.key) for spec in BOT_SPECS]

        with Horizontal(id="edit-header"):
            yield Static(
                f"[bold]{title}[/bold]  [dim]3v3 Great League • Ctrl+R Randomize[/dim]",
                id="edit-title",
            )
            yield Static("", id="edit-validation")
            yield Button(btn_label, id="start-battle-btn", variant="primary")

        with Horizontal(id="edit-roster"):
            for player in (0, 1):
                p_tag = "[bold #38BDF8]Player 1[/]" if player == 0 else "[bold #F472B6]Player 2[/]"
                with Vertical(id=f"edit-p{player}-panel", classes="edit-team-panel"):
                    with Horizontal(classes="edit-team-header"):
                        yield Static(p_tag, classes="edit-player-label")
                        yield Static("[dim]Bot:[/dim]", classes="edit-bot-label")
                        yield Select(
                            bot_options,
                            value=self._bot_keys[player],
                            allow_blank=False,
                            compact=True,
                            id=f"edit-bot-{player}",
                            classes="edit-bot-select",
                        )
                    for slot_idx in range(3):
                        yield Static(
                            "",
                            id=f"slot-card-{player}-{slot_idx}",
                            classes="slot-card",
                        )

        with Vertical(id="edit-slot-panel"):
            yield Static("", id="edit-slot-title")
            with Horizontal(id="edit-slot-body"):
                with Center(id="edit-sprite-wrap"):
                    yield TerminalImage(id="edit-slot-sprite")
                with Vertical(id="edit-fields"):
                    with Horizontal(classes="edit-field-row"):
                        with Vertical(classes="edit-field-col"):
                            yield Static("Pokémon (Tab to autocomplete)", classes="field-label")
                            yield Input(
                                placeholder="Type Pokémon name...",
                                suggester=SpeciesSuggester(self.game_data.species),
                                id="edit-species-input",
                            )
                        with Vertical(classes="edit-field-col"):
                            yield Static("Fast Move (↓ to list)", classes="field-label")
                            yield Input(
                                placeholder="Select Pokémon first...",
                                suggester=MoveSuggester(self._legal_fast_moves),
                                id="edit-fast-input",
                            )
                    with Horizontal(classes="edit-field-row"):
                        with Vertical(classes="edit-field-col"):
                            yield Static("Charged Move 1 (↓ to list)", classes="field-label")
                            yield Input(
                                placeholder="Select Pokémon first...",
                                suggester=MoveSuggester(self._legal_cm0_moves),
                                id="edit-cm0-input",
                            )
                        with Vertical(classes="edit-field-col"):
                            yield Static("Charged Move 2 (↓ to list)", classes="field-label")
                            yield Input(
                                placeholder="Select Pokémon first...",
                                suggester=MoveSuggester(self._legal_cm1_moves),
                                id="edit-cm1-input",
                            )
                    with Horizontal(id="edit-modifiers-row"):
                        yield Static("Shadow", id="edit-shadow-label")
                        yield Static("[ ]", id="edit-shadow-box")
                        yield Static("Mega Lv:", id="edit-mega-level-label")
                        yield Select(
                            [
                                ("Lv. 1", 1),
                                ("Lv. 2", 2),
                                ("Lv. 3", 3),
                                ("Lv. 4", 4),
                            ],
                            value=4,
                            allow_blank=False,
                            compact=True,
                            id="edit-mega-level-select",
                        )
                        yield Static("", id="edit-mega-move-label")

        yield OptionList(id="edit-suggestions")
        yield StableFooter()

    def on_mount(self) -> None:
        self._refresh_all_cards()
        self._load_active_slot_into_inputs()
        self._refresh_validation(show_errors=False)
        self.query_one("#edit-species-input", Input).focus()

    def select_slot(self, player: int, slot_idx: int, *, focus_species: bool = True) -> None:
        """Select a team slot to edit and load its fields into the editor panel."""
        self._hide_suggestions()
        self.selected_player = player
        self.selected_slot = slot_idx
        self._refresh_all_cards()
        self._load_active_slot_into_inputs()
        if focus_species:
            self.query_one("#edit-species-input", Input).focus()

    def _set_input_value(self, input_id: str, text: str) -> None:
        widget = self.query_one(f"#{input_id}", Input)
        with widget.prevent(Input.Changed):
            widget.value = text
            widget.cursor_position = len(text)

    def _refresh_modifiers(self) -> None:
        """Sync the conditional Shadow toggle and Super Mega level selector."""
        slot = self.current_slot_config
        species = self.current_species
        shadow_label = self.query_one("#edit-shadow-label", Static)
        shadow_box = self.query_one("#edit-shadow-box", Static)
        mega_label = self.query_one("#edit-mega-level-label", Static)
        mega_select = self.query_one("#edit-mega-level-select", Select)
        mega_move_label = self.query_one("#edit-mega-move-label", Static)

        if species is not None and species.shadow_eligible:
            shadow_box.update("[✓]" if slot.is_shadow else "[ ]")
            shadow_label.add_class("-visible")
            shadow_box.add_class("-visible")
        else:
            shadow_box.update("[ ]")
            shadow_label.remove_class("-visible")
            shadow_box.remove_class("-visible")

        show_mega_level = (
            species is not None
            and species.max_mega_level >= 4
            and species.mega_charged_move is not None
        )
        if show_mega_level and species is not None and species.mega_charged_move is not None:
            target_lv = (
                slot.mega_level
                if 1 <= slot.mega_level <= species.max_mega_level
                else species.max_mega_level
            )
            with mega_select.prevent(Select.Changed):
                mega_select.value = target_lv
            mega_select.disabled = False
            mega_label.add_class("-visible")
            mega_select.add_class("-visible")
            mult = MEGA_DAMAGE_MULTIPLIERS[target_lv - 1]
            mega_move_label.update(
                f"Charged Move 3: {escape(species.mega_charged_move.name)} "
                f"[dim]({mult:.1f}x Damage Multiplier)[/dim]"
            )
            mega_move_label.add_class("-visible")
        else:
            mega_label.remove_class("-visible")
            mega_select.remove_class("-visible")
            mega_select.disabled = True
            mega_move_label.remove_class("-visible")

    def _load_active_slot_into_inputs(self) -> None:
        player = self.selected_player
        slot_idx = self.selected_slot
        slot = self.current_slot_config
        species = self.current_species

        p_tag = "[bold #38BDF8]Player 1[/]" if player == 0 else "[bold #F472B6]Player 2[/]"
        title = self.query_one("#edit-slot-title", Static)
        title.update(
            f"Editing {p_tag} • [bold]{_SLOT_LABELS[slot_idx]}[/bold]   "
            "[dim](Click any slot above to switch • Tab to autocomplete • ↓ to browse moves)[/dim]"
        )

        fast_input = self.query_one("#edit-fast-input", Input)
        cm0_input = self.query_one("#edit-cm0-input", Input)
        cm1_input = self.query_one("#edit-cm1-input", Input)

        if species is None:
            self._set_input_value("edit-species-input", "")
            self._set_input_value("edit-fast-input", "")
            self._set_input_value("edit-cm0-input", "")
            self._set_input_value("edit-cm1-input", "")
            fast_input.disabled = True
            cm0_input.disabled = True
            cm1_input.disabled = True
            fast_input.placeholder = "Select Pokémon first..."
            cm0_input.placeholder = "Select Pokémon first..."
            cm1_input.placeholder = "Select Pokémon first..."
        else:
            fast_by_id = {mv.id: mv for mv in species.fast_moves}
            cm_by_id = {mv.id: mv for mv in species.charged_moves}
            fast_name = (
                fast_by_id[slot.fast_move_id].name if slot.fast_move_id in fast_by_id else ""
            )
            cm0_id, cm1_id = self._normal_cm_ids(slot, species)
            cm0_name = cm_by_id[cm0_id].name if cm0_id in cm_by_id else ""
            cm1_name = cm_by_id[cm1_id].name if cm1_id in cm_by_id else ""

            self._set_input_value("edit-species-input", species.name)
            self._set_input_value("edit-fast-input", fast_name)
            self._set_input_value("edit-cm0-input", cm0_name)
            self._set_input_value("edit-cm1-input", cm1_name)

            fast_input.disabled = False
            cm0_input.disabled = False
            fast_input.placeholder = "Type fast move..."
            cm0_input.placeholder = "Type charged move 1..."
            if len(species.charged_moves) < 2:
                cm1_input.disabled = True
                cm1_input.placeholder = "— (only 1 charged move)"
            else:
                cm1_input.disabled = False
                cm1_input.placeholder = "Type charged move 2..."

        self._refresh_modifiers()
        self._refresh_sprite()

    def _refresh_sprite(self) -> None:
        slot = self.current_slot_config
        species = self.current_species
        sprite_view = self.query_one("#edit-slot-sprite", TerminalImage)
        sprite_data = self._sprites.get(species.id) if species is not None else None
        if sprite_data is not None:
            sprite_view.image = sprite_to_pil(
                sprite_data,
                shadow=slot.is_shadow,
                scale=2,
                square_pad=True,
            )
            sprite_view.add_class("-visible")
        else:
            sprite_view.image = None
            sprite_view.remove_class("-visible")

    def _format_slot_card(self, player: int, slot_idx: int) -> str:
        slot = self._teams[player][slot_idx]
        label = _SLOT_LABELS[slot_idx]
        is_selected = player == self.selected_player and slot_idx == self.selected_slot
        marker = "▶ " if is_selected else "  "

        species = self.game_data.species.get(slot.species_id) if slot.species_id else None
        if species is None:
            return f"{marker}[dim]{label}:[/dim] [italic dim]Empty Slot[/]"

        cp = self._rank1_cp(species)
        fast_by_id = {mv.id: mv.name for mv in species.fast_moves}
        cm_by_id = {mv.id: mv.name for mv in species.charged_moves}
        if species.mega_charged_move is not None:
            cm_by_id[species.mega_charged_move.id] = species.mega_charged_move.name
        fast_str = fast_by_id.get(slot.fast_move_id, "[red]No Fast Move[/]")
        cm_names = [cm_by_id[cid] for cid in slot.charged_move_ids if cid in cm_by_id]
        cm_str = " / ".join(escape(name) for name in cm_names) if cm_names else "[red]No Charged[/]"

        badge = ""
        if slot.is_shadow:
            badge = " [bold #A855F7]Shadow[/]"
        elif species.is_mega and slot.mega_level > 0:
            badge = f" [bold #F59E0B]Lv.{slot.mega_level}[/]"

        return (
            f"{marker}[dim]{label}:[/dim] [bold]{escape(species.name)}[/bold]{badge} "
            f"[dim]({cp} CP)[/dim]\n"
            f"   [dim]{fast_str} • {cm_str}[/dim]"
        )

    def _refresh_card(self, player: int, slot_idx: int) -> None:
        card = self.query_one(f"#slot-card-{player}-{slot_idx}", Static)
        slot = self._teams[player][slot_idx]
        is_selected = player == self.selected_player and slot_idx == self.selected_slot
        is_invalid = not slot.is_empty and validate_slot_config(self.game_data, slot) is not None
        card.set_class(is_selected, "-selected")
        card.set_class(slot.is_empty, "-empty")
        card.set_class(is_invalid, "-invalid")
        card.update(self._format_slot_card(player, slot_idx))

    def _refresh_all_cards(self) -> None:
        for player in (0, 1):
            for slot_idx in range(3):
                self._refresh_card(player, slot_idx)

    def _refresh_validation(self, *, show_errors: bool) -> str | None:
        error = validate_battle_setup(self.game_data, self.build_config())
        banner = self.query_one("#edit-validation", Static)
        if error is None:
            banner.update("[bold #22C55E]Ready! Press Ctrl+Enter to start[/]")
        elif show_errors:
            banner.update(f"[bold #EF4444]{escape(error)}[/]")
        else:
            filled = sum(1 for team in self._teams for slot in team if not slot.is_empty)
            banner.update(f"[dim]{filled}/6 Pokémon configured[/dim]")
        return error

    def _hide_suggestions(self) -> None:
        self._active_ac_input_id = None
        self._ac_candidates = []
        suggestions = self.query_one("#edit-suggestions", OptionList)
        suggestions.remove_class("-visible")

    def _position_suggestions(self, input_widget: Input) -> None:
        suggestions = self.query_one("#edit-suggestions", OptionList)
        region = input_widget.region
        dropdown_height = min(8, max(3, suggestions.option_count + 2))
        screen_height = self.size.height
        # Open above the input if opening below would clip past the footer
        if region.bottom + dropdown_height > screen_height - 1 and region.y >= dropdown_height:
            y = region.y - dropdown_height
        else:
            y = region.bottom
        suggestions.styles.offset = (region.x, y)
        suggestions.styles.width = region.width

    def _show_suggestions(
        self,
        input_id: str,
        candidates: list[tuple[str, str]],
    ) -> None:
        suggestions = self.query_one("#edit-suggestions", OptionList)
        suggestions.clear_options()
        self._active_ac_input_id = input_id
        self._ac_candidates = candidates
        if not candidates:
            self._hide_suggestions()
            return
        for item_id, label in candidates:
            suggestions.add_option(Option(label, id=item_id))
        input_widget = self.query_one(f"#{input_id}", Input)
        self._position_suggestions(input_widget)
        suggestions.add_class("-visible")

    def on_resize(self) -> None:
        suggestions = self.query_one("#edit-suggestions", OptionList)
        if suggestions.has_class("-visible") and self._active_ac_input_id is not None:
            input_widget = self.query_one(f"#{self._active_ac_input_id}", Input)
            self.call_after_refresh(self._position_suggestions, input_widget)

    def _apply_species(self, species: Species) -> None:
        current = self.current_slot_config
        if current.species_id == species.id:
            self._set_input_value("edit-species-input", species.name)
            self._hide_suggestions()
            return

        fast_id, charged_ids = random_moveset_for_species(species, rng=self._rng)
        self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
            species_id=species.id,
            fast_move_id=fast_id,
            charged_move_ids=charged_ids,
            is_shadow=False,
            mega_level=species.max_mega_level,
        )
        self._hide_suggestions()
        self._load_active_slot_into_inputs()
        self._refresh_card(self.selected_player, self.selected_slot)
        self._refresh_validation(show_errors=False)

    def _apply_fast_move(self, move: FastMove) -> None:
        current = self.current_slot_config
        self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
            species_id=current.species_id,
            fast_move_id=move.id,
            charged_move_ids=current.charged_move_ids,
            is_shadow=current.is_shadow,
            mega_level=current.mega_level,
        )
        self._set_input_value("edit-fast-input", move.name)
        self._hide_suggestions()
        self._refresh_card(self.selected_player, self.selected_slot)
        self._refresh_validation(show_errors=False)

    def _apply_charged_move(self, cm_slot: int, move: ChargedMove | None) -> None:
        current = self.current_slot_config
        species = self.current_species
        cm0, cm1 = self._normal_cm_ids(current, species)
        if cm_slot == 0:
            cm0 = move.id if move is not None else ""
        else:
            cm1 = move.id if move is not None else ""
        cleaned = self._compose_cm_tuple(
            cm0,
            cm1,
            include_mega=species is not None and species.mega_charged_move is not None,
            species=species,
        )
        self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
            species_id=current.species_id,
            fast_move_id=current.fast_move_id,
            charged_move_ids=cleaned,
            is_shadow=current.is_shadow,
            mega_level=current.mega_level,
        )
        input_id = f"edit-cm{cm_slot}-input"
        self._set_input_value(input_id, move.name if move is not None else "")
        self._hide_suggestions()
        self._refresh_card(self.selected_player, self.selected_slot)
        self._refresh_validation(show_errors=False)

    def _commit_candidate(self, input_id: str, item_id: str) -> None:
        if input_id == "edit-species-input":
            sp = self.game_data.species.get(item_id)
            if sp is not None:
                self._apply_species(sp)
        elif input_id == "edit-fast-input":
            mv = next((m for m in self._legal_fast_moves() if m.id == item_id), None)
            if mv is not None:
                self._apply_fast_move(mv)
        elif input_id == "edit-cm0-input":
            mv = next((m for m in self._legal_cm0_moves() if m.id == item_id), None)
            if mv is not None:
                self._apply_charged_move(0, mv)
        elif input_id == "edit-cm1-input":
            mv = next((m for m in self._legal_cm1_moves() if m.id == item_id), None)
            if mv is not None:
                self._apply_charged_move(1, mv)

    @on(Select.Changed)
    def _on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "edit-bot-0" and isinstance(event.value, str):
            self._bot_keys[0] = event.value
        elif event.select.id == "edit-bot-1" and isinstance(event.value, str):
            self._bot_keys[1] = event.value
        elif event.select.id == "edit-mega-level-select" and isinstance(event.value, int):
            species = self.current_species
            if species is None or not species.is_mega:
                return
            current = self.current_slot_config
            self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
                species_id=current.species_id,
                fast_move_id=current.fast_move_id,
                charged_move_ids=current.charged_move_ids,
                is_shadow=current.is_shadow,
                mega_level=event.value,
            )
            self._refresh_modifiers()
            self._refresh_card(self.selected_player, self.selected_slot)
        else:
            return
        self._refresh_validation(show_errors=False)

    def _toggle_shadow(self) -> None:
        species = self.current_species
        if species is None or not species.shadow_eligible:
            return
        current = self.current_slot_config
        self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
            species_id=current.species_id,
            fast_move_id=current.fast_move_id,
            charged_move_ids=current.charged_move_ids,
            is_shadow=not current.is_shadow,
            mega_level=current.mega_level,
        )
        self._refresh_modifiers()
        self._refresh_sprite()
        self._refresh_card(self.selected_player, self.selected_slot)
        self._refresh_validation(show_errors=False)

    @on(Input.Changed, "#edit-species-input")
    def _on_species_changed(self, event: Input.Changed) -> None:
        query = event.value.strip()
        if not query:
            self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig()
            self._hide_suggestions()
            self._load_active_slot_into_inputs()
            self._refresh_card(self.selected_player, self.selected_slot)
            self._refresh_validation(show_errors=False)
            return

        matches = search_species(query, self.game_data.species, limit=8)
        self._show_suggestions("edit-species-input", [(sp.id, sp.name) for sp in matches])

        if matches and query.lower() in (matches[0].name.lower(), matches[0].id.lower()):
            self._apply_species(matches[0])

    @on(Input.Changed, "#edit-fast-input")
    def _on_fast_changed(self, event: Input.Changed) -> None:
        if self.current_species is None:
            return
        query = event.value.strip()
        matches = search_moves(query, self._legal_fast_moves(), limit=8)
        self._show_suggestions("edit-fast-input", [(mv.id, mv.name) for mv in matches])

        if matches and query.lower() in (matches[0].name.lower(), matches[0].id.lower()):
            self._apply_fast_move(matches[0])
        else:
            current = self.current_slot_config
            if current.fast_move_id:
                self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
                    species_id=current.species_id,
                    fast_move_id="",
                    charged_move_ids=current.charged_move_ids,
                    is_shadow=current.is_shadow,
                    mega_level=current.mega_level,
                )
                self._refresh_card(self.selected_player, self.selected_slot)
                self._refresh_validation(show_errors=False)

    @on(Input.Changed, "#edit-cm0-input")
    def _on_cm0_changed(self, event: Input.Changed) -> None:
        self._handle_cm_changed(0, event.value)

    @on(Input.Changed, "#edit-cm1-input")
    def _on_cm1_changed(self, event: Input.Changed) -> None:
        self._handle_cm_changed(1, event.value)

    def _handle_cm_changed(self, cm_slot: int, raw_value: str) -> None:
        if self.current_species is None:
            return
        legal = self._legal_cm0_moves() if cm_slot == 0 else self._legal_cm1_moves()
        query = raw_value.strip()
        input_id = f"edit-cm{cm_slot}-input"
        matches = search_moves(query, legal, limit=8)
        self._show_suggestions(input_id, [(mv.id, mv.name) for mv in matches])

        if matches and query.lower() in (matches[0].name.lower(), matches[0].id.lower()):
            self._apply_charged_move(cm_slot, matches[0])
        else:
            current = self.current_slot_config
            species = self.current_species
            cm0, cm1 = self._normal_cm_ids(current, species)
            had_value = cm0 if cm_slot == 0 else cm1
            if had_value:
                if cm_slot == 0:
                    cm0 = ""
                else:
                    cm1 = ""
                cleaned = self._compose_cm_tuple(
                    cm0,
                    cm1,
                    include_mega=species is not None and species.mega_charged_move is not None,
                    species=species,
                )
                self._teams[self.selected_player][self.selected_slot] = PokemonSlotConfig(
                    species_id=current.species_id,
                    fast_move_id=current.fast_move_id,
                    charged_move_ids=cleaned,
                    is_shadow=current.is_shadow,
                    mega_level=current.mega_level,
                )
                self._refresh_card(self.selected_player, self.selected_slot)
                self._refresh_validation(show_errors=False)

    @on(Input.Submitted)
    def _on_input_submitted(self, event: Input.Submitted) -> None:
        input_id = event.input.id
        if (
            input_id in _AUTOCOMPLETE_INPUT_IDS
            and self._active_ac_input_id == input_id
            and self._ac_candidates
        ):
            self._commit_candidate(input_id, self._ac_candidates[0][0])

    @on(OptionList.OptionSelected, "#edit-suggestions")
    def _on_suggestion_selected(self, event: OptionList.OptionSelected) -> None:
        input_id = self._active_ac_input_id
        option_id = event.option.id
        if input_id is not None and option_id:
            self._commit_candidate(input_id, option_id)
            self.query_one(f"#{input_id}", Input).focus()

    @on(Button.Pressed, "#start-battle-btn")
    def _on_start_button_pressed(self) -> None:
        self.action_start_battle()

    def on_click(self, event: events.Click) -> None:
        widget = event.widget
        if widget is None or widget.id is None:
            return
        if widget.id == "edit-shadow-box":
            self._toggle_shadow()
            event.stop()
            return
        if widget.id.startswith("slot-card-"):
            parts = widget.id.split("-")
            if len(parts) == 4 and parts[2].isdigit() and parts[3].isdigit():
                self.select_slot(int(parts[2]), int(parts[3]))

    def on_key(self, event: events.Key) -> None:
        focused = self.focused
        if not isinstance(focused, Input) or focused.id not in _AUTOCOMPLETE_INPUT_IDS:
            return
        input_id = focused.id

        if event.key == "tab" and self._active_ac_input_id == input_id and self._ac_candidates:
            top_id, top_name = self._ac_candidates[0]
            if focused.value.strip().lower() != top_name.lower():
                self._commit_candidate(input_id, top_id)
                event.prevent_default()
                event.stop()
                return

        if event.key == "down":
            suggestions = self.query_one("#edit-suggestions", OptionList)
            # For move inputs, Down opens the full legal move list even when empty
            if not suggestions.has_class("-visible") and input_id != "edit-species-input":
                if input_id == "edit-fast-input":
                    moves = search_moves(focused.value, self._legal_fast_moves(), limit=8)
                elif input_id == "edit-cm0-input":
                    moves = search_moves(focused.value, self._legal_cm0_moves(), limit=8)
                else:
                    moves = search_moves(focused.value, self._legal_cm1_moves(), limit=8)
                self._show_suggestions(input_id, [(mv.id, mv.name) for mv in moves])

            if suggestions.has_class("-visible") and suggestions.option_count > 0:
                suggestions.focus()
                suggestions.highlighted = 0
                event.stop()

    def action_randomize_teams(self) -> None:
        """Randomize both 3-Pokémon teams & movesets while preserving selected bots."""
        self._hide_suggestions()
        team0, team1 = random_gl_team_slots(self.game_data, rng=self._rng)
        self._teams = [list(team0), list(team1)]
        self._refresh_all_cards()
        self._load_active_slot_into_inputs()
        self._refresh_validation(show_errors=False)

    def action_start_battle(self) -> None:
        """Validate setup and launch/update BattleScreen."""
        self._hide_suggestions()
        error = self._refresh_validation(show_errors=True)
        if error is not None:
            return
        config = self.build_config()
        if self.mode == "edit":
            self.dismiss(config)
        else:
            from pogolab.tui.battle_screen import BattleScreen

            self.app.switch_screen(BattleScreen(self.game_data, config=config))

    def action_cancel_or_dismiss(self) -> None:
        """Dismiss open dropdowns or suggestions, or leave the edit screen."""
        for select in self.query(Select):
            if select.expanded:
                select.expanded = False
                select.focus()
                return
        suggestions = self.query_one("#edit-suggestions", OptionList)
        if suggestions.has_class("-visible"):
            active_id = self._active_ac_input_id
            self._hide_suggestions()
            if active_id is not None:
                self.query_one(f"#{active_id}", Input).focus()
            return
        if self.mode == "edit":
            self.dismiss(None)
        else:
            self.app.pop_screen()
