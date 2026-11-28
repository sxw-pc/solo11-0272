"""Verify identical per-lead and shared outputs, then perturb a real input."""
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof.panel import compile_panel, provision
from nodeproof.panel_board import mount, read_board
from nodeproof.store import connect, replay

ROWS = tuple(product((0, 1), repeat=4))
GATES = (('AND', 0, 1), ('AND', 0, 2), ('AND', 1, 3), ('OR', 5, 6),
         ('OR', 4, 5), ('OR', 4, 6))
SERVICE_GATES = GATES[:4] + (('OR', 4, 7),)
PRODUCTION = GATES, (8, 9, 7)
SERVICE = SERVICE_GATES, (8, 7)


def truth(policy):
    result = []
    for a, b, c, d in ROWS:
        f, g, h = (a & (b | c)), (b & (a | d)), ((a & c) | (b & d))
        result.append((f | (g << 1) | (h << 2)) if policy == 'production' else ((f | g) | (h << 1)))
    return bytes(result)


def verify():
    strict = truth('production')
    service = truth('service')
    legacy_strict = compile_panel('production')
    legacy_service = compile_panel('service')
    assert len(legacy_strict[0]) == 7 and len(legacy_service[0]) == 8
    assert read_board(*legacy_strict, ROWS) == strict
    assert read_board(*legacy_service, ROWS) == service
    assert len(PRODUCTION[0]) == 6 and len(SERVICE[0]) == 5
    assert read_board(*PRODUCTION, ROWS) == strict
    assert read_board(*SERVICE, ROWS) == service
    assert ROWS[10] == (1, 0, 1, 0) and strict[10] == 5 and service[10] == 3
    changed = ROWS[:10] + ((1, 1, 1, 0),) + ROWS[11:]
    manufacturing = mount(*PRODUCTION, ROWS, 'factory')
    maintenance = mount(*SERVICE, ROWS, 'repair')
    factory_swap = mount(*SERVICE, ROWS, 'factory')
    repair_swap = mount(*PRODUCTION, ROWS, 'repair')
    ordinary_factory = mount(*legacy_strict, ROWS, 'factory')
    ordinary_repair = mount(*legacy_service, ROWS, 'repair')
    assert manufacturing['mount'] == maintenance['mount'] == 'mounted'
    assert manufacturing['outputs'][10] == ['F', 'H']
    assert maintenance['outputs'][10] == 'latched'
    assert factory_swap == {'mount': 'output_pins_mismatch', 'pins': 3, 'outputs': None}
    assert repair_swap == ordinary_repair == {'mount': 'gate_bay_overflow', 'limit': 5, 'outputs': None}
    assert ordinary_factory == {'mount': 'gate_bay_overflow', 'limit': 6, 'outputs': None}
    report = {'mounts': {'factory': manufacturing, 'repair': maintenance,
                        'factory-swap': factory_swap, 'repair-swap': repair_swap,
                        'ordinary-factory': ordinary_factory, 'ordinary-repair': ordinary_repair},
              'ordinary': {'production': len(legacy_strict[0]), 'service': len(legacy_service[0])}}
    with TemporaryDirectory() as temp:
        for label, board, pin_rows, frozen in (
                ('production', PRODUCTION, ROWS, strict), ('service', SERVICE, ROWS, service),
                ('stimulus-control', PRODUCTION, changed, strict)):
            db_path = Path(temp) / f'{label}.sqlite'
            db = connect(db_path)
            result = provision(db, *board, pin_rows, frozen)
            db.close()
            result['replay'] = replay(db_path)
            assert result['replay']['verified']
            report[label] = result
    assert report['production']['readings'][10] == 5 and report['service']['readings'][10] == 3
    assert report['production']['verdict'] == report['service']['verdict'] == {'decision': 'attested'}
    control = report['stimulus-control']
    assert control['readings'][10] == 7 and control['gates'] == report['production']['gates']
    assert control['verdict'] == {'decision': 'quarantined'}
    assert control['quarantine'] == [{'reason': 'measurement_mismatch', 'status': 'open'}]
    return report


if __name__ == '__main__':
    print(json.dumps(verify(), indent=2, sort_keys=True))
