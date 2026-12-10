# SPDX-FileCopyrightText: 2025 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import (
    DataTable,
    Input,
    Label,
    Static,
    TabbedContent,
    TabPane,
)

from ...torrent.models import ClientPreferences, ClientPreferencesDetail
from ...util.format import print_speed_kb
from ...util.log import log_time
from ..messages import Notification, UpdatePreferencesCommand
from ..util import plain_text, subtitle_keys


class PreferencesDialog(ModalScreen[None]):
    # Content of first tab, not tab headers (focused by default)
    AUTO_FOCUS = "#speed"

    BINDINGS = [
        Binding("s,1", "open_tab('tab-speed')", "[Navigation] Open Speed"),
        Binding("o,2", "open_tab('tab-other')", "[Navigation] Open Other"),
        Binding("k", "move_up", "[Navigation] Move up"),
        Binding("j", "move_down", "[Navigation] Move down"),
        Binding("g", "move_top", "[Navigation] Move to the top"),
        Binding("G", "move_bottom", "[Navigation] Move to the bottom"),
        Binding("enter", "edit", "[Preferences] Edit or toggle"),
        Binding("x,escape", "close", "[Navigation] Close"),
    ]

    @log_time
    def __init__(self, preferences: ClientPreferencesDetail):
        """
        Args:
            preferences: Client preferences, fields not available in
                client (None) aren't shown
        """
        self.preferences = preferences
        super().__init__()

    @log_time
    def compose(self) -> ComposeResult:
        yield PreferencesWidget(self.preferences)

    @log_time
    def action_open_tab(self, tab: str) -> None:
        self.query_one(TabbedContent).active = tab

    @log_time
    def action_move_up(self) -> None:
        if self._speed_active():
            self._widget().move_selection(-1)
        else:
            self._active_content().scroll_up()

    @log_time
    def action_move_down(self) -> None:
        if self._speed_active():
            self._widget().move_selection(1)
        else:
            self._active_content().scroll_down()

    @log_time
    def action_move_top(self) -> None:
        if self._speed_active():
            self._widget().select(0)
        else:
            self._active_content().scroll_home()

    @log_time
    def action_move_bottom(self) -> None:
        if self._speed_active():
            widget = self._widget()
            widget.select(len(widget.fields) - 1)
        else:
            self._active_content().scroll_end()

    @log_time
    def action_edit(self) -> None:
        if self._speed_active():
            self._widget().edit()

    @log_time
    def action_close(self) -> None:
        # Escape in editor cancels editing, not closes dialog
        widget = self._widget()
        if widget.editing is not None:
            widget.cancel_edit()
        else:
            self.dismiss()

    @log_time
    @on(TabbedContent.TabActivated)
    def handle_tab_activated(self) -> None:
        self._widget().cancel_edit()
        self._active_content().focus()

    def _widget(self) -> "PreferencesWidget":
        return self.query_one(PreferencesWidget)

    def _speed_active(self) -> bool:
        return self.query_one(TabbedContent).active == "tab-speed"

    def _active_content(self) -> Widget:
        """Content of active tab: speed preferences or other ones."""
        if self._speed_active():
            return self.query_one("#speed")
        return self.query_one("#other")


@dataclass(frozen=True)
class PreferenceType:
    """How preference value is shown and edited."""

    text: Callable[[Any], str]
    """Format value to show."""

    parse: Callable[[str], Any] | None = None
    """Parse edited value, raises ValueError if it's invalid; None if
    value is toggled instead."""

    edit_text: Callable[[Any], str] | None = None
    """Format value to edit, None to edit it as shown."""

    restrict: str | None = None
    """Regex restricting editor input."""

    placeholder: str = ""
    """Editor placeholder."""


