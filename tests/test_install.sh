#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Installer/uninstaller tests in a throwaway HOME with stub `systemctl` and `pactl`.
# Touches neither your real systemd user session nor your real home directory.
# Run:  bash tests/test_install.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/home"
pass=0; fail=0
ok()   { echo "PASS  $1"; pass=$((pass+1)); }
bad()  { echo "FAIL  $1"; fail=$((fail+1)); }
check(){ if eval "$2"; then ok "$1"; else bad "$1"; fi; }

cat > "$T/bin/systemctl" <<EOF
#!/usr/bin/env bash
echo "\$*" >> "$T/systemctl.log"
case "\$*" in
  *show-environment*) [ -n "\${STUB_SD_XDG_CONFIG:-}" ] && echo "XDG_CONFIG_HOME=\$STUB_SD_XDG_CONFIG"; exit 0 ;;
  *is-active*) [ -e "$T/active" ]; exit \$? ;;
  *restart*) touch "$T/active" ;;
  *"disable --now"*) rm -f "$T/active" ;;
esac
exit 0
EOF
cat > "$T/bin/pactl" <<EOF
#!/usr/bin/env bash
case "\$*" in
  "-f json list sinks") cat "$REPO/tests/fixtures/oled_sinks.json" ;;
  "-f json info") echo '{"default_sink_name":"x"}' ;;
esac
EOF
chmod +x "$T/bin/"*
run() { env -u XDG_DATA_HOME -u XDG_CONFIG_HOME HOME="$T/home" PATH="$T/bin:$PATH" "$@"; }

D="$T/home/.local/share/deckjack-fix"; U="$T/home/.config/systemd/user/deckjack-fix.service"

# 1. fresh install
out="$(run bash "$REPO/install.sh" --force)"
check "fresh install: files present" '[ -f "$D/deckjack_fix.py" ] && [ -x "$D/uninstall.sh" ] && [ -f "$U" ]'
check "unit points to installed script" 'grep -q "ExecStart=.*python3 -I $D/deckjack_fix.py --service$" "$U"'
check "unit has no unexpanded placeholders" '! grep -q "@" "$U"'
check "daemon-reload, enable, restart called" 'grep -q "^--user daemon-reload" "$T/systemctl.log" && grep -q "^--user enable" "$T/systemctl.log" && grep -q "^--user restart" "$T/systemctl.log"'
check "installed script identical to repo" 'cmp -s "$REPO/deckjack_fix.py" "$D/deckjack_fix.py"'

# 2. second install is a no-op
: > "$T/systemctl.log"
out="$(run bash "$REPO/install.sh" --force)"
check "re-install: nothing reinstalled" '! grep -q "^==> installed /" <<<"$out"'
check "re-install: no restart" '! grep -q "restart" "$T/systemctl.log"'
check "re-install: reports nothing to do" 'grep -q "nothing to do" <<<"$out"'

# 3. damaged install is repaired and restarted
echo "# tampered" >> "$D/deckjack_fix.py"; : > "$T/systemctl.log"
run bash "$REPO/install.sh" --force >/dev/null
check "repair: script restored" 'cmp -s "$REPO/deckjack_fix.py" "$D/deckjack_fix.py"'
check "repair: service restarted" 'grep -q "restart" "$T/systemctl.log"'

# 4. --no-start
rm -f "$T/active"; : > "$T/systemctl.log"
run bash "$REPO/install.sh" --force --no-start >/dev/null
check "--no-start: enabled but not started" 'grep -q "enable" "$T/systemctl.log" && ! grep -q "restart" "$T/systemctl.log"'

# 5. refuses root (stub id)
mkdir -p "$T/rootbin"; printf '#!/bin/sh\necho 0\n' > "$T/rootbin/id"; chmod +x "$T/rootbin/id"
if env HOME="$T/home" PATH="$T/rootbin:$T/bin:$PATH" bash "$REPO/install.sh" --force >/dev/null 2>&1; then bad "install refuses root"; else ok "install refuses root"; fi
if env HOME="$T/home" PATH="$T/rootbin:$T/bin:$PATH" bash "$REPO/uninstall.sh" >/dev/null 2>&1; then bad "uninstall refuses root"; else ok "uninstall refuses root"; fi

# 6. uninstall keeps unrelated files, then is idempotent
echo keep > "$D/user-notes.txt"; : > "$T/systemctl.log"
out="$(run bash "$D/uninstall.sh")"
check "uninstall: our files removed" '[ ! -e "$D/deckjack_fix.py" ] && [ ! -e "$D/uninstall.sh" ] && [ ! -e "$U" ]'
check "uninstall: unrelated file kept" '[ -f "$D/user-notes.txt" ]'
check "uninstall: service disabled and stopped" 'grep -q "disable --now deckjack-fix.service" "$T/systemctl.log"'
rm -f "$D/user-notes.txt"
out="$(run bash "$REPO/uninstall.sh")"
check "uninstall again: leftover folder removed and reported" 'grep -q "removed $D" <<<"$out" && grep -q "uninstalled" <<<"$out"'
out="$(run bash "$REPO/uninstall.sh")"
check "uninstall a third time: exit 0 and nothing to do" 'grep -q "nothing to do" <<<"$out"'
check "uninstall: empty data dir removed" '[ ! -d "$D" ]'

