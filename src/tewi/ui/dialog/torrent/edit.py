# SPDX-FileCopyrightText: 2025 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

from collections import Counter
from collections.abc import Iterable
from typing import cast

from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import Input, Label, Static

from tewi.torrent.models import Torrent

from ....util.log import log_time
from ...messages import EditTorrentCommand
from ...util import subtitle_keys


class LocationSuggester(Suggester):
    """Suggests location from known directories one segment at a time.

    Directories come from the torrent client, so suggestions are valid on
    the daemon's filesystem even when it runs on a remote host.
    """

    def __init__(self, dirs: Iterable[str]):
        """
        Args:
            dirs: Known directories, duplicates raise their priority
        """
        super().__init__(case_sensitive=True)
        self.dirs = Counter(d for d in dirs if d)

    async def get_suggestion(self, value: str) -> str | None:
        """Complete value up to the end of the next path segment.

        Args:
            value: Current input value

        Returns:
            The most used matching location or None.
        """
        candidates: Counter[str] = Counter()
        for d, count in self.dirs.items():
            if len(d) > len(value) and d.startswith(value):
                sep = "\\" if "\\" in d and "/" not in d else "/"
                end = d.find(sep, len(value))
                # Separator right at cursor: complete next segment instead
                if end == len(value):
                    end = d.find(sep, end + 1)
                candidates[d if end == -1 else d[: end + 1]] += count

        if not candidates:
            return None

        # Most used first, then shortest
        return min(candidates, key=lambda c: (-candidates[c], len(c)))


class EditTorrentDialog(ModalScreen[None]):
    @log_time
    def __init__(self, torrents: list[Torrent], locations: list[str]):
        """
        Args:
            torrents: Torrents to edit
            locations: Known locations to suggest
        """
        self.torrents = torrents
        self.locations = locations
        super().__init__()

    @log_time
    def compose(self) -> ComposeResult:
        yield EditTorrentWidget(self.torrents, self.locations)


class EditTorrentWidget(Static):
    BINDINGS = [
        Binding("enter", "update", "[Torrent] Update", priority=True),
        Binding("escape", "close", "[Torrent] Close"),
    ]

    @log_time
    def __init__(self, torrents: list[Torrent], locations: list[str]):
        """
        Args:
            torrents: Torrents to edit: several torrents can only be moved
                to new location, keeping their names
            locations: Known locations to suggest
        """
        self.torrents = torrents
        self.locations = locations
        self.edit_name = len(torrents) == 1
        super().__init__()

    @log_time
    def compose(self) -> ComposeResult:
        if self.edit_name:
            yield Label("[bold]Name:[/]")
            yield Input(id="name-input", placeholder="Torrent name...")
        yield Label("[bold]Location:[/]")
        yield Input(
            id="location-input",
            placeholder="Torrent location...",
            suggester=LocationSuggester(self.locations),
        )

    @log_time
    def on_mount(self) -> None:
        # Prefilled only if all torrents have the same location: Enter on
        # empty location does nothing, so unchanged value doesn't move data
        # of other torrents to location of the first one
        location = self.torrents[0].download_dir
        location_input = self.query_one("#location-input", Input)
        if all(t.download_dir == location for t in self.torrents):
            location_input.value = location

        if self.edit_name:
            self.border_title = "Edit torrent"
            self.border_subtitle = subtitle_keys(
                ("Enter", "Update"),
                ("Tab", "Switch field"),
                ("→", "Complete"),
                ("ESC", "Close"),
            )

            name_input = self.query_one("#name-input", Input)
            name_input.value = self.torrents[0].name
            name_input.focus()
        else:
            self.border_title = f"Move {len(self.torrents)} torrents"
            self.border_subtitle = subtitle_keys(
                ("Enter", "Move"), ("→", "Complete"), ("ESC", "Close")
            )

            location_input.focus()

    @log_time
    def action_update(self) -> None:
        location_input = self.query_one("#location-input", Input)
        new_location = location_input.value.strip()

        if not new_location:
            return

        if self.edit_name:
            name_input = self.query_one("#name-input", Input)
            new_name = name_input.value.strip()

            if not new_name:
                return
        else:
            new_name = None

        self.post_message(
            EditTorrentCommand(self.torrents, new_name, new_location)
        )

        cast(ModalScreen[None], self.parent).dismiss()

    @log_time
    def action_close(self) -> None:
        cast(ModalScreen[None], self.parent).dismiss()
