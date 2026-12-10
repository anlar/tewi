# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for torrent edit dialog."""

import asyncio
from dataclasses import replace

import pytest
from textual.app import App
from textual.widgets import Input

from src.tewi.ui.dialog.torrent.edit import (
    EditTorrentDialog,
    LocationSuggester,
)
from src.tewi.ui.messages import EditTorrentCommand
from tests.tewi.ui.helpers import make_torrent


class EditApp(App):
    def __init__(self, torrents, locations=()) -> None:
        super().__init__()
        self.torrents = torrents
        self.locations = list(locations)
        self.commands = []

    def on_mount(self) -> None:
        self.push_screen(EditTorrentDialog(self.torrents, self.locations))

    def on_edit_torrent_command(self, event: EditTorrentCommand) -> None:
        self.commands.append(event)


@pytest.mark.parametrize(
    "locations,expected",
    [
        (["/a"], "/a"),
        (["/a", "/a"], "/a"),
        # Unchanged location would move second torrent to /a
        (["/a", "/b"], ""),
    ],
)
def test_location_is_prefilled_only_if_shared(locations, expected):
    torrents = [
        replace(make_torrent(str(i)), download_dir=location)
        for i, location in enumerate(locations)
    ]

    async def run() -> None:
        app = EditApp(torrents)
        async with app.run_test() as pilot:
            await pilot.pause()
            location = app.screen.query_one("#location-input", Input)
            assert location.value == expected

            await pilot.press("enter")
            await pilot.pause()

            if expected:
                (command,) = app.commands
                name = "0" if len(torrents) == 1 else None
                assert (command.name, command.location) == (name, expected)
            else:
                assert app.commands == []

    asyncio.run(run())


def suggest(dirs: list[str], value: str) -> str | None:
    return asyncio.run(LocationSuggester(dirs).get_suggestion(value))


@pytest.mark.parametrize(
    "dirs,value,expected",
    [
        # Completes one segment at a time
        (["/mnt/data/movies"], "/m", "/mnt/"),
        (["/mnt/data/movies"], "/mnt/", "/mnt/data/"),
        (["/mnt/data/movies"], "/mnt/d", "/mnt/data/"),
        (["/mnt/data/movies"], "/mnt/data", "/mnt/data/movies"),
        (["/mnt/data/movies"], "/mnt/data/m", "/mnt/data/movies"),
        # Nothing to add or no match
        (["/mnt/data/movies"], "/mnt/data/movies", None),
        (["/mnt/data/movies"], "/srv", None),
        ([], "/", None),
        # Case sensitive
        (["/mnt/Data"], "/mnt/d", None),
        # Most used first
        (["/mnt/a", "/mnt/b", "/mnt/b"], "/mnt/", "/mnt/b"),
        # Segment shared by several dirs wins over single dir
        (["/mnt/x", "/mnt/y/1", "/mnt/y/2"], "/mnt/", "/mnt/y/"),
        # Windows paths
        (["C:\\Downloads\\tv"], "C:\\D", "C:\\Downloads\\"),
    ],
)
def test_location_suggestion(dirs, value, expected):
    assert suggest(dirs, value) == expected


def test_location_suggestion_accepted_with_right():
    torrents = [
        replace(make_torrent("0"), download_dir="/a"),
        replace(make_torrent("1"), download_dir="/b"),
    ]

    async def run() -> None:
        app = EditApp(torrents, ["/mnt/data/movies"])
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("/", "m", "right")
            await pilot.pause()
            location = app.screen.query_one("#location-input", Input)
            assert location.value == "/mnt/"

    asyncio.run(run())
