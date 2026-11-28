"""Run complete and missing-page certificates, plus the ordinary coverage failure."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof.catalog_cuts import certify, consume_absence, consume_range, independent_listing
from nodeproof.page_tree import read_rack, single
from nodeproof.store import connect, replay

PAGES = {2:b'b', 4:b'ee', 5:b'fx', 9:b'ix', 12:b'lz', 13:b'm', 18:b'r', 21:b'u'}


def verify():
    _, levels = read_rack(PAGES)
    root = levels[-1][0]
    result = {}
    with TemporaryDirectory() as temp:
        for name, pages in (('frozen',PAGES),('changed-page',{**PAGES,5:b'fy'})):
            path = Path(temp) / f'{name}.sqlite'
            db = connect(path)
            report = certify(db,pages,root)
            db.close()
            report['replay'] = replay(path)
            assert report['replay']['verified']
            result[name] = report
    assert result['frozen']['root'] == root.hex()
    assert result['frozen']['verdict'] == {'decision':'attested'}
    assert result['changed-page']['root'] != root.hex()
    assert result['changed-page']['verdict'] == {'decision':'quarantined'}
    assert result['changed-page']['quarantine'] == [{'reason':'measurement_mismatch','status':'open'}]
    full = [single(PAGES,p,reveal=0<p<4) for p in range(5)]
    measured = consume_range(root,full,4,10)
    assert measured == {'decision':'complete','pages':[(4,'6565'),(5,'6678'),(9,'6978')]}
    low,high = single(PAGES,2),single(PAGES,3)
    assert low['raw'] is high['raw'] is None
    absent = consume_absence(root,low,high,7)
    assert absent == {'decision':'page_absent','key':7,'bounds':[5,9]}
    common = independent_listing(root,[full[1],full[3]],4,10)
    assert common == {'decision':'listed','keys':[4,9]}
    assert consume_range(root,[full[0],full[1],full[3],full[4]],4,10) == {'decision':'coverage_gap'}
    assert consume_absence(root,single(PAGES,1),high,7) == {'decision':'unproven_absence'}
    return {'root-checks':result,'interval':measured,'missing':absent,'ordinary':common,'omitted-key':5}


if __name__ == '__main__':
    print(json.dumps(verify(),indent=2,sort_keys=True))
