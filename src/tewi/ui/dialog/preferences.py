# SPDX-FileCopyrightText: 2025 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

from collections.abc import Callable
from typing import Any

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import (
    DataTable,
    Label,
    Static,
    TabbedContent,
    TabPane,
)

from ...torrent.models import ClientPreferences, ClientPreferencesDetail
from ...util.format import print_speed_kb
from ...util.log import log_time
from ..util import plain_text, subtitle_keys


class PreferencesDialog(ModalScreen[None]):
    # Content of first tab, not tab headers (focused by default)
    AUTO_FOCUS = "#speed"

    BINDINGS = [
        Binding("s,1", "open_tab('tab-speed')", "[Navigation] Open Speed"),
        Binding("o,2", "open_tab('tab-other')", "[Navigation] Open Other"),
        Binding("k", "scroll_up", "[Navigation] Scroll up"),
        Binding("j", "scroll_down", "[Navigation] Scroll down"),
        Binding("g", "scroll_top", "[Navigation] Scroll to the top"),
        Binding("G", "scroll_bottom", "[Navigation] Scroll to the bottom"),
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
    def action_scroll_up(self) -> None:
        self._active_content().scroll_up()

    @log_time
    def action_scroll_down(self) -> None:
        self._active_content().scroll_down()

    @log_time
    def action_scroll_top(self) -> None:
        self._active_content().scroll_home()

    @log_time
    def action_scroll_bottom(self) -> None:
        self._active_content().scroll_end()

    @log_time
    def action_close(self) -> None:
        self.dismiss(False)

    @log_time
    @on(TabbedContent.TabActivated)
    def handle_tab_activated(self) -> None:
        self._active_content().focus()

    def _active_content(self) -> Widget:
        """Content of active tab: speed preferences or other ones."""
        if self.query_one(TabbedContent).active == "tab-speed":
            return self.query_one("#speed")
        return self.query_one("#other")


class PreferencesWidget(Static):
    @log_time
    def __init__(self, preferences: ClientPreferencesDetail):
        self.preferences = preferences
        super().__init__()

    @log_time
    def compose(self) -> ComposeResult:
        with TabbedContent():
            with TabPane("[u]S[/]peed", id="tab-speed"):
                with ScrollableContainer(id="speed"):
                    yield from self._box(
                        "Speed Limits (kB/s)",
                        (
                            ("speed_limit_up", "Upload", speed_text),
                            ("speed_limit_down", "Download", speed_text),
                        ),
                    )
                    yield from self._box(
                        "Alternative Speed Limits (kB/s)",
                        (
                            ("alt_speed_up", "Upload", speed_text),
                            ("alt_speed_down", "Download", speed_text),
                        ),
                    )
                    yield from self._box(
                        "Alternative Speed Schedule",
                        (
                            (
                                "alt_speed_schedule_enabled",
                                "Enabled",
                                bool_text,
                            ),
                            ("alt_speed_schedule_begin", "From", time_text),
                            ("alt_speed_schedule_end", "To", time_text),
                            ("alt_speed_schedule_days", "Days", days_text),
                        ),
                    )

            with TabPane("[u]O[/]ther", id="tab-other"):
                yield DataTable(
                    id="other", cursor_type="none", zebra_stripes=True
                )

    @log_time
    def on_mount(self) -> None:
        self.border_title = "Torrent Client Preferences"
        self.border_subtitle = subtitle_keys(
            ("1/S", "Speed"), ("2/O", "Other"), ("X", "Close")
        )

        table = self.query_one(DataTable)
        table.add_columns("Name", "Value")

        for key, value in self.preferences.extra.items():
            table.add_row(plain_text(key), plain_text(value))

    def _box(
        self,
        title: str,
        fields: tuple[tuple[str, str, Callable[[Any], str]], ...],
    ) -> ComposeResult:
        """Box with preferences available in client, none if all aren't.

        Args:
            title: Box title
            fields: ClientPreferences field name, name shown to user and
                function formatting field value, for each preference
        """
        available = [
            (field, name, text(getattr(self.preferences, field)))
            for field, name, text in fields
            if getattr(self.preferences, field) is not None
        ]
        if not available:
            return

        box = Vertical(classes="box")
        box.border_title = title
        with box:
            for field, name, value in available:
                yield PreferenceField(field, name, value)


class PreferenceField(Widget):
    """Preference: name and value."""

    @log_time
    def __init__(self, field: str, name: str, value: str):
        """
        Args:
            field: ClientPreferences field name
            name: Name shown to user
            value: Formatted value
        """
        self.field = field
        self.title = name
        self.value = value
        super().__init__(id=field)

    @log_time
    def compose(self) -> ComposeResult:
        yield Label(f"{self.title}:", classes="name")
        yield Label(self.value, classes="value")


WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def speed_text(speed: int) -> str:
    """Speed in kB/s, or Unlimited."""
    if speed == ClientPreferences.UNLIMITED:
        return "Unlimited"
    return print_speed_kb(speed)


def bool_text(value: bool) -> str:
    return "Yes" if value else "No"


def time_text(minutes: int) -> str:
    """Time of day from minutes after midnight, e.g. 09:30."""
    return f"{minutes // 60:02}:{minutes % 60:02}"


def days_text(days: frozenset[int]) -> str:
    """Schedule days, e.g. Every day, Weekdays or Mon, Wed."""
    if days == frozenset(range(7)):
        return "Every day"
    if days == frozenset(range(5)):
        return "Weekdays"
    if days == frozenset({5, 6}):
        return "Weekends"
    if not days:
        return "Never"
    return ", ".join(WEEKDAYS[d] for d in sorted(days))
