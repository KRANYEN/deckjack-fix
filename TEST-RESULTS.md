# Test results

Test date: 2026-12-14. One device only (Steam Deck OLED). **Steam Deck LCD is unverified.** Results on other devices or software versions are unknown.

## Test environment

| Item | Value |
|---|---|
| Device | Steam Deck OLED (DMI `Galileo`) |
| SteamOS | 3.9.8, build 20261208.2, stable branch |
| Steam client | stable |
| Audio stack | PipeWire 1.6.8, WirePlumber 0.5.18, pactl 17.0 (PipeWire) |
| Python | 3.14 |
| Mode | Game Mode |
| Headphones | wired 3.5 mm in-ear monitors |
| Other output | USB-C DAC/amp (Aune Yuki) |
| Games | Amnesia: The Dark Descent (Proton), Slay the Spire 2 (native Linux) |

## Which build was tested how

The volume logic was first field-tested with physical button presses as a **private pre-release build**. That build used hard-coded sink names and non-English log messages.

**This release build (0.1.0-beta)** then went through an independent code and security review. The review fixes changed its behaviour (see CHANGELOG):
- increases are limited per event;
- nothing is mirrored while the headphones become active or while the speaker output settles;
- unmute is mirrored only after a mute by the service;
- one instance per user;
- safer installer and uninstaller.

The installed release build was then **field-tested with physical buttons on the device** (below). That test found one more bug (a stale default output after a reboot), which was fixed and re-tested.

## Automated tests (release build)

