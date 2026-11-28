"""Freeze a sorted synthetic boot page rack into a position-bound digest tree."""
from hashlib import sha256


def digest(raw):
    return sha256(raw).digest()


def leaf(position, key, payload_digest):
    return digest(b'L' + position.to_bytes(4,'big') + key.to_bytes(4,'big') + payload_digest)


def parent(left, right):
    return digest(b'N' + left + right)


def read_rack(pages):
    ordered = sorted(pages.items())
    levels = [[leaf(index,key,digest(raw)) for index,(key,raw) in enumerate(ordered)]]
    while len(levels[-1]) > 1:
        row = levels[-1]
        levels.append([parent(row[index],row[index+1]) for index in range(0,len(row),2)])
    return ordered, levels


def single(pages, position, reveal=False):
    ordered, levels = read_rack(pages)
    key, raw = ordered[position]
    path = [level[(position >> depth) ^ 1] for depth,level in enumerate(levels[:-1])]
    return {'position':position,'key':key,'payload_digest':digest(raw),'raw':raw if reveal else None,'path':path}


def verify_single(root, proof):
    position = proof['position']
    raw = proof['raw']
    if raw is not None and digest(raw) != proof['payload_digest']:
        return False
    node = leaf(position,proof['key'],proof['payload_digest'])
    for sibling in proof['path']:
        node = parent(sibling,node) if position & 1 else parent(node,sibling)
        position >>= 1
    return position == 0 and node == root
