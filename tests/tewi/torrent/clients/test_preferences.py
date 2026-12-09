# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for conversion of client preferences (without daemons)."""

from types import SimpleNamespace

from qbittorrentapi.definitions import Dictionary
from transmission_rpc import Session

from src.tewi.torrent.clients.deluge import DelugeClient
from src.tewi.torrent.clients.qbittorrent import QBittorrentClient
from src.tewi.torrent.clients.transmission import TransmissionClient
from src.tewi.torrent.models import ClientPreferences


def test_transmission():
    session = Session(
        fields={
            "speed-limit-down": 500,
            "speed-limit-down-enabled": True,
            "speed-limit-up": 100,
            "speed-limit-up-enabled": False,
            "alt-speed-down": 50,
            "alt-speed-up": 20,
            "alt-speed-enabled": False,
            "download-dir": "/data",
            "version": "4.0.0",
        }
    )
    client = object.__new__(TransmissionClient)
    client.client = SimpleNamespace(get_session=lambda: session)

    prefs = client.preferences()

    assert prefs.speed_limit_down == 500_000
    # Disabled limit is unlimited, whatever its stored value
    assert prefs.speed_limit_up == ClientPreferences.UNLIMITED
    assert prefs.alt_speed_down == 50_000
    assert prefs.alt_speed_up == 20_000
    assert prefs.extra == {
        "alt-speed-enabled": "False",
        "download-dir": "/data",
    }


def test_qbittorrent():
    client = object.__new__(QBittorrentClient)
    client.client = SimpleNamespace(
        app=SimpleNamespace(
            preferences=Dictionary(
                {
                    "dl_limit": 2_000_000,
                    "up_limit": 0,
                    "alt_dl_limit": 0,
                    "alt_up_limit": 10_000,
                    "save_path": "/data",
                }
            )
        )
    )

    prefs = client.preferences()

    assert prefs.speed_limit_down == 2_000_000
    assert prefs.speed_limit_up == ClientPreferences.UNLIMITED
    assert prefs.alt_speed_down == ClientPreferences.UNLIMITED
    assert prefs.alt_speed_up == 10_000
    assert prefs.extra == {"save_path": "/data"}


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
    assert prefs.extra == {"download_location": "/data", "proxy.type": "0"}
