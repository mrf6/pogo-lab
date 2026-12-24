"""Stable-order Textual Footer widget for the pogolab TUI."""

from __future__ import annotations

from collections import defaultdict
from itertools import groupby

from textual.app import ComposeResult
from textual.binding import Binding
from textual.widgets import Footer
from textual.widgets._footer import FooterKey, FooterLabel, KeyGroup


class StableFooter(Footer):
    """Footer that preserves Screen -> App binding order regardless of focused widget."""

    def compose(self) -> ComposeResult:
        if not self._bindings_ready:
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

        bindings = [
            (binding, enabled, tooltip)
            for key in ordered_keys
            for (_, binding, enabled, tooltip) in (active_bindings[key],)
            if binding.show
        ]
        action_to_bindings: defaultdict[str, list[tuple[Binding, bool, str]]] = defaultdict(list)
        for binding, enabled, tooltip in bindings:
            action_to_bindings[binding.action].append((binding, enabled, tooltip))

        self.styles.grid_size_columns = len(action_to_bindings)

        for group, multi_bindings_iterable in groupby(
            action_to_bindings.values(),
            lambda multi_bindings_: multi_bindings_[0][0].group,
        ):
            multi_bindings = list(multi_bindings_iterable)
            if group is not None and len(multi_bindings) > 1:
                with KeyGroup(classes="-compact" if group.compact else ""):
                    for item in multi_bindings:
                        binding, enabled, tooltip = item[0]
                        yield FooterKey(
                            binding.key,
                            self.app.get_key_display(binding),
                            "",
                            binding.action,
                            disabled=not enabled,
                            tooltip=tooltip or binding.description,
                            classes="-grouped",
                        ).data_bind(compact=Footer.compact)
                yield FooterLabel(group.description)
            else:
                for item in multi_bindings:
                    binding, enabled, tooltip = item[0]
                    yield FooterKey(
                        binding.key,
                        self.app.get_key_display(binding),
                        binding.description,
                        binding.action,
                        disabled=not enabled,
                        tooltip=tooltip,
                    ).data_bind(compact=Footer.compact)
