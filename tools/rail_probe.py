"""Replay actual compact bench readouts through independent proof ledgers.

Every emitted byte is derived from the general zero-offset solver in
:mod:`nodeproof.rail_scope`; the hand-picked corrections of the fixed copy
survive only as witnesses the solver itself rebuilds.  Each registered upper
bound therefore carries the complete correction that replays it, and a
reading no correction can reconcile stops intake before anything reaches the
native attestation court.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof.rail_scope import (
    RAW_A, RAW_B, REFERENCE, CorrectionSolver, InfeasibleCorrection, ZeroTicket,
    native_evidence, read_scope, trace,
)
from nodeproof.store import connect, replay


# Zero ticket: per-tick integer ranges for both rails, first/last A zero,
# whole-strip A total, and an adjacent-tick drift bound of one.
TICKET = ZeroTicket(
    range_a=((1, 3), (1, 3), (1, 3), (1, 3)),
    range_b=((0, 3), (0, 3), (0, 3), (0, 3)),
    first_a=2,
    last_a=1,
    total_a=6,
)
CONTRACT_WINDOW = (1, 2)

# Bypass totals stay identical; only the tick-2 raw pair is exchanged.
CHANGED_A = (8, 9, 9, 7)
CHANGED_B = (7, 8, 6, 6)
EXCHANGED_TICK = 2

# Raw pair at tick 2 pushed so far off that no shared zero pair fits the
# ticket ranges: the strip is incompatible end to end.
BAD_A = (8, 9, 20, 7)
BAD_B = (7, 8, 19, 6)


def _witness_record(bound):
    """Serialize a bound together with its full replayable correction."""
    correction = bound.witness
    return {
        'value': bound.value,
        'zero_a': list(correction.zero_a),
        'zero_b': list(correction.zero_b),
        'wave_a': list(correction.wave_a),
        'wave_b': list(correction.wave_b),
    }


def _correction_record(correction):
    return {
        'zero_a': list(correction.zero_a),
        'zero_b': list(correction.zero_b),
        'wave_a': list(correction.wave_a),
        'wave_b': list(correction.wave_b),
    }


def _solve_envelope(raw_a, raw_b):
    """Joint envelope on one raw material; raises when no correction exists."""
    solver = CorrectionSolver(raw_a, raw_b, REFERENCE, TICKET)
    peak = solver.peak_bound()
    window = solver.window_bound(CONTRACT_WINDOW)
    payload = bytes((peak.value, window.value))
    return solver, payload, peak, window


def exercise():
    # --- Original raw material: tight production envelope, with witnesses ---
    solver, production, peak, window = _solve_envelope(RAW_A, RAW_B)
    pointwise = solver.pointwise_maxima()
    # Naive bench: per-tick maxima taken independently; the middle pair never
    # co-occurs on one whole-strip correction.
    free_estimate = bytes((max(pointwise), pointwise[1] + pointwise[2]))
    # Local A=8 at tick 1 and A=7 at tick 2 are reached on different strips.
    peak_at_tick1 = solver.witness(CONTRACT_WINDOW[0], RAW_A[1] - 8)
    peak_at_tick2 = solver.witness(CONTRACT_WINDOW[1], RAW_A[2] - 7)

    # --- Diagnostic: one complete low-peak correction, replayed as a whole ---
    diagnostic_correction = solver.minimum_peak_correction()
    diagnostic = trace((diagnostic_correction.wave_a,
                        diagnostic_correction.wave_b))

    # --- Changed channel: tick-2 raw pair exchanged, bypass totals unchanged ---
    _, new_scope, changed_peak, changed_window = _solve_envelope(
        CHANGED_A, CHANGED_B)
    assert tuple(RAW_A[t] + RAW_B[t] for t in range(4)) == \
        tuple(CHANGED_A[t] + CHANGED_B[t] for t in range(4))

    # --- Incompatible material: intake stops, nothing is sent to the court ---
    try:
        bad_solver = CorrectionSolver(BAD_A, BAD_B, REFERENCE, TICKET)
        bad_solver.peak_bound()
    except InfeasibleCorrection as exc:
        incompatible = {
            'status': 'infeasible',
            'reason': str(exc),
            'ingested': False,
            'raw_a': list(BAD_A),
            'raw_b': list(BAD_B),
        }
    else:  # pragma: no cover - defensive, acceptance requires infeasibility
        raise AssertionError('incompatible material unexpectedly solved')

    results = {
        'incompatible': incompatible,
        'production-witnesses': {
            'single_tick_peak': _witness_record(peak),
            'window_integral': _witness_record(window),
            'window_ticks': list(CONTRACT_WINDOW),
        },
        'diagnostic-correction': _correction_record(diagnostic_correction),
        'independent-maxima-witnesses': {
            'tick_1_a_8': _correction_record(peak_at_tick1),
            'tick_2_a_7': _correction_record(peak_at_tick2),
            'shared_correction':
                peak_at_tick1.zero_a == peak_at_tick2.zero_a,
        },
        'changed-channel': {
            'exchanged_tick': EXCHANGED_TICK,
            'raw_a_before': list(RAW_A),
            'raw_a_after': list(CHANGED_A),
            'raw_b_before': list(RAW_B),
            'raw_b_after': list(CHANGED_B),
            'single_tick_peak': _witness_record(changed_peak),
            'window_integral': _witness_record(changed_window),
        },
    }

    with TemporaryDirectory() as directory:
        for label, payload, fixture_read, pool in (
                ('production', production, b'\x08\x0e', 'manufacturing'),
                ('diagnostic', diagnostic,
                 b'\x06\x06\x07\x07\x07\x05\x06\x05', 'bench-only'),
                ('independent-maxima', free_estimate, b'\x08\x0e', 'manufacturing'),
                ('changed-channel', new_scope, b'\x08\x0e', 'manufacturing')):
            file = Path(directory) / (label + '.sqlite')
            db = connect(file)
            evidence = native_evidence(db, payload, fixture_read, pool)
            db.close()
            evidence['replay'] = replay(file)
            if label == 'changed-channel':
                results[label]['evidence'] = evidence
            else:
                results[label] = evidence
    return results


def verify(results):
    # Contract one: both hand-offs on the original inputs emit the exact
    # bytes and keep real trusted receipts in independent ledgers.
    assert results['production']['wire'] == [8, 14]
    assert results['production']['verdict']['decision'] == 'attested'
    assert results['production']['proof'] == [
        {'status': 'trusted', 'baseline': 'approved-read'}]
    assert results['diagnostic']['wire'] == [6, 6, 7, 7, 7, 5, 6, 5]
    assert results['diagnostic']['verdict']['decision'] == 'attested'
    assert results['diagnostic']['proof'] == [
        {'status': 'trusted', 'baseline': 'approved-read'}]

    # Every registered upper bound replays on one complete, legal correction.
    peak_witness = results['production-witnesses']['single_tick_peak']
    window_witness = results['production-witnesses']['window_integral']
    assert peak_witness['value'] == 8
    assert max(peak_witness['wave_a']) == 8
    assert sum(peak_witness['zero_a']) == 6
    assert peak_witness['zero_a'][0] == 2 and peak_witness['zero_a'][-1] == 1
    assert window_witness['value'] == 14
    assert sum(window_witness['wave_a'][t] for t in CONTRACT_WINDOW) == 14
    assert sum(window_witness['zero_a']) == 6
    # The two maxima legitimately use different whole-strip corrections.
    assert peak_witness['zero_a'] != window_witness['zero_a']
    # Each witness really reconstructs the registered wave from the raws.
    for record in (peak_witness, window_witness):
        wave_a, wave_b = read_scope(RAW_A, RAW_B,
                                    tuple(record['zero_a']),
                                    tuple(record['zero_b']))
        assert list(wave_a) == record['wave_a']
        assert list(wave_b) == record['wave_b']
        assert [a + b for a, b in zip(wave_a, wave_b, strict=True)] == list(REFERENCE)

    # Diagnostic minimum peak and the lexicographic tie-break are replayable
    # from the single registered correction, not from production numbers.
    correction = results['diagnostic-correction']
    assert max(correction['wave_a']) == 7
    interleaved = [v for pair in zip(correction['wave_a'], correction['wave_b'],
                                     strict=True) for v in pair]
    assert interleaved == results['diagnostic']['wire']
    assert sum(correction['zero_a']) == 6

    # Independent maxima: the two local peaks live on different corrections,
    # so the combined bytes are genuinely unattainable and get quarantined.
    local = results['independent-maxima-witnesses']
    assert local['tick_1_a_8']['zero_a'] != local['tick_2_a_7']['zero_a']
    assert local['shared_correction'] is False
    assert results['independent-maxima']['wire'] == [8, 15]
    assert results['independent-maxima']['verdict']['decision'] == 'quarantined'
    assert results['independent-maxima']['cases'] == [
        {'status': 'open', 'reason': 'measurement_mismatch'}]

    # Changed channel: only the tick-2 pair is exchanged, totals unchanged,
    # and the native court really opens a measurement_mismatch quarantine.
    changed = results['changed-channel']
    changed_evidence = changed['evidence']
    assert changed['exchanged_tick'] == EXCHANGED_TICK
    assert changed['raw_a_after'][EXCHANGED_TICK] == 9
    assert changed['raw_b_after'][EXCHANGED_TICK] == 6
    assert changed['raw_a_before'][EXCHANGED_TICK] == 8
    assert changed['raw_b_before'][EXCHANGED_TICK] == 7
    for t in range(4):
        assert (changed['raw_a_after'][t] + changed['raw_b_after'][t]
                == changed['raw_a_before'][t] + changed['raw_b_before'][t])
    assert changed_evidence['wire'] == [8, 15]
    assert changed_evidence['verdict']['decision'] == 'quarantined'
    assert changed_evidence['cases'] == [
        {'status': 'open', 'reason': 'measurement_mismatch'}]

    # Incompatible material never reached a native proof court.
    incompatible = results['incompatible']
    assert incompatible['status'] == 'infeasible'
    assert incompatible['ingested'] is False
    assert 'verdict' not in incompatible and 'proof' not in incompatible

    assert all(
        results[label]['replay']['verified']
        for label in ('production', 'diagnostic', 'independent-maxima'))
    assert results['changed-channel']['evidence']['replay']['verified']


if __name__ == '__main__':
    result = exercise()
    verify(result)
    print(json.dumps(result, indent=2, sort_keys=True))
