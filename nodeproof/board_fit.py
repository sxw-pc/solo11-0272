"""Automatic patch-table selection for a frozen boot board.

The board carries its own contact classes, directed wiring and original bytes.
A patch table is a permutation that assigns every source contact to exactly one
same-class target slot.  A candidate is usable only when

* its projected directed wiring is exactly the target wiring, and
* the byte string read through that same patch table hashes to the pool's
  *active* baseline digest.

Selection therefore happens on the complete wiring constraint first and on the
real slot-dependent readback second.  Topology alone never issues anything.
"""
from hashlib import sha256
from itertools import permutations, product
import json

from .patchboard import read_patch
from .store import one, run

MAX_CONTACTS = 12
MAX_PER_CLASS = 3


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def digest_bytes(value):
    return sha256(bytes(value)).hexdigest()


def board_digest(source):
    """Freeze identity, contact classes, actual wiring and original bytes."""
    body = {
        'id': source.get('id', 'source-board'),
        'contacts': list(source['contacts']),
        'wires': sorted([list(wire) for wire in source['wires']]),
        'bytes': list(source['bytes']),
    }
    return sha256(_json(body).encode('utf-8')).hexdigest()


def board_identity(source):
    return {
        'id': source.get('id', 'source-board'),
        'generation': int(source.get('generation', 1)),
        'digest': board_digest(source),
    }


def target_digest(target):
    body = {
        'id': target.get('id', target.get('pool', 'target')),
        'contacts': list(target['contacts']),
        'wires': sorted([list(wire) for wire in target['wires']]),
    }
    return sha256(_json(body).encode('utf-8')).hexdigest()


def target_identity(target, pool=None):
    return {
        'id': target.get('id', target.get('pool', pool or 'target')),
        'generation': int(target.get('generation', 1)),
        'digest': target_digest(target),
    }


def baseline_identity(baseline):
    return {
        'id': baseline['id'],
        'pool': baseline['pool'],
        'generation': int(baseline['generation']),
        'digest': baseline['digest'],
    }


def _classes(contacts):
    groups = {}
    for index, name in enumerate(contacts):
        groups.setdefault(name, []).append(index)
    return groups


def _static_reason(source, target):
    source_contacts = list(source['contacts'])
    target_contacts = list(target['contacts'])
    if len(source_contacts) > MAX_CONTACTS or len(target_contacts) > MAX_CONTACTS:
        return 'invalid_board', 'more_than_12_contacts'
    for contacts in (source_contacts, target_contacts):
        if any(len(group) > MAX_PER_CLASS for group in _classes(contacts).values()):
            return 'invalid_board', 'more_than_3_contacts_in_a_class'
    if len(source_contacts) != len(target_contacts):
        return 'unroutable', 'contact_count_mismatch'
    if sorted(source_contacts) != sorted(target_contacts):
        return 'unroutable', 'contact_class_mismatch'
    if len(source.get('bytes', [])) != len(source_contacts):
        return 'invalid_board', 'byte_count_mismatch'
    return None, None


def candidate_patches(source, target):
    """All class-respecting bijections, sorted by target slot / contact id.

    Returns ``(patches, decision, reason)``.  Sorting here is what makes the
    eventual tie break stable: compare the source contact id in target-slot
    order, smallest first.
    """
    decision, reason = _static_reason(source, target)
    if decision:
        return [], decision, reason
    source_groups = _classes(source['contacts'])
    target_groups = _classes(target['contacts'])
    if set(source_groups) != set(target_groups):
        return [], 'unroutable', 'contact_class_mismatch'
    options = []
    for name in sorted(source_groups, key=str):
        slots = sorted(target_groups[name])
        options.append([tuple(zip(slots, order)) for order in permutations(source_groups[name])])
    patches = set()
    for combination in product(*options):
        patch = [None] * len(source['contacts'])
        for pairs in combination:
            for slot, contact in pairs:
                patch[slot] = contact
        patches.add(tuple(patch))
    return sorted(patches), None, None


def topology_candidates(source, target):
    """Enumerate installable mappings and their real slot-dependent readback."""
    patches, decision, reason = candidate_patches(source, target)
    if decision:
        return [], decision, reason
    found = []
    for patch in patches:
        try:
            observed = read_patch(source, target, list(patch))
        except ValueError:
            continue
        found.append({
            'patch': list(patch),
            'readback': list(observed),
            'readback_digest': digest_bytes(observed),
        })
    return found, None, None


