"""Execute the physical observations published by a synthetic boot controller."""
INITIAL = ('idle', 0)
LEGAL = {'idle': ('prepare',), 'armed': ('north','south'), 'selected': ('ping','seal')}


def move(firmware, state, command):
    phase, stored = state
    if command not in LEGAL[phase]:
        raise ValueError('command unavailable in current phase')
    inverse_register = firmware != 'reference'
    visible = firmware != 'sealed'
    if command == 'prepare':
        return ('armed', 0), 8 if visible else None
    if command in ('north','south'):
        sample = int((command == 'south') != (firmware == 'crossed'))
        return ('selected', sample ^ inverse_register), sample if visible else None
    sample = stored ^ inverse_register
    if command == 'ping':
        return state, 4 + sample if visible else None
    return INITIAL, 16 + sample


def capture(firmware, commands):
    records = []
    state = INITIAL
    for command in commands:
        state, reading = move(firmware,state,command)
        if reading is not None:
            records.append(reading)
    return bytes(records)
