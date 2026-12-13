<div align="center">
  <a href="https://github.com/anlar/tewi">
    <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-logo.png" alt="Tewi logo" width="100">
  </a>

  <h1>Tewi</h1>

  <p>Text-based interface for BitTorrent clients (Transmission, qBittorrent, Deluge, rTorrent)</p>
</div>

## About

> [!IMPORTANT]
> The PyPI package has been renamed from `tewi-transmission` to `tewi-torrent`
> to reflect multi-client support. If you have the old package installed,
> please uninstall it first. Future updates will be published only in
> `tewi-torrent`.

![Tewi Screen Shot](https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-1.png)

<p align="center">
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-2.png" width="200"/>
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-3.png" width="200"/>
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-4.png" width="200"/>
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-5.png" width="200"/>
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-6.png" width="200"/>
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-7.png" width="200"/>
  <img src="https://raw.githubusercontent.com/anlar/tewi/refs/heads/master/docs/images/tewi-screenshot-8.png" width="200"/>
</p>

Tewi is a TUI (text user interface) for BitTorrent clients, supporting
Transmission, qBittorrent, Deluge and rTorrent daemons.

Features:

- Connect to Transmission/qBittorrent/Deluge/rTorrent daemon by credentials,
  with HTTPS support
- Browse torrents list with sorting by multiple orders, filtering by state,
  name, category or label and in-list search
- Different view modes: card, compact, oneline
- Display torrent details: overview, files, trackers, peers
- Manage torrent files: toggle download, change priority, multi-select,
  open downloaded files
- View and edit torrent categories and labels
- Edit torrent name and location (with suggestions from other torrents)
- Add new torrents from file, magnet link, URL, info hash or clipboard
- Torrent actions: start/pause, start/stop all, remove/trash, verify,
  reannounce, change priority, copy magnet link (single or multi-select)
- View and edit speed limits and alternative speed schedule, toggle
  alternative speed limits
- View session statistics
- View torrent client preferences
- Search torrents on popular trackers (built-in search providers,
  [Jackett](https://github.com/Jackett/Jackett),
  [Prowlarr](https://github.com/Prowlarr/Prowlarr) and
  [bitmagnet](https://github.com/bitmagnet-io/bitmagnet)
  integrations) with indexer and category selection, search presets and
  results sorting
- Support for configuration files and different configuration profiles,
  with environment variable references for secrets
- Color themes selection
- Vim-style keybindings
- Shell completion for bash, zsh, tcsh, fish and powershell

### Built With

* [Python 3](https://www.python.org/)
* [Textual](https://textual.textualize.io/)
* [transmission-rpc](https://github.com/Trim21/transmission-rpc)
* [qbittorrent-api](https://github.com/rmartin16/qbittorrent-api)
* [requests](https://github.com/psf/requests)
* [platformdirs](https://github.com/tox-dev/platformdirs)
* [shtab](https://github.com/iterative/shtab)
* [ip-location-db](https://github.com/sapics/ip-location-db) (`user-country`
  database, used for peer country lookup)
* [pyperclip](https://github.com/asweigart/pyperclip) (optional, used for
  system clipboard access: pasting links when adding torrents and copying
  magnet links; terminal clipboard is used without it)

## Getting Started

### Prerequisites

Tewi requires Python 3.11+.

### Installation

Recommended way to install is to use `pipx`, `pip`, or `uv`:

```
$ pipx install tewi-torrent
```

```
$ pip install tewi-torrent
```

```
$ uv tool install tewi-torrent
```

On Debian, Ubuntu, Fedora and other distributions using `deb` or `rpm`
packages, you can install the package attached to the
[GitHub release](https://github.com/anlar/tewi/releases) instead. It bundles
all Python dependencies and only requires system Python:

```
$ sudo apt install ./tewi_*_all.deb
```

```
$ sudo dnf install ./tewi-*.noarch.rpm
```

### Shell completion

The package ships a pre-generated `bash` completion script as an installer data
file (`share/bash-completion/completions/tewi`).

If you install Tewi with `pipx` or `pip` into a prefix your shell already scans
for completions (e.g. a system-wide install), it's picked up automatically. `deb` and `rpm`
packages install it system-wide as well.

For any other install method, or for other shells, generate the script
manually with `--print-completion` and install it into a directory your shell
loads completions from. Tewi supports `bash`, `zsh`, `tcsh`, `fish`, and
`powershell`.

For `bash` (loaded automatically by `bash-completion` in new shells):

```
$ mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion/completions"
$ tewi --print-completion bash > \
    "${XDG_DATA_HOME:-$HOME/.local/share}/bash-completion/completions/tewi"
```

For `zsh`:

```
$ mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions"
$ tewi --print-completion zsh > \
    "${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions/_tewi"
```

If that directory is not in your `fpath` yet, add it to `~/.zshrc` before
`compinit` is called:

```
fpath=("${XDG_DATA_HOME:-$HOME/.local/share}/zsh/site-functions" $fpath)
```

The generated script is static: re-generate it after upgrading Tewi to pick
up new command line options.

## Usage

Launch Tewi from command line:

```
$ tewi
```

By default it connects to Transmission daemon on http://localhost:9091. To
change these settings you could specify your connection details:

```
$ tewi --host XXXX --port XXXX
```

To connect to qBittorrent instead of Transmission:

```
$ tewi --client-type qbittorrent --port 8080
```

Or to Deluge (via Web UI):

```
$ tewi --client-type deluge --port 8112 --password XXXX
```

Or to rTorrent (0.9.7 or newer), directly via SCGI port
(`network.scgi.open_port` in `.rtorrent.rc`):

```
$ tewi --client-type rtorrent --port 5000
```

Or to rTorrent via web server exposing XML-RPC (e.g. nginx or ruTorrent):

```
$ tewi --client-type rtorrent --host XXXX --port 443 --path /RPC2 --username XXXX --password XXXX
```

For daemon on another machine enable HTTPS with `--tls` (or `https://`
prefix in host), otherwise password is sent unencrypted. Daemon must
serve HTTPS itself (qBittorrent and Deluge web UI support it) or via web
server in front of it. Self-signed certificate (or its CA) could be
trusted with `--ca-cert`:

```
$ tewi --client-type qbittorrent --host https://nas --port 8080 --ca-cert ~/nas.pem --username XXXX --password XXXX
```

Alternatively connect through SSH tunnel or VPN (e.g. WireGuard).

Status line shows connection security: `TLS`, `TLS unverified` (certificate
verification is disabled) or `No TLS` (unencrypted connection to another
machine, not shown for `localhost`).

Connection and other settings could be stored in configuration file. To
create default configuration file use:

```
$ tewi --create-config
```

Multiple configuration profiles could be defined (e.g. for different
daemons) in `tewi-NAME.conf` files, which are loaded on top of the main
configuration file. Profile name may contain letters, digits, `.`, `_`
and `-`. To load one of them use:

```
$ tewi --profile NAME
```

Check other command line options using help command:

```
$ tewi --help
```

View available hot-keys in Tewi by pressing `?` key.

## Roadmap

See the [open issues](https://github.com/anlar/tewi/issues) for a full list of
proposed features (and known issues).

## Contributing

Feel free to open bug reports and send pull requests.

## License

Distributed under the GPL3+ license. See `LICENSE.txt` for more information.
