# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for client calls loading data in background thread."""

import asyncio
import threading
from dataclasses import replace
from types import SimpleNamespace

import pytest
from textual.app import App

from src.tewi.app import MainApp
from src.tewi.torrent.models import (
    ClientError,
    ClientPreferences,
    TorrentFilePriority,
)
from src.tewi.ui.dialog.preferences import PreferencesDialog
from src.tewi.ui.dialog.statistics import StatisticsDialog
from src.tewi.ui.dialog.torrent.add import AddTorrentDialog
from src.tewi.ui.dialog.torrent.category import UpdateTorrentCategoryDialog
from src.tewi.ui.messages import (
    Notification,
    OpenAddTorrentCommand,
    OpenTorrentInfoCommand,
    OpenUpdateTorrentCategoryCommand,
    ToggleFileDownloadCommand,
    UpdatePreferencesCommand,
)
from tests.tewi.ui.helpers import make_torrent

SESSION = {"download_dir": "/data", "download_dir_free_space": 1000}


class FakeClient:
    """Torrent client recording calls with their threads.

    Returns configured result of each method, or raises configured error.
    """

    def __init__(self, results: dict, errors: dict | None = None) -> None:
        self.results = results
        self.errors = errors or {}
        self.calls = []

    def __getattr__(self, name: str):
        def call(*args):
            self.calls.append((name, args, threading.current_thread()))
            if name in self.errors:
                raise self.errors[name]
            return self.results.get(name)

        return call


class ClientCallsApp(App):
    """App running MainApp handlers with fake client; opened screens and
    shown torrent details are recorded, not mounted."""

    run_client_call = MainApp.run_client_call
    run_torrent_action = MainApp.run_torrent_action
    handle_update_preferences_command = (
        MainApp.handle_update_preferences_command
    )
    action_toggle_alt_speed = MainApp.action_toggle_alt_speed
    action_show_statistics = MainApp.action_show_statistics
    action_show_preferences = MainApp.action_show_preferences
    handle_open_update_torrent_category_command = (
        MainApp.handle_open_update_torrent_category_command
    )
    handle_open_add_torrent_command = MainApp.handle_open_add_torrent_command
    handle_toggle_file_download_command = (
        MainApp.handle_toggle_file_download_command
    )
    handle_open_torrent_info_command = MainApp.handle_open_torrent_info_command

    def __init__(self, client: FakeClient, session=None) -> None:
        super().__init__()
        self.client = client
        self.r_session = session
        self.screens = []
        self.shown = []
        self.notifications = []

    def push_screen(self, screen, *args, **kwargs) -> None:
        self.screens.append((screen, threading.current_thread()))

    def show_torrent_info(self, torrent) -> None:
        self.shown.append(("show", torrent, threading.current_thread()))

    def update_torrent_info(self, torrent) -> None:
        self.shown.append(("update", torrent, threading.current_thread()))

    def update_preferences_dialog(self, preferences) -> None:
        self.shown.append(
            ("preferences", preferences, threading.current_thread())
        )

    def on_notification(self, event: Notification) -> None:
        self.notifications.append((event.message, event.severity))


def run_app(client: FakeClient, act, check, session=None) -> None:
    """Run act in app with fake client, then check after workers finish."""

    async def run() -> None:
        app = ClientCallsApp(client, session)
        async with app.run_test() as pilot:
            act(app)
            await app.workers.wait_for_complete()
            await pilot.pause()

            # Client is never called in UI thread
            for _, _, thread in client.calls:
                assert thread is not threading.main_thread()

            check(app)

    asyncio.run(run())


@pytest.mark.parametrize(
    "enabled,message",
    [(True, "Turtle Mode enabled"), (False, "Turtle Mode disabled")],
)
def test_toggle_alt_speed(enabled, message):
    client = FakeClient({"toggle_alt_speed": enabled})

    def act(app) -> None:
        app.action_toggle_alt_speed()

    def check(app) -> None:
        assert [name for name, _, _ in client.calls] == ["toggle_alt_speed"]
        assert app.notifications == [(message, "information")]

    run_app(client, act, check)


@pytest.mark.parametrize(
    "action,method,dialog",
    [
        ("action_show_statistics", "stats", StatisticsDialog),
        ("action_show_preferences", "preferences", PreferencesDialog),
    ],
)
def test_dialog_opened_with_loaded_data(action, method, dialog):
    client = FakeClient({method: {}})

    def act(app) -> None:
        getattr(app, action)()

    def check(app) -> None:
        assert [name for name, _, _ in client.calls] == [method]
        ((screen, thread),) = app.screens
        assert isinstance(screen, dialog)
        assert thread is threading.main_thread()

    run_app(client, act, check)


def test_category_dialog_opened_with_loaded_categories():
    torrents = [make_torrent("a")]
    client = FakeClient({"get_categories": []})

    def act(app) -> None:
        app.handle_open_update_torrent_category_command(
            OpenUpdateTorrentCategoryCommand(torrents)
        )

    def check(app) -> None:
        ((screen, _),) = app.screens
        assert isinstance(screen, UpdateTorrentCategoryDialog)

    run_app(client, act, check)


