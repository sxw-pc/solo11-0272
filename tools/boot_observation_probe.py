"""Two actual consumer captures and an indistinguishable marginal report."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof.boot_compatibility import certify, unlabelled
from nodeproof.boot_observer import capture
from nodeproof.store import connect, replay

TAPE = ('prepare','north','ping','seal')


def verify():
    strict = bytes((8,0,4,16))
    closed = bytes((16,))
    assert capture('reference', TAPE) == strict
    assert capture('native', TAPE) == strict
    assert capture('sealed', TAPE) == closed
    assert capture('crossed', TAPE) == bytes((8,1,5,17))
    assert unlabelled('crossed') == unlabelled('reference')
    reports = {}
    with TemporaryDirectory() as tmp:
        for name, firmware, expected in (('live', 'native', strict), ('repair', 'sealed', closed),
                                          ('cross-signal', 'crossed', strict)):
            path = Path(tmp) / f'{name}.sqlite'
            db = connect(path)
            result = certify(db, firmware, TAPE, expected)
            db.close()
            result['replay'] = replay(path)
            assert result['replay']['verified']
            reports[name] = result
    assert reports['live']['observed'] == [8,0,4,16] and reports['live']['verdict'] == {'decision':'attested'}
    assert reports['repair']['observed'] == [16] and reports['repair']['verdict'] == {'decision':'attested'}
    bad = reports['cross-signal']
    assert bad['observed'] == [8,1,5,17] and bad['verdict'] == {'decision':'quarantined'}
    assert bad['quarantine'] == [{'reason':'measurement_mismatch','status':'open'}]
    return {'reports':reports, 'unlabelled_equal':True}


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2, sort_keys=True))
