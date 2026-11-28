"""Compare available transitions and certify actual boot observation tapes."""
from hashlib import sha256

from .boot_observer import INITIAL, LEGAL, capture, move
from .store import rows, run


def unlabelled(firmware):
    states = {INITIAL}
    pending = [INITIAL]
    result = set()
    while pending:
        state = pending.pop()
        for command in LEGAL[state[0]]:
            following, reading = move(firmware,state,command)
            result.add((state[0], reading, following[0]))
            if following not in states:
                states.add(following)
                pending.append(following)
    return result


def certify(db, firmware, commands, frozen):
    def event(module, op, token, **fields):
        return run(db, module, {'op': op, 'id': token, 'event_id': token, **fields})

    actual = capture(firmware, commands)
    assert event('instance', 'register', 'board', node_uid='unit', tenant='shop',
                 cluster='fixture', generation=1)['decision'] == 'instance_active'
    assert event('instance', 'grant', 'grant', instance='board', tenant='shop',
                 generation=1, actor='tech')['decision'] == 'owner_granted'
    assert event('attest', 'baseline', 'frozen', pool='gauge', generation=1,
                 digest=sha256(bytes(frozen)).hexdigest())['decision'] == 'baseline_active'
    assert event('attest', 'challenge', 'ask', instance='board', node_uid='unit',
                 boot_generation=1, nonce='gauge', issued=1, expires=3)['decision'] == 'challenge_issued'
    verdict = event('attest', 'measure', 'measurement', challenge='ask', nonce='gauge', at=2,
                    pool='gauge', attestation='result', case='case',
                    digest=sha256(actual).hexdigest())
    return {'observed':list(actual), 'verdict': verdict,
            'quarantine': rows(db, 'SELECT reason,status FROM quarantine_cases')}
