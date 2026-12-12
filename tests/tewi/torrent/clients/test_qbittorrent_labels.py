# SPDX-FileCopyrightText: 2026 Anton Larionov
# SPDX-License-Identifier: GPL-3.0-or-later

"""Tests for updating qBittorrent torrent tags."""

from unittest.mock import MagicMock

import pytest
from qbittorrentapi.definitions import Dictionary

from src.tewi.torrent.clients.qbittorrent import QBittorrentClient

HASH_1 = "a" * 40
HASH_2 = "b" * 40


def make_client(
    torrents: dict[str, str],
) -> tuple[QBittorrentClient, MagicMock]:
    """Client whose API returns torrents with the given tags by hash."""
    client = object.__new__(QBittorrentClient)
    api = MagicMock()
    api.torrents.info.side_effect = lambda torrent_hashes: [
        Dictionary({"hash": h, "tags": torrents[h]}) for h in torrent_hashes
    ]
    client.client = api
    return client, api


@pytest.mark.parametrize(
    "current,labels,removed,added",
    [
        ("", ["a", "b c"], None, ["a", "b c"]),
        ("keep, movies", ["tv"], ["keep", "movies"], ["tv"]),
        ("keep, movies", ["movies", "tv"], ["keep"], ["tv"]),
        ("keep, movies", ["keep", "movies"], None, None),
        ("keep, movies", [], ["keep", "movies"], None),
    ],
)
def test_update_labels(current, labels, removed, added):
    client, api = make_client({HASH_1: current})

    client.update_labels(HASH_1, labels)

    if removed is None:
        api.torrents_remove_tags.assert_not_called()
    else:
        api.torrents_remove_tags.assert_called_once_with(
            tags=removed, torrent_hashes=HASH_1
        )
    if added is None:
        api.torrents_add_tags.assert_not_called()
    else:
        api.torrents_add_tags.assert_called_once_with(
            tags=added, torrent_hashes=HASH_1
        )


def test_update_labels_never_deletes_tags_globally():
    client, api = make_client({HASH_1: "keep, movies", HASH_2: "keep"})

    client.update_labels([HASH_1, HASH_2], ["tv"])

    api.torrents_delete_tags.assert_not_called()
    assert api.torrents_remove_tags.call_args_list == [
        ((), {"tags": ["keep", "movies"], "torrent_hashes": HASH_1}),
        ((), {"tags": ["keep"], "torrent_hashes": HASH_2}),
    ]
