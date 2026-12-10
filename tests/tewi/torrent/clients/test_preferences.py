# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for conversion of client preferences (without daemons)."""

from types import SimpleNamespace

import pytest
from qbittorrentapi.definitions import Dictionary
from transmission_rpc import Session

from src.tewi.torrent.clients.deluge import DelugeClient
from src.tewi.torrent.clients.qbittorrent import QBittorrentClient
from src.tewi.torrent.clients.transmission import TransmissionClient
from src.tewi.torrent.models import ClientError, ClientPreferences


def transmission_client(**fields) -> TransmissionClient:
    """Transmission client answering session call without daemon."""
    session = Session(
        fields={
            "speed-limit-down": 500,
            "speed-limit-down-enabled": True,
            "speed-limit-up": 100,
            "speed-limit-up-enabled": False,
            "alt-speed-down": 50,
            "alt-speed-up": 20,
            "alt-speed-enabled": False,
            "alt-speed-time-enabled": True,
            "alt-speed-time-begin": 9 * 60 + 30,
            "alt-speed-time-end": 17 * 60,
            "alt-speed-time-day": 62,
            "download-dir": "/data",
            "version": "4.0.0",
            **fields,
        }
    )
    client = object.__new__(TransmissionClient)
    client.client = SimpleNamespace(get_session=lambda: session)
    return client


def test_transmission():
    prefs = transmission_client().preferences()

    assert prefs.speed_limit_down == 500_000
    # Disabled limit is unlimited, whatever its stored value
    assert prefs.speed_limit_up == ClientPreferences.UNLIMITED
    assert prefs.alt_speed_down == 50_000
    assert prefs.alt_speed_up == 20_000
    assert prefs.alt_speed_schedule_enabled is True
    assert prefs.alt_speed_schedule_begin == 570
    assert prefs.alt_speed_schedule_end == 1020
    assert prefs.alt_speed_schedule_days == frozenset(range(5))
    assert prefs.extra == {
        "alt-speed-enabled": "False",
        "download-dir": "/data",
    }


@pytest.mark.parametrize(
    "mask,days",
    [
        # Sunday is 1, Monday is 2, ..., Saturday is 64
        (127, set(range(7))),
        (62, {0, 1, 2, 3, 4}),
        (65, {5, 6}),
        (1, {6}),
        (2, {0}),
        (2 | 8 | 32, {0, 2, 4}),
        (0, set()),
    ],
)
def test_transmission_schedule_days(mask, days):
    client = transmission_client(**{"alt-speed-time-day": mask})
    assert client.preferences().alt_speed_schedule_days == frozenset(days)


def qbittorrent_client(**prefs) -> QBittorrentClient:
    """qBittorrent client answering preferences without daemon."""
    client = object.__new__(QBittorrentClient)
    client.client = SimpleNamespace(
        app=SimpleNamespace(
            preferences=Dictionary(
                {
                    "dl_limit": 2_000_000,
                    "up_limit": 0,
                    "alt_dl_limit": 0,
                    "alt_up_limit": 10_000,
                    "scheduler_enabled": False,
                    "schedule_from_hour": 8,
                    "schedule_from_min": 15,
                    "schedule_to_hour": 20,
                    "schedule_to_min": 0,
                    "scheduler_days": 0,
                    "save_path": "/data",
                    **prefs,
                }
            )
        )
    )
    return client


def test_qbittorrent():
    prefs = qbittorrent_client().preferences()

    assert prefs.speed_limit_down == 2_000_000
    assert prefs.speed_limit_up == ClientPreferences.UNLIMITED
    assert prefs.alt_speed_down == ClientPreferences.UNLIMITED
    assert prefs.alt_speed_up == 10_000
    assert prefs.alt_speed_schedule_enabled is False
    assert prefs.alt_speed_schedule_begin == 495
    assert prefs.alt_speed_schedule_end == 1200
    assert prefs.alt_speed_schedule_days == frozenset(range(7))
    assert prefs.extra == {"save_path": "/data"}


@pytest.mark.parametrize(
    "choice,days",
    [
        (0, set(range(7))),
        (1, {0, 1, 2, 3, 4}),
        (2, {5, 6}),
        # Single days from Monday to Sunday
        (3, {0}),
        (9, {6}),
    ],
)
def test_qbittorrent_schedule_days(choice, days):
    client = qbittorrent_client(scheduler_days=choice)
    assert client.preferences().alt_speed_schedule_days == frozenset(days)


def test_deluge():
    config = {
        "max_download_speed": 1.5,
        "max_upload_speed": -1.0,
        "download_location": "/data",
        "proxy": {"type": 0},
    }
    client = object.__new__(DelugeClient)
    client._call = lambda method, params=None: config

    prefs = client.preferences()

    # Deluge limits are in KiB/s
    assert prefs.speed_limit_down == 1536
    assert prefs.speed_limit_up == ClientPreferences.UNLIMITED
    # Not available in Deluge
    assert prefs.alt_speed_down is None
    assert prefs.alt_speed_up is None
    assert prefs.alt_speed_schedule_enabled is None
    assert prefs.alt_speed_schedule_days is None
    assert prefs.extra == {"download_location": "/data", "proxy.type": "0"}


