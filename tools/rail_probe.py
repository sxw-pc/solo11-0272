"""Replay actual compact bench readouts through four independent proof ledgers."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof.rail_scope import RAW_A, RAW_B, REFERENCE, envelope, native_evidence, read_scope, trace
from nodeproof.store import connect, replay


FIRST = ((2,2,1,1), (1,1,2,1))
SECOND = ((2,1,2,1), (1,2,1,1))


def exercise():
    first = read_scope(RAW_A, RAW_B, *FIRST)
    second = read_scope(RAW_A, RAW_B, *SECOND)
    for wave in (first, second):
        assert tuple(a + b for a, b in zip(*wave, strict=True)) == REFERENCE
    for a, b in (FIRST, SECOND):
        assert sum(a) == 6 and a[0] == 2 and a[-1] == 1
        assert all(abs(x-y) <= 1 for values in (a, b) for x, y in zip(values, values[1:]))
    production = envelope((first, second))
    diagnostic = trace(first)
    # Pointwise A maximum has middle [8,7], unattainable together.
    free_estimate = bytes((max(a for wave in (first, second) for a in wave[0]),
                           sum(max(wave[0][j] for wave in (first, second)) for j in (1, 2))))
    changed_a = (8,9,9,7)
    changed_b = (7,8,6,6)
    new_scope = envelope(tuple(read_scope(changed_a, changed_b, *zeros) for zeros in (FIRST, SECOND)))
    results = {}
    with TemporaryDirectory() as directory:
        for label, payload, fixture_read, pool in (
                ('production', production, b'\x08\x0e', 'manufacturing'),
                ('diagnostic', diagnostic, b'\x06\x06\x07\x07\x07\x05\x06\x05', 'bench-only'),
                ('independent-maxima', free_estimate, b'\x08\x0e', 'manufacturing'),
                ('changed-channel', new_scope, b'\x08\x0e', 'manufacturing')):
            file = Path(directory) / (label + '.sqlite')
            db = connect(file)
            results[label] = native_evidence(db, payload, fixture_read, pool)
            db.close()
            results[label]['replay'] = replay(file)
    return results


def verify(results):
    for label, data in [('production',[8,14]), ('diagnostic',[6,6,7,7,7,5,6,5])]:
        assert results[label]['wire'] == data
        assert results[label]['verdict']['decision'] == 'attested'
        assert results[label]['proof'] == [{'status':'trusted','baseline':'approved-read'}]
    assert results['independent-maxima']['wire'] == [8,15]
    for label in ('independent-maxima','changed-channel'):
        assert results[label]['verdict']['decision'] == 'quarantined'
        assert results[label]['cases'] == [{'status':'open','reason':'measurement_mismatch'}]
    assert results['changed-channel']['wire'] == [8,15]
    assert all(result['replay']['verified'] for result in results.values())


if __name__ == '__main__':
    result = exercise()
    verify(result)
    print(json.dumps(result, indent=2, sort_keys=True))
