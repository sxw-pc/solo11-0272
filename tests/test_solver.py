import unittest

from nodeproof.rail_scope import (
    RAW_A, RAW_B, REFERENCE, CorrectionSolver, InfeasibleCorrection, ZeroTicket,
    read_scope, trace,
)


# Ticket used by the production bench: nine-value integer bands, first/last
# A zero fixed, whole-strip A total and an adjacent drift bound of one.
TICKET = ZeroTicket(
    range_a=((1, 3), (1, 3), (1, 3), (1, 3)),
    range_b=((0, 3), (0, 3), (0, 3), (0, 3)),
    first_a=2,
    last_a=1,
    total_a=6,
)


class SolverContractTest(unittest.TestCase):
    def setUp(self):
        self.solver = CorrectionSolver(RAW_A, RAW_B, REFERENCE, TICKET)

    def test_only_two_legal_corrections_and_both_match_manual_zeros(self):
        # The hand-picked corrections of the fixed copy must be rebuilt.
        peak = self.solver.peak_bound()
        window = self.solver.window_bound((1, 2))
        self.assertEqual(peak.witness.zero_a, (2, 1, 2, 1))
        self.assertEqual(window.witness.zero_a, (2, 2, 1, 1))
        for bound in (peak, window):
            self.solver.validate(bound.witness)
            za, zb = bound.witness.zero_a, bound.witness.zero_b
            self.assertEqual(za[0], 2)
            self.assertEqual(za[-1], 1)
            self.assertEqual(sum(za), 6)
            for values in (za, zb):
                self.assertTrue(all(abs(x - y) <= 1
                                    for x, y in zip(values, values[1:])))
            wave_a, wave_b = read_scope(RAW_A, RAW_B, za, zb)
            self.assertEqual(tuple(a + b for a, b in zip(wave_a, wave_b)),
                             REFERENCE)

    def test_production_envelope_is_jointly_attainable(self):
        peak = self.solver.peak_bound()
        window = self.solver.window_bound((1, 2))
        self.assertEqual((peak.value, window.value), (8, 14))
        # Each bound replays on its own complete correction.
        self.assertEqual(max(peak.witness.wave_a), 8)
        self.assertEqual(peak.witness.wave_a[1], 8)
        self.assertEqual(window.witness.wave_a[1] + window.witness.wave_a[2], 14)
        # The two maxima genuinely come from different whole-strip corrections.
        self.assertNotEqual(peak.witness.zero_a, window.witness.zero_a)

    def test_pointwise_maxima_split_across_corrections(self):
        # Local A=8 at tick 1 and A=7 at tick 2 never share one strip.
        self.assertEqual(self.solver.pointwise_maxima(), (6, 8, 7, 6))
        at_tick1 = self.solver.witness(1, RAW_A[1] - 8)
        at_tick2 = self.solver.witness(2, RAW_A[2] - 7)
        self.assertNotEqual(at_tick1.zero_a, at_tick2.zero_a)
        with self.assertRaises(InfeasibleCorrection):
            # A zero 3 at tick 1 cannot extend to any whole-strip correction.
            self.solver.witness(1, 3)

    def test_diagnostic_minimum_peak_and_lexicographic_tie_break(self):
        correction = self.solver.minimum_peak_correction()
        self.assertEqual(max(correction.wave_a), 7)
        self.assertEqual(correction.zero_a, (2, 2, 1, 1))
        self.assertEqual(
            trace((correction.wave_a, correction.wave_b)),
            bytes((6, 6, 7, 7, 7, 5, 6, 5)))

    def test_changed_channel_keeps_totals_but_breaks_frozen_template(self):
        changed_a = (8, 9, 9, 7)
        changed_b = (7, 8, 6, 6)
        self.assertEqual(
            [a + b for a, b in zip(changed_a, changed_b, strict=True)],
            [a + b for a, b in zip(RAW_A, RAW_B, strict=True)])
        changed = CorrectionSolver(changed_a, changed_b, REFERENCE, TICKET)
        self.assertEqual(
            (changed.peak_bound().value, changed.window_bound((1, 2)).value),
            (8, 15))

    def test_incompatible_material_stops_before_intake(self):
        bad_a = (8, 9, 20, 7)
        bad_b = (7, 8, 19, 6)
        solver = CorrectionSolver(bad_a, bad_b, REFERENCE, TICKET)
        self.assertFalse(solver.feasible())
        with self.assertRaises(InfeasibleCorrection):
            solver.peak_bound()
        with self.assertRaises(InfeasibleCorrection):
            solver.minimum_peak_correction()

    def test_infeasible_total_ticket(self):
        ticket = ZeroTicket(
            range_a=((1, 3),) * 4, range_b=((0, 3),) * 4,
            first_a=2, last_a=1, total_a=99)
        solver = CorrectionSolver(RAW_A, RAW_B, REFERENCE, ticket)
        self.assertFalse(solver.feasible())
        with self.assertRaises(InfeasibleCorrection):
            solver.peak_bound()

    def test_sixty_four_tick_strip_keeps_bounded_state_and_replayable_witnesses(self):
        import random
        random.seed(7)
        n = 64
        zero_a = [random.randint(2, 6) for _ in range(n)]
        zero_a[0] = 4
        for i in range(1, n):
            zero_a[i] = max(2, min(6, zero_a[i - 1] + random.choice((-1, 0, 1))))
        zero_a[-2], zero_a[-1] = 3, 3
        zero_b = [random.randint(2, 6) for _ in range(n)]
        for i in range(1, n):
            zero_b[i] = max(2, min(6, zero_b[i - 1] + random.choice((-1, 0, 1))))
        raw_a = [zero_a[t] + random.randint(3, 9) for t in range(n)]
        raw_b = [zero_b[t] + random.randint(3, 9) for t in range(n)]
        reference = [raw_a[t] + raw_b[t] - zero_a[t] - zero_b[t] for t in range(n)]
        ticket = ZeroTicket(
            range_a=((1, 9),) * n, range_b=((1, 9),) * n,
            first_a=zero_a[0], last_a=zero_a[-1], total_a=sum(zero_a))
        solver = CorrectionSolver(raw_a, raw_b, reference, ticket)
        self.assertTrue(solver.feasible())
        # State stays polynomial: under nine offsets and n ticks the layer
        # cannot hold more than 9 * (9n + 1) (offset, prefix-sum) entries.
        for layer in solver.build_forward():
            self.assertLessEqual(len(layer), 9 * (9 * n + 1))
        peak = solver.peak_bound()
        solver.validate(peak.witness)
        # Sixteen contract windows, each with its own replayable witness.
        windows = [tuple(range(i, min(n, i + 4))) for i in range(0, n, 4)][:16]
        self.assertEqual(len(windows), 16)
        for window in windows:
            bound = solver.window_bound(window)
            solver.validate(bound.witness)
            self.assertEqual(
                sum(bound.witness.wave_a[t] for t in window), bound.value)
        diagnostic = solver.minimum_peak_correction()
        solver.validate(diagnostic)


if __name__ == '__main__':
    unittest.main()
