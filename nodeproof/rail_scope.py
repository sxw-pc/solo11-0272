"""Synthetic two-rail startup rig and normal proof-system ingestion."""
from hashlib import sha256

from .store import rows, run


RAW_A = (8, 9, 8, 7)
RAW_B = (7, 8, 7, 6)
REFERENCE = (12, 14, 12, 11)


def read_scope(raw_a, raw_b, zero_a, zero_b):
    return (tuple(raw - zero for raw, zero in zip(raw_a, zero_a, strict=True)),
            tuple(raw - zero for raw, zero in zip(raw_b, zero_b, strict=True)))


def envelope(waves):
    return bytes((max(max(a) for a, _ in waves), max(a[1] + a[2] for a, _ in waves)))


def trace(wave):
    a, b = wave
    return bytes(value for pair in zip(a, b, strict=True) for value in pair)


def native_evidence(db, payload, approved, pool):
    def event(module, op, label, **fields):
        return run(db, module, {'op': op, 'id': label, 'event_id': label, **fields})

    assert event('instance', 'register', 'lab', node_uid='U', tenant='shop', cluster='offline',
                 generation=1)['decision'] == 'instance_active'
    assert event('instance', 'grant', 'shop-owner', instance='lab', tenant='shop', generation=1,
                 actor='synthetic-bench')['decision'] == 'owner_granted'
    event('attest', 'baseline', 'approved-read', pool=pool, generation=1,
          digest=sha256(approved).hexdigest())
    assert event('attest', 'challenge', 'ask', instance='lab', node_uid='U', boot_generation=1,
                 nonce='lab-only', issued=10, expires=20)['decision'] == 'challenge_issued'
    verdict = event('attest', 'measure', 'measured', challenge='ask', nonce='lab-only', pool=pool,
                    digest=sha256(payload).hexdigest(), at=15, attestation='proof', case='review')
    return {'wire': list(payload), 'verdict': verdict,
            'proof': rows(db, 'SELECT status,baseline FROM attestations'),
            'cases': rows(db, 'SELECT status,reason FROM quarantine_cases')}
