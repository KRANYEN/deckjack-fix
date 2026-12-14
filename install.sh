#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# DeckJack Fix installer: rootless, idempotent. Installs into your home directory only.
#   ./install.sh            install or update, enable and start
#   ./install.sh --no-start install files and enable, but do not start now
#   ./install.sh --force    skip the Steam Deck / audio layout checks
set -Eeuo pipefail

NAME=deckjack-fix
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FORCE=0; START=1
for a in "$@"; do
  case "$a" in
    --force) FORCE=1 ;;
    --no-start) START=0 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "Unknown option: $a" >&2; exit 2 ;;
  esac
done

die() { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }
# Only plain absolute paths: they go unquoted into the systemd unit.
safe_path() { [[ "$2" =~ ^/[A-Za-z0-9._/+-]+$ ]] || die "$1 path '$2' contains characters this installer does not support (allowed: letters, digits, . _ / + -)."; }
abs_or() { case "${1:-}" in /*) echo "$1" ;; *) echo "$2" ;; esac; }   # XDG spec: ignore relative values

[ "$(id -u)" -ne 0 ] || die "do not run as root or with sudo; DeckJack Fix is a per-user service."
command -v systemctl >/dev/null || die "systemctl not found."
SDENV="$(systemctl --user show-environment 2>/dev/null)" || die "no systemd user session (run this as the desktop/Game Mode user, e.g. from Konsole in Desktop Mode)."
command -v pactl >/dev/null || die "pactl not found."
if [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; else PY="$(command -v python3 || true)"; fi
[ -n "$PY" ] || die "python3 not found."
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || die "python3 >= 3.8 required."
pactl -f json info >/dev/null 2>&1 || die "'pactl -f json' is not supported by this pactl version."

# Data in the user's XDG data dir; the unit where the *systemd user manager* looks for it.
DATADIR="$(abs_or "${XDG_DATA_HOME:-}" "$HOME/.local/share")/$NAME"
SD_XDG_CONFIG="$(sed -n 's/^XDG_CONFIG_HOME=//p' <<<"$SDENV")"
UNITDIR="$(abs_or "$SD_XDG_CONFIG" "$HOME/.config")/systemd/user"
UNIT="$UNITDIR/$NAME.service"
safe_path "Data" "$DATADIR"; safe_path "Unit" "$UNITDIR"; safe_path "Python" "$PY"

if [ "$FORCE" -eq 0 ]; then
  MODEL="$(cat /sys/class/dmi/id/product_name 2>/dev/null || echo unknown)"
  case "$MODEL" in
    Jupiter|Galileo) ;;
    *) die "this does not look like a Steam Deck (product_name='$MODEL'). Use --force to install anyway." ;;
  esac
  rc=0; out="$("$PY" -I "$SRC/deckjack_fix.py" --check 2>&1)" || rc=$?
  case "$rc" in
    0) ;;
    1) echo "$out"; die "supported speaker/headphone outputs not detected. Use --force to install anyway." ;;
    *) echo "$out"; die "could not query the audio system (pactl). Is PipeWire running?" ;;
  esac
fi

trap 'echo "ERROR: installation did not complete. Re-run ./install.sh, or run ./uninstall.sh to clean up." >&2' ERR
changed=0
install_file() { # src dst mode
  if [ -f "$2" ] && [ ! -L "$2" ] && cmp -s "$1" "$2"; then return 0; fi
  install -D -m "$3" "$1" "$2"; changed=1; info "installed $2"
}

tmp="$(mktemp)"; trap 'rm -f "$tmp"' EXIT
sed -e "s|@PYTHON@|$PY|g" -e "s|@DATADIR@|$DATADIR|g" "$SRC/systemd/$NAME.service.in" > "$tmp"
# Marker first: the uninstaller only deletes files in a folder that carries it,
# so even a partial install can be cleaned up.
mkdir -p "$DATADIR"
if [ ! -f "$DATADIR/.deckjack-fix-installed" ]; then
  printf 'Installed by DeckJack Fix install.sh. The uninstaller removes only its own files in this folder.\n' > "$DATADIR/.deckjack-fix-installed"
fi
install_file "$SRC/deckjack_fix.py" "$DATADIR/deckjack_fix.py" 0644
install_file "$SRC/uninstall.sh" "$DATADIR/uninstall.sh" 0755
install_file "$tmp" "$UNIT" 0644

systemctl --user daemon-reload
systemctl --user enable --quiet "$NAME.service"
if [ "$START" -eq 1 ]; then
  if [ "$changed" -eq 1 ] || ! systemctl --user is-active --quiet "$NAME.service"; then
    systemctl --user reset-failed "$NAME.service" >/dev/null 2>&1 || true
    systemctl --user restart "$NAME.service"; info "service (re)started"
  else
    info "already installed and running; nothing to do"
  fi
elif [ "$changed" -eq 1 ] && systemctl --user is-active --quiet "$NAME.service"; then
  info "files updated; the running service still uses the old version. Restart it: systemctl --user restart $NAME"
fi
info "done. Status:  systemctl --user status $NAME"
info "Logs:          journalctl --user -u $NAME -f"
info "Uninstall:     $DATADIR/uninstall.sh"
