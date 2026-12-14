# Changelog

## 0.1.0-beta (unreleased)

First public beta. Tested on one Steam Deck OLED; Steam Deck LCD is unverified.

- Applies only the speaker volume *change* to the headphones (no jumps), clamped to 0-100 %, mirrors mute.
- Nudges the headphone volume by 1/65536 when the headphones become the active output, so Steam binds to them.
- Detects the internal speaker/headphone outputs by UCM port name on the same card (no model-specific sink names).
- `--check` and `--dry-run` modes.
- Rootless, idempotent `install.sh` / `uninstall.sh`.
- Coalesces bursts of events (a batch waits at most 200 ms) and does not react to events on its own headphone sink or on unrelated outputs (USB, Bluetooth, HDMI).

Changes after the pre-release audit:
- Increases are limited to about one Steam step (≈5 %) per event; decreases are still applied in full.
- No mirroring when the headphones become active, or for 1.5 s after the speaker sink appears or is re-created (identity tracked by name and index).
- Unmute is mirrored only if DeckJack Fix muted the headphones.
- The headphone level is re-read right before writing; the write is skipped if it changed meanwhile.
- Single instance per user (flock in `$XDG_RUNTIME_DIR`, exit 75, `RestartPreventExitStatus=75`).
- pactl write failures and timeouts are logged instead of crashing; unexpected sink data is handled.
- systemd: `StartLimitBurst=5` in 60 s, `RestartSec=5`.
- The systemd service waits for the lock (`--service`) instead of failing when a manual instance runs.

Changes after the real-device test:
- Fixed: after a reboot the service could read the default output before the audio stack had set it, and then never become active. The default output is now re-read on every check, and `pactl subscribe` starts before the first read.
- The service logs why the headphones are not active (not found, jack unplugged, other default output) when that changes.
- The uninstaller removes the runtime lock file.
- Installer: refuses unsafe path characters, ignores relative XDG paths, takes the unit directory from the systemd user manager's environment, prefers `/usr/bin/python3`, reports partial installs and "restart needed" for `--no-start` updates.
- Uninstaller: finds the data directory from the installed unit, removes dangling symlinks, keeps and reports user drop-ins, and tolerates `daemon-reload` failures.
