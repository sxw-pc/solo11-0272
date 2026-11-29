"""Compile the indicator panel as one board-wide physical gate table.

Each alarm lead may be written as its own factored expression, but a shared
intermediate signal is sometimes the only way to fit inside a socket's gate
budget.  ``compile_panel`` therefore selects intermediates and lead wiring
together over the whole panel instead of flattening each lead in isolation.
Every gate is a real two-input AND or OR reading original input pins or an
already mounted gate, and a gate output may feed several successors.
"""
from hashlib import sha256
from itertools import product

from .panel_board import read_board
from .store import rows, run


F = ('AND', 0, ('OR', 1, 2))
G = ('AND', 1, ('OR', 0, 3))
H = ('OR', ('AND', 0, 2), ('AND', 1, 3))
PANEL = {'production': (F, G, H), 'service': (('OR', F, G), H)}
LIMITS = {'production': 6, 'service': 5}
MAX_INPUTS = 5
MAX_OUTPUTS = 3
MAX_BAYS = 7


class GateBudgetExceeded(ValueError):
    """No legal gate table fits the stated physical constraints."""


def _rows(width):
    return tuple(product((0, 1), repeat=width))


def _evaluate(expression, row):
    if isinstance(expression, int):
        return row[expression]
    kind, first, second = expression
    if kind not in ('AND', 'OR'):
        raise ValueError('unsupported physical gate')
    left, right = _evaluate(first, row), _evaluate(second, row)
    return (left & right) if kind == 'AND' else (left | right)


def _mask(expression, rows):
    result = 0
    for index, row in enumerate(rows):
        if _evaluate(expression, row):
            result |= 1 << index
    return result


def _width(expressions):
    def walk(expression):
        if isinstance(expression, int):
            return expression + 1
        return max(walk(expression[1]), walk(expression[2]))
    return max(walk(expression) for expression in expressions)


def _is_monotone(mask, rows):
    for low_index, low in enumerate(rows):
        if not (mask >> low_index) & 1:
            continue
        for high_index, high in enumerate(rows):
            if all(pin <= other for pin, other in zip(low, high)):
                if not (mask >> high_index) & 1:
                    return False
    return True


def _search_gates(inputs, wanted, full, limit):
    failed = set()

    def search(values, path, remaining):
        present = set(values)
        if wanted <= present:
            return path
        if remaining == 0:
            return None
        key = (frozenset(values), remaining)
        if key in failed:
            return None
        best = {}
        for first in range(len(values)):
            for second in range(first + 1, len(values)):
                left, right = values[first], values[second]
                for kind, value in (('AND', left & right), ('OR', left | right)):
                    if value in present or value in (0, full):
                        continue
                    candidate = (0 if value in wanted else 1, kind,
                                 first, second, value)
                    if value not in best or candidate < best[value]:
                        best[value] = candidate
        for _, kind, first, second, value in sorted(best.values()):
            found = search(values + (value,), path + ((kind, first, second),),
                           remaining - 1)
            if found is not None:
                return found
        failed.add(key)
        return None

    return search(inputs, (), limit)


def synthesize_masks(targets, width, limit):
    """Build a gate table whose lead values realise ``targets`` bit masks."""
    if not 1 <= width <= MAX_INPUTS:
        raise ValueError(f'panel supports 1..{MAX_INPUTS} input pins')
    if not 1 <= len(targets) <= MAX_OUTPUTS:
        raise ValueError(f'panel supports 1..{MAX_OUTPUTS} alarm leads')
    if not 0 <= limit <= MAX_BAYS:
        raise ValueError(f'panel supports at most {MAX_BAYS} gate bays')
    if len(set(targets)) != len(targets):
        raise ValueError('alarm leads must be distinct')
    rows = _rows(width)
    full = (1 << len(rows)) - 1
    for target in targets:
        if not 0 <= target <= full:
            raise ValueError('alarm lead lies outside the input truth table')
        if not _is_monotone(target, rows):
            raise GateBudgetExceeded('alarm lead needs inverting logic')
    inputs = tuple(_mask(pin, rows) for pin in range(width))
    if len(set(inputs)) != len(inputs):
        raise ValueError('input pins must be independent')
    gates = _search_gates(inputs, set(targets), full, limit)
    if gates is None:
        raise GateBudgetExceeded(f'no gate table within {limit} bays')

    # Replay the real gate table to recover its ordered wire values.
    values = list(inputs)
    for kind, left, right in gates:
        values.append((values[left] & values[right]) if kind == 'AND'
                      else (values[left] | values[right]))
    position = {value: index for index, value in enumerate(values)}
    leads = tuple(position[target] for target in targets)
    return tuple(gates), leads


def compile_panel(policy, limit=None):
    """Return a compliant physical gate table for a complete work order."""
    if policy not in PANEL:
        raise ValueError(f'unknown panel policy: {policy}')
    expressions = PANEL[policy]
    if limit is None:
        limit = LIMITS[policy]
    width = _width(expressions)
    rows = _rows(width)
    targets = tuple(_mask(expression, rows) for expression in expressions)
    return synthesize_masks(targets, width, limit)


def factor_panel(policy):
    """The ordinary route: factor each lead alone, then merge identical gates."""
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