# 7. XDG: data dir from the shell, unit dir from the systemd user manager's environment
X="$T/xdg"; env HOME="$T/home" XDG_DATA_HOME="$X/data" STUB_SD_XDG_CONFIG="$X/config" PATH="$T/bin:$PATH" bash "$REPO/install.sh" --force >/dev/null
check "XDG paths respected" '[ -f "$X/data/deckjack-fix/deckjack_fix.py" ] && [ -f "$X/config/systemd/user/deckjack-fix.service" ]'
# uninstall from a shell WITHOUT XDG_DATA_HOME still finds the data dir via the unit
env -u XDG_DATA_HOME HOME="$T/home" STUB_SD_XDG_CONFIG="$X/config" PATH="$T/bin:$PATH" bash "$REPO/uninstall.sh" >/dev/null
check "XDG uninstall clean from a different shell environment" '[ ! -e "$X/data/deckjack-fix" ] && [ ! -e "$X/config/systemd/user/deckjack-fix.service" ]'
env HOME="$T/home" XDG_DATA_HOME="relative/dir" PATH="$T/bin:$PATH" bash "$REPO/install.sh" --force >/dev/null
check "relative XDG_DATA_HOME ignored (spec)" '[ -f "$D/deckjack_fix.py" ] && [ ! -e "$T/home/relative" ] && [ ! -e "relative" ]'
run bash "$REPO/uninstall.sh" >/dev/null

# 7b. unsafe characters in paths are refused before anything is written
for bad_home in "$T/a&b" "$T/a|b" "$T/a b" "$T/a%b" "$T/a\$b"; do
  mkdir -p "$bad_home"
  if env -u XDG_DATA_HOME HOME="$bad_home" PATH="$T/bin:$PATH" bash "$REPO/install.sh" --force >/dev/null 2>&1; then bad "unsafe path refused: $bad_home"
  elif [ -n "$(find "$bad_home" -mindepth 1 -print -quit)" ]; then bad "unsafe path left files: $bad_home"
  else ok "unsafe path refused cleanly: ${bad_home#$T/}"; fi
done

# 7c. --no-start on an update while running tells the user to restart
run bash "$REPO/install.sh" --force >/dev/null; echo "# old" >> "$D/deckjack_fix.py"
out="$(run bash "$REPO/install.sh" --force --no-start)"
check "--no-start update while running: restart hint" 'grep -q "still uses the old version" <<<"$out"'
check "unit uses /usr/bin/python3 when present" '[ ! -x /usr/bin/python3 ] || grep -q "^ExecStart=/usr/bin/python3 -I " "$U"'
check "unit has start limit and no-restart on lock" 'grep -q "^StartLimitBurst=" "$U" && grep -q "^RestartPreventExitStatus=75" "$U"'

# 7d. uninstall: dangling unit symlink removed, user drop-in kept and reported
mkdir -p "$U.d"; echo "[Unit]" > "$U.d/local.conf"
rm -f "$U"; ln -s "$T/does-not-exist" "$U"
out="$(run bash "$REPO/uninstall.sh")"
check "uninstall removes a dangling unit symlink" '[ ! -L "$U" ]'
check "uninstall keeps and reports user drop-in" '[ -f "$U.d/local.conf" ] && grep -q "drop-in" <<<"$out"'
rm -rf "$U.d"

# 7d2. uninstall removes the runtime lock file of the stopped service
mkdir -p "$T/rt"; run bash "$REPO/install.sh" --force >/dev/null; touch "$T/rt/deckjack-fix.lock"
XDG_RUNTIME_DIR="$T/rt" run bash "$REPO/uninstall.sh" >/dev/null
check "uninstall removes runtime lock file" '[ ! -e "$T/rt/deckjack-fix.lock" ]'

# 7e. marker file; uninstall never touches a folder without it (e.g. a git clone)
run bash "$REPO/install.sh" --force >/dev/null
check "install writes marker file" '[ -f "$D/.deckjack-fix-installed" ]'
CLONE="$T/home/src/deckjack-fix"; mkdir -p "$CLONE"; cp "$REPO/deckjack_fix.py" "$REPO/uninstall.sh" "$CLONE/"
sed -i "s|^ExecStart=.*|ExecStart=/usr/bin/python3 -I $CLONE/deckjack_fix.py|" "$U"   # user edited the unit
run bash "$REPO/uninstall.sh" >/dev/null
check "uninstall leaves an unmarked clone alone" '[ -f "$CLONE/deckjack_fix.py" ] && [ -f "$CLONE/uninstall.sh" ]'
check "uninstall still removes the real install" '[ ! -e "$D" ] && [ ! -e "$U" ]'

# 7f. a failure while copying files is reported (ERR trap also inside functions)
mkdir -p "$T/ro/.local/share" "$T/ro/.config"; chmod 0500 "$T/ro/.local/share"
out="$(env -u XDG_DATA_HOME HOME="$T/ro" PATH="$T/bin:$PATH" bash "$REPO/install.sh" --force 2>&1)" && rc=0 || rc=$?
chmod 0700 "$T/ro/.local/share"
check "install failure inside install_file is reported" '[ "$rc" -ne 0 ] && grep -q "did not complete" <<<"$out"'

# 8. model check without --force (only meaningful on a Steam Deck)
MODEL="$(cat /sys/class/dmi/id/product_name 2>/dev/null || echo unknown)"
if [ "$MODEL" = Jupiter ] || [ "$MODEL" = Galileo ]; then
  run bash "$REPO/install.sh" --no-start >/dev/null && ok "install without --force on Steam Deck ($MODEL)" || bad "install without --force on Steam Deck ($MODEL)"
  run bash "$REPO/uninstall.sh" >/dev/null
else
  if run bash "$REPO/install.sh" >/dev/null 2>&1; then bad "non-Deck refused without --force"; else ok "non-Deck refused without --force"; fi
fi

echo; echo "$pass passed, $fail failed"
[ "$fail" -eq 0 ]
