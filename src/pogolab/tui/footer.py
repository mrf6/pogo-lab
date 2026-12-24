"""Stable-order Textual footer widget built strictly on public Textual APIs."""

from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.screen import Screen
from textual.widgets import Static


class FooterItem(Horizontal):
    """Single clickable keybinding entry in ``StableFooter``."""

    def __init__(
        self,
        key: str,
        key_display: str,
        description: str,
        action: str,
        *,
        disabled: bool = False,
        tooltip: str = "",
    ) -> None:
        super().__init__(classes="-disabled" if disabled else "")
        self.key = key
        self.key_display = key_display
        self.description = description
        self.action = action
        self._action_disabled = disabled
        if tooltip:
            self.tooltip = tooltip

    def compose(self) -> ComposeResult:
        yield Static(self.key_display, classes="footer-item-key", markup=False)
        yield Static(self.description, classes="footer-item-desc", markup=False)

    async def on_click(self) -> None:
        if not self._action_disabled:
            await self.app.run_action(self.action)


class StableFooter(Horizontal):
    """Footer that preserves Screen -> App binding order regardless of focused widget."""

    def on_mount(self) -> None:
        self.screen.bindings_updated_signal.subscribe(self, self._on_bindings_changed)

    def _on_bindings_changed(self, _screen: Screen[object]) -> None:
        if self.is_mounted:
            self.call_after_refresh(self.recompose)

    def compose(self) -> ComposeResult:
        if not self.is_attached:
            return
        active_bindings = self.screen.active_bindings

        ordered_keys: list[str] = []
        seen: set[str] = set()
        for source in (self.screen.BINDINGS, self.app.BINDINGS):
            for entry in source:
                raw_key = entry.key if isinstance(entry, Binding) else entry[0]
                for key in raw_key.split(","):
                    key = key.strip()
                    if key in active_bindings and key not in seen:
                        ordered_keys.append(key)
                        seen.add(key)
        for key in active_bindings:
            if key not in seen:
                ordered_keys.append(key)
                seen.add(key)

        seen_actions: set[str] = set()
        for key in ordered_keys:
            _, binding, enabled, tooltip = active_bindings[key]
            if not binding.show or binding.action in seen_actions:
                continue
            seen_actions.add(binding.action)
            yield FooterItem(
                binding.key,
                self.app.get_key_display(binding),
                binding.description,
                binding.action,
                disabled=not enabled,
                tooltip=tooltip or binding.description,
            )
