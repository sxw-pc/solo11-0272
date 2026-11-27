"""Apply a fixed hand-written socket map to a local boot circuit."""


def read_patch(source, target, patch):
    if set(patch) != set(range(len(source['contacts']))) or len(patch) != len(target['contacts']):
        raise ValueError('every physical contact must occur once')
    if [source['contacts'][index] for index in patch] != target['contacts']:
        raise ValueError('contact class mismatch')
    slot = {pin: index for index, pin in enumerate(patch)}
    projected = sorted((slot[src], slot[dst], function) for src, dst, function in source['wires'])
    if projected != sorted(tuple(wire) for wire in target['wires']):
        raise ValueError('physical wire mismatch')
    return bytes(source['bytes'][pin] for pin in patch)