class PreferencesWidget(Static):
    @log_time
    def __init__(self, preferences: ClientPreferencesDetail):
        self.preferences = preferences
        self.selected = 0
        self.editing: PreferenceField | None = None
        super().__init__()

    @log_time
    def compose(self) -> ComposeResult:
        with TabbedContent():
            with TabPane("[u]S[/]peed", id="tab-speed"):
                with ScrollableContainer(id="speed"):
                    yield from self._box(
                        "Speed Limits (kB/s)",
                        (
                            ("speed_limit_up", "Upload", SPEED),
                            ("speed_limit_down", "Download", SPEED),
                        ),
                    )
                    yield from self._box(
                        "Alternative Speed Limits (kB/s)",
                        (
                            ("alt_speed_up", "Upload", SPEED),
                            ("alt_speed_down", "Download", SPEED),
                        ),
                    )
                    yield from self._box(
                        "Alternative Speed Schedule",
                        (
                            ("alt_speed_schedule_enabled", "Enabled", BOOL),
                            ("alt_speed_schedule_begin", "From", TIME),
                            ("alt_speed_schedule_end", "To", TIME),
                            ("alt_speed_schedule_days", "Days", DAYS),
                        ),
                    )

            with TabPane("[u]O[/]ther", id="tab-other"):
                yield DataTable(
                    id="other", cursor_type="none", zebra_stripes=True
                )

    @log_time
    def on_mount(self) -> None:
        self.border_title = "Torrent Client Preferences"
        self._update_subtitle()

        table = self.query_one(DataTable)
        table.add_columns("Name", "Value")
        self._fill_table()

        self.select(0)

    @property
    def fields(self) -> list["PreferenceField"]:
        return list(self.query(PreferenceField))

    @log_time
    def select(self, index: int) -> None:
        """Select preference, index is clamped to available ones."""
        fields = self.fields
        if not fields:
            return

        self.selected = max(0, min(index, len(fields) - 1))

        for i, f in enumerate(fields):
            f.set_class(i == self.selected, "-selected")
        fields[self.selected].scroll_visible()

    @log_time
    def move_selection(self, delta: int) -> None:
        self.select(self.selected + delta)

    @log_time
    def edit(self) -> None:
        """Toggle selected preference or open its editor."""
        fields = self.fields
        if not fields:
            return

        field = fields[self.selected]
        if field.type.parse is None:
            self._update(field, not field.value)
        else:
            self.editing = field
            field.start_edit()
            self._update_subtitle()

    @log_time
    def cancel_edit(self) -> None:
        if self.editing is not None:
            self.editing.stop_edit()
            self.editing = None
            self._update_subtitle()
            self.query_one("#speed").focus()

    @log_time
    @on(Input.Submitted)
    def handle_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        field = self.editing
        if field is None or field.type.parse is None:
            return

        try:
            value = field.type.parse(event.value)
        except ValueError as e:
            self.post_message(
                Notification(f"Invalid {field.title}: {e}", "warning")
            )
            return

        self.cancel_edit()
        if value != field.value:
            self._update(field, value)

    @log_time
    def update_preferences(self, preferences: ClientPreferencesDetail) -> None:
        """Show preferences reloaded from client."""
        self.preferences = preferences
        for f in self.fields:
            f.update_value(getattr(preferences, f.field))
        self._fill_table()

    def _update(self, field: "PreferenceField", value: Any) -> None:
        """Send updated preference to client."""
        self.post_message(
            UpdatePreferencesCommand(ClientPreferences(**{field.field: value}))
        )

    def _fill_table(self) -> None:
        table = self.query_one(DataTable)
        table.clear()
        for key, value in self.preferences.extra.items():
            table.add_row(plain_text(key), plain_text(value))

    def _update_subtitle(self) -> None:
        if self.editing is not None:
            self.border_subtitle = subtitle_keys(
                ("Enter", "Save"), ("ESC", "Cancel")
            )
        else:
            self.border_subtitle = subtitle_keys(
                ("1/S", "Speed"),
                ("2/O", "Other"),
                ("J/K", "Move"),
                ("Enter", "Edit"),
                ("X", "Close"),
            )

    def _box(
        self,
        title: str,
        fields: tuple[tuple[str, str, PreferenceType], ...],
    ) -> ComposeResult:
        """Box with preferences available in client, none if all aren't.

        Args:
            title: Box title
            fields: ClientPreferences field name, name shown to user and
                preference type, for each preference
        """
        available = [
            (field, name, type)
            for field, name, type in fields
            if getattr(self.preferences, field) is not None
        ]
        if not available:
            return

        box = Vertical(classes="box")
        box.border_title = title
        with box:
            for field, name, type in available:
                yield PreferenceField(
                    field, name, type, getattr(self.preferences, field)
                )


class PreferenceField(Widget):
    """Preference: name and value, which can be edited."""

    @log_time
    def __init__(self, field: str, name: str, type: PreferenceType, value: Any):
        """
        Args:
            field: ClientPreferences field name
            name: Name shown to user
            type: How value is shown and edited
            value: Preference value
        """
        self.field = field
        self.title = name
        self.type = type
        self.value = value
        super().__init__(id=field)

    @log_time
    def compose(self) -> ComposeResult:
        yield Label(f"{self.title}:", classes="name")
        yield Label(self.type.text(self.value), classes="value")

    @log_time
    def start_edit(self) -> None:
        edit_text = self.type.edit_text or self.type.text
        self.query_one(".value", Label).display = False
        editor = Input(
            edit_text(self.value),
            placeholder=self.type.placeholder,
            restrict=self.type.restrict,
            compact=True,
        )
        self.mount(editor)
        editor.focus()

    @log_time
    def stop_edit(self) -> None:
        self.query(Input).remove()
        self.query_one(".value", Label).display = True

    @log_time
    def update_value(self, value: Any) -> None:
        self.value = value
        self.query_one(".value", Label).update(self.type.text(value))