def select_patch(source, target, baseline_digest, pool=None):
    """Choose the first mapping that both installs and reaches the baseline.

    ``baseline_digest`` must come from the pool's active baseline row.  The
    target's fixture ``reference`` bytes are deliberately not consulted here.
    """
    board = board_identity(source)
    target_id = target_identity(target, pool)
    common = {
        'pool': pool,
        'board': board,
        'target': target_id,
        'baseline_digest': baseline_digest,
        'patch': None,
        'readback': None,
        'readback_digest': None,
        'native': None,
    }
    found, decision, reason = topology_candidates(source, target)
    if decision:
        return {
            **common,
            'decision': decision,
            'reason': reason,
            'reason_code': 'invalid_board' if decision == 'invalid_board' else 'no_topology',
            'candidates': [],
            'qualifying': [],
        }
    if not found:
        return {
            **common,
            'decision': 'unroutable',
            'reason': 'no_class_preserving_mapping_matches_directed_wiring',
            'reason_code': 'no_topology',
            'candidates': [],
            'qualifying': [],
        }
    for candidate in found:
        candidate['matches_baseline'] = candidate['readback_digest'] == baseline_digest
    qualifying = [candidate for candidate in found if candidate['matches_baseline']]
    if not qualifying:
        return {
            **common,
            'decision': 'no_baseline_match',
            'reason': 'wiring_matches_but_no_readback_equals_active_baseline',
            'reason_code': 'no_matching_readback',
            'candidates': found,
            'qualifying': [],
        }
    chosen = min(qualifying, key=lambda candidate: tuple(candidate['patch']))
    return {
        **common,
        'decision': 'ready',
        'reason': None,
        'reason_code': None,
        'patch': chosen['patch'],
        'readback': chosen['readback'],
        'readback_digest': chosen['readback_digest'],
        'chosen': chosen,
        'candidates': found,
        'qualifying': [candidate['patch'] for candidate in qualifying],
        'selected_by': 'target_slot_order_then_physical_contact_id',
    }


def artifact_id(source, target, pool, baseline, patch):
    body = {
        'board': board_identity(source),
        'target': target_identity(target, pool),
        'baseline': baseline_identity(baseline),
        'patch': list(patch),
    }
    return sha256(_json(body).encode('utf-8')).hexdigest()


def active_baseline(db, pool):
    return one(
        db,
        "SELECT * FROM baselines WHERE pool=? AND status='active' "
        "ORDER BY generation DESC LIMIT 1",
        (pool,),
    )


def _challenge(db, challenge):
    return one(db, 'SELECT * FROM challenges WHERE id=?', (challenge,))


def _witness(db, event_id, challenge, measurement, attestation, case):
    return {
        'event_id': event_id,
        'challenge': challenge,
        'measurement': measurement,
        'attestation': attestation,
        'case': case,
        'measurement_row': one(db, 'SELECT * FROM measurements WHERE id=?', (measurement,)),
        'attestation_row': one(db, 'SELECT * FROM attestations WHERE id=?', (attestation,)),
        'case_row': one(db, 'SELECT * FROM quarantine_cases WHERE id=?', (case,)),
    }


def issue(db, source, target, pool, challenge, *, measurement=None, attestation=None, case=None,
          event_prefix='fit:'):
    """Plan first, then take exactly one native measurement.

    A failure to route or a missing baseline match returns before any attest
    event is written, so the current challenge stays open for rework.
    """
    active = active_baseline(db, pool)
    current = _challenge(db, challenge)
    base = {
        'pool': pool,
        'challenge': challenge,
        'challenge_status': current['status'] if current else None,
        'consumed': False,
        'native': None,
        'witness': None,
    }
    if not active:
        return {
            **base,
            'decision': 'baseline_missing',
            'reason': 'pool_has_no_active_baseline',
            'reason_code': 'no_active_baseline',
        }
    plan = select_patch(source, target, active['digest'], pool=pool)
    if plan['decision'] != 'ready':
        return {**plan, **base}
    if not current:
        return {**plan, **base, 'decision': 'challenge_missing', 'reason': 'challenge_not_found'}

    measurement = measurement or ('measurement-' + challenge)
    attestation = attestation or ('attestation-' + challenge)
    case = case or ('isolation-' + challenge)
    event_id = event_prefix + 'measure'
    verdict = run(db, 'attest', {
        'event_id': event_id,
        'op': 'measure',
        'id': measurement,
        'challenge': challenge,
        'nonce': current['nonce'],
        'pool': pool,
        'digest': plan['readback_digest'],
        'at': current['issued'],
        'attestation': attestation,
        'case': case,
    })
    fresh = _challenge(db, challenge)
    artifact = {
        'decision': 'issued' if verdict.get('decision') == 'attested' else 'native_rejected',
        'artifact_id': artifact_id(source, target, pool, active, plan['patch']),
        'pool': pool,
        'board': plan['board'],
        'target': plan['target'],
        'baseline': baseline_identity(active),
        'patch': plan['patch'],
        'readback': plan['readback'],
        'readback_digest': plan['readback_digest'],
        'candidates': plan['candidates'],
        'qualifying': plan['qualifying'],
        'selected_by': plan.get('selected_by'),
        'challenge': challenge,
        'challenge_status': fresh['status'] if fresh else None,
        'consumed': verdict.get('decision') in ('attested', 'quarantined'),
        'native': verdict,
        'witness': _witness(db, event_id, challenge, measurement, attestation, case),
    }
    return artifact


