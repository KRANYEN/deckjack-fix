# SPDX-License-Identifier: MIT
"""Output detection and service-flow tests against a fake PulseAudio server.
No audio system needed.

Fixtures:
  fixtures/oled_sinks.json  - captured on a Steam Deck OLED (SteamOS, PipeWire 1.6.8),
                              reduced to the fields used here; volumes normalised.
  LCD layout below          - SYNTHETIC. Built from the port names in the acp5x UCM
                              profile shipped with SteamOS; not captured on LCD hardware.
"""
import copy, importlib.util, json, os, subprocess, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("deckjack_fix", os.path.join(HERE, "..", "deckjack_fix.py"))
dj = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dj)

with open(os.path.join(HERE, "fixtures", "oled_sinks.json")) as f:
    OLED = json.load(f)


def sink(index, name, port, card, avail="availability unknown", vol=32768, mute=False):
    return {"index": index, "name": name, "mute": mute, "state": "IDLE",
            "volume": {"front-left": {"value": vol}, "front-right": {"value": vol}},
            "active_port": port,
            "ports": [{"name": port, "availability": avail}],
            "properties": {"alsa.card": str(card)}}


LCD_SYNTHETIC = [
    sink(50, "alsa_output.SYNTHETIC-acp5x.HiFi__Speaker__sink", "[Out] Speaker", 1),
    sink(51, "alsa_output.SYNTHETIC-acp5x.HiFi__Headphones__sink", "[Out] Headphones", 1, "available"),
]
USB_DAC = sink(80, "alsa_output.usb-EXAMPLE_DAC-00.analog-stereo", "analog-output", 3)
HDMI = sink(90, "alsa_output.pci-EXAMPLE.hdmi-stereo", "[Out] HDMI1", 0, "available")


class DetectionTests(unittest.TestCase):
    def test_oled_fixture(self):
        spk, hp = dj.find_pair(OLED)
        self.assertTrue(spk["name"].endswith("HiFi__Speaker__sink"))
        self.assertTrue(hp["name"].endswith("HiFi__Headphones__sink"))

    def test_lcd_synthetic_layout(self):
        spk, hp = dj.find_pair(LCD_SYNTHETIC)
        self.assertEqual((spk["index"], hp["index"]), (50, 51))

    def test_extra_usb_and_hdmi_sinks_ignored(self):
        spk, hp = dj.find_pair([USB_DAC, HDMI] + copy.deepcopy(OLED))
        self.assertEqual((spk["index"], hp["index"]), (OLED[0]["index"], OLED[1]["index"]))

    def test_ports_on_different_cards_not_paired(self):
        a = sink(1, "a", "[Out] Speaker", 1)
        b = sink(2, "b", "[Out] Headphones", 2, "available")
        self.assertEqual(dj.find_pair([a, b]), (None, None))

    def test_missing_headphones(self):
        self.assertEqual(dj.find_pair([OLED[0], USB_DAC]), (None, None))

    def test_jack_availability(self):
        hp = copy.deepcopy(OLED[1])
        self.assertTrue(dj.hp_available(hp))
        hp["ports"][0]["availability"] = "not available"
        self.assertFalse(dj.hp_available(hp))


class FakePulse:
    """Minimal stand-in for `pactl` used by the service."""
    def __init__(self, sinks, default):
        self.sinks = copy.deepcopy(sinks)
        self.default = default
        self.writes = []
        self.lists = 0
        self.on_list = None      # optional hook: called before each `list sinks`
        self.fail_writes = None  # optional exception raised on writes

    def by_name(self, n):
        return next(s for s in self.sinks if s["name"] == n)

    def __call__(self, *args):
        class R:  # mimics subprocess.CompletedProcess
            returncode, stderr, stdout = 0, "", ""
        r = R()
        if args == ("-f", "json", "list", "sinks"):
            self.lists += 1
            if self.on_list:
                self.on_list(self)
            r.stdout = json.dumps(self.sinks)
        elif args == ("-f", "json", "info"):
            r.stdout = json.dumps({"default_sink_name": self.default})
        elif args[0].startswith("set-") and self.fail_writes:
            raise self.fail_writes
        elif args[0] == "set-sink-volume":
            self.writes.append(args)
            vols = [int(v) for v in args[2:]]
            for ch, v in zip(self.by_name(args[1])["volume"].values(), vols):
                ch["value"] = v
        elif args[0] == "set-sink-mute":
            self.writes.append(args)
            self.by_name(args[1])["mute"] = args[2] == "1"
        return r


