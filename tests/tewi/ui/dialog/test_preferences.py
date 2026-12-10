# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for editing preferences in preferences dialog."""

import asyncio
from dataclasses import replace

import pytest
from textual.app import App
from textual.widgets import Input, Label

from src.tewi.torrent.models import ClientPreferences, ClientPreferencesDetail
from src.tewi.ui.dialog.preferences import (
    PreferenceField,
    PreferencesDialog,
    PreferencesWidget,
    days_text,
    parse_days,
    parse_speed,
    parse_time,
)
from src.tewi.ui.messages import Notification, UpdatePreferencesCommand

UNLIMITED = ClientPreferences.UNLIMITED

PREFS = ClientPreferencesDetail(
    speed_limit_up=500_000,
    speed_limit_down=UNLIMITED,
    alt_speed_up=20_000,
    alt_speed_down=50_000,
    alt_speed_schedule_enabled=True,
    alt_speed_schedule_begin=570,
    alt_speed_schedule_end=1020,
    alt_speed_schedule_days=frozenset(range(5)),
    extra={"download-dir": "/data"},
)

# Index of fields in Speed tab
SPEED_UP, SPEED_DOWN, ENABLED, BEGIN, DAYS = 0, 1, 4, 5, 7


@pytest.mark.parametrize(
    "text,speed",
    [
        ("", UNLIMITED),
        ("  ", UNLIMITED),
        ("0", UNLIMITED),
        ("-1", UNLIMITED),
        ("500", 500_000),
        (" 1 ", 1000),
    ],
)
def test_parse_speed(text, speed):
    assert parse_speed(text) == speed


@pytest.mark.parametrize("text", ["-2", "1.5", "abc", "-"])
def test_parse_speed_invalid(text):
    with pytest.raises(ValueError):
        parse_speed(text)


@pytest.mark.parametrize(
    "text,minutes",
    [
        ("00:00", 0),
        ("9:30", 570),
        ("09:30", 570),
        ("23:59", 1439),
        ("0000", 0),
        ("930", 570),
        ("0930", 570),
        ("2359", 1439),
    ],
)
def test_parse_time(text, minutes):
    assert parse_time(text) == minutes


@pytest.mark.parametrize(
    "text",
    ["", "24:00", "12:60", "9", "9:3", "a:bc", "2400", "1260", "93", "12345"],
)
def test_parse_time_invalid(text):
    with pytest.raises(ValueError):
        parse_time(text)


@pytest.mark.parametrize(
    "text,days",
    [
        ("Every day", set(range(7))),
        ("everyday", set(range(7))),
        ("WEEKDAYS", {0, 1, 2, 3, 4}),
        ("weekends", {5, 6}),
        ("never", set()),
        ("Mon", {0}),
        ("sunday", {6}),
        ("Mon, Wed", {0, 2}),
        ("weekends, fri,", {4, 5, 6}),
    ],
)
def test_parse_days(text, days):
    assert parse_days(text) == frozenset(days)


@pytest.mark.parametrize(
    "days,text",
    [
        (set(range(7)), "Everyday"),
        ({0, 1, 2, 3, 4}, "Weekdays"),
        ({5, 6}, "Weekends"),
        (set(), "Never"),
        ({0, 2}, "Mon, Wed"),
    ],
)
def test_days_text(days, text):
    assert days_text(frozenset(days)) == text
    # Shown days are prefilled in editor, so they are parsed back
    assert parse_days(text) == frozenset(days)


@pytest.mark.parametrize("text", ["", ",", "mo", "holiday", "mon, xyz"])
def test_parse_days_invalid(text):
    with pytest.raises(ValueError):
        parse_days(text)


class PreferencesApp(App):
    def __init__(self, prefs: ClientPreferencesDetail = PREFS) -> None:
        super().__init__()
        self.prefs = prefs
        self.commands = []
        self.notifications = []

    def on_mount(self) -> None:
        self.push_screen(PreferencesDialog(self.prefs))

    def on_update_preferences_command(
        self, event: UpdatePreferencesCommand
    ) -> None:
        self.commands.append(event.preferences)

    def on_notification(self, event: Notification) -> None:
        self.notifications.append((event.message, event.severity))


def run_dialog(test, prefs: ClientPreferencesDetail = PREFS) -> None:
    """Run test(app, pilot) with preferences dialog open."""

    async def run() -> None:
        app = PreferencesApp(prefs)
        async with app.run_test(size=(120, 50)) as pilot:
            await pilot.pause()
            await test(app, pilot)

    asyncio.run(run())


def widget(app) -> PreferencesWidget:
    return app.screen.query_one(PreferencesWidget)