@pytest.mark.parametrize(
    "action,method,message",
    [
        ("action_toggle_alt_speed", "toggle_alt_speed", "toggle speed limits"),
        ("action_show_statistics", "stats", "load statistics"),
        ("action_show_preferences", "preferences", "load preferences"),
    ],
)
def test_failed_call_shows_warning(action, method, message):
    client = FakeClient({}, {method: ClientError("boom")})

    def act(app) -> None:
        getattr(app, action)()

    def check(app) -> None:
        assert app.screens == []
        assert app.notifications == [(f"Failed to {message}:\nboom", "warning")]

    run_app(client, act, check)


def test_add_dialog_uses_loaded_session():
    client = FakeClient({})

    def act(app) -> None:
        app.handle_open_add_torrent_command(OpenAddTorrentCommand())

    def check(app) -> None:
        assert client.calls == []
        ((screen, _),) = app.screens
        assert isinstance(screen, AddTorrentDialog)
        assert screen.download_dir == "/data"
        assert screen.download_dir_free_space == 1000

    run_app(client, act, check, SESSION)


def test_add_dialog_loads_session_before_first_refresh():
    client = FakeClient({"session": SESSION})

    def act(app) -> None:
        app.handle_open_add_torrent_command(OpenAddTorrentCommand())

    def check(app) -> None:
        assert [(name, args) for name, args, _ in client.calls] == [
            ("session", ([],))
        ]
        ((screen, _),) = app.screens
        assert screen.download_dir == "/data"

    run_app(client, act, check)


def test_torrent_info_shown_after_loading():
    torrent = make_torrent("a")
    client = FakeClient({"torrent": torrent})

    def act(app) -> None:
        app.handle_open_torrent_info_command(OpenTorrentInfoCommand("hash-a"))

    def check(app) -> None:
        assert [(name, args) for name, args, _ in client.calls] == [
            ("torrent", ("hash-a",))
        ]
        assert app.shown == [("show", torrent, threading.main_thread())]

    run_app(client, act, check)


def test_torrent_info_not_shown_if_loading_fails():
    client = FakeClient({}, {"torrent": ClientError("gone")})

    def act(app) -> None:
        app.handle_open_torrent_info_command(OpenTorrentInfoCommand("hash-a"))

    def check(app) -> None:
        assert app.shown == []
        assert app.notifications == [
            ("Failed to load torrent details:\ngone", "warning")
        ]

    run_app(client, act, check)


def test_file_priority_set_then_details_reloaded():
    torrent = make_torrent("a")
    client = FakeClient({"torrent": torrent})

    def act(app) -> None:
        app.handle_toggle_file_download_command(
            ToggleFileDownloadCommand(
                "hash-a", [1, 2], TorrentFilePriority.HIGH
            )
        )

    def check(app) -> None:
        assert [(name, args) for name, args, _ in client.calls] == [
            ("set_file_priority", ("hash-a", [1, 2], TorrentFilePriority.HIGH)),
            ("torrent", ("hash-a",)),
        ]
        assert app.shown == [("update", torrent, threading.main_thread())]

    run_app(client, act, check)


def test_failed_file_priority_doesnt_reload_details():
    client = FakeClient({}, {"set_file_priority": ClientError("boom")})

    def act(app) -> None:
        app.handle_toggle_file_download_command(
            ToggleFileDownloadCommand("hash-a", [1], TorrentFilePriority.LOW)
        )

    def check(app) -> None:
        assert [name for name, _, _ in client.calls] == ["set_file_priority"]
        assert app.shown == []
        assert app.notifications == [
            ("Failed to set file priority:\nboom", "warning")
        ]

    run_app(client, act, check)


@pytest.mark.parametrize(
    "shown_hash,updated",
    [
        ("hash-a", True),
        # Details of other torrent were opened while reloading
        ("hash-b", False),
    ],
)
def test_update_torrent_info_only_for_shown_torrent(shown_hash, updated):
    shown = replace(make_torrent("a"), hash=shown_hash)
    reloaded = replace(make_torrent("a"), name="reloaded")
    panel = SimpleNamespace(r_torrent=shown)
    app = SimpleNamespace(query_one=lambda _: panel)

    MainApp.update_torrent_info(app, reloaded)

    assert panel.r_torrent is (reloaded if updated else shown)


def test_update_torrent_info_without_shown_torrent():
    panel = SimpleNamespace(r_torrent=None)
    app = SimpleNamespace(query_one=lambda _: panel)

    MainApp.update_torrent_info(app, make_torrent("a"))

    assert panel.r_torrent is None


def test_update_preferences_reloads_them():
    prefs = ClientPreferences(speed_limit_up=1000)
    client = FakeClient({"preferences": "reloaded"})

    def act(app) -> None:
        app.handle_update_preferences_command(UpdatePreferencesCommand(prefs))

    def check(app) -> None:
        assert [(n, a) for n, a, _ in client.calls] == [
            ("set_preferences", (prefs,)),
            ("preferences", ()),
        ]
        assert app.shown == [
            ("preferences", "reloaded", threading.main_thread())
        ]
        assert app.notifications == [("Preferences updated", "information")]

    run_app(client, act, check)


def test_update_preferences_failed():
    prefs = ClientPreferences(speed_limit_up=1000)
    client = FakeClient({}, {"set_preferences": ClientError("boom")})

    def act(app) -> None:
        app.handle_update_preferences_command(UpdatePreferencesCommand(prefs))

    def check(app) -> None:
        assert [name for name, _, _ in client.calls] == ["set_preferences"]
        assert app.shown == []
        assert app.notifications == [
            ("Failed to update preferences:\nboom", "warning")
        ]

    run_app(client, act, check)
