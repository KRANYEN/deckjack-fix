# SPDX-License-Identifier: MIT
"""Unit tests for the delta / clamp / mute logic. No audio system needed.
Run:  python3 -m unittest discover -s tests -v
"""
import importlib.util, os, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("deckjack_fix", os.path.join(HERE, "..", "deckjack_fix.py"))
dj = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dj)

M = dj.VMAX
STEP = 3277  # one Steam volume step (~5 %)


def st(v, mute=False):
    return ((v, v), mute)


class DeltaTests(unittest.TestCase):
    def test_increase_applies_delta_not_absolute(self):
        # speaker 0.90 -> 0.95, headphones 0.30 -> 0.35 (not 0.95)
        self.assertEqual(dj.decide(st(58982), st(58982 + STEP), st(19660), True),
                         ([19660 + STEP] * 2, None, False))

    def test_decrease(self):
        self.assertEqual(dj.decide(st(58982), st(58982 - STEP), st(19660), True),
                         ([19660 - STEP] * 2, None, False))

    def test_per_channel(self):
        self.assertEqual(dj.apply_delta([20000, 21000], [30000, 31000], [30100, 31200]), [20100, 21200])

    def test_channel_count_mismatch_uses_mean(self):
        self.assertEqual(dj.apply_delta([20000, 20000], [30000], [30000 + STEP]), [20000 + STEP] * 2)


class BoundTests(unittest.TestCase):
    def test_upper_clamp(self):
        self.assertEqual(dj.decide(st(30000), st(30000 + STEP), st(64225), True), ([M] * 2, None, False))

    def test_at_100_increase_nudges(self):
        self.assertEqual(dj.decide(st(30000), st(30000 + STEP), st(M), True), (None, None, True))

    def test_above_100_not_lowered_by_increase(self):
        self.assertEqual(dj.decide(st(30000), st(30000 + STEP), st(72000), True), (None, None, True))

    def test_above_100_decrease(self):
        self.assertEqual(dj.decide(st(30000), st(30000 - STEP), st(72000), True), ([72000 - STEP] * 2, None, False))

    def test_lower_clamp(self):
        self.assertEqual(dj.decide(st(30000), st(30000 - STEP), st(1300), True), ([0, 0], None, False))

    def test_at_zero_decrease_nudges(self):
        self.assertEqual(dj.decide(st(30000), st(30000 - STEP), st(0), True), (None, None, True))


class MuteTests(unittest.TestCase):
    def test_mute(self):
        self.assertEqual(dj.decide(st(30000), st(30000, True), st(20000), True), (None, True, False))

    def test_unmute_after_our_mute(self):
        self.assertEqual(dj.decide(st(30000, True), st(30000, False), st(20000, True), True, muted_by_us=True), (None, False, False))

    def test_already_muted(self):
        self.assertEqual(dj.decide(st(30000), st(30000, True), st(20000, True), True), (None, None, True))

    def test_unmute_with_delta(self):
        self.assertEqual(dj.decide(st(30000, True), st(30000 + STEP, False), st(20000, True), True, muted_by_us=True),
                         ([20000 + STEP] * 2, False, False))


class GatingTests(unittest.TestCase):
    def test_not_armed_does_nothing(self):
        self.assertIsNone(dj.decide(st(30000), st(30000 + STEP), st(20000), False))

    def test_first_reading_does_nothing(self):
        self.assertIsNone(dj.decide(None, st(30000), st(20000), True))

    def test_no_change_does_nothing(self):
        self.assertIsNone(dj.decide(st(30000), st(30000), st(20000), True))


class RapidPressTests(unittest.TestCase):
    def test_step_by_step_equals_sum(self):
        hp, spk, seq = 20000, 40000, [+1, +1, -1, +1, +1, +1, -1, -1, +1, +1]
        h, s = hp, spk
        for d in seq:
            r = dj.decide(st(s), st(s + d * STEP), st(h), True)
            s += d * STEP
            h = r[0][0] if r[0] else h
        self.assertEqual(h, hp + sum(seq) * STEP)

    def test_coalesced_increase_limited_to_one_step(self):
        # several presses merged into one event: increase applied as at most MAX_UP
        self.assertEqual(dj.decide(st(20000), st(20000 + 4 * STEP), st(20000), True)[0], [20000 + dj.MAX_UP] * 2)

    def test_coalesced_decrease_applied_in_full(self):
        self.assertEqual(dj.decide(st(40000), st(40000 - 4 * STEP), st(30000), True)[0], [30000 - 4 * STEP] * 2)

    def test_coalesced_burst_clamps(self):
        self.assertEqual(dj.decide(st(1000), st(1000 + 5 * STEP), st(62259), True)[0], [M, M])


class HearingSafetyTests(unittest.TestCase):
    def test_external_jump_to_100_moves_headphones_one_step_only(self):
        # e.g. a mixer or restored level: speaker 0 % -> 100 % while headphones at 30 %
        self.assertEqual(dj.decide(st(0), st(M), st(19661), True)[0], [19661 + dj.MAX_UP] * 2)

    def test_max_up_is_about_one_steam_step(self):
        self.assertTrue(STEP <= dj.MAX_UP < 2 * STEP)

    def test_unmute_not_mirrored_unless_we_muted(self):
        self.assertEqual(dj.decide(st(30000, True), st(30000), st(20000, True), True, muted_by_us=False), (None, None, True))
        self.assertEqual(dj.decide(st(30000, True), st(30000), st(20000, True), True, muted_by_us=True), (None, False, False))


class RobustnessTests(unittest.TestCase):
    def test_sink_without_channels(self):
        self.assertIsNone(dj.sink_state({"volume": {}, "mute": False}))
        self.assertIsNone(dj.sink_state(None))
        self.assertIsNone(dj.sink_state({"mute": False}))

    def test_decide_with_missing_states(self):
        self.assertIsNone(dj.decide(st(1), None, st(1), True))
        self.assertIsNone(dj.decide(st(1), st(2), None, True))


if __name__ == "__main__":
    unittest.main()