UNLIMITED = ClientPreferences.UNLIMITED


def transmission_set(prefs: ClientPreferences) -> dict:
    """Session arguments set by Transmission client."""
    calls = []
    client = object.__new__(TransmissionClient)
    client.client = SimpleNamespace(set_session=lambda **kw: calls.append(kw))
    client.set_preferences(prefs)
    (args,) = calls
    return args


@pytest.mark.parametrize(
    "prefs,args",
    [
        # Unlimited disables limit, keeping its value
        (
            ClientPreferences(speed_limit_down=UNLIMITED),
            {"speed_limit_down_enabled": False},
        ),
        (
            ClientPreferences(speed_limit_up=500_000),
            {"speed_limit_up": 500, "speed_limit_up_enabled": True},
        ),
        (ClientPreferences(alt_speed_down=50_000), {"alt_speed_down": 50}),
        (
            ClientPreferences(alt_speed_schedule_enabled=False),
            {"alt_speed_time_enabled": False},
        ),
        (
            ClientPreferences(
                alt_speed_schedule_begin=570, alt_speed_schedule_end=1020
            ),
            {"alt_speed_time_begin": 570, "alt_speed_time_end": 1020},
        ),
        (
            ClientPreferences(alt_speed_schedule_days=frozenset(range(5))),
            {"alt_speed_time_day": 62},
        ),
        (
            ClientPreferences(alt_speed_schedule_days=frozenset({5, 6})),
            {"alt_speed_time_day": 65},
        ),
        (
            ClientPreferences(alt_speed_schedule_days=frozenset()),
            {"alt_speed_time_day": 0},
        ),
    ],
)
def test_transmission_set(prefs, args):
    assert transmission_set(prefs) == args


@pytest.mark.parametrize("field", ["alt_speed_down", "alt_speed_up"])
def test_transmission_set_unlimited_alt_speed(field):
    with pytest.raises(ClientError):
        transmission_set(ClientPreferences(**{field: UNLIMITED}))


@pytest.mark.parametrize(
    "days",
    [set(range(7)), {0}, {3}, set(), {1, 4}, {0, 5, 6}],
)
def test_transmission_schedule_days_roundtrip(days):
    mask = transmission_set(
        ClientPreferences(alt_speed_schedule_days=frozenset(days))
    )["alt_speed_time_day"]
    client = transmission_client(**{"alt-speed-time-day": mask})
    assert client.preferences().alt_speed_schedule_days == frozenset(days)


def qbittorrent_set(prefs: ClientPreferences) -> dict:
    """Preferences set by qBittorrent client."""
    calls = []
    client = object.__new__(QBittorrentClient)
    client.client = SimpleNamespace(
        app=SimpleNamespace(set_preferences=lambda prefs: calls.append(prefs))
    )
    client.set_preferences(prefs)
    (sent,) = calls
    return sent


@pytest.mark.parametrize(
    "prefs,sent",
    [
        # Limits are in bytes/s, 0 is unlimited
        (
            ClientPreferences(speed_limit_down=UNLIMITED),
            {"dl_limit": 0},
        ),
        (ClientPreferences(speed_limit_up=500_000), {"up_limit": 500_000}),
        (
            ClientPreferences(alt_speed_down=UNLIMITED),
            {"alt_dl_limit": 0},
        ),
        (ClientPreferences(alt_speed_up=10_000), {"alt_up_limit": 10_000}),
        (
            ClientPreferences(alt_speed_schedule_enabled=True),
            {"scheduler_enabled": True},
        ),
        (
            ClientPreferences(alt_speed_schedule_begin=570),
            {"schedule_from_hour": 9, "schedule_from_min": 30},
        ),
        (
            ClientPreferences(alt_speed_schedule_end=0),
            {"schedule_to_hour": 0, "schedule_to_min": 0},
        ),
        (
            ClientPreferences(alt_speed_schedule_days=frozenset({5, 6})),
            {"scheduler_days": 2},
        ),
        (
            ClientPreferences(alt_speed_schedule_days=frozenset({6})),
            {"scheduler_days": 9},
        ),
    ],
)
def test_qbittorrent_set(prefs, sent):
    assert qbittorrent_set(prefs) == sent


@pytest.mark.parametrize("days", [set(), {0, 2}])
def test_qbittorrent_set_unsupported_days(days):
    with pytest.raises(ClientError):
        qbittorrent_set(
            ClientPreferences(alt_speed_schedule_days=frozenset(days))
        )


def deluge_client(calls: list) -> DelugeClient:
    client = object.__new__(DelugeClient)
    client._call = lambda method, params=None: calls.append((method, params))
    return client


def test_deluge_set():
    calls = []
    deluge_client(calls).set_preferences(
        ClientPreferences(speed_limit_down=1536, speed_limit_up=UNLIMITED)
    )
    # Limits are in KiB/s, -1 is unlimited
    assert calls == [
        (
            "core.set_config",
            [{"max_download_speed": 1.5, "max_upload_speed": -1}],
        )
    ]


def test_deluge_set_unsupported():
    calls = []
    with pytest.raises(ClientError):
        deluge_client(calls).set_preferences(
            ClientPreferences(alt_speed_schedule_enabled=True)
        )
    assert calls == []