def selected(app) -> str:
    (field,) = app.screen.query("PreferenceField.-selected")
    return field.field


async def select(pilot, index: int) -> None:
    await pilot.press("g", *["j"] * index)


def test_move_selection():
    async def test(app, pilot) -> None:
        assert selected(app) == "speed_limit_up"

        await pilot.press("j")
        assert selected(app) == "speed_limit_down"

        await pilot.press("k", "k")
        assert selected(app) == "speed_limit_up"

        await pilot.press("G")
        assert selected(app) == "alt_speed_schedule_days"

        await pilot.press("j")
        assert selected(app) == "alt_speed_schedule_days"

        await pilot.press("g")
        assert selected(app) == "speed_limit_up"

    run_dialog(test)


def test_toggle():
    async def test(app, pilot) -> None:
        await select(pilot, ENABLED)
        await pilot.press("enter")
        await pilot.pause()

        assert app.commands == [
            ClientPreferences(alt_speed_schedule_enabled=False)
        ]
        assert not app.screen.query(Input)

    run_dialog(test)


@pytest.mark.parametrize(
    "index,prefilled,typed,expected",
    [
        (SPEED_UP, "500", "250", ClientPreferences(speed_limit_up=250_000)),
        (SPEED_UP, "500", "", ClientPreferences(speed_limit_up=UNLIMITED)),
        (SPEED_DOWN, "", "100", ClientPreferences(speed_limit_down=100_000)),
        (
            BEGIN,
            "09:30",
            "8:15",
            ClientPreferences(alt_speed_schedule_begin=495),
        ),
        (
            DAYS,
            "Weekdays",
            "mon, Fri",
            ClientPreferences(alt_speed_schedule_days=frozenset({0, 4})),
        ),
    ],
)
def test_edit(index, prefilled, typed, expected):
    async def test(app, pilot) -> None:
        await select(pilot, index)
        await pilot.press("enter")
        await pilot.pause()

        editor = app.screen.query_one(Input)
        assert editor.value == prefilled
        assert editor.has_focus

        editor.value = ""
        await pilot.press(*typed, "enter")
        await pilot.pause()

        assert app.commands == [expected]
        assert not app.screen.query(Input)
        assert widget(app).editing is None

    run_dialog(test)


def test_edit_keys_are_typed():
    """Dialog keys typed in editor don't move selection or close it."""

    async def test(app, pilot) -> None:
        await select(pilot, DAYS)
        await pilot.press("enter")
        editor = app.screen.query_one(Input)
        editor.value = ""

        await pilot.press(*"jkgGxso12")
        assert editor.value == "jkgGxso12"
        assert selected(app) == "alt_speed_schedule_days"
        assert isinstance(app.screen, PreferencesDialog)

    run_dialog(test)


def test_edit_unchanged():
    async def test(app, pilot) -> None:
        await pilot.press("enter", "enter")
        await pilot.pause()

        assert app.commands == []
        assert not app.screen.query(Input)

    run_dialog(test)


def test_edit_invalid():
    async def test(app, pilot) -> None:
        await select(pilot, DAYS)
        await pilot.press("enter")
        app.screen.query_one(Input).value = "holiday"
        await pilot.press("enter")
        await pilot.pause()

        assert app.commands == []
        assert app.notifications == [
            ("Invalid Days: unknown day: holiday", "warning")
        ]
        # Editor stays open to fix value
        assert app.screen.query_one(Input).value == "holiday"

    run_dialog(test)


def test_escape_cancels_edit():
    async def test(app, pilot) -> None:
        await pilot.press("enter")
        await pilot.press("escape")
        await pilot.pause()

        assert app.commands == []
        assert not app.screen.query(Input)
        assert isinstance(app.screen, PreferencesDialog)

        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, PreferencesDialog)

    run_dialog(test)


def test_update_preferences():
    async def test(app, pilot) -> None:
        widget(app).update_preferences(
            replace(PREFS, speed_limit_up=UNLIMITED, extra={"a": "b"})
        )
        await pilot.pause()

        field = app.screen.query_one("#speed_limit_up", PreferenceField)
        assert field.value == UNLIMITED
        assert str(field.query_one(".value", Label).render()) == "Unlimited"

    run_dialog(test)


def test_only_available_fields():
    """Clients without alt speed (Deluge, rTorrent) edit limits only."""
    prefs = ClientPreferencesDetail(
        speed_limit_down=UNLIMITED, speed_limit_up=UNLIMITED
    )

    async def test(app, pilot) -> None:
        assert len(app.screen.query(PreferenceField)) == 2

        await pilot.press("G")
        assert selected(app) == "speed_limit_down"

    run_dialog(test, prefs)