def submit_patch(db, source, target, pool, challenge, patch, *, measurement=None,
                 attestation=None, case=None, event_prefix='trial:'):
    """Live-run one forced patch table.

    Topology is checked with :func:`read_patch` before any attest event, so a
    class-only match is rejected without touching the challenge.  A topology
    match is submitted exactly once; a digest mismatch is isolated by the
    native gate as usual.
    """
    current = _challenge(db, challenge)
    active = active_baseline(db, pool)
    base = {
        'pool': pool,
        'challenge': challenge,
        'challenge_status': current['status'] if current else None,
        'patch': list(patch),
        'readback': None,
        'readback_digest': None,
        'candidates': [],
        'consumed': False,
        'native': None,
        'witness': None,
    }
    try:
        observed = read_patch(source, target, list(patch))
    except ValueError as error:
        return {
            **base,
            'decision': 'unroutable',
            'reason': str(error),
            'reason_code': 'no_topology',
        }
    readback_digest = digest_bytes(observed)
    base['readback'] = list(observed)
    base['readback_digest'] = readback_digest
    if not active:
        return {**base, 'decision': 'baseline_missing', 'reason': 'pool_has_no_active_baseline'}
    if not current:
        return {**base, 'decision': 'challenge_missing', 'reason': 'challenge_not_found'}

    measurement = measurement or ('measurement-' + challenge)
    attestation = attestation or ('attestation-' + challenge)
    case = case or ('isolation-' + challenge)
    event_id = event_prefix + 'measure'
    verdict = run(db, 'attest', {
        'event_id': event_id,
        'op': 'measure',
        'id': measurement,
        'challenge': challenge,
        'nonce': current['nonce'],
        'pool': pool,
        'digest': readback_digest,
        'at': current['issued'],
        'attestation': attestation,
        'case': case,
    })
    fresh = _challenge(db, challenge)
    return {
        **base,
        'decision': verdict.get('decision', 'native_rejected'),
        'reason': None if verdict.get('decision') in ('attested', 'quarantined') else verdict.get('decision'),
        'baseline': baseline_identity(active),
        'challenge_status': fresh['status'] if fresh else None,
        'consumed': verdict.get('decision') in ('attested', 'quarantined'),
        'native': verdict,
        'witness': _witness(db, event_id, challenge, measurement, attestation, case),
    }


def verify_artifact(artifact, source, target, active_baseline_row):
    """Re-check an issued artifact against the current board and baseline.

    Rejects an old patch table when either the board generation/content or the
    active baseline generation/content has moved on.
    """
    if not artifact or artifact.get('decision') != 'issued':
        return {'decision': 'not_issued', 'reason': 'artifact_was_not_issued'}
    expected_board = board_identity(source)
    if artifact.get('board') != expected_board:
        return {
            'decision': 'stale_board',
            'reason': 'board_identity_or_generation_changed',
            'expected': expected_board,
            'actual': artifact.get('board'),
        }
    expected_target = target_identity(target, artifact.get('pool'))
    if artifact.get('target') != expected_target:
        return {
            'decision': 'stale_target',
            'reason': 'target_identity_changed',
            'expected': expected_target,
            'actual': artifact.get('target'),
        }
    if not active_baseline_row:
        return {'decision': 'stale_baseline', 'reason': 'no_active_baseline'}
    expected_baseline = baseline_identity(active_baseline_row)
    if artifact.get('baseline') != expected_baseline:
        return {
            'decision': 'stale_baseline',
            'reason': 'baseline_identity_or_generation_changed',
            'expected': expected_baseline,
            'actual': artifact.get('baseline'),
        }
    try:
        observed = read_patch(source, target, list(artifact['patch']))
    except (KeyError, ValueError) as error:
        return {'decision': 'invalid_patch', 'reason': str(error)}
    if list(observed) != list(artifact.get('readback', [])):
        return {'decision': 'readback_mismatch', 'reason': 'stored_readback_does_not_replay'}
    digest = digest_bytes(observed)
    if digest != active_baseline_row['digest']:
        return {'decision': 'baseline_mismatch', 'reason': 'readback_does_not_match_active_baseline'}
    if artifact.get('readback_digest') != digest:
        return {'decision': 'readback_mismatch', 'reason': 'stored_digest_does_not_match_readback'}
    if artifact.get('native', {}).get('decision') != 'attested':
        return {'decision': 'native_not_trusted', 'reason': 'native_measurement_not_attested'}
    return {
        'decision': 'verified',
        'reason': None,
        'artifact_id': artifact.get('artifact_id'),
        'readback': list(observed),
        'readback_digest': digest,
        'baseline': expected_baseline,
    }