class FlowBase(unittest.TestCase):
    """Shared fixture: a Fixer wired to a FakePulse."""
    def setUp(self):
        self.real = dj.pactl
        self.spk, self.hp = OLED[0]["name"], OLED[1]["name"]

    def tearDown(self):
        dj.pactl = self.real

    def make(self, default, dry_run=False, sinks=None):
        fp = FakePulse(sinks or OLED, default)
        dj.pactl = fp
        fx = dj.Fixer(dry_run=dry_run)
        fx.refresh_default()
        fx.check()
        fx.settle_until = 0.0    # skip the start-up settle period in tests
        return fp, fx

    def bump(self, fp, name, d):
        for ch in fp.by_name(name)["volume"].values():
            ch["value"] += d

    def vol(self, fp, name):
        return list(fp.by_name(name)["volume"].values())[0]["value"]


class ServiceFlowTests(FlowBase):
    def test_arming_nudges_headphones_and_restores(self):
        fp, fx = self.make(self.hp)
        self.assertEqual([w[0] for w in fp.writes], ["set-sink-volume"] * 2)
        self.assertEqual(fp.writes[0][2], str(32768 - 1))
        self.assertEqual(self.vol(fp, self.hp), 32768)

    def test_speaker_change_applies_delta_once(self):
        fp, fx = self.make(self.hp)
        fp.writes.clear()
        fp.by_name(self.spk)["volume"]["front-left"]["value"] += 3277
        fp.by_name(self.spk)["volume"]["front-right"]["value"] += 3277
        fx.check()
        self.assertEqual(self.vol(fp, self.hp), 32768 + 3277)
        fx.check()  # nothing changed since -> no further writes
        self.assertEqual(len(fp.writes), 1)

    def test_usb_dac_default_changes_nothing(self):
        fp, fx = self.make(USB_DAC["name"], sinks=OLED + [USB_DAC])
        for ch in fp.by_name(self.spk)["volume"].values():
            ch["value"] += 3277
        fx.check()
        self.assertEqual(fp.writes, [])

    def test_unplugged_jack_changes_nothing(self):
        sinks = copy.deepcopy(OLED)
        sinks[1]["ports"][0]["availability"] = "not available"
        fp, fx = self.make(self.spk, sinks=sinks)
        for ch in fp.by_name(self.spk)["volume"].values():
            ch["value"] += 3277
        fx.check()
        self.assertEqual(fp.writes, [])

    def test_dry_run_never_writes(self):
        fp, fx = self.make(self.hp, dry_run=True)
        for ch in fp.by_name(self.spk)["volume"].values():
            ch["value"] += 3277
        fx.check()
        self.assertEqual(fp.writes, [])

    def test_event_filter(self):
        fp, fx = self.make(self.hp)
        s, h = OLED[0]["index"], OLED[1]["index"]
        self.assertEqual(fx.wants(f"Event 'change' on sink #{s}"), "check")
        self.assertIsNone(fx.wants(f"Event 'change' on sink #{h}"))          # our own writes
        self.assertIsNone(fx.wants("Event 'change' on sink #80"))            # USB DAC etc.
        self.assertIsNone(fx.wants("Event 'new' on client #12"))
        self.assertIsNone(fx.wants("Event 'change' on sink-input #7"))
        self.assertEqual(fx.wants("Event 'new' on sink #80"), "check")
        self.assertEqual(fx.wants("Event 'change' on card #53"), "check")
        self.assertEqual(fx.wants("Event 'change' on server #-1"), "default")


