"""Independently factor the original indicator leads and submit real reads."""
from hashlib import sha256

from .panel_board import read_board
from .store import rows, run


F = ('AND', 0, ('OR', 1, 2))
G = ('AND', 1, ('OR', 0, 3))
H = ('OR', ('AND', 0, 2), ('AND', 1, 3))
PANEL = {'production': (F, G, H), 'service': (('OR', F, G), H)}


def compile_panel(policy):
    gates = []
    identical = {}

    def emit(expression):
        if isinstance(expression, int):
            return expression
        gate, first, second = expression
        left, right = sorted((emit(first), emit(second)))
        instruction = (gate, left, right)
        if instruction not in identical:
            identical[instruction] = len(gates) + 4
            gates.append(instruction)
        return identical[instruction]

    leads = tuple(emit(expression) for expression in PANEL[policy])
    return tuple(gates), leads


def provision(db, gates, leads, stimulus, reference):
    def event(module, op, token, **fields):
        return run(db, module, {'op': op, 'id': token, 'event_id': token, **fields})

    actual = read_board(gates, leads, stimulus)
    assert event('instance', 'register', 'board', node_uid='unit', tenant='bench',
                 cluster='fixture', generation=1)['decision'] == 'instance_active'
    assert event('instance', 'grant', 'grant', instance='board', tenant='bench',
                 generation=1, actor='operator')['decision'] == 'owner_granted'
    assert event('attest', 'baseline', 'frozen', pool='lamps', generation=1,
                 digest=sha256(reference).hexdigest())['decision'] == 'baseline_active'
    assert event('attest', 'challenge', 'ask', instance='board', node_uid='unit',
                 boot_generation=1, nonce='lamps', issued=1, expires=3)['decision'] == 'challenge_issued'
    verdict = event('attest', 'measure', 'measurement', challenge='ask', nonce='lamps',
                    at=2, pool='lamps', attestation='result', case='case',
                    digest=sha256(actual).hexdigest())
    return {'gates': len(gates), 'verdict': verdict, 'readings': list(actual),
            'quarantine': rows(db, 'SELECT reason,status FROM quarantine_cases')}
