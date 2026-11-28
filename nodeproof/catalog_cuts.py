"""Verify unbatched page paths and consume page certificates on local stations."""
from .page_tree import read_rack, verify_single
from .store import rows, run


def independent_listing(root, proofs, start, end):
    if any(not start <= p['key'] < end or p['raw'] is None or not verify_single(root,p) for p in proofs):
        return {'decision':'invalid'}
    return {'decision':'listed','keys':[p['key'] for p in proofs]}


def consume_range(root, proofs, start, end):
    expected = range(proofs[0]['position'],proofs[-1]['position']+1)
    if [p['position'] for p in proofs] != list(expected):
        return {'decision':'coverage_gap'}
    if any(not verify_single(root,p) for p in proofs):
        return {'decision':'invalid'}
    keys = [p['key'] for p in proofs]
    if not (keys[0] < start <= min(keys[1:-1]) <= max(keys[1:-1]) < end <= keys[-1]):
        return {'decision':'coverage_gap'}
    if any(p['raw'] is None for p in proofs[1:-1]):
        return {'decision':'unreadable'}
    return {'decision':'complete','pages':[(p['key'],p['raw'].hex()) for p in proofs[1:-1]]}


def consume_absence(root, low, high, missing):
    if any(proof['raw'] is not None for proof in (low,high)):
        return {'decision':'scope_exceeded'}
    if low['position'] + 1 != high['position'] or not low['key'] < missing < high['key']:
        return {'decision':'unproven_absence'}
    if not all(verify_single(root,proof) for proof in (low, high)):
        return {'decision':'invalid'}
    return {'decision':'page_absent','key':missing,'bounds':[low['key'],high['key']]}


def certify(db, pages, baseline_root):
    def event(module, op, token, **fields):
        return run(db, module, {'op': op, 'id': token, 'event_id': token, **fields})

    _, levels = read_rack(pages)
    observed = levels[-1][0].hex()
    assert event('instance','register','board',node_uid='unit',tenant='shop',cluster='fixture',
                 generation=1)['decision'] == 'instance_active'
    assert event('instance','grant','grant',instance='board',tenant='shop',generation=1,
                 actor='tech')['decision'] == 'owner_granted'
    assert event('attest','baseline','frozen',pool='rack',generation=1,
                 digest=baseline_root.hex())['decision'] == 'baseline_active'
    assert event('attest','challenge','ask',instance='board',node_uid='unit',boot_generation=1,
                 nonce='rack',issued=1,expires=3)['decision'] == 'challenge_issued'
    verdict = event('attest','measure','measurement',challenge='ask',nonce='rack',at=2,
                    pool='rack',attestation='result',case='case',digest=observed)
    return {'root':observed,'verdict':verdict,'quarantine':rows(db,'SELECT reason,status FROM quarantine_cases')}
