# pogo-lab

A Python project for Pokémon GO rankings and simulations. The initial focus is a
PvP IV rank checker and battle simulation, with longer-term goals of exploring
reinforcement learning and large-scale raid simulations.

## Development

Prerequisites: [uv](https://docs.astral.sh/uv/), Python 3.12+, CMake 3.18+, and a C++20 compiler (for the native battle engine extension). uv can install Python if a compatible interpreter is not already available.

```sh
uv sync --locked
source .venv/bin/activate  # macOS/Linux
pre-commit install

# Or, without activating the virtual environment:
uv run pre-commit install
```

Run the checks locally:

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run pre-commit run --all-files
```

Use `uv add <package>` to add a runtime dependency or `uv add --dev <package>`
for a development dependency. Commit changes to both `pyproject.toml` and
`uv.lock`. The virtual environment in `.venv/` is local and is not committed.

## Usage

Launch the interactive TUI:

```sh
uv run pogolab
```

Keybindings:
- `1` (or `Enter`) on Home: open Rank Checker
- `2` on Home: open Battle Setup (team & bot editor)
- `Tab` in Pokémon / Move search: autocomplete the top prefix match
- `Shift+Tab`: cycle PvP league (Great, Ultra, Master)
- `Ctrl+B`: toggle Best Buddy max level (Lv 50 / Lv 51)
- `Ctrl+F`: cycle IV floor preset (Wild, Friend, Raid/Egg, Lucky)
- `Ctrl+R` in Battle Setup / Edit: randomize both 3v3 teams (preserves selected bots)
- `Ctrl+Enter` in Battle Setup / Edit: start or apply battle with the configured teams
- `p` / `Left` / `Right` / `Up` / `Down` in Battle Sim: play/pause, scrub turns, and adjust playback speed
- `Tab` in Battle Sim: toggle battle turn log
- `Ctrl+E` in Battle Sim: edit teams, movesets, and bots
- `Ctrl+N` in Battle Sim: restart battle with current teams (fresh RNG seed)
- `Esc`: dismiss autocomplete, cancel edit, or return to Home
- `Ctrl+C`: quit

## Roadmap

- Shared Pokémon GO data and stat mechanics
- PvP IV rankings and battle simulation
- Reinforcement learning experiments and raid simulation

## Acknowledgments

Special thanks to the open-source projects and communities that inspired the development of `pogo-lab`:

- [PvPoke](https://github.com/pvpoke/pvpoke) — a driving force in the Pokémon GO Battle League community and the primary inspiration for this project, as well as a foundational reference for Pokémon GO data and PvP battle simulation mechanics.
- [PokéAPI](https://github.com/PokeAPI/pokeapi) and [PokeAPI/sprites](https://github.com/PokeAPI/sprites) — source of the Pokémon sprite assets used to build `data/sprites.json`.

## License & Disclaimer

The source code in this repository is licensed under the [MIT License](LICENSE).

Pokémon, Pokémon GO, and all related names, game data, and sprite assets in `data/` are excluded from the MIT License and remain copyright © The Pokémon Company, Nintendo, Creatures Inc., GAME FREAK inc., and Scopely Explore (formerly Niantic). `pogo-lab` is an independent, non-commercial open-source project and is not affiliated with, endorsed by, or sponsored by any of these entities.
