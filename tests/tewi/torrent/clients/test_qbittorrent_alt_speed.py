# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for toggling qBittorrent alternative speed limits."""

from unittest.mock import MagicMock, PropertyMock

import pytest

from src.tewi.torrent.clients.qbittorrent import QBittorrentClient


def make_client(modes: list[str]) -> tuple[QBittorrentClient, MagicMock]:
    """Client whose API reports the given speed limits modes in turn."""
    client = object.__new__(QBittorrentClient)
    api = MagicMock()
    type(api.transfer).speed_limits_mode = PropertyMock(side_effect=modes)
    client.client = api
    return client, api


@pytest.mark.parametrize(
    "before,after,intended",
    [
        ("0", "1", True),
        ("1", "0", False),
    ],
)
def test_toggle_alt_speed(before, after, intended):
    client, api = make_client([before, after])

    assert client.toggle_alt_speed() is intended

    # Explicit state (setSpeedLimitsMode) instead of a toggle request
    api.transfer.set_speed_limits_mode.assert_called_once_with(
        intended_state=intended
    )


def test_toggle_alt_speed_reports_daemon_state():
    # Toggle undone on the daemon side (e.g. retried toggle request)
    client, _ = make_client(["0", "0"])

    assert client.toggle_alt_speed() is False
