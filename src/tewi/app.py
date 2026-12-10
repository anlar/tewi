# SPDX-FileCopyrightText: 2024 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

import argparse
import sys
from collections.abc import Callable
from datetime import datetime
from time import time
from typing import Any

import shtab
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.reactive import reactive
from textual.theme import BUILTIN_THEMES, Theme
from textual.widgets import ContentSwitcher

from .config import (
    TrackSetAction,
    TrackSetBooleanAction,
    create_default_config,
    get_available_profiles,
    get_config_path,
    load_config,
    merge_config_with_args,
    positive_int,
    profile_name,
)
from .search.manager import (
    AVAILABLE_PROVIDERS,
    DEFAULT_ENABLED_PROVIDERS,
    PROVIDER_ALIASES,
    SearchClient,
    print_available_providers,
)
from .theme import ThemeConfigError, build_custom_themes
from .torrent.factory import (
    ClientCapability,
    TlsOptions,
    create_client,
    split_host_scheme,
)
from .torrent.models import (
    ClientError,
    ClientPreferencesDetail,
    ClientSession,
    Torrent,
    TorrentDetail,
)
from .ui.dialog.confirm import ConfirmDialog
from .ui.dialog.help import HelpDialog
from .ui.dialog.preferences import PreferencesDialog, PreferencesWidget
from .ui.dialog.search.query import WebSearchQueryDialog
from .ui.dialog.statistics import StatisticsDialog
from .ui.dialog.torrent.add import AddTorrentDialog
from .ui.dialog.torrent.category import UpdateTorrentCategoryDialog
from .ui.dialog.torrent.edit import EditTorrentDialog
from .ui.dialog.torrent.filter import FilterDialog
from .ui.dialog.torrent.filter_name import FilterNameDialog
from .ui.dialog.torrent.filter_tag import FilterTagDialog
from .ui.dialog.torrent.label import UpdateTorrentLabelsDialog
from .ui.dialog.torrent.search import SearchDialog
from .ui.dialog.torrent.sort import SortOrderDialog
from .ui.messages import (
    AddTorrentCommand,
    AddTorrentFromWebSearchCommand,
    ChangeTorrentPriorityCommand,
    ClearFiltersCommand,
    Confirm,
    CopyToClipboardCommand,
    EditTorrentCommand,
    FilterNameUpdatedEvent,
    FilterTagUpdatedEvent,
    FilterUpdatedEvent,
    MarksChangedEvent,
    Notification,
    OpenAddTorrentCommand,
    OpenEditTorrentCommand,
    OpenFilterCommand,
    OpenFilterNameCommand,
    OpenFilterTagCommand,
    OpenSearchCommand,
    OpenSortOrderCommand,
    OpenTorrentInfoCommand,
    OpenTorrentListCommand,
    OpenUpdateTorrentCategoryCommand,
    OpenUpdateTorrentLabelsCommand,
    PageChangedEvent,
    ReannounceTorrentCommand,
    RemoveTorrentCommand,
    SearchCompletedEvent,
    SearchStateChangedEvent,
    SortOrderUpdatedEvent,
    StartAllTorrentsCommand,
    StopAllTorrentsCommand,
    ToggleFileDownloadCommand,
    ToggleTorrentCommand,
    TorrentLabelsUpdatedEvent,
    TorrentRemovedEvent,
    TorrentTrashedEvent,
    TrashTorrentCommand,
    UpdatePreferencesCommand,
    UpdateTorrentCategoryCommand,
    VerifyTorrentCommand,
    WebSearchQuerySubmitted,
)
from .ui.models import (
    FilterOption,
    FilterState,
    TagType,
    count_tags,
    default_sort_keys,
    filter_options,
    filter_torrents,
    get_filter_by_id,
    parse_filter,
    sort_torrents,
)
from .ui.panel.details import TorrentInfoPanel
from .ui.panel.info import InfoPanel
from .ui.panel.listview import TorrentListViewPanel
from .ui.panel.state import StatePanel
from .ui.panel.websearch import TorrentWebSearch
from .util import clipboard
from .util.format import print_size
from .util.log import get_logger, init_logger, log_time
from .util.misc import is_http_url, is_torrent_link, strip_control_chars
from .util.redact import redact_secrets
from .version import __version__

logger = get_logger()

DEFAULT_THEME = "textual-dark"

# Built-in Textual actions that are never used by Tewi itself, but could
# harm user if triggered by markup injected in remote data
UNSAFE_ACTIONS = {"simulate_key", "suspend_process"}

# Built-in Textual actions that are bound to keys without parameters, but
# could harm user if called with parameters (e.g. screenshot overwriting
# arbitrary file)
UNSAFE_ACTIONS_WITH_PARAMS = {"screenshot"}

# CLI options holding secrets, masked when options are logged
SECRET_OPTIONS = {"password", "jackett_api_key", "prowlarr_api_key"}

# Number of torrent names listed in remove confirmation
CONFIRM_MAX_NAMES = 3

# Number of errors listed when adding several torrents fails
ADD_MAX_ERRORS = 3

# Max size of text copied to clipboard (bytes): terminals and multiplexers
# silently drop larger OSC 52 sequences (base64 adds 1/3, tmux accepts up
# to 1 MiB)
CLIPBOARD_MAX_SIZE = 512 * 1024


def count_message(count: int, single: str, multi: str) -> str:
    """Return message for one torrent, or for several ones.

    Messages are complete text, not format strings, as they may include
    text from torrent client (e.g. category name).

    Args:
        count: Number of torrents
        single: Message for one torrent
        multi: Message for several torrents
    """
    return single if count == 1 else multi


def confirm_names(torrents: list[Torrent]) -> list[str]:
    """Return names of first torrents to list in confirmation."""
    names = [t.name for t in torrents[:CONFIRM_MAX_NAMES]]

    if len(torrents) > CONFIRM_MAX_NAMES:
        names.append(f"and {len(torrents) - CONFIRM_MAX_NAMES} more")

    return names


# Core UI panels


