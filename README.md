# DeckJack Fix

**A community-developed workaround for [SteamOS issue #1593](https://github.com/ValveSoftware/SteamOS/issues/1593): on Steam Deck in Game Mode, the volume buttons sometimes stop changing the volume of wired 3.5 mm headphones.**

> **This is not an official fix.** It is not made, endorsed or supported by Valve. It works around the problem from the outside. When Valve fixes the underlying bug, you should not need it any more. Use at your own risk (see [LICENSE](LICENSE)).

> **Status: beta (v0.1.0-beta).** Tested on one Steam Deck OLED only; Steam Deck LCD is unverified. Feedback and test reports are welcome.

[Türkçe README](README.tr.md)

## The problem

With wired headphones in the 3.5 mm jack, the default output is correctly set to *Headphones* and game audio plays there. But the physical volume buttons (and sometimes the Quick Access slider) change the volume of the internal **Speaker** output instead. The volume slider moves, but what you hear does not change.

On the test device, the Steam client log (`~/.local/share/Steam/logs/steamui_audio.txt`) and the PipeWire route volumes confirmed it: every button press changed the speaker volume, and the headphone volume did not move. It happened after launching some games, after re-plugging the headphones, and after unplugging a USB DAC.

## How it works

A small Python script runs as a **systemd user service**. No root access. It does not change any system files, PipeWire or WirePlumber configuration. It only listens to `pactl subscribe` events and acts only while the internal **headphone output is the default output and the jack reports headphones plugged in**:

1. **Pre-emptive nudge.** When the headphones become active (service start, jack plugged in, default output switched back), it lowers the headphone volume by 1/65536 and restores it immediately. On the test device, Steam generally followed the most recently changed output, so this usually keeps the volume buttons on the headphones.
2. **Delta mirroring (fallback).** If the speaker volume changes anyway, only the *difference* is applied to the headphones: `headphones += new_speaker − old_speaker`.
   - Decreases are applied in full.
   - Increases are limited to about one Steam volume step (≈5 %) per event and never go above 100 %. A large external speaker change (e.g. from a mixer) therefore raises the headphones by at most one step.
   - Speaker mute is mirrored. Unmute is mirrored only if DeckJack Fix muted the headphones itself.
   - No mirroring happens right after the headphones become active or for 1.5 s after the speaker output is (re)created, because its level may simply be restored then.

   Once the headphone volume changes, Steam binds to it again.

When anything else is the active output (speakers, USB DAC, Bluetooth, HDMI), it does nothing. Only one instance runs per user (lock file in `$XDG_RUNTIME_DIR`).

Outputs are detected by their UCM port names (`[Out] Speaker`, `[Out] Headphones`) on the same sound card, not by model-specific sink names.

## Compatibility

| Configuration | Status |
|---|---|
| Steam Deck OLED, SteamOS 3.9.8 (stable), Steam client stable, PipeWire 1.6.8, WirePlumber 0.5.18, Game Mode | **Tested** (see [TEST-RESULTS.md](TEST-RESULTS.md)) |
| Steam Deck LCD | **Untested.** SteamOS's LCD UCM profile (`acp5x`) defines the same `Headphones` / `Speaker` devices, so detection is *expected* to work. Please report your results. |
| Other SteamOS versions | Untested |
| Desktop Mode | Untested (the bug was reported in Game Mode) |
| Non-Steam-Deck devices | Not supported. The installer refuses unless `--force` is given. |

Run `python3 deckjack_fix.py --check` to see what is detected on your device. It changes nothing.

## Install

From **Desktop Mode**, open Konsole:

```bash
git clone https://github.com/KRANYEN/deckjack-fix.git
cd deckjack-fix
python3 deckjack_fix.py --check   # optional: confirm detection, changes nothing
./install.sh
```

Then return to Game Mode. The installer:

- refuses to run as root,
- checks for `systemctl --user`, `pactl` with JSON output, `python3 ≥ 3.8`, a Steam Deck model and the expected outputs,
- installs `~/.local/share/deckjack-fix/` and `~/.config/systemd/user/deckjack-fix.service` (respects absolute `XDG_DATA_HOME` and the systemd user manager's `XDG_CONFIG_HOME`; paths may only contain letters, digits and `. _ / + -`),
- enables and starts the service.

Running it again is safe: unchanged files are not rewritten, and the service is not restarted. Options: `--no-start`, `--force`.

**Check it:**

```bash
systemctl --user status deckjack-fix
journalctl --user -u deckjack-fix -f
```

## Uninstall

```bash
~/.local/share/deckjack-fix/uninstall.sh
```

(or `./uninstall.sh` from the repository). This stops and disables the service and removes only the files the installer created. Volume levels stay as they are. Running it twice is safe.

## Try without installing

```bash
python3 deckjack_fix.py --dry-run
```

This logs what it would do without changing any volume. Stop it with Ctrl+C.

## Known limitations

See [KNOWN-LIMITATIONS.md](KNOWN-LIMITATIONS.md). In short: this is a workaround for closed-source Steam client behaviour. The nudge does not always prevent the wrong binding. In that case the first press goes through the speaker and is applied to the headphones as one step. One press can be lost if the speaker is already at 0 % or 100 %, and several quick volume-up presses merged into one event raise the headphones by only one step.

## Tests

```bash
python3 -m unittest discover -s tests -v   # logic, detection, service flow (no audio needed)
bash tests/test_install.sh                 # installer/uninstaller in a throwaway HOME with stub systemctl
```

## Privacy

No network access, no telemetry, no data collection. It reads and sets sink volumes through `pactl` and logs to the systemd journal.

## License

MIT, see [LICENSE](LICENSE). Not affiliated with Valve Corporation. Steam and Steam Deck are trademarks of Valve Corporation.
