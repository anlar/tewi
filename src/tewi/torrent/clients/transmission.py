# SPDX-FileCopyrightText: 2025 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Transmission torrent client implementation."""

import os
import pathlib
from dataclasses import asdict
from datetime import datetime
from typing import Any

from transmission_rpc import Client as TransmissionRPCClient
from transmission_rpc import File as TransmissionFile
from transmission_rpc import Torrent as TransmissionTorrent
from transmission_rpc import TransmissionError
from transmission_rpc.torrent import TrackerStats as TransmissionTrackerStats

from ...util.log import log_time
from ...util.misc import is_torrent_hash, is_torrent_link
from ..base import BaseClient, ClientCapability
from ..models import (
    ClientError,
    ClientMeta,
    ClientPreferences,
    ClientPreferencesDetail,
    ClientSession,
    ClientStats,
    ConnectionSecurity,
    TlsOptions,
    Torrent,
    TorrentCategory,
    TorrentDetail,
    TorrentFile,
    TorrentFilePriority,
    TorrentPeer,
    TorrentPeerState,
    TorrentTracker,
)
from ..util import (
    connection_security,
    count_torrents_by_status,
    download_torrent_from_url,
)


class _TransmissionRPCClient(TransmissionRPCClient):
    """transmission-rpc client with configurable certificate verification.

    Library has no option for it and makes first request from constructor,
    so verification is set on its HTTP session before session requests.
    """

    def __init__(self, verify: bool | str, **kwargs) -> None:
        self._verify = verify
        super().__init__(**kwargs)

    def get_session(self, *args, **kwargs):
        self._http_session.verify = self._verify
        return super().get_session(*args, **kwargs)