class MainApp(App):
    ENABLE_COMMAND_PALETTE = False

    CSS_PATH = "app.tcss"

    BINDINGS = [
        Binding("t", "toggle_alt_speed", "[Speed] Toggle limits"),
        Binding("S", "show_statistics", "[Info] Statistics"),
        Binding("P", "show_preferences", "[App] Preferences"),
        Binding("w", "open_websearch_clean", "[Search] Web search (clean)"),
        Binding("W", "open_websearch", "[Search] Web search"),
        Binding('"', "screenshot", "[App] Screenshot", priority=True),
        Binding("T", "change_theme", "[UI] Theme"),
        Binding("?", "help", "[App] Help"),
        Binding("q", "quit", "[App] Quit", priority=True),
    ]

    r_torrents: list[Torrent] | None = reactive(None)
    r_session = reactive(None)
    r_page = reactive(None)
    r_search = reactive(None)
    r_marks = reactive(None)

    r_connected = reactive(True)
    r_connected_ts = reactive(time)
    r_connected_error_ts = reactive(None)

    r_sort_keys = reactive(default_sort_keys)
    r_filter_state = reactive(None)

    last_search_query = None
    last_search_indexers = None
    last_search_categories = None
    last_search_preset = None

    @log_time
    def __init__(
        self,
        client_type: str,
        host: str,
        port: str,
        path: str,
        username: str,
        password: str,
        view_mode: str,
        refresh_interval: int,
        page_size: int,
        test_mode: int,
        version: str,
        jackett_url: str,
        jackett_api_key: str,
        jackett_multi: bool,
        prowlarr_url: str,
        prowlarr_api_key: str,
        prowlarr_multi: bool,
        bitmagnet_url: str,
        search_query: str,
        filter_option: FilterOption,
        filter_tags: dict[TagType, str],
        badge_max_count: int,
        badge_max_length: int,
        search_default_mode: str,
        search_timeout: int,
        search_providers: list[str] | None = None,
        search_hide_zero_seeders: bool = False,
        search_presets: list | None = None,
        search_default_preset: str | None = None,
        theme: str = DEFAULT_THEME,
        custom_themes: list[Theme] | None = None,
        tls: TlsOptions | None = None,
    ):
        super().__init__()

        logger.info(f"Initializing Tewi application v{version}")
        logger.info(f"Client configuration: {client_type} at {host}:{port}")

        self.title = "Tewi"
        for custom_theme in custom_themes or []:
            self.register_theme(custom_theme)
        self.theme = theme

        self.view_mode = view_mode
        self.refresh_interval = refresh_interval
        self.page_size = page_size
        self.test_mode = test_mode
        self.badge_max_count = badge_max_count
        self.badge_max_length = badge_max_length

        self.tewi_version = version
        self.initial_search_query = search_query
        self.search_hide_zero_seeders = search_hide_zero_seeders
        self.search_default_mode = search_default_mode
        self.search_presets = search_presets or []
        self.search_default_preset = search_default_preset

        self.c_type = client_type
        self.c_host = host
        self.c_port = port

        self.client = create_client(
            client_type=self.c_type,
            host=self.c_host,
            port=self.c_port,
            path=path,
            username=username,
            password=password,
            tls=tls,
        )

        self.search = SearchClient(
            jackett_url,
            jackett_api_key,
            jackett_multi,
            prowlarr_url,
            prowlarr_api_key,
            prowlarr_multi,
            bitmagnet_url,
            search_timeout,
            enabled_providers=search_providers,
        )

        self.filter_option = filter_option
        self.filter_name = ""
        # Category/label name per tag type. Replaced, not changed in place,
        # as it's read by worker thread loading torrents
        self.filter_tags = self.supported_filter_tags(filter_tags)
        # All torrents before filtering, to list categories/labels
        self.all_torrents: list[Torrent] = []
        self.r_filter_state = FilterState(
            self.filter_option,
            0,
            self.filter_name,
            tuple(self.filter_tags.items()),
        )

        logger.info("Application initialization completed")

    @log_time
    def supported_tag_types(self) -> list[TagType]:
        """Get tag types supported by torrent client.

        Returns:
            Tag types (category, label) supported by torrent client
        """
        return [t for t in TagType if self.client.capable(t.capability)]

    @log_time
    def supported_filter_tags(
        self, filter_tags: dict[TagType, str]
    ) -> dict[TagType, str]:
        """Drop filters by category/label not supported by torrent client.

        They are ignored instead of failing, so the same config file can be
        used with different clients.

        Args:
            filter_tags: Category/label name per tag type

        Returns:
            Filters by tag types supported by torrent client
        """
        supported = self.supported_tag_types()

        for tag_type, name in filter_tags.items():
            if tag_type not in supported:
                logger.warning(
                    f"Ignore filter by {tag_type.value.lower()} '{name}': "
                    f"not supported by {self.c_type}"
                )

        return {t: n for t, n in filter_tags.items() if t in supported}

    @log_time
    def compose(self) -> ComposeResult:
        logger.info("Composing UI components")
        meta = self.client.meta()
        yield InfoPanel(
            self.tewi_version,
            meta["name"],
            meta["version"],
            # Scheme is shown as TLS badge
            split_host_scheme(self.c_host, TlsOptions())[0],
            self.c_port,
            self.client.connection_security(),
        ).data_bind(
            r_connected=MainApp.r_connected,
            r_connected_ts=MainApp.r_connected_ts,
            r_connected_error_ts=MainApp.r_connected_error_ts,
        )

        with Horizontal():
            with ContentSwitcher(initial="torrent-list"):
                yield TorrentListViewPanel(
                    id="torrent-list",
                    page_size=self.page_size,
                    view_mode=self.view_mode,
                    capability_set_priority=self.client.capable(
                        ClientCapability.SET_PRIORITY
                    ),
                    capability_label=self.client.capable(
                        ClientCapability.LABEL
                    ),
                    capability_category=self.client.capable(
                        ClientCapability.CATEGORY
                    ),
                    badge_max_count=self.badge_max_count,
                    badge_max_length=self.badge_max_length,
                ).data_bind(r_torrents=MainApp.r_torrents)
                yield TorrentInfoPanel(
                    capability_torrent_id=self.client.capable(
                        ClientCapability.TORRENT_ID
                    ),
                    id="torrent-info",
                )
                yield TorrentWebSearch(
                    id="torrent-websearch",
                    hide_zero_seeders=self.search_hide_zero_seeders,
                    default_mode=self.search_default_mode,
                )

        yield StatePanel().data_bind(
            r_session=MainApp.r_session,
            r_sort_keys=MainApp.r_sort_keys,
            r_filter_state=MainApp.r_filter_state,
            r_page=MainApp.r_page,
            r_search=MainApp.r_search,
            r_marks=MainApp.r_marks,
        )

    @log_time
    def on_mount(self) -> None:
        logger.info("Application mounted, starting initial data load")
        self.load_tdata()
        logger.info(f"Setting up refresh interval: {self.refresh_interval}s")
        self.set_interval(self.refresh_interval, self.load_tdata)

        # Auto-start web search if query provided via CLI
        if self.initial_search_query:
            logger.info(
                f"Auto-starting web search with query: "
                f"{self.initial_search_query}"
            )
            self.post_message(
                WebSearchQuerySubmitted(self.initial_search_query)
            )

        self.query_one(TorrentListViewPanel).focus()
        logger.info("Application startup completed")

    @log_time
    def on_unmount(self) -> None:
        logger.info("Tewi application shutdown")

    @log_time
    @work(exclusive=True, thread=True)
    async def load_tdata(self) -> None:
        logger.debug("Start loading data from torrent client...")

        current_pane = self.query_one(ContentSwitcher).current

        try:
            if current_pane == "torrent-list":
                if self.test_mode:
                    torrents = self.client.torrents_test(self.test_mode)
                else:
                    torrents = self.client.torrents()

                # Load session with full list of torrents (before filtering)
                session = self.client.session(torrents)
                all_torrents = torrents
                # Torrents hidden by filter keep their marks
                torrent_hashes = {t.hash for t in torrents}

                # Filters are read once, as UI thread may change them while
                # loading, so state shows filters which were applied
                filter_option = self.filter_option
                filter_name = self.filter_name
                filter_tags = self.filter_tags

                torrents = filter_torrents(
                    torrents, filter_option, filter_name, filter_tags
                )

                filter_state = FilterState(
                    filter_option,
                    len(torrents),
                    filter_name,
                    tuple(filter_tags.items()),
                )

                sort_torrents(torrents, self.r_sort_keys)

                logger.info(f"Loaded {len(torrents)} torrents from client")

                self.call_from_thread(
                    self.set_tdata_list,
                    torrents,
                    torrent_hashes,
                    all_torrents,
                    session,
                    filter_state,
                )
            elif current_pane == "torrent-info":
                info_panel = self.query_one(TorrentInfoPanel)
                torrent = self.client.torrent(info_panel.r_torrent.hash)

                logger.info(f"Loaded torrent ID = {torrent.id} from client")

                self.call_from_thread(self.set_tdata_info, torrent)
        except Exception as e:
            logger.warning(f"Failed to load data from torrent client: {e}")
            self.call_from_thread(self.set_connection_status, False)
            return

        self.call_from_thread(self.set_connection_status, True)

    @log_time
    def set_connection_status(self, connected: bool) -> None:
        self.r_connected = connected
        if connected:
            self.r_connected_ts = datetime.now()
        else:
            self.r_connected_error_ts = datetime.now()

    @log_time
    def set_tdata_info(self, torrent: Torrent) -> None:
        self.query_one(TorrentInfoPanel).r_torrent = torrent

    @log_time
    def set_tdata_list(
        self,
        torrents: list[Torrent],
        torrent_hashes: set[str],
        all_torrents: list[Torrent],
        session,
        filter_state: FilterState,
    ) -> None:
        # Before updating list, so it isn't drawn with removed marks
        self.query_one(TorrentListViewPanel).drop_missing_marks(torrent_hashes)
        self.all_torrents = all_torrents
        self.r_torrents = torrents
        self.r_session = session
        self.r_filter_state = filter_state

    @log_time
    def action_toggle_alt_speed(self) -> None:
        def notify(alt_speed_enabled: bool) -> None:
            if alt_speed_enabled:
                self.post_message(Notification("Turtle Mode enabled"))
            else:
                self.post_message(Notification("Turtle Mode disabled"))

        self.run_client_call(
            self.client.toggle_alt_speed,
            notify,
            "Failed to toggle speed limits",
        )

    @log_time
    def action_show_statistics(self) -> None:
        self.run_client_call(
            self.client.stats,
            lambda stats: self.push_screen(StatisticsDialog(stats)),
            "Failed to load statistics",
        )

    @log_time
    def action_show_preferences(self) -> None:
        self.run_client_call(
            self.client.preferences,
            lambda prefs: self.push_screen(PreferencesDialog(prefs)),
            "Failed to load preferences",
        )

    @log_time
    def action_help(self) -> None:
        self.push_screen(HelpDialog(self.screen.active_bindings.values()))

    @log_time
    def action_open_websearch_clean(self) -> None:
        """Open web search dialog with clean state (no pre-filled data)."""
        self.push_screen(
            WebSearchQueryDialog(
                presets=self.search_presets,
                default_preset=self.search_default_preset,
            )
        )

    @log_time
    def action_open_websearch(self) -> None:
        """Open web search dialog with last search query and selections."""
        self.push_screen(
            WebSearchQueryDialog(
                self.last_search_query,
                self.last_search_indexers,
                self.last_search_categories,
                presets=self.search_presets,
                restore_preset=self.last_search_preset,
            )
        )

    @log_time
    @on(Notification)
    def handle_notification(self, event: Notification) -> None:
        timeout = 3 if event.severity == "information" else 5

        # Messages may include remote text (e.g. errors returned by
        # torrent client or search provider), so they are shown literally
        # without control characters, and URLs in them (e.g. download
        # links) may contain API keys
        self.notify(
            message=strip_control_chars(redact_secrets(event.message)),
            severity=event.severity,
            timeout=timeout,
            markup=False,
        )

    @log_time
    @on(Confirm)
    def handle_confirm(self, event: Confirm) -> None:
        self.push_screen(
            ConfirmDialog(
                message=event.message,
                description=event.description,
                items=event.items,
            ),
            event.check_quit,
        )

    @log_time
    @on(OpenSortOrderCommand)
    def handle_open_sort_order_command(
        self, event: OpenSortOrderCommand
    ) -> None:
        self.push_screen(SortOrderDialog(self.r_sort_keys))

    @log_time
    @on(OpenFilterCommand)
    def handle_open_filter_command(self, event: OpenFilterCommand) -> None:
        self.push_screen(FilterDialog(self.supported_tag_types()))

    @log_time
    @on(OpenFilterTagCommand)
    def handle_open_filter_tag_command(
        self, event: OpenFilterTagCommand
    ) -> None:
        current = self.filter_tags.get(event.tag_type)

        self.push_screen(
            FilterTagDialog(
                event.tag_type,
                count_tags(self.all_torrents, event.tag_type, current),
                current,
            )
        )

    @log_time
    @on(OpenFilterNameCommand)
    def handle_open_filter_name_command(
        self, event: OpenFilterNameCommand
    ) -> None:
        self.push_screen(FilterNameDialog())

    @log_time
    @on(OpenSearchCommand)
    def handle_open_search(self, event: OpenSearchCommand) -> None:
        self.push_screen(SearchDialog())

    @log_time
    @on(AddTorrentCommand)
    def handle_add_torrent_command(self, event: AddTorrentCommand) -> None:
        self.add_torrent(event.value, "New torrent was added")

    @work(thread=True, group="add_torrent")
    def add_torrent(self, value: str, success_message: str) -> None:
        """Add torrent in background thread.

        Adding may download torrent file from URL (with redirects), which
        would block UI if done in message handler.

        Value may contain several torrents, one per line (e.g. magnet links
        copied from torrent list): they are added one by one, as clients
        would read whole text as single link.
        """
        values = [v.strip() for v in value.splitlines() if v.strip()]
        values = values or [value]

        errors = []
        for v in values:
            try:
                self.client.add_torrent(v)
            except ClientError as e:
                errors.append(str(e))
            except FileNotFoundError:
                errors.append(f"File not found {v}")

        if len(values) == 1:
            if errors:
                self.post_message(
                    Notification(
                        f"Failed to add torrent:\n{errors[0]}", "warning"
                    )
                )
            else:
                self.post_message(Notification(success_message))
        elif errors:
            shown = errors[:ADD_MAX_ERRORS]
            if len(errors) > ADD_MAX_ERRORS:
                shown.append(f"and {len(errors) - ADD_MAX_ERRORS} more")

            added = len(values) - len(errors)
            self.post_message(
                Notification(
                    f"Added {added} of {len(values)} torrents, "
                    f"failed {len(errors)}:\n" + "\n".join(shown),
                    "warning",
                )
            )
        else:
            self.post_message(
                Notification(f"{len(values)} new torrents were added")
            )

    def copy_to_clipboard(self, text: str) -> None:
        """Copy text to clipboard, also used by Textual (e.g. copying
        selected text in input).

        Args:
            text: Text to copy
        """
        self.copy_text(text, None)

    @log_time
    @on(CopyToClipboardCommand)
    def handle_copy_to_clipboard_command(
        self, event: CopyToClipboardCommand
    ) -> None:
        size = len(event.text.encode())
        if size > CLIPBOARD_MAX_SIZE:
            self.post_message(
                Notification(
                    f"Failed to copy {event.description}:\n"
                    f"too large for clipboard ({print_size(size)})",
                    "warning",
                )
            )
            return

        self.copy_text(event.text, event.description)

    def copy_text(self, text: str, description: str | None) -> None:
        """Copy text to terminal clipboard and system clipboard.

        Terminal clipboard (OSC 52) works over SSH, but not every terminal
        supports it, so text is also put to system clipboard when it is
        the one user works with: not in SSH session or textual-serve
        (it would be clipboard of machine running Tewi).

        Args:
            text: Text to copy
            description: What is copied, to notify about result (no
                notification if not set)
        """
        # Terminal clipboard (OSC 52)
        App.copy_to_clipboard(self, text)

        if not self.is_web and clipboard.is_available():
            self.copy_to_system_clipboard(text, description)
        elif description is not None:
            self.post_message(
                Notification(f"Sent {description} to terminal clipboard")
            )

    @work(thread=True, group="clipboard")
    def copy_to_system_clipboard(
        self, text: str, description: str | None
    ) -> None:
        """Copy text to system clipboard in background thread.

        Clipboard helper program (e.g. xclip) may not respond, which would
        block UI if done in message handler.

        Args:
            text: Text to copy
            description: What is copied, to notify about result (no
                notification if not set)
        """
        copied = clipboard.copy(text)

        if description is None:
            return

        # Text is already sent to terminal clipboard, but terminal may
        # not support it, so it's reported separately
        if copied:
            self.post_message(Notification(f"Copied {description}"))
        else:
            self.post_message(
                Notification(f"Sent {description} to terminal clipboard")
            )

    @work(thread=True, group="torrent_action")
    def run_torrent_action(
        self,
        action: Callable[[], None],
        success_message: str,
        failure_message: str,
        on_success: Callable[[], None] | None = None,
    ) -> None:
        """Run torrent client call in background thread.

        Client calls may take long (slow daemon, actions sending request
        per torrent, moving data), which would block UI if done in message
        handler.

        Args:
            action: Client call to run
            success_message: Notification shown when call succeeds
            failure_message: Notification shown with error when call fails
            on_success: Callback run in UI thread when call succeeds
        """
        try:
            action()
        except Exception as e:
            logger.warning(f"{failure_message}: {e}")
            self.post_message(
                Notification(f"{failure_message}:\n{e}", "warning")
            )
            return

        if on_success is not None:
            self.call_from_thread(on_success)

        self.post_message(Notification(success_message))

    @work(thread=True, group="torrent_action")
    def run_client_call(
        self,
        call: Callable[[], Any],
        on_success: Callable[[Any], None],
        failure_message: str,
    ) -> None:
        """Run torrent client call in background thread and pass its
        result to callback in UI thread.

        Used for calls loading data to show (e.g. dialog opened with data
        from client), which would block UI if done in message handler.

        Args:
            call: Client call to run
            on_success: Callback run in UI thread with call result
            failure_message: Notification shown with error when call fails
        """
        try:
            result = call()
        except Exception as e:
            logger.warning(f"{failure_message}: {e}")
            self.post_message(
                Notification(f"{failure_message}:\n{e}", "warning")
            )
            return

        self.call_from_thread(on_success, result)

    @log_time
    @on(OpenUpdateTorrentLabelsCommand)
    def handle_open_update_torrent_labels_command(
        self, event: OpenUpdateTorrentLabelsCommand
    ) -> None:
        self.push_screen(UpdateTorrentLabelsDialog(event.torrents))

    @log_time
    @on(OpenEditTorrentCommand)
    def handle_open_edit_torrent_command(
        self, event: OpenEditTorrentCommand
    ) -> None:
        # Torrent locations, so most used are suggested first
        locations = [t.download_dir for t in self.all_torrents]
        if self.r_session is not None:
            locations.append(self.r_session["download_dir"])

        self.push_screen(EditTorrentDialog(event.torrents, locations))

    @log_time
    @on(VerifyTorrentCommand)
    def handle_verify_torrent_command(
        self, event: VerifyTorrentCommand
    ) -> None:
        count = len(event.torrent_hashes)

        self.run_torrent_action(
            lambda: self.client.verify_torrent(event.torrent_hashes),
            count_message(
                count,
                "Torrent sent to verification",
                f"{count} torrents sent to verification",
            ),
            "Failed to verify torrent",
        )

    @log_time
    @on(ReannounceTorrentCommand)
    def handle_reannounce_torrent_command(
        self, event: ReannounceTorrentCommand
    ) -> None:
        count = len(event.torrent_hashes)

        self.run_torrent_action(
            lambda: self.client.reannounce_torrent(event.torrent_hashes),
            count_message(
                count,
                "Torrent reannounce started",
                f"Reannounce started for {count} torrents",
            ),
            "Failed to reannounce torrent",
        )

    @log_time
    @on(ChangeTorrentPriorityCommand)
    def handle_change_torrent_priority_command(
        self, event: ChangeTorrentPriorityCommand
    ) -> None:
        # Cycle: None/0 -> 1 (high) -> -1 (low) -> 0 (normal) -> 1...
        if event.current_priority is None or event.current_priority == 0:
            new_priority = 1
            priority_label = "High"
        elif event.current_priority == 1:
            new_priority = -1
            priority_label = "Low"
        else:  # -1
            new_priority = 0
            priority_label = "Normal"

        count = len(event.torrent_hashes)

        self.run_torrent_action(
            lambda: self.client.set_priority(
                event.torrent_hashes, new_priority
            ),
            count_message(
                count,
                f"Torrent priority set to {priority_label}",
                f"Priority of {count} torrents set to {priority_label}",
            ),
            "Failed to set torrent priority",
        )

    @log_time
    @on(ToggleFileDownloadCommand)
    def handle_toggle_file_download_command(
        self, event: ToggleFileDownloadCommand
    ) -> None:
        def set_file_priority() -> TorrentDetail:
            self.client.set_file_priority(
                event.torrent_hash, event.file_ids, event.priority
            )
            # Reload torrent details to show updated file priorities
            return self.client.torrent(event.torrent_hash)

        self.run_client_call(
            set_file_priority,
            self.update_torrent_info,
            "Failed to set file priority",
        )

    @log_time
    def update_torrent_info(self, torrent: TorrentDetail) -> None:
        """Show reloaded torrent details, unless details of other torrent
        were opened while loading."""
        panel = self.query_one(TorrentInfoPanel)
        if panel.r_torrent is not None and panel.r_torrent.hash == torrent.hash:
            panel.r_torrent = torrent

    @log_time
    @on(SearchCompletedEvent)
    def handle_search_completed_event(
        self, event: SearchCompletedEvent
    ) -> None:
        self.query_one(TorrentListViewPanel).search_torrent(event.search_term)

    @log_time
    @on(TorrentLabelsUpdatedEvent)
    def handle_torrent_labels_updated_event(
        self, event: TorrentLabelsUpdatedEvent
    ) -> None:
        labels = [x.strip() for x in event.value.split(",") if x.strip()]

        if len(event.torrent_hashes) == 1:
            count_label = "1 torrent"
        else:
            count_label = f"{len(event.torrent_hashes)} torrents"

        if len(labels) > 0:
            message = (
                f"Updated torrent labels ({count_label}):\n{','.join(labels)}"
            )
        else:
            message = f"Removed torrent labels ({count_label})"

        self.run_torrent_action(
            lambda: self.client.update_labels(event.torrent_hashes, labels),
            message,
            "Failed to update torrent labels",
        )

    @log_time
    @on(EditTorrentCommand)
    def handle_edit_torrent_command(self, event: EditTorrentCommand) -> None:
        def edit() -> None:
            for torrent in event.torrents:
                # Without new name (moving several torrents) each keeps
                # its own one
                name = torrent.name if event.name is None else event.name
                self.client.edit_torrent(torrent.hash, name, event.location)

        count = len(event.torrents)

        self.run_torrent_action(
            edit,
            count_message(
                count,
                "Torrent updated successfully",
                f"{count} torrents moved",
            ),
            "Failed to update torrent",
        )

    @log_time
    @on(OpenUpdateTorrentCategoryCommand)
    def handle_open_update_torrent_category_command(
        self, event: OpenUpdateTorrentCategoryCommand
    ) -> None:
        self.run_client_call(
            self.client.get_categories,
            lambda categories: self.push_screen(
                UpdateTorrentCategoryDialog(event.torrents, categories)
            ),
            "Failed to load categories",
        )

    @log_time
    @on(UpdateTorrentCategoryCommand)
    def handle_update_torrent_category_command(
        self, event: UpdateTorrentCategoryCommand
    ) -> None:
        category_name = event.category if event.category else "None"
        count = len(event.torrent_hashes)

        self.run_torrent_action(
            lambda: self.client.set_category(
                event.torrent_hashes, event.category
            ),
            count_message(
                count,
                f"Category set to: {category_name}",
                f"Category of {count} torrents set to: {category_name}",
            ),
            "Failed to set category",
        )

    @log_time
    @on(UpdatePreferencesCommand)
    def handle_update_preferences_command(
        self, event: UpdatePreferencesCommand
    ) -> None:
        # Reloaded, so dialog shows values as stored by client
        self.run_torrent_action(
            lambda: self.client.set_preferences(event.preferences),
            "Preferences updated",
            "Failed to update preferences",
            on_success=lambda: self.run_client_call(
                self.client.preferences,
                self.update_preferences_dialog,
                "Failed to load preferences",
            ),
        )

    @log_time
    def update_preferences_dialog(
        self, preferences: ClientPreferencesDetail
    ) -> None:
        """Show reloaded preferences in dialog, if it's still open."""
        for widget in self.screen.query(PreferencesWidget):
            widget.update_preferences(preferences)

    @log_time
    @on(SortOrderUpdatedEvent)
    def handle_sort_order_updated_event(
        self, event: SortOrderUpdatedEvent
    ) -> None:
        self.r_sort_keys = event.sort_keys

        if event.notify:
            orders = ", ".join(
                f"{k.order.name} {'ASC' if k.is_asc else 'DESC'}"
                for k in event.sort_keys
            )
            self.post_message(Notification(f"Selected sort order: {orders}"))

    @log_time
    @on(FilterUpdatedEvent)
    def handle_filter_updated_event(self, event: FilterUpdatedEvent) -> None:
        self.filter_option = event.filter_option

        self.post_message(
            Notification(f"Selected filter: {event.filter_option.name}")
        )

    @log_time
    @on(FilterNameUpdatedEvent)
    def handle_filter_name_updated_event(
        self, event: FilterNameUpdatedEvent
    ) -> None:
        self.filter_name = event.name.strip()

        if self.filter_name:
            self.post_message(
                Notification(f"Filter by name: {self.filter_name}")
            )
        else:
            self.post_message(Notification("Filter by name cleared"))

    @log_time
    @on(FilterTagUpdatedEvent)
    def handle_filter_tag_updated_event(
        self, event: FilterTagUpdatedEvent
    ) -> None:
        type_name = event.tag_type.value.lower()

        if event.name is not None:
            self.filter_tags = {**self.filter_tags, event.tag_type: event.name}
            self.post_message(
                Notification(f"Filter by {type_name}: {event.name}")
            )
        else:
            self.filter_tags = {
                k: v for k, v in self.filter_tags.items() if k != event.tag_type
            }
            self.post_message(Notification(f"Filter by {type_name} cleared"))

    @log_time
    @on(ClearFiltersCommand)
    def handle_clear_filters_command(self, event: ClearFiltersCommand) -> None:
        self.filter_option = get_filter_by_id("all")
        self.filter_name = ""
        self.filter_tags = {}

        self.post_message(Notification("Filters cleared"))

    @log_time
    @on(PageChangedEvent)
    def handle_page_changed_event(self, event: PageChangedEvent) -> None:
        self.r_page = event.state

    @log_time
    @on(MarksChangedEvent)
    def handle_marks_changed_event(self, event: MarksChangedEvent) -> None:
        self.r_marks = event.state

    @log_time
    @on(SearchStateChangedEvent)
    def handle_search_state_changed_event(
        self, event: SearchStateChangedEvent
    ) -> None:
        if event.current and event.total:
            self.r_search = f" Found: {event.current} / {event.total} "
        else:
            self.r_search = None

    # refactored

    @log_time
    @on(OpenTorrentInfoCommand)
    def handle_open_torrent_info_command(
        self, event: OpenTorrentInfoCommand
    ) -> None:
        self.run_client_call(
            lambda: self.client.torrent(event.torrent_hash),
            self.show_torrent_info,
            "Failed to load torrent details",
        )

    @log_time
    def show_torrent_info(self, torrent: TorrentDetail) -> None:
        logger.info(f"Switching to torrent info view for hash: {torrent.hash}")

        self.query_one(ContentSwitcher).current = "torrent-info"
        self.query_one(TorrentInfoPanel).r_torrent = torrent
        # Ensure that correct tab is opened,
        # because tab panel stores previously selected tab.
        self.query_one(TorrentInfoPanel).open_default_tab()

    @log_time
    @on(OpenTorrentListCommand)
    def handle_open_torrent_list_command(
        self, event: OpenTorrentListCommand
    ) -> None:
        logger.info("Switching to torrent list view")
        self.query_one(ContentSwitcher).current = "torrent-list"
        # Focus on the torrent list when returning from other panels
        self.query_one(TorrentListViewPanel).focus()

    @log_time
    @on(OpenAddTorrentCommand)
    def handle_open_add_torrent_command(
        self, event: OpenAddTorrentCommand
    ) -> None:
        def open_dialog(session: ClientSession) -> None:
            self.push_screen(
                AddTorrentDialog(
                    session["download_dir"],
                    session["download_dir_free_space"],
                )
            )

        # Session is loaded with torrent list on every refresh, it's
        # requested only if dialog is opened before first refresh
        if self.r_session is not None:
            open_dialog(self.r_session)
        else:
            # Torrent counts aren't used by dialog
            self.run_client_call(
                lambda: self.client.session([]),
                open_dialog,
                "Failed to load session",
            )

    @log_time
    @on(ToggleTorrentCommand)
    def handle_toggle_torrent_command(
        self, event: ToggleTorrentCommand
    ) -> None:
        hashes = [t.hash for t in event.torrents]
        count = len(hashes)

        # Several torrents are started if any of them is stopped, so they
        # end up in the same state
        if any(t.status == "stopped" for t in event.torrents):
            self.run_torrent_action(
                lambda: self.client.start_torrent(hashes),
                count_message(
                    count, "Torrent started", f"{count} torrents started"
                ),
                "Failed to start torrent",
            )
        else:
            self.run_torrent_action(
                lambda: self.client.stop_torrent(hashes),
                count_message(
                    count, "Torrent stopped", f"{count} torrents stopped"
                ),
                "Failed to stop torrent",
            )

    @log_time
    @on(RemoveTorrentCommand)
    def handle_remove_torrent_command(
        self, event: RemoveTorrentCommand
    ) -> None:
        # Torrents are chosen when key is pressed: list refresh while
        # dialog is open doesn't change what is removed
        hashes = [t.hash for t in event.torrents]
        count = len(hashes)

        def check_quit(confirmed: bool | None) -> None:
            if confirmed:
                self.run_torrent_action(
                    lambda: self.client.remove_torrent(
                        hashes, delete_data=False
                    ),
                    count_message(
                        count, "Torrent removed", f"{count} torrents removed"
                    ),
                    "Failed to remove torrent",
                    on_success=lambda: self.query_one(
                        TorrentListViewPanel
                    ).post_message(TorrentRemovedEvent(hashes)),
                )

        message = count_message(
            count, "Remove torrent?", f"Remove {count} torrents?"
        )
        description = count_message(
            count,
            "Once removed, continuing the "
            "transfer will require the torrent file. "
            "Are you sure you want to remove it?",
            "Once removed, continuing the "
            "transfer will require the torrent files. "
            "Are you sure you want to remove them?",
        )

        self.post_message(
            Confirm(
                message=message,
                description=description,
                check_quit=check_quit,
                items=confirm_names(event.torrents),
            )
        )

    @log_time
    @on(TrashTorrentCommand)
    def handle_trash_torrent_command(self, event: TrashTorrentCommand) -> None:
        # Torrents are chosen when key is pressed: list refresh while
        # dialog is open doesn't change what is removed
        hashes = [t.hash for t in event.torrents]
        count = len(hashes)

        def check_quit(confirmed: bool | None) -> None:
            if confirmed:
                self.run_torrent_action(
                    lambda: self.client.remove_torrent(
                        hashes, delete_data=True
                    ),
                    count_message(
                        count,
                        "Torrent and its data removed",
                        f"{count} torrents and their data removed",
                    ),
                    "Failed to remove torrent and its data",
                    on_success=lambda: self.query_one(
                        TorrentListViewPanel
                    ).post_message(TorrentTrashedEvent(hashes)),
                )

        message = count_message(
            count,
            "Remove torrent and delete data?",
            f"Remove {count} torrents and delete data?",
        )
        description = count_message(
            count,
            "All data downloaded for this torrent "
            "will be deleted. Are you sure you "
            "want to remove it?",
            "All data downloaded for these torrents "
            "will be deleted. Are you sure you "
            "want to remove them?",
        )

        self.post_message(
            Confirm(
                message=message,
                description=description,
                check_quit=check_quit,
                items=confirm_names(event.torrents),
            )
        )

    @log_time
    @on(StartAllTorrentsCommand)
    def handle_start_all_torrents_command(
        self, event: StartAllTorrentsCommand
    ) -> None:
        def check_quit(confirmed: bool | None) -> None:
            if confirmed:
                self.run_torrent_action(
                    self.client.start_all_torrents,
                    "All torrents started",
                    "Failed to start all torrents",
                )

        message = "Start all torrents?"
        description = (
            "All torrents will be started. Are you sure you want to start them?"
        )

        self.post_message(
            Confirm(
                message=message, description=description, check_quit=check_quit
            )
        )

    @log_time
    @on(StopAllTorrentsCommand)
    def handle_stop_all_torrents_command(
        self, event: StopAllTorrentsCommand
    ) -> None:
        def check_quit(confirmed: bool | None) -> None:
            if confirmed:
                self.run_torrent_action(
                    self.client.stop_all_torrents,
                    "All torrents stopped",
                    "Failed to stop all torrents",
                )

        message = "Stop all torrents?"
        description = (
            "All torrents will be stopped. Are you sure you want to stop them?"
        )

        self.post_message(
            Confirm(
                message=message, description=description, check_quit=check_quit
            )
        )

    @log_time
    @on(WebSearchQuerySubmitted)
    def handle_websearch_query_submitted(
        self, event: WebSearchQuerySubmitted
    ) -> None:
        logger.info(f"Starting web search with query: '{event.query}'")
        # Save executed search parameters to use on next search
        self.last_search_query = event.query
        self.last_search_indexers = event.selected_indexers
        self.last_search_categories = event.selected_categories
        self.last_search_preset = event.selected_preset
        # Switch to results panel
        logger.info("Switching to web search results view")
        self.query_one(ContentSwitcher).current = "torrent-websearch"
        # Execute search with query and selected indexers
        self.query_one(TorrentWebSearch).execute_search(
            event.query, event.selected_indexers, event.selected_categories
        )

    @log_time
    @on(AddTorrentFromWebSearchCommand)
    def handle_add_torrent_from_websearch_command(
        self, event: AddTorrentFromWebSearchCommand
    ) -> None:
        # Link comes from search provider, so only magnet and HTTP(S)
        # links are accepted: anything else would be read as local file
        # path and uploaded to torrent client
        if not is_torrent_link(event.magnet_link):
            logger.warning(
                f"Rejected link from web search: {event.magnet_link!r}"
            )
            self.post_message(
                Notification(
                    "Failed to add torrent:\n"
                    "Search provider returned unsupported link",
                    "warning",
                )
            )
            return

        self.add_torrent(
            event.magnet_link, "New torrent was added from web search"
        )

    def open_url(self, url: str, *, new_tab: bool = True) -> None:
        """Open URL in web browser, only HTTP(S) URLs are allowed.

        Used for all links, which may come from remote data (e.g. search
        results and torrent details from search providers): other schemes
        or file paths could open local files or custom URL handlers.
        """
        if not is_http_url(url):
            logger.warning(f"Rejected opening non-HTTP(S) URL: {url!r}")
            self.post_message(
                Notification("Only HTTP(S) links can be opened", "warning")
            )
            return

        super().open_url(url.strip(), new_tab=new_tab)

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Check if an action may run."""
        if action == "toggle_alt_speed":
            return self.client.capable(ClientCapability.TOGGLE_ALT_SPEED)

        # Defense in depth against markup injected in remote data, like
        # "[@click=app.screenshot('../.bashrc')]", which runs action
        # on mouse click (remote data must never be parsed as markup)
        if action in UNSAFE_ACTIONS or (
            action in UNSAFE_ACTIONS_WITH_PARAMS and parameters
        ):
            logger.warning(f"Blocked unsafe action: {action}{parameters}")
            return False

        return True


def _setup_argument_parser(version: str) -> argparse.ArgumentParser:
    """Set up and return the argument parser."""
    p = argparse.ArgumentParser(
        prog="tewi",
        description="Text-based interface for BitTorrent clients "
        "(Transmission, qBittorrent, Deluge, and rTorrent)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    shtab.add_argument_to(p, "--print-completion")

    # Actions
    add_torrent_arg = p.add_argument(
        "-a",
        "--add-torrent",
        type=str,
        metavar="PATH_OR_MAGNET",
        help="Add torrent from file path or magnet link and exit",
    )
    add_torrent_arg.complete = shtab.FILE
    p.add_argument(
        "-s",
        "--search",
        type=str,
        metavar="QUERY",
        help="Start web search with the given query",
    )
    p.add_argument(
        "--create-config",
        action="store_true",
        help="Create default configuration file (if it doesn't exist) and exit",
    )

    # Client
    p.add_argument(
        "--client-type",
        type=str,
        default="transmission",
        choices=["transmission", "qbittorrent", "deluge", "rtorrent"],
        action=TrackSetAction,
        help="Type of BitTorrent client to connect to",
    )
    p.add_argument(
        "--host",
        type=str,
        default="localhost",
        action=TrackSetAction,
        help="BitTorrent daemon host for connection",
    )
    p.add_argument(
        "--port",
        type=str,
        default="9091",
        action=TrackSetAction,
        help="BitTorrent daemon port for connection",
    )
    p.add_argument(
        "--path",
        type=str,
        action=TrackSetAction,
        help="RPC path for Transmission (default: /transmission/rpc), "
        "base JSON path for Deluge (default: /json) "
        "or XML-RPC path for rTorrent over HTTP, e.g. /RPC2 "
        "(default: connect directly via SCGI)",
    )
    p.add_argument(
        "--username",
        type=str,
        action=TrackSetAction,
        help="BitTorrent daemon username for connection",
    )
    p.add_argument(
        "--password",
        type=str,
        action=TrackSetAction,
        help="BitTorrent daemon password for connection (visible to other "
        "users in process list and saved in shell history, prefer password "
        "option in config file)",
    )
    p.add_argument(
        "--tls",
        default=False,
        action=TrackSetBooleanAction,
        help="Connect to BitTorrent daemon over HTTPS (default: off; "
        "host with https:// prefix enables it too)",
    )
    p.add_argument(
        "--tls-verify",
        default=True,
        action=TrackSetBooleanAction,
        help="Verify BitTorrent daemon TLS certificate (default: on)",
    )
    ca_cert_arg = p.add_argument(
        "--ca-cert",
        type=str,
        metavar="FILE",
        action=TrackSetAction,
        help="CA certificate (or self-signed daemon certificate) "
        "file to trust for TLS connection",
    )
    ca_cert_arg.complete = shtab.FILE

    # UI
    p.add_argument(
        "--view-mode",
        type=str,
        default="card",
        choices=["card", "compact", "oneline"],
        action=TrackSetAction,
        help="View mode for torrents in list",
    )
    theme_arg = p.add_argument(
        "--theme",
        type=str,
        default=DEFAULT_THEME,
        metavar="THEME",
        action=TrackSetAction,
        help="Color theme (see --themes for available values)",
    )
    # Themes are resolved at completion time to include custom themes
    # from config file
    theme_arg.complete = shtab.cmd("tewi --themes")
    p.add_argument(
        "--themes",
        action="store_true",
        help="List available themes (one per line) and exit",
    )
    p.add_argument(
        "--page-size",
        type=positive_int,
        default=1000,
        action=TrackSetAction,
        help="Number of torrents displayed per page",
    )
    filter_arg = p.add_argument(
        "--filter",
        type=str,
        default="all",
        action=TrackSetAction,
        help="Filter torrents: comma-separated state "
        f"({', '.join(f.id for f in filter_options)}), category:NAME and "
        "label:NAME, e.g. seeding,label:hd",
    )
    # Completes single state or prefix, as values aren't fixed choices
    filter_arg.complete = shtab.cmd(
        "echo "
        + " ".join([f.id for f in filter_options] + ["category:", "label:"])
    )
    p.add_argument(
        "--badge-max-count",
        type=int,
        default=3,
        action=TrackSetAction,
        help="Maximum number of badges (category and labels) "
        "to display (-1: unlimited, 0: none, 1+: count)",
    )
    p.add_argument(
        "--badge-max-length",
        type=int,
        default=10,
        action=TrackSetAction,
        help="Maximum length of badge (category or label) text"
        "(0: unlimited, 1+: truncate with …)",
    )
    p.add_argument(
        "--refresh-interval",
        type=positive_int,
        default=5,
        action=TrackSetAction,
        help="Refresh interval (in seconds) for loading data from daemon",
    )

    # Search
    p.add_argument(
        "--jackett-url",
        type=str,
        default="http://localhost:9117",
        action=TrackSetAction,
        help="URL of your Jackett instance",
    )
    p.add_argument(
        "--jackett-api-key",
        type=str,
        action=TrackSetAction,
        help="API key for Jackett authentication",
    )
    p.add_argument(
        "--jackett-multi",
        action="store_true",
        default=False,
        help="Enable multi-indexer mode: load all Jackett indexers "
        "individually in search dialog (default: use single 'all' endpoint)",
    )
    p.add_argument(
        "--prowlarr-url",
        type=str,
        default="http://localhost:9696",
        action=TrackSetAction,
        help="URL of your Prowlarr instance",
    )
    p.add_argument(
        "--prowlarr-api-key",
        type=str,
        default="http://localhost:3333",
        action=TrackSetAction,
        help="API key for Prowlarr authentication",
    )
    p.add_argument(
        "--prowlarr-multi",
        action="store_true",
        default=False,
        help="Enable multi-indexer mode: load all Prowlarr indexers "
        "individually in search dialog (default: use single 'all' endpoint)",
    )
    p.add_argument(
        "--bitmagnet-url",
        type=str,
        action=TrackSetAction,
        help="URL of your Bitmagnet instance",
    )
    p.add_argument(
        "--search-providers",
        type=str,
        nargs="*",
        choices=[*AVAILABLE_PROVIDERS, *PROVIDER_ALIASES],
        default=list(DEFAULT_ENABLED_PROVIDERS),
        action=TrackSetAction,
        help="Space-separated list of enabled search providers. "
        "Order matters: first providers take priority when deduplicating",
    )
    p.add_argument(
        "--list-search-providers",
        action="store_true",
        help="List available search providers and exit",
    )
    p.add_argument(
        "--search-hide-zero-seeders",
        action="store_true",
        default=False,
        help="Hide search results with zero seeders",
    )
    p.add_argument(
        "--search-default-mode",
        type=str,
        choices=["standard", "compact"],
        default="standard",
        action=TrackSetAction,
        help="Default view mode for search results",
    )
    p.add_argument(
        "--search-default-preset",
        type=str,
        default=None,
        action=TrackSetAction,
        help="Name of the preset to select by default in search dialog",
    )
    p.add_argument(
        "--search-timeout",
        type=positive_int,
        default=30,
        metavar="SECONDS",
        action=TrackSetAction,
        help="Maximum time in seconds to wait for search results",
    )

    # Profiles
    profile_arg = p.add_argument(
        "--profile",
        type=profile_name,
        action=TrackSetAction,
        help="Load configuration profile from tewi-PROFILE.conf",
    )
    # Profiles are resolved at completion time, so the generated
    # completion script stays valid when profiles are added or removed
    profile_arg.complete = shtab.cmd("tewi --profiles")
    p.add_argument(
        "--profiles",
        action="store_true",
        help="List available configuration profiles (one per line) and exit",
    )

    # Other
    p.add_argument(
        "--log-level",
        type=str,
        default="info",
        choices=["debug", "info", "warning", "error", "critical"],
        action=TrackSetAction,
        help="Set logging level",
    )
    p.add_argument(
        "--log-size",
        type=positive_int,
        default=10,
        metavar="MB",
        action=TrackSetAction,
        help="Max size per log file in MB (up to 3 backups kept)",
    )
    p.add_argument(
        "--version",
        action="version",
        version="%(prog)s " + version,
        help="Show version and exit",
    )

    # Hidden
    p.add_argument(
        "--test-mode", type=int, default=None, help=argparse.SUPPRESS
    )

    return p


def _loggable_args(args: argparse.Namespace) -> argparse.Namespace:
    """Copy of CLI options with secrets masked, safe to write to log."""
    return argparse.Namespace(
        **{
            key: "***" if key in SECRET_OPTIONS and value else value
            for key, value in vars(args).items()
        }
    )


def _tls_options(args) -> TlsOptions:
    """Build TLS settings for torrent client from CLI/config options."""
    return TlsOptions(
        enabled=args.tls, verify=args.tls_verify, ca_cert=args.ca_cert
    )


def _handle_add_torrent_mode(args) -> None:
    """Handle non-interactive add-torrent mode."""
    try:
        client = create_client(
            client_type=args.client_type,
            host=args.host,
            port=args.port,
            path=args.path,
            username=args.username,
            password=args.password,
            tls=_tls_options(args),
        )
        client.add_torrent(args.add_torrent)
        print(
            f"Successfully added torrent to {args.client_type} daemon "
            f"at {args.host}:{args.port}"
        )
        sys.exit(0)
    except ClientError as e:
        print(f"Failed to add torrent: {e}", file=sys.stderr)
        sys.exit(1)
    except FileNotFoundError:
        print(
            f"Failed to add torrent: File not found {args.add_torrent}",
            file=sys.stderr,
        )
        sys.exit(1)
    except Exception as e:
        print(f"Failed to add torrent: {e}", file=sys.stderr)
        sys.exit(1)


def _handle_profiles_command():
    """Handle --profiles command to print profile names, one per line."""
    for profile in get_available_profiles():
        print(profile)
    sys.exit(0)


def _handle_list_search_providers_command():
    """Handle --list-search-providers command."""
    print_available_providers()
    sys.exit(0)


def _load_custom_themes(config: dict) -> list[Theme]:
    """Build custom themes from config, exit on invalid theme."""
    try:
        return build_custom_themes(config.get("custom_themes", {}))
    except ThemeConfigError as e:
        print(f"Error: Invalid theme in config: {e}", file=sys.stderr)
        sys.exit(1)


def _available_themes(custom_themes: list[Theme]) -> dict[str, Theme]:
    """Get built-in and custom themes by name."""
    return {**BUILTIN_THEMES, **{t.name: t for t in custom_themes}}


def _handle_themes_command(profile: str | None):
    """Handle --themes command to print theme names, one per line."""
    custom_themes = _load_custom_themes(load_config(profile))
    for name in sorted(_available_themes(custom_themes)):
        print(name)
    sys.exit(0)


def _handle_create_config_command(profile: str | None):
    """Handle --create-config command to create config file."""
    config_path = get_config_path(profile)
    create_default_config(config_path)
    if profile:
        print(f"Profile config file created: {config_path}")
    else:
        print(f"Config file created: {config_path}")
    sys.exit(0)


@log_time
def _handle_commands(args) -> None:
    # Handle --list-search-providers (list providers and exit)
    if args.list_search_providers:
        logger.info("Listing available search providers")
        _handle_list_search_providers_command()

    # Handle --themes (list available themes and exit)
    if args.themes:
        logger.info("Listing available themes")
        _handle_themes_command(getattr(args, "profile", None))

    # Handle --profiles (list available profiles and exit)
    if args.profiles:
        logger.info("Listing available configuration profiles")
        _handle_profiles_command()

    # Handle --create-config (must happen before other processing)
    if args.create_config:
        logger.info("Creating default configuration file")
        _handle_create_config_command(getattr(args, "profile", None))


@log_time
def create_app():
    """Create and return a MainApp instance."""
    tewi_version = __version__

    parser = _setup_argument_parser(tewi_version)
    args = parser.parse_args()

    _handle_commands(args)

    # Load config file and merge with CLI arguments
    profile = getattr(args, "profile", None)
    config = load_config(profile)
    merge_config_with_args(config, args)

    # Initialize logging
    init_logger(args.log_level, args.log_size)

    logger.info(f"Start Tewi {tewi_version}...")
    if profile:
        logger.info(f"Using configuration profile: {profile}")
    logger.info(f"Loaded CLI options: {_loggable_args(args)}")

    # Validate theme
    custom_themes = _load_custom_themes(config)
    if args.theme not in _available_themes(custom_themes):
        print(
            f"Error: Unknown theme '{args.theme}' "
            "(see --themes for available values)",
            file=sys.stderr,
        )
        sys.exit(1)

    # Validate search query if provided
    if args.search:
        query = args.search.strip()
        if not query:
            print("Error: Search query cannot be empty", file=sys.stderr)
            sys.exit(1)
        args.search = query

    # Handle add-torrent mode (non-interactive)
    if args.add_torrent:
        logger.info(f"Running in add-torrent mode: {args.add_torrent}")
        _handle_add_torrent_mode(args)

    # Validate filter (after add-torrent mode, which doesn't use it)
    try:
        filter_option, filter_tags = parse_filter(args.filter)
    except ValueError as e:
        print(f"Error: Invalid filter: {e}", file=sys.stderr)
        sys.exit(1)

    # Create and return the app instance
    try:
        app = MainApp(
            client_type=args.client_type,
            host=args.host,
            port=args.port,
            path=args.path,
            username=args.username,
            password=args.password,
            tls=_tls_options(args),
            view_mode=args.view_mode,
            theme=args.theme,
            custom_themes=custom_themes,
            refresh_interval=args.refresh_interval,
            page_size=args.page_size,
            test_mode=args.test_mode,
            version=tewi_version,
            jackett_url=args.jackett_url,
            jackett_api_key=args.jackett_api_key,
            jackett_multi=args.jackett_multi,
            prowlarr_url=args.prowlarr_url,
            prowlarr_api_key=args.prowlarr_api_key,
            prowlarr_multi=args.prowlarr_multi,
            bitmagnet_url=args.bitmagnet_url,
            search_query=args.search,
            filter_option=filter_option,
            filter_tags=filter_tags,
            badge_max_count=args.badge_max_count,
            badge_max_length=args.badge_max_length,
            search_providers=getattr(args, "search_providers", None),
            search_hide_zero_seeders=args.search_hide_zero_seeders,
            search_default_mode=args.search_default_mode,
            search_presets=getattr(args, "search_presets", []),
            search_default_preset=getattr(args, "search_default_preset", None),
            search_timeout=args.search_timeout,
        )
        return app
    except ClientError as e:
        print(
            f"Failed to connect to {args.client_type} daemon at "
            f"{args.host}:{args.port}: {e}",
            file=sys.stderr,
        )
        sys.exit(1)
    except Exception as e:
        print(f"Failed to initialize application: {e}", file=sys.stderr)
        sys.exit(1)


@log_time
def cli():
    """CLI entry point. Creates and runs the MainApp."""

    app = create_app()

    # set terminal title
    print("\33]0;Tewi\a", end="", flush=True)

    logger.info("Starting Tewi application")
    try:
        app.run()
    finally:
        # clean terminal title
        print("\33]0;\a", end="", flush=True)


if __name__ == "__main__":
    cli()