class SafetyFlowTests(FlowBase):
    def test_speaker_recreated_at_other_level_is_not_mirrored(self):
        fp, fx = self.make(self.hp)
        fp.writes.clear()
        spk = fp.by_name(self.spk)
        spk["index"] = 200                         # re-created sink, new index, restored at 100 %
        for ch in spk["volume"].values():
            ch["value"] = dj.VMAX
        fx.check()
        self.assertEqual(fp.writes, [])
        self.bump(fp, self.spk, -3277)             # still settling: re-baseline only
        fx.check()
        self.assertEqual(fp.writes, [])
        fx.settle_until = 0.0                      # after settling, normal deltas again
        self.bump(fp, self.spk, -3277)
        fx.check()
        self.assertEqual(self.vol(fp, self.hp), 32768 - 3277)

    def test_change_in_same_batch_as_activation_is_not_mirrored(self):
        sinks = copy.deepcopy(OLED)
        sinks[1]["ports"][0]["availability"] = "not available"
        fp, fx = self.make(self.spk, sinks=sinks)  # jack unplugged, speaker default
        fp.by_name(self.hp)["ports"][0]["availability"] = "available"
        fp.default = self.hp
        self.bump(fp, self.spk, dj.VMAX // 2)      # speaker 50 % -> 100 % in the same batch
        fp.writes.clear()
        fx.refresh_default(); fx.check()
        self.assertEqual(len(fp.writes), 2)        # only the nudge
        self.assertEqual(self.vol(fp, self.hp), 32768)

    def test_external_jump_moves_headphones_one_step(self):
        fp, fx = self.make(self.hp)
        self.bump(fp, self.spk, dj.VMAX // 2)
        fx.check()
        self.assertEqual(self.vol(fp, self.hp), 32768 + dj.MAX_UP)

    def test_headphones_changed_meanwhile_skips_write(self):
        fp, fx = self.make(self.hp)
        fp.writes.clear()
        self.bump(fp, self.spk, -3277)
        def steam_changes_hp(f):
            if f.lists == 2:                       # the fresh re-read just before writing
                self.bump(f, self.hp, -3277)
        fp.on_list = steam_changes_hp
        fp.lists = 0
        fx.check()
        self.assertEqual(fp.writes, [])
        self.assertEqual(self.vol(fp, self.hp), 32768 - 3277)

    def test_write_timeout_does_not_crash(self):
        fp, fx = self.make(self.hp)
        fp.fail_writes = subprocess.TimeoutExpired(["pactl"], 5)
        self.bump(fp, self.spk, 3277)
        fx.check()                                 # must not raise

    def test_mute_flow(self):
        fp, fx = self.make(self.hp)
        fp.by_name(self.spk)["mute"] = True
        fx.check()
        self.assertTrue(fp.by_name(self.hp)["mute"])
        fp.by_name(self.spk)["mute"] = False
        fx.check()
        self.assertFalse(fp.by_name(self.hp)["mute"])

    def test_user_muted_headphones_stay_muted(self):
        sinks = copy.deepcopy(OLED)
        sinks[0]["mute"] = True
        sinks[1]["mute"] = True                    # user muted the headphones themselves
        fp, fx = self.make(self.hp, sinks=sinks)
        fp.by_name(self.spk)["mute"] = False
        fx.check()
        self.assertTrue(fp.by_name(self.hp)["mute"])

    def test_rearm_after_replug_nudges_again(self):
        fp, fx = self.make(self.hp)
        fp.by_name(self.hp)["ports"][0]["availability"] = "not available"
        fp.default = self.spk
        fx.refresh_default(); fx.check()
        fp.writes.clear()
        fp.by_name(self.hp)["ports"][0]["availability"] = "available"
        fp.default = self.hp
        fx.refresh_default(); fx.check()
        self.assertEqual(len(fp.writes), 2)


class FollowUpTests(FlowBase):
    def test_mute_flag_cleared_when_headphones_inactive(self):
        fp, fx = self.make(self.hp)
        fp.by_name(self.spk)["mute"] = True
        fx.check()                                 # we mute the headphones
        self.assertTrue(fx.muted_by_us)
        fp.default = self.spk                      # switch away ...
        fx.refresh_default(); fx.check()
        self.assertFalse(fx.muted_by_us)
        fp.default = self.hp                       # ... and back
        fx.refresh_default(); fx.check(); fx.settle_until = 0.0
        fp.by_name(self.spk)["mute"] = False
        fx.check()
        self.assertTrue(fp.by_name(self.hp)["mute"])   # not undone after the switch

    def test_activation_nudge_uses_fresh_level(self):
        sinks = copy.deepcopy(OLED)
        sinks[1]["ports"][0]["availability"] = "not available"
        fp, fx = self.make(self.spk, sinks=sinks)
        fp.by_name(self.hp)["ports"][0]["availability"] = "available"
        fp.default = self.hp
        def wireplumber_restores(f):
            if f.lists == 2:                       # level restored between snapshot and nudge
                for ch in f.by_name(self.hp)["volume"].values():
                    ch["value"] = 20000
        fp.lists = 0; fp.on_list = wireplumber_restores; fp.writes.clear()
        fx.refresh_default(); fx.check()
        self.assertEqual([w[2] for w in fp.writes], ["19999", "20000"])

    def test_failed_write_is_not_logged_as_applied(self):
        fp, fx = self.make(self.hp)
        lines = []
        real_log = dj.log
        dj.log = lines.append
        try:
            fp.fail_writes = subprocess.TimeoutExpired(["pactl"], 5)
            self.bump(fp, self.spk, 3277)
            fx.check()
        finally:
            dj.log = real_log
        self.assertTrue(any("NOT applied" in l for l in lines))
        self.assertFalse(any(l.startswith("speaker change applied") for l in lines))

    def test_first_check_error_does_not_crash_run(self):
        fx = dj.Fixer()
        fx.refresh_default = lambda: None
        fx.check = lambda: (_ for _ in ()).throw(ValueError("bad sink data"))
        real_popen = dj.subprocess.Popen
        class P:
            def __init__(self, *a, **k):
                self.r, w = os.pipe(); os.close(w)
                self.stdout = os.fdopen(self.r, "rb")
        dj.subprocess.Popen = P
        try:
            self.assertEqual(fx.run(), 1)          # logs, reaches end of stream, returns normally
        finally:
            dj.subprocess.Popen = real_popen


class StartupRaceTests(FlowBase):
    """Regression: after a reboot the service started before WirePlumber had set
    the default output, read a stale default once, and never became active."""

    def test_default_set_later_without_server_event(self):
        fp, fx = self.make(None, sinks=[])         # login: no sinks, no default yet
        fp.writes.clear()
        fp.sinks = copy.deepcopy(OLED)             # sinks appear ...
        fp.default = self.hp                       # ... and the default is set, but only
        fx.check()                                 # a 'new' sink event reaches the service
        self.assertTrue(fx.armed)
        self.assertEqual(len(fp.writes), 2)        # activation nudge

    def test_subscribe_starts_before_first_check(self):
        order = []
        fx = dj.Fixer()
        fx.check = lambda: order.append("check")
        real_popen = dj.subprocess.Popen
        class P:
            def __new__(cls, args, *a, **k):
                if list(args[:2]) != ["pactl", "subscribe"]:
                    return real_popen(args, *a, **k)   # other pactl calls run for real
                return super().__new__(cls)
            def __init__(self, args, *a, **k):
                order.append("subscribe")
                r, w = os.pipe(); os.close(w)
                self.stdout = os.fdopen(r, "rb")
        fx.refresh_default = lambda: order.append("default")
        dj.subprocess.Popen = P
        try:
            fx.run()
        finally:
            dj.subprocess.Popen = real_popen
        self.assertEqual(order[0], "subscribe")    # nothing is read before subscribing


class LockTests(unittest.TestCase):
    def test_second_instance_refused(self):
        with tempfile.TemporaryDirectory() as d:
            old = os.environ.get("XDG_RUNTIME_DIR")
            os.environ["XDG_RUNTIME_DIR"] = d
            try:
                a = dj.acquire_lock()
                self.assertIsNotNone(a)
                self.assertIsNone(dj.acquire_lock())
                self.assertEqual(dj.main([]), dj.EXIT_LOCKED)
                os.close(a)
                b = dj.acquire_lock()
                self.assertIsNotNone(b)
                os.close(b)
            finally:
                if old is None:
                    del os.environ["XDG_RUNTIME_DIR"]
                else:
                    os.environ["XDG_RUNTIME_DIR"] = old


class LockWaitTests(unittest.TestCase):
    def test_service_waits_for_lock_instead_of_failing(self):
        with tempfile.TemporaryDirectory() as d:
            saved = {k: os.environ.get(k) for k in ("XDG_RUNTIME_DIR",)}
            os.environ["XDG_RUNTIME_DIR"] = d
            real_fixer, real_retry = dj.Fixer, dj.LOCK_RETRY_S
            class DummyFixer:
                def __init__(self, dry_run=False): pass
                def run(self): return 0
            dj.Fixer, dj.LOCK_RETRY_S = DummyFixer, 0.05
            held = dj.acquire_lock()
            threading.Timer(0.3, os.close, args=(held,)).start()
            try:
                t0 = time.monotonic()
                self.assertEqual(dj.main(["--service"]), 0)
                self.assertGreaterEqual(time.monotonic() - t0, 0.25)
            finally:
                dj.Fixer, dj.LOCK_RETRY_S = real_fixer, real_retry
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


class BatchTests(unittest.TestCase):
    def test_split_lines_and_grouping(self):
        r, w = os.pipe()
        def writer():
            os.write(w, b"Event 'change' on si"); time.sleep(0.005)
            os.write(w, b"nk #1\nEvent 'change' on sink #2\n"); time.sleep(0.1)
            os.write(w, b"Event 'change' on card #3\n"); os.close(w)
        threading.Thread(target=writer).start()
        got = list(dj.batches(r))
        os.close(r)
        self.assertEqual(got, [["Event 'change' on sink #1", "Event 'change' on sink #2"],
                               ["Event 'change' on card #3"]])

    def test_continuous_stream_does_not_delay_forever(self):
        r, w = os.pipe()
        stop = threading.Event()
        def writer():
            while not stop.is_set():
                os.write(w, b"Event 'change' on sink-input #7\n"); time.sleep(0.01)
            os.close(w)
        threading.Thread(target=writer).start()
        t0 = time.monotonic()
        first = next(dj.batches(r))
        elapsed = time.monotonic() - t0
        stop.set()
        while os.read(r, 4096):
            pass
        os.close(r)
        self.assertTrue(first)
        self.assertLess(elapsed, dj.BATCH_MAX_S + 0.15)


if __name__ == "__main__":
    unittest.main()
