"""Simulate the two-input logic gates of an offline indicator panel."""


def read_board(gates, leads, stimulus):
    result = bytearray()
    for pin_row in stimulus:
        values = list(pin_row)
        for kind, left, right in gates:
            if not 0 <= left < len(values) or not 0 <= right < len(values):
                raise ValueError('gate must read input pins or prior gates')
            if kind == 'AND':
                values.append(values[left] & values[right])
            elif kind == 'OR':
                values.append(values[left] | values[right])
            else:
                raise ValueError('unsupported physical gate')
        result.append(sum(values[lead] << slot for slot, lead in enumerate(leads)))
    return bytes(result)


def mount(gates, leads, stimulus, socket):
    limits = {'factory': (6, 3), 'repair': (5, 2)}
    gate_bays, pins = limits[socket]
    if len(gates) > gate_bays:
        return {'mount': 'gate_bay_overflow', 'limit': gate_bays, 'outputs': None}
    if len(leads) != pins:
        return {'mount': 'output_pins_mismatch', 'pins': pins, 'outputs': None}
    readings = read_board(gates, leads, stimulus)
    if socket == 'factory':
        outputs = [[name for slot, name in enumerate(('F', 'G', 'H')) if word & (1 << slot)]
                   for word in readings]
    else:
        outputs = ['latched' if word & 3 == 3 else 'clear' for word in readings]
    return {'mount': 'mounted', 'outputs': outputs, 'readings': list(readings)}