class TransmissionClient(BaseClient):
    """Transmission torrent client implementation."""

    # Transmission bandwidth priority values
    PRIORITY_LOW = -1
    PRIORITY_NORMAL = 0
    PRIORITY_HIGH = 1

    # Tracker announce state codes to human-readable status labels
    TRACKER_ANNOUNCE_STATE: dict[int, str] = {
        0: "Inactive",
        1: "Waiting",
        2: "Queued",
        3: "Active",
    }

    # ========================================================================
    # Client Lifecycle & Metadata
    # ========================================================================

    @log_time
    def __init__(
        self,
        host: str,
        port: str,
        path: str | None = None,
        username: str | None = None,
        password: str | None = None,
        tls: TlsOptions | None = None,
    ) -> None:
        tls = tls or TlsOptions()
        kwargs = {
            "protocol": "https" if tls.enabled else "http",
            "host": host,
            "port": port,
            "username": username,
            "password": password,
        }
        if path is not None:
            kwargs["path"] = path

        self.client = _TransmissionRPCClient(tls.requests_verify, **kwargs)
        self._host = host
        self._tls = tls

    @log_time
    def connection_security(self) -> ConnectionSecurity:
        return connection_security(
            self._host, self._tls.enabled, self._tls.verify
        )

    @log_time
    def capable(self, capability: ClientCapability) -> bool:
        if capability == ClientCapability.CATEGORY:
            return False

        return True

    @log_time
    def meta(self) -> ClientMeta:
        return {
            "name": "Transmission",
            "version": self.client.get_session().version,
        }

    # ========================================================================
    # Session & Global Settings
    # ========================================================================

    @log_time
    def session(self, torrents: list[Torrent]) -> ClientSession:
        s = self.client.get_session()
        stats = self.client.session_stats()

        counts = count_torrents_by_status(torrents)

        if s.speed_limit_up_enabled:
            speed_limit_up = s.speed_limit_up * 1000
        else:
            speed_limit_up = None

        if s.speed_limit_down_enabled:
            speed_limit_down = s.speed_limit_down * 1000
        else:
            speed_limit_down = None

        # Get free space for download directory
        try:
            free_space = self.client.free_space(s.download_dir) or 0
        except Exception:
            free_space = 0

        return {
            "download_dir": s.download_dir,
            "download_dir_free_space": free_space,
            "upload_speed": stats.upload_speed,
            "download_speed": stats.download_speed,
            "alt_speed_enabled": s.alt_speed_enabled,
            # Transmission returns KB/s - convert to bytes/s for consistency
            "alt_speed_up": s.alt_speed_up * 1000,
            "alt_speed_down": s.alt_speed_down * 1000,
            "speed_limit_up": speed_limit_up,
            "speed_limit_down": speed_limit_down,
            "torrents_complete_size": counts["complete_size"],
            "torrents_total_size": counts["total_size"],
            "torrents_count": counts["count"],
            "torrents_down": counts["down"],
            "torrents_seed": counts["seed"],
            "torrents_check": counts["check"],
            "torrents_stop": counts["stop"],
        }

    @log_time
    def stats(self) -> ClientStats:
        s = self.client.session_stats()

        return {
            "current_uploaded_bytes": s.current_stats.uploaded_bytes,
            "current_downloaded_bytes": s.current_stats.downloaded_bytes,
            "current_ratio": self._calculate_ratio(
                s.current_stats.downloaded_bytes, s.current_stats.uploaded_bytes
            ),
            "current_active_seconds": s.current_stats.seconds_active,
            "current_waste": None,
            "current_connected_peers": None,
            "total_uploaded_bytes": s.cumulative_stats.uploaded_bytes,
            "total_downloaded_bytes": s.cumulative_stats.downloaded_bytes,
            "total_ratio": self._calculate_ratio(
                s.cumulative_stats.downloaded_bytes,
                s.cumulative_stats.uploaded_bytes,
            ),
            "total_active_seconds": s.cumulative_stats.seconds_active,
            "total_started_count": s.cumulative_stats.session_count,
            "cache_read_hits": None,
            "cache_total_buffers_size": None,
            "perf_write_cache_overload": None,
            "perf_read_cache_overload": None,
            "perf_queued_io_jobs": None,
            "perf_average_time_queue": None,
            "perf_total_queued_size": None,
        }

    # Session keys mapped to ClientPreferences fields
    PREFERENCES_KNOWN = frozenset(
        {
            "speed-limit-down",
            "speed-limit-down-enabled",
            "speed-limit-up",
            "speed-limit-up-enabled",
            "alt-speed-down",
            "alt-speed-up",
            "alt-speed-time-enabled",
            "alt-speed-time-begin",
            "alt-speed-time-end",
            "alt-speed-time-day",
        }
    )

    @log_time
    def preferences(self) -> ClientPreferencesDetail:
        s = self.client.get_session()

        excluded_prefixes = ("units", "version")
        # Newer RPC versions use snake_case keys
        extra = {
            k: str(v)
            for k, v in sorted(s.fields.items())
            if not k.startswith(excluded_prefixes)
            and k.replace("_", "-") not in self.PREFERENCES_KNOWN
        }

        # Transmission uses KB/s - convert to bytes/s for consistency
        return ClientPreferencesDetail(
            speed_limit_down=(
                s.speed_limit_down * 1000
                if s.speed_limit_down_enabled
                else ClientPreferences.UNLIMITED
            ),
            speed_limit_up=(
                s.speed_limit_up * 1000
                if s.speed_limit_up_enabled
                else ClientPreferences.UNLIMITED
            ),
            alt_speed_down=s.alt_speed_down * 1000,
            alt_speed_up=s.alt_speed_up * 1000,
            alt_speed_schedule_enabled=s.alt_speed_time_enabled,
            alt_speed_schedule_begin=s.alt_speed_time_begin,
            alt_speed_schedule_end=s.alt_speed_time_end,
            alt_speed_schedule_days=self._schedule_days(s.alt_speed_time_day),
            extra=extra,
        )

    @staticmethod
    def _schedule_days(mask: int) -> frozenset[int]:
        """Convert Transmission schedule days (bitmask, Sunday is 1).

        Returns:
            Weekdays, 0 is Monday
        """
        return frozenset(d for d in range(7) if mask & (1 << ((d + 1) % 7)))

    @log_time
    def set_preferences(self, p: ClientPreferences) -> None:
        args: dict[str, Any] = {}

        # Normal limits are disabled to be unlimited, keeping stored value
        for name, limit in (
            ("speed_limit_down", p.speed_limit_down),
            ("speed_limit_up", p.speed_limit_up),
        ):
            if limit == ClientPreferences.UNLIMITED:
                args[f"{name}_enabled"] = False
            elif limit is not None:
                args[name] = self._speed_kb(limit)
                args[f"{name}_enabled"] = True

        for name, limit in (
            ("alt_speed_down", p.alt_speed_down),
            ("alt_speed_up", p.alt_speed_up),
        ):
            if limit == ClientPreferences.UNLIMITED:
                raise ClientError(
                    "Transmission doesn't support unlimited alternative "
                    "speed limits"
                )
            if limit is not None:
                args[name] = self._speed_kb(limit)

        self.client.set_session(**args, **self._schedule_args(p))

    @staticmethod
    def _schedule_args(p: ClientPreferences) -> dict[str, Any]:
        """Session arguments of alternative speed schedule to update."""
        args: dict[str, Any] = {}
        if p.alt_speed_schedule_enabled is not None:
            args["alt_speed_time_enabled"] = p.alt_speed_schedule_enabled
        if p.alt_speed_schedule_begin is not None:
            args["alt_speed_time_begin"] = p.alt_speed_schedule_begin
        if p.alt_speed_schedule_end is not None:
            args["alt_speed_time_end"] = p.alt_speed_schedule_end
        if p.alt_speed_schedule_days is not None:
            # Bitmask, Sunday is 1
            args["alt_speed_time_day"] = sum(
                1 << ((d + 1) % 7) for d in p.alt_speed_schedule_days
            )
        return args

    @staticmethod
    def _speed_kb(speed: int) -> int:
        """Convert speed limit in bytes/s to Transmission kB/s."""
        return round(speed / 1000)

    @log_time
    def toggle_alt_speed(self) -> bool:
        alt_speed_enabled = self.client.get_session().alt_speed_enabled
        self.client.set_session(alt_speed_enabled=not alt_speed_enabled)
        return not alt_speed_enabled

    # ========================================================================
    # Torrent Retrieval
    # ========================================================================

    @log_time
    def torrents(self) -> list[Torrent]:
        torrents = self.client.get_torrents(
            arguments=[
                "id",
                "hashString",
                "name",
                "status",
                "totalSize",
                "downloadDir",
                "percentDone",
                "eta",
                "rateUpload",
                "rateDownload",
                "uploadRatio",
                "sizeWhenDone",
                "leftUntilDone",
                "addedDate",
                "activityDate",
                "queuePosition",
                "peersConnected",
                "peersGettingFromUs",
                "peersSendingToUs",
                "bandwidthPriority",
                "uploadedEver",
                "labels",
            ]
        )

        return [self._torrent_to_dto(t) for t in torrents]

    @log_time
    def torrent(self, hash: str) -> TorrentDetail:
        """Get detailed information about a specific torrent."""
        torrent = self.client.get_torrent(hash)
        return self._torrent_detail_to_dto(torrent)

    # ========================================================================
    # Torrent Lifecycle Operations
    # ========================================================================

    @log_time
    def add_torrent(self, value: str) -> None:
        """Add a torrent from an info hash, magnet link, URL or file.

        A bare v1 info hash (40-char hex or 32-char Base32) is
        converted to a magnet link before being submitted.
        """
        if is_torrent_hash(value):
            self._add(f"magnet:?xt=urn:btih:{value.strip()}")
        elif is_torrent_link(value):
            magnet_link, torrent_data = download_torrent_from_url(value)
            # Bytes are sent as torrent file content
            self._add(magnet_link or torrent_data)
        else:
            file = os.path.expanduser(value)
            if not os.path.exists(file):
                raise ClientError(f"Torrent file not found: {file}")
            self._add(pathlib.Path(file))

    def _add(self, torrent: str | bytes | pathlib.Path) -> None:
        """Add torrent, reporting daemon errors as ClientError."""
        try:
            self.client.add_torrent(torrent)
        except TransmissionError as e:
            raise ClientError(str(e)) from e

    @log_time
    def start_torrent(self, hashes: str | list[str]) -> None:
        self.client.start_torrent(hashes)

    @log_time
    def start_all_torrents(self) -> None:
        # Explicit ids: transmission-rpc 7.0.11 can't start without them,
        # while start_all() is removed in transmission-rpc 8
        torrents = self.client.get_torrents(
            arguments=["hashString", "queuePosition"]
        )
        if torrents:
            torrents.sort(key=lambda t: t.queue_position)
            self.start_torrent([t.hash_string for t in torrents])

    @log_time
    def stop_torrent(self, hashes: str | list[str]) -> None:
        self.client.stop_torrent(hashes)

    @log_time
    def stop_all_torrents(self) -> None:
        torrents = self.client.get_torrents(arguments=["hashString"])
        self.stop_torrent([t.hash_string for t in torrents])

    @log_time
    def remove_torrent(
        self,
        hashes: str | list[str],
        delete_data: bool = False,
    ) -> None:
        self.client.remove_torrent(hashes, delete_data=delete_data)

    @log_time
    def verify_torrent(self, hashes: str | list[str]) -> None:
        self.client.verify_torrent(hashes)

    @log_time
    def reannounce_torrent(self, hashes: str | list[str]) -> None:
        self.client.reannounce_torrent(hashes)

    # ========================================================================
    # Torrent Organization & Metadata
    # ========================================================================

    @log_time
    def edit_torrent(self, hash: str, name: str, location: str) -> None:
        torrent = self.torrent(hash)

        if name != torrent.name:
            self.client.rename_torrent_path(hash, torrent.name, name)

        if location != torrent.download_dir:
            self.client.move_torrent_data(hash, location)

    @log_time
    def get_categories(self) -> list[TorrentCategory]:
        """Get list of available torrent categories.

        Note: Transmission does not support categories.
        """
        raise ClientError("Transmission doesn't support categories")

    @log_time
    def set_category(
        self, hashes: str | list[str], category: str | None
    ) -> None:
        """Set category for one or more torrents.

        Note: Transmission does not support categories.
        """
        raise ClientError("Transmission doesn't support categories")

    @log_time
    def update_labels(self, hashes: str | list[str], labels: list[str]) -> None:
        if isinstance(hashes, str):
            hashes = [hashes]

        self.client.change_torrent(hashes, labels=labels)

    # ========================================================================
    # Priority Management
    # ========================================================================

    @log_time
    def set_priority(self, hashes: str | list[str], priority: int) -> None:
        """Set bandwidth priority for one or more torrents."""
        if isinstance(hashes, str):
            hashes = [hashes]

        self.client.change_torrent(hashes, bandwidth_priority=priority)

    @log_time
    def set_file_priority(
        self,
        hash: str,
        file_ids: list[int],
        priority: TorrentFilePriority,
    ) -> None:
        """Set download priority for files within a torrent."""
        # Transmission uses different arguments based on priority:
        # - files_wanted/files_unwanted for selection
        # - priority_high/priority_low/priority_normal for priority
        args = {}

        match priority:
            case TorrentFilePriority.NOT_DOWNLOADING:
                args["files_unwanted"] = file_ids
            case TorrentFilePriority.LOW:
                args["files_wanted"] = file_ids
                args["priority_low"] = file_ids
            case TorrentFilePriority.MEDIUM:
                args["files_wanted"] = file_ids
                args["priority_normal"] = file_ids
            case TorrentFilePriority.HIGH:
                args["files_wanted"] = file_ids
                args["priority_high"] = file_ids

        self.client.change_torrent(hash, **args)

    # ========================================================================
    # Internal Helpers
    # ========================================================================

    @log_time
    def _torrent_to_dto(self, torrent: TransmissionTorrent) -> Torrent:
        """Convert transmission-rpc Torrent to Torrent DTO.

        Populates list view fields only.
        """
        return Torrent(
            id=torrent.id,
            hash=torrent.hash_string,
            # Transmission supports only v1 torrents
            hash_v1=torrent.hash_string,
            name=torrent.name,
            status=torrent.status,
            total_size=torrent.total_size,
            size_when_done=torrent.size_when_done,
            left_until_done=torrent.left_until_done,
            percent_done=torrent.percent_done,
            eta=torrent.eta,
            rate_upload=torrent.rate_upload,
            rate_download=torrent.rate_download,
            ratio=torrent.ratio,
            peers_connected=torrent.peers_connected,
            peers_getting_from_us=torrent.peers_getting_from_us,
            peers_sending_to_us=torrent.peers_sending_to_us,
            uploaded_ever=torrent.uploaded_ever,
            priority=torrent.priority,
            added_date=torrent.added_date,
            activity_date=torrent.activity_date,
            queue_position=torrent.queue_position,
            download_dir=torrent.download_dir,
            category=None,  # Transmission does not support categories
            labels=list(torrent.labels) if torrent.labels else [],
        )

    @log_time
    def _torrent_detail_to_dto(
        self, torrent: TransmissionTorrent
    ) -> TorrentDetail:
        """Convert transmission-rpc Torrent to TorrentDetail.

        Reuses _torrent_to_dto for base fields and adds detail-specific
        fields plus files, peers, and trackers.
        """

        # Get base torrent data
        base_torrent = self._torrent_to_dto(torrent)
        base_dict = asdict(base_torrent)

        # Parse files, peers, and trackers
        files = [self._file_to_dto(f) for f in torrent.get_files()]
        peers = [self._peer_to_dto(p) for p in torrent.peers]
        trackers = [self._tracker_to_dto(t) for t in torrent.tracker_stats]

        return TorrentDetail(
            **base_dict,
            hash_string=torrent.hash_string,
            piece_count=torrent.piece_count,
            piece_size=torrent.piece_size,
            is_private=torrent.is_private,
            comment=torrent.comment,
            creator=torrent.creator,
            downloaded_ever=torrent.downloaded_ever,
            error_string=torrent.error_string,
            start_date=torrent.start_date,
            done_date=torrent.done_date,
            files=files,
            peers=peers,
            trackers=trackers,
        )

    @log_time
    def _file_to_dto(self, file: TransmissionFile) -> TorrentFile:
        """Convert transmission-rpc File to TorrentFile."""

        if file.selected:
            match file.priority:
                case self.PRIORITY_LOW:
                    priority = TorrentFilePriority.LOW
                case self.PRIORITY_NORMAL:
                    priority = TorrentFilePriority.MEDIUM
                case self.PRIORITY_HIGH:
                    priority = TorrentFilePriority.HIGH
        else:
            priority = TorrentFilePriority.NOT_DOWNLOADING

        return TorrentFile(
            id=file.id,
            name=file.name,
            size=file.size,
            completed=file.completed,
            priority=priority,
        )

    @log_time
    def _peer_to_dto(self, peer: dict[str, object]) -> TorrentPeer:
        """Convert transmission-rpc peer dict to TorrentPeer."""

        connection_type = "μTP" if peer.get("isUTP", False) else "TCP"

        direction = "Incoming" if peer.get("isIncoming", False) else "Outgoing"

        dl_state = self._get_peer_state(
            peer.get("clientIsInterested"), peer.get("clientIsChoked")
        )
        ul_state = self._get_peer_state(
            peer.get("peerIsInterested"), peer.get("peerIsChoked")
        )

        return TorrentPeer(
            address=peer.get("address"),
            client_name=peer.get("clientName"),
            progress=peer.get("progress"),
            is_encrypted=peer.get("isEncrypted"),
            rate_to_client=peer.get("rateToClient"),
            rate_to_peer=peer.get("rateToPeer"),
            flag_str=peer.get("flagStr"),
            port=peer.get("port", -1),
            connection_type=connection_type,
            direction=direction,
            country=None,
            dl_state=dl_state,
            ul_state=ul_state,
        )

    @log_time
    def _tracker_to_dto(self, t: TransmissionTrackerStats) -> TorrentTracker:
        """Convert transmission-rpc Tracker to TorrentTracker."""

        return TorrentTracker(
            host=t.host,
            tier=t.tier,
            seeder_count=t.seeder_count if t.seeder_count >= 0 else None,
            leecher_count=t.leecher_count if t.leecher_count >= 0 else None,
            download_count=t.download_count if t.download_count >= 0 else None,
            peer_count=t.last_announce_peer_count
            if t.last_announce_peer_count >= 0
            else None,
            status=self.TRACKER_ANNOUNCE_STATE.get(
                t.announce_state, self.TRACKER_STATUS_UNKNOWN
            ),
            message=t.last_announce_result,
            last_announce=self._ts_to_dt(t.last_announce_time),
            next_announce=self._ts_to_dt(t.next_announce_time),
            last_scrape=self._ts_to_dt(t.last_scrape_time),
            next_scrape=self._ts_to_dt(t.next_scrape_time),
        )

    @staticmethod
    @log_time
    def _calculate_ratio(downloaded: int, uploaded: int) -> float:
        """Calculate download ratio (zero div safe)."""
        if downloaded == 0:
            return float("inf")
        else:
            return uploaded / downloaded

    @staticmethod
    @log_time
    def _ts_to_dt(timestamp: int) -> datetime | None:
        """Convert Unix timestamp to datetime (None for invalid values)."""
        return datetime.fromtimestamp(timestamp) if timestamp > 0 else None

    @staticmethod
    @log_time
    def _get_peer_state(
        is_interested: bool, is_choked: bool
    ) -> TorrentPeerState:
        """Determine peer state from interest and choke flags."""
        if not is_interested:
            return TorrentPeerState.NONE
        if is_choked:
            return TorrentPeerState.CHOKED
        return TorrentPeerState.INTERESTED
