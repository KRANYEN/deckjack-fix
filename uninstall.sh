#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# DeckJack Fix uninstaller: rootless, idempotent. Removes only files this project installed.
# Volume levels are left as they are.
set -euo pipefail

NAME=deckjack-fix
abs_or() { case "${1:-}" in /*) echo "$1" ;; *) echo "$2" ;; esac; }

[ "$(id -u)" -ne 0 ] || { echo "ERROR: do not run as root or with sudo." >&2; exit 1; }

SD=0; SDENV=""
if command -v systemctl >/dev/null && SDENV="$(systemctl --user show-environment 2>/dev/null)"; then SD=1; fi
SD_XDG_CONFIG="$(sed -n 's/^XDG_CONFIG_HOME=//p' <<<"$SDENV")"
UNITDIR="$(abs_or "$SD_XDG_CONFIG" "$HOME/.config")/systemd/user"
UNIT="$UNITDIR/$NAME.service"

# Find the data dir from the installed unit, so a different shell environment still finds it.
# Only a folder carrying the installer's marker file is ever touched.
MARK=.deckjack-fix-installed
DATADIR=""
if [ -f "$UNIT" ]; then
  DATADIR="$(sed -n 's|^ExecStart=[^ ]* -I \(/.*\)/deckjack_fix\.py\( --service\)\{0,1\}$|\1|p' "$UNIT" | head -n1)"
fi
[ -n "$DATADIR" ] && [ -f "$DATADIR/$MARK" ] || DATADIR="$(abs_or "${XDG_DATA_HOME:-}" "$HOME/.local/share")/$NAME"
[ -f "$DATADIR/$MARK" ] || DATADIR=""

[ "$SD" -eq 1 ] && { systemctl --user disable --now "$NAME.service" >/dev/null 2>&1 || true; }
removed=0
if [ -e "$UNIT" ] || [ -L "$UNIT" ]; then rm -f "$UNIT"; removed=1; echo "==> removed $UNIT"; fi
if [ -n "$DATADIR" ]; then
  for f in deckjack_fix.py uninstall.sh; do
    if [ -e "$DATADIR/$f" ] || [ -L "$DATADIR/$f" ]; then rm -f "$DATADIR/$f"; removed=1; fi
  done
  [ -d "$DATADIR/__pycache__" ] && rm -rf "$DATADIR/__pycache__"
  if [ -z "$(find "$DATADIR" -mindepth 1 ! -name "$MARK" -print -quit)" ]; then
    rm -f "$DATADIR/$MARK"; rmdir "$DATADIR" && { removed=1; echo "==> removed $DATADIR"; }
  else
    echo "==> kept $DATADIR (contains files not installed by DeckJack Fix)"
  fi
fi
# runtime lock file of the stopped service (tmpfs, would vanish at logout anyway)
RT="${XDG_RUNTIME_DIR:-}"
case "$RT" in /*) [ -f "$RT/$NAME.lock" ] && [ ! -L "$RT/$NAME.lock" ] && rm -f "$RT/$NAME.lock" ;; esac
[ -d "$UNIT.d" ] && echo "==> note: $UNIT.d/ (your own drop-in configuration) was left in place"
if [ "$SD" -eq 1 ]; then
  systemctl --user daemon-reload || true
  systemctl --user reset-failed "$NAME.service" >/dev/null 2>&1 || true
fi
if [ "$removed" -eq 1 ]; then echo "==> DeckJack Fix uninstalled."; else echo "==> DeckJack Fix was not installed; nothing to do."; fi