| Suite | Result |
|---|---|
| `tests/test_logic.py`: delta, per-channel, channel mismatch, clamps, values above 100 %, increase limit per event, external 0→100 % jump moves the headphones by one step only, mute/unmute rules, rapid presses, unexpected sink data | 26/26 passed |
| `tests/test_detection.py`: detection (OLED fixture, synthetic LCD layout, USB/HDMI sinks, different cards, missing headphones, jack availability); service flow against a fake pactl; re-created speaker sink, change in the activation batch, fresh re-read before writing, write timeouts, mute flag reset, first-check errors, start-up race (default output set after start without a server event; subscription before first read), single-instance lock and lock wait under systemd, event batching | 30/30 passed |
| `tests/test_install.sh`: fresh install, idempotent re-install, repair, `--no-start` (incl. restart hint on update), refuses root, unsafe path characters refused with nothing written, XDG handling (systemd's config dir, relative values ignored, uninstall from a different environment), marker file (uninstall never touches an unmarked folder such as a git clone), partial-install error message, dangling unit symlink, user drop-ins kept, runtime lock file removed, repeated uninstall | 38/38 passed |
| `systemd-analyze --user verify` on the generated unit | no warnings |

## Live checks of the release build on the device

| Check | Result |
|---|---|
| `--check` | Detected the speaker and headphone sinks, jack plugged, headphones default; exit 0 |
| `--dry-run` next to the pre-release service, speaker +1 % then back | Same decisions as the pre-release service in both directions; dry-run wrote nothing |

## Field tests of the installed release build (physical buttons)

The pre-release service was stopped and disabled, and a local systemd `Conflicts=` drop-in made sure the two could never run together. The package was then installed like an end user would: copied to a fresh folder, `python3 deckjack_fix.py --check`, `./install.sh`.

| Scenario | Result |
|---|---|
| Install | Files and unit installed, service enabled and started, nudge on start; installed script identical to the package |
| Second `./install.sh` | "already installed and running; nothing to do", nothing changed |
| Manual second instance while the service runs | Exited immediately with code 75 |
| Starting the pre-release service | systemd stopped DeckJack Fix (and vice versa); never both running |
| Amnesia | Presses changed the headphones directly (0.88→0.98→0.88); speaker unchanged |
| Re-plugging the 3.5 mm jack in Amnesia | Nudge on re-plug. After 4 direct presses Steam switched to the speaker once (0.60→0.55); the headphones followed by exactly one step (0.88→0.83); then direct again |
| Slay the Spire 2 | Presses changed the headphones directly (0.72↔0.82); the service did nothing |
| USB DAC (Aune Yuki) plugged in | Only the DAC volume changed (0.74↔0.84); speaker and headphones unchanged; no service activity |
| USB DAC out, 3.5 mm back in | Nudge; Steam still went to the speaker once (0.55→0.50); the headphones followed by one step (0.82→0.77); then direct |
| **Reboot (first attempt): FAILED** | The service started before the audio stack had set the default output, read a stale value once and never became active. Steam controlled the speaker, the headphones did not change. |
| Reboot after the fix | Log: "headphones not active: default output is @DEFAULT_SINK@" at start, then "headphones active" one second later. In Amnesia, the first press went to the speaker (0.50→0.55) and the headphones followed by one step (0.72→0.77); all later presses changed the headphones directly (down to 0.37) |
| Uninstall (`~/.local/share/deckjack-fix/uninstall.sh`) | Service stopped and disabled, unit and data folder removed, local drop-in kept and reported; exit 0 |
| Second uninstall | "not installed; nothing to do"; exit 0 |
| Suspend / resume (release build `0.1.0-beta`, installed with `./install.sh`) | The same service process kept running across suspend (no restart). Before suspend, the first press went to the speaker and the headphones followed by one step (0.57→0.62); after resume, all presses changed the headphones directly (0.62→0.67→0.62→0.57); speaker unchanged |
| Uninstall after this test | Service removed, runtime lock file removed |

No sudden volume increase was observed. The first-attempt reboot failure did not raise any volume: the service simply did nothing.

## Field tests with physical buttons (pre-release build, same core logic)

| Scenario | Result |
|---|---|
| Amnesia, bug state forced, nudge disabled (fallback only): speaker 0.30, headphones 0.64 | First press: speaker 0.30→0.35, headphones changed by one step, 0.64→0.69 (a previous absolute-copy version would have dropped them to 0.35). Next presses went to the headphones directly: 0.74, 0.79, 0.74, 0.69, 0.64. |
| Amnesia, bug state forced, service started (nudge) | All presses went to the headphones; the speaker did not change |
| Re-plugging the 3.5 mm jack in Amnesia | Nudge on re-plug; all presses went to the headphones |
| Slay the Spire 2 | First press after launch went to the speaker; the headphones changed by one step; next presses went to the headphones directly |
| USB DAC plugged in | The DAC became default; only the DAC volume changed (0.74–0.84); the speaker and headphones did not change; the service did nothing |
| USB DAC unplugged, 3.5 mm re-plugged | Nudge on re-plug, but the first press still went to the speaker; the headphones changed by one step; then direct |
| Reboot | Service started automatically, nudged when the headphones became active; one later speaker change was applied as one step |
| Suspend / resume | Service process kept running across suspend; behaviour unchanged after resume |

No sudden volume jump was observed in any scenario.

Note: the pre-release build had the same start-up race found above. In its reboot test it became active only 25 s after start, when an unrelated audio event happened to trigger a re-read. The same fix was applied to the pre-release build afterwards; after a reboot it became active one second after start.

## Resource use (pre-release build, same event loop)

| Measurement | Result |
|---|---|
| Idle CPU over 5 min | 0 ms, 0 context switches |
| CPU per speaker-change event (40-event burst) | about 16 ms |
| 30 back-to-back changes | coalesced, 32 ms total |
| Memory | cgroup about 8 MiB (peak about 11 MiB); RSS: Python about 14 MB, `pactl subscribe` about 5 MB |
| Battery | No measurable effect (idle CPU 0) |

The release build re-reads the default output on every check, which adds one short `pactl` call per speaker/card event. It still does nothing while idle. Its per-event CPU use was not re-measured.

The upper clamp (100 %) was verified by unit tests only and not by a live test, to avoid loud output in the headphones.