# Shown abbreviated to first 3 letters, parsed in both forms
WEEKDAYS = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

# Named day sets, without spaces
DAY_SETS = {
    "everyday": frozenset(range(7)),
    "weekdays": frozenset(range(5)),
    "weekends": frozenset({5, 6}),
    "never": frozenset(),
}

# Day sets and single days by name: full or first 3 letters
DAY_NAMES = DAY_SETS | {
    name.lower()[:length]: frozenset({i})
    for i, name in enumerate(WEEKDAYS)
    for length in (3, None)
}


def speed_text(speed: int) -> str:
    """Speed in kB/s, or Unlimited."""
    if speed == ClientPreferences.UNLIMITED:
        return "Unlimited"
    return print_speed_kb(speed)


def speed_edit_text(speed: int) -> str:
    """Speed in whole kB/s, empty if unlimited."""
    if speed == ClientPreferences.UNLIMITED:
        return ""
    return str(round(speed / 1000))


def parse_speed(text: str) -> int:
    """Parse speed in kB/s.

    Args:
        text: Whole kB/s, -1, 0 or empty for unlimited

    Returns:
        Speed in bytes/s or ClientPreferences.UNLIMITED

    Raises:
        ValueError: If text isn't valid speed
    """
    text = text.strip()
    if not text:
        return ClientPreferences.UNLIMITED

    try:
        speed = int(text)
    except ValueError:
        raise ValueError("expected whole number of kB/s") from None

    if speed in (-1, 0):
        return ClientPreferences.UNLIMITED
    if speed < 0:
        raise ValueError("expected -1, 0 or empty for unlimited")
    return speed * 1000


def bool_text(value: bool) -> str:
    return "Yes" if value else "No"


def time_text(minutes: int) -> str:
    """Time of day from minutes after midnight, e.g. 09:30."""
    return f"{minutes // 60:02}:{minutes % 60:02}"


def parse_time(text: str) -> int:
    """Parse time of day.

    Args:
        text: Time as hh:mm or hhmm, e.g. 9:30, 09:30, 930 or 0930

    Returns:
        Minutes after midnight

    Raises:
        ValueError: If text isn't valid time
    """
    match = re.fullmatch(r"(\d{1,2}):?(\d{2})", text.strip())
    if not match:
        raise ValueError("expected time as hh:mm or hhmm")

    hours, minutes = int(match[1]), int(match[2])
    if hours > 23 or minutes > 59:
        raise ValueError("expected time from 00:00 to 23:59")
    return hours * 60 + minutes


def days_text(days: frozenset[int]) -> str:
    """Schedule days, e.g. Everyday, Weekdays or Mon, Wed."""
    for name, day_set in DAY_SETS.items():
        if days == day_set:
            return name.capitalize()
    return ", ".join(WEEKDAYS[d][:3] for d in sorted(days))


def parse_days(text: str) -> frozenset[int]:
    """Parse schedule days (case insensitive).

    Args:
        text: Comma separated day sets (everyday or every day, weekdays,
            weekends, never) and days (mon or monday), e.g. Mon, Wed

    Returns:
        Weekdays, 0 is Monday

    Raises:
        ValueError: If text has unknown days
    """
    tokens = [t.replace(" ", "").lower() for t in text.split(",")]
    tokens = [t for t in tokens if t]
    if not tokens:
        raise ValueError("expected days")

    days: frozenset[int] = frozenset()
    for token in tokens:
        if token not in DAY_NAMES:
            raise ValueError(f"unknown day: {token}")
        days |= DAY_NAMES[token]
    return days


SPEED = PreferenceType(
    speed_text,
    parse_speed,
    speed_edit_text,
    restrict=r"-?\d*",
    placeholder="kB/s, empty for unlimited",
)
BOOL = PreferenceType(bool_text)
TIME = PreferenceType(
    time_text,
    parse_time,
    restrict=r"[\d:]*",
    placeholder="hh:mm or hhmm",
)
DAYS = PreferenceType(
    days_text,
    parse_days,
    placeholder="everyday, weekdays, weekends, mon, tue, ...",
)
