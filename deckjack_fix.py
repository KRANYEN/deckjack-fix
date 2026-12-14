#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""DeckJack Fix - community workaround for SteamOS issue #1593.

In Steam Deck Game Mode, the volume buttons can end up adjusting the internal
*Speaker* output while audio is actually playing through the 3.5 mm *Headphones*
output, so the volume buttons appear to do nothing.

This is NOT an official Valve fix. It is a small user-level helper that, only
while the internal headphones are the default output and plugged in:

  1. When the headphones become active, nudges their volume by 1/65536 and
     restores it. Steam appears to follow the most recently changed output on
     the internal card, so this usually keeps Steam bound to the headphones.
  2. If the speaker volume changes anyway, applies only the *difference* to the
     headphones. Decreases are applied in full; increases are limited to about
     one Steam volume step per event and never go above 100 %. Speaker mute is
     mirrored; unmute is mirrored only if this tool muted the headphones.

When anything else is the active output (speakers, USB/Bluetooth audio, HDMI,
...) it changes nothing.
"""
import argparse, fcntl, json, os, select, subprocess, sys, time

__version__ = "0.1.0-beta"

SPK_PORT = "[Out] Speaker"
HP_PORT = "[Out] Headphones"
VMAX = 65536          # 100 % in PulseAudio volume units
MAX_UP = 3400         # largest increase applied per event (one Steam step is ~3277, i.e. 5 %)
DEBOUNCE_S = 0.02     # wait this long for more events before acting
BATCH_MAX_S = 0.2     # ...but never delay a check by more than this
SETTLE_S = 1.5        # after the speaker sink (re)appears, only re-baseline for this long
EXIT_LOCKED = 75      # another instance runs (manual start) / unusable runtime dir (systemd: no restart)
LOCK_RETRY_S = 5.0    # the systemd service retries the lock this often instead of failing


def log(msg):
    print(msg, flush=True)


# ---------------- pure logic (covered by tests/test_logic.py) ----------------

def apply_delta(hp_vols, old_spk, new_spk, max_up=MAX_UP):
    """Add the speaker volume change to each headphone channel.
    Decreases are applied in full (never below 0). Increases are limited to
    `max_up` per call and never push past 100 % (a level already above 100 %
    is not lowered by an increase)."""
    if len(old_spk) == len(new_spk) == len(hp_vols):
        deltas = [n - o for o, n in zip(old_spk, new_spk)]
    else:
        d = round(sum(new_spk) / len(new_spk) - sum(old_spk) / len(old_spk))
        deltas = [d] * len(hp_vols)
    out = []
    for h, d in zip(hp_vols, deltas):
        if d > 0:
            v = min(h + min(d, max_up), max(h, VMAX))
        elif d < 0:
            v = max(h + d, 0)
        else:
            v = h
        out.append(int(v))
    return out


def decide(prev_spk, cur_spk, hp, armed, muted_by_us=False):
    """prev_spk / cur_spk / hp: (volumes, mute) or None.
    Returns None (do nothing) or (new_volumes | None, new_mute | None, touch: bool)."""
    if not armed or prev_spk is None or cur_spk is None or hp is None or cur_spk == prev_spk:
        return None
    (ov, om), (nv, nm) = prev_spk, cur_spk
    hv, hm = hp
    new_vols = apply_delta(list(hv), list(ov), list(nv)) if tuple(nv) != tuple(ov) else None
    if new_vols is not None and new_vols == list(hv):
        new_vols = None
    new_mute = None
    if nm != om:
        if nm and not hm:
            new_mute = True                       # speaker muted -> mute headphones
        elif not nm and hm and muted_by_us:
            new_mute = False                      # undo only a mute we applied ourselves
    # Speaker changed but nothing to change on the headphones (e.g. already at
    # 100 %): nudge them so Steam re-binds to the headphones.
    touch = new_vols is None and new_mute is None
    return (new_vols, new_mute, touch)


def sink_state(s):
    """(volumes, mute) of a sink, or None if it reports no channels."""
    if not s:
        return None
    try:
        vols = tuple(int(v["value"]) for v in s["volume"].values())
        return (vols, bool(s["mute"])) if vols else None
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def hp_available(hp):
    return any(p.get("name") == hp.get("active_port") and p.get("availability") == "available"
               for p in hp.get("ports", []))


def find_pair(sinks):
    """Find the internal speaker and headphone sinks on the same sound card.
    Matches by UCM port name, not by card or device name, so it does not depend
    on the Steam Deck model. Returns (speaker, headphones); either may be None."""
    def card(s):
        return (s.get("properties") or {}).get("alsa.card")
    spks = [s for s in sinks if s.get("active_port") == SPK_PORT]
    hps = [s for s in sinks if s.get("active_port") == HP_PORT]
    for spk in spks:
        for hp in hps:
            if card(spk) is not None and card(spk) == card(hp):
                return spk, hp
    return None, None


def batches(fd, debounce=DEBOUNCE_S, max_s=BATCH_MAX_S):
    """Yield lists of complete lines read from `fd`. Lines arriving within
    `debounce` of each other are grouped, but a group never waits longer than
    `max_s`. Ends when the stream ends."""
    buf = b""
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            return
        start = time.monotonic()
        lines = []
        eof = False
        while True:
            buf += chunk
            *new, buf = buf.split(b"\n")
            lines += new
            remaining = max_s - (time.monotonic() - start)
            if remaining <= 0:
                break
            r, _, _ = select.select([fd], [], [], min(debounce, remaining))
            if not r:
                break
            chunk = os.read(fd, 4096)
            if not chunk:
                eof = True
                break
        yield [l.decode(errors="replace") for l in lines]
        if eof:
            return


# ---------------- PulseAudio (pipewire-pulse) access ----------------

def pactl(*args):
    return subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=5)


def list_sinks():
    r = pactl("-f", "json", "list", "sinks")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "pactl failed")
    data = json.loads(r.stdout or "[]")
    if not isinstance(data, list):
        raise RuntimeError("unexpected pactl output")
    return data


def default_sink():
    r = pactl("-f", "json", "info")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "pactl failed")
    return json.loads(r.stdout).get("default_sink_name")


def acquire_lock():
    """One instance per user. Returns the lock fd, or None if another instance holds it."""
    d = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    fd = os.open(os.path.join(d, "deckjack-fix.lock"),
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    return fd


class Fixer:
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.default = None
        self.spk_idx = self.hp_idx = None
        self.spk_id = None          # (name, index) of the speaker sink last seen
        self.last_spk = None        # (volumes, mute) baseline of that sink
        self.settle_until = 0.0
        self.armed = False
        self.muted_by_us = False
        self.idle_why = ""          # last logged reason the headphones are not active

    def refresh_default(self):
        try:
            self.default = default_sink()
        except Exception as e:
            log(f"could not read default sink: {e}")

    def write(self, *args):
        """Run a state-changing pactl command. Never raises."""
        if self.dry_run:
            return True
        try:
            r = pactl(*args)
        except Exception as e:
            log(f"pactl {args[0]} failed: {e}")
            return False
        if r.returncode != 0:
            log(f"pactl {args[0]} failed: {r.stderr.strip()}")
            return False
        return True

    def set_vol(self, name, vols):
        return self.write("set-sink-volume", name, *[str(v) for v in vols])

    def nudge(self, name, vols):
        self.set_vol(name, [v - 1 if v > 0 else v + 1 for v in vols])
        self.set_vol(name, list(vols))

    def fresh_hp(self, name):
        """Re-read the headphone sink right before writing."""
        try:
            return sink_state(next((s for s in list_sinks() if s.get("name") == name), None))
        except Exception as e:
            log(f"read error: {e}")
            return None

    def check(self):
        # Re-read the default output on every check: at login the audio stack is
        # still starting, and a value read once can stay stale with no later event.
        self.refresh_default()
        try:
            sinks = list_sinks()
        except Exception as e:
            log(f"read error: {e}")
            return
        spk, hp = find_pair(sinks)
        self.spk_idx = spk["index"] if spk else None
        self.hp_idx = hp["index"] if hp else None
        tag = "[dry-run] " if self.dry_run else ""
        now = time.monotonic()

        spk_id = (spk["name"], spk["index"]) if spk else None
        cur = sink_state(spk)
        hp_st = sink_state(hp)
        reset = spk_id != self.spk_id              # speaker sink appeared, vanished or was re-created
        if reset:
            self.spk_id = spk_id
            self.settle_until = now + SETTLE_S
        if hp_st and not hp_st[1]:
            self.muted_by_us = False               # headphones are unmuted now, whoever did it

        armed = bool(hp) and hp_st is not None and self.default == hp["name"] and hp_available(hp)
        if not hp or hp_st is None:
            why = "headphone output not found"
        elif not hp_available(hp):
            why = "jack unplugged"
        elif self.default != hp["name"]:
            why = f"default output is {self.default}"
        else:
            why = None
        if why and why != self.idle_why:
            log(f"{tag}headphones not active: {why}")
        self.idle_why = why
        if armed and not self.armed:               # just became active: nudge and re-baseline only
            self.armed = True
            self.last_spk = cur
            fresh = self.fresh_hp(hp["name"])      # use the newest level, never an older one
            if fresh is not None:
                self.nudge(hp["name"], fresh[0])
                log(f"{tag}headphones active: nudged headphone volume so Steam binds to them")
            return
        if not armed:
            self.muted_by_us = False               # a mute we applied is not undone after a switch
        self.armed = armed

        if reset or now < self.settle_until:       # re-baseline only, never mirror
            self.last_spk = cur
            return

        act = decide(self.last_spk, cur, hp_st, armed, self.muted_by_us)
        prev = self.last_spk
        self.last_spk = cur
        if not act:
            return
        new_vols, new_mute, touch = act
        fresh = self.fresh_hp(hp["name"])
        if fresh is None or fresh != hp_st:
            log(f"{tag}headphones changed meanwhile; skipped")
            return
        ok = True
        if new_vols is not None:
            ok = self.set_vol(hp["name"], new_vols) and ok
        if new_mute is not None:
            if self.write("set-sink-mute", hp["name"], "1" if new_mute else "0"):
                self.muted_by_us = new_mute
            else:
                ok = False
        if touch:
            self.nudge(hp["name"], hp_st[0])
        if not ok:
            log(f"{tag}speaker change NOT applied to headphones (pactl write failed)")
            return
        old = hp_st[0][0]
        log(f"{tag}speaker change applied to headphones: "
            f"speaker {prev[0][0]/VMAX:.2f}->{cur[0][0]/VMAX:.2f}, "
            f"headphones {old/VMAX:.2f}->{(new_vols[0] if new_vols else old)/VMAX:.2f}"
            + (f", mute={new_mute}" if new_mute is not None else "")
            + (" (nudged)" if touch else ""))

    def wants(self, line):
        """Does this `pactl subscribe` line need a check? Our own headphone
        changes and unrelated sinks (USB/Bluetooth/HDMI) are ignored."""
        if "on server" in line:
            return "default"
        if "on card" in line:
            return "check"
        if "on sink #" in line:
            if "'new'" in line or "'remove'" in line:
                return "check"
            try:
                idx = int(line.rsplit("#", 1)[1])
            except ValueError:
                return "check"
            if idx == self.spk_idx or self.spk_idx is None or self.hp_idx is None:
                return "check"
        return None

    def run(self):
        # Subscribe first, so no change between the first read and the
        # subscription can be missed (matters at login, while the audio stack starts).
        p = subprocess.Popen(["pactl", "subscribe"], stdout=subprocess.PIPE)
        mode = " (dry-run: no changes will be made)" if self.dry_run else ""
        log(f"DeckJack Fix {__version__} started{mode}")
        try:
            self.check()
        except Exception as e:
            log(f"unexpected error: {e!r}")
        for lines in batches(p.stdout.fileno()):
            wants = {self.wants(l) for l in lines}
            try:
                if wants - {None}:
                    self.check()
            except Exception as e:                 # never die on an unexpected sink layout
                log(f"unexpected error: {e!r}")
        log("pactl subscribe ended; exiting so systemd can restart the service")
        return 1


def model_name():
    try:
        with open("/sys/class/dmi/id/product_name") as f:
            return f.read().strip()
    except OSError:
        return "unknown"


def check_mode():
    """Print what DeckJack Fix detects on this device. Changes nothing.
    Exit codes: 0 detected, 1 not detected, 2 audio system not reachable."""
    print(f"DeckJack Fix {__version__}")
    print(f"Device model (DMI product_name): {model_name()}  (Jupiter = Steam Deck LCD, Galileo = Steam Deck OLED)")
    try:
        sinks = list_sinks()
        default = default_sink()
    except Exception as e:
        print(f"ERROR: cannot query the audio system with 'pactl -f json': {e}")
        return 2
    spk, hp = find_pair(sinks)
    if not spk or not hp:
        print(f"NOT DETECTED: no sinks with active ports '{SPK_PORT}' and '{HP_PORT}' on the same card.")
        print("Sinks seen:")
        for s in sinks:
            print(f"  {s.get('name')}  active_port={s.get('active_port')}")
        return 1
    def lvl(s):
        st = sink_state(s)
        return f"{st[0][0]/VMAX:.2f}" if st else "?"
    print(f"Speaker sink:    {spk['name']}  volume={lvl(spk)}")
    print(f"Headphones sink: {hp['name']}  volume={lvl(hp)}  jack={'plugged' if hp_available(hp) else 'not plugged'}")
    print(f"Default sink:    {default}")
    print("OK: supported layout detected.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Community workaround for SteamOS issue #1593 (Steam Deck 3.5 mm headphone volume buttons).")
    ap.add_argument("--check", action="store_true", help="print detected outputs and exit; changes nothing")
    ap.add_argument("--dry-run", action="store_true", help="run and log decisions without changing any volume")
    ap.add_argument("--service", action="store_true", help="used by the systemd unit: wait for the lock instead of exiting if another instance runs")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    if a.check:
        return check_mode()
    if not a.dry_run:
        waited = False
        while True:
            try:
                lock = acquire_lock()
            except OSError as e:
                log(f"cannot create lock file: {e}")
                return EXIT_LOCKED
            if lock is not None:
                break
            if not a.service:
                log("another DeckJack Fix instance is already running; exiting")
                return EXIT_LOCKED
            if not waited:                         # the service waits instead of failing
                log("another DeckJack Fix instance is running; waiting for it to exit")
                waited = True
            time.sleep(LOCK_RETRY_S)
        if waited:
            log("lock acquired")
    return Fixer(dry_run=a.dry_run).run()


if __name__ == "__main__":
    sys.exit(main())
