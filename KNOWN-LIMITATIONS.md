# Known limitations

1. **Workaround, not a fix.** The root cause is in the closed-source Steam client (SteamOS issue #1593). DeckJack Fix corrects the symptom from outside. A future Steam or SteamOS update could make it unnecessary or change the behaviour it relies on.

2. **Steam's output binding is not fully understood.** On the test device, Steam generally followed the most recently changed output on the internal card, but not always. The pre-emptive nudge did not prevent a wrong binding:
   - after launching a game,
   - after unplugging a USB DAC and re-plugging the 3.5 mm headphones.

   In those cases the delta fallback took over: the first press changed the headphones by exactly one step, and later presses went to the headphones directly.

3. **A press can be lost at the speaker's limits.** If Steam is bound to the speaker and the speaker is already at 100 % (or 0 %), a volume-up (or volume-down) press changes nothing that the service can see. Press the other direction once. After that, presses control the headphones.

4. **The speaker volume changes as a side effect.** While Steam is wrongly bound to the speaker, the speaker level moves with your presses and is not restored. The next time you use the speakers, the level may differ from what you left it at.

5. **Speaker volume changes from other sources are mirrored while headphones are active.** If an app or the Desktop Mode mixer changes the *speaker* volume while the headphones are the active output, the change is applied to the headphones too. For hearing safety, increases are limited to about one Steam step (≈5 %) per event; decreases are applied in full.

5a. **Quick volume-up bursts can be under-applied.** If several presses reach the service as one event (within about 20 ms) while Steam is bound to the speaker, the headphones go up by only one step. After that change Steam is normally bound to the headphones again, and further presses work directly.

5b. **Mute rules.** Speaker mute is mirrored. Speaker unmute is mirrored only if DeckJack Fix muted the headphones itself, so headphones you muted on purpose stay muted.

5c. **Short blind periods.** Nothing is mirrored in the check where the headphones become active, or for 1.5 s after the speaker output appears or is re-created (for example after a profile change or a PipeWire restart). A press during that time is not mirrored.

6. **The nudge is a real volume change.** It lowers the headphone volume by 1/65536 (about 0.0015 %) and restores it. This was not audible in testing, and it appears briefly in the Steam audio log.

7. **Tested on one configuration only.** Steam Deck OLED, SteamOS 3.9.8, Game Mode. Steam Deck LCD, other SteamOS versions, Desktop Mode and behaviour across SteamOS updates are untested.

8. **Only the internal 3.5 mm headphone output is handled.** USB, Bluetooth and HDMI outputs are deliberately left alone. Issue #1593 reports no problem with them, and this tool does not address any problems there.

9. **One instance per user.** A second copy (for example a manual run next to the service) exits immediately (exit code 75), so changes are never applied twice. `--dry-run` and `--check` are not limited, because they write nothing. A *different* tool that also mirrors volumes cannot be detected.

10. **Installer paths.** Install paths may only contain letters, digits and `. _ / + -`. Otherwise the installer refuses and writes nothing.

11. **Requirements:** a systemd user session, `pactl` with JSON output (`pactl -f json`, PulseAudio 16+ or PipeWire's pactl), `python3 ≥ 3.8`. The service starts with your user session. It runs a `pactl subscribe` process (about 5 MB) and a Python process (about 13 MB).
