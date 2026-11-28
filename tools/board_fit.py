"""Issue patch tables for authorized plant/depot pools and probe the failure modes.

The fixture ``reference`` bytes are used here only to pre-install each pool's
active baseline — the fixture describes those bytes as the pool baseline, and a
baseline digest cannot be synthesised without them.  Candidate selection itself
(:func:`nodeproof.board_fit.select_patch`) only ever consumes the active
baseline *digest*; it never sees ``reference`` and never back-fills a readback
from it.
"""
import argparse
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof import board_fit
from nodeproof.store import connect, replay, run

FIXTURE = Path('fixtures/board-orientation.json')

PLANT_PATCH = [0, 1, 3, 2]
DEPOT_PATCH = [0, 1, 2, 3]
WRONG_ISOMORPHISM = [1, 0, 2, 3]
CLASS_ONLY = [0, 1, 2, 3]


def _fixture_base(source, targets):
    """Pre-install the two pool baselines described by the fixture."""
    return {
        'source': board_fit.board_identity(source),
        'targets': {
            pool: board_fit.target_identity(target, pool) for pool, target in targets.items()
        },
        'baselines': {
            pool: {
                'id': 'baseline-' + pool,
                'pool': pool,
                'generation': 1,
                'digest': board_fit.digest_bytes(target['reference']),
            }
            for pool, target in targets.items()
        },
    }


def _normalise_base(base):
    """Accept a caller-supplied identity record with explicit generations."""
    out = {'targets': {}, 'baselines': {}}
    out['source'] = dict(base['source'])
    out['source'].setdefault('id', 'source-board')
    out['source'].setdefault('generation', 1)
    for pool, target in base['targets'].items():
        out['targets'][pool] = dict(target)
        out['targets'][pool].setdefault('id', pool)
        out['targets'][pool].setdefault('generation', 1)
    for pool, baseline in base['baselines'].items():
        out['baselines'][pool] = dict(baseline)
        out['baselines'][pool].setdefault('pool', pool)
    return out


def _install(db, base):
    for pool, baseline in base['baselines'].items():
        assert baseline['pool'] == pool, 'baseline pool identity mismatch'
        run(db, 'attest', {
            'event_id': 'baseline:' + pool,
            'op': 'baseline',
            'id': baseline['id'],
            'pool': pool,
            'digest': baseline['digest'],
            'generation': baseline['generation'],
        })


def _fitter(db, pool, board):
    instance = 'fitter-' + pool
    node_uid = 'node-' + pool
    run(db, 'instance', {
        'event_id': 'register:' + pool, 'op': 'register', 'id': instance,
        'node_uid': node_uid, 'tenant': 'bench', 'cluster': 'island', 'generation': 1,
    })
    run(db, 'instance', {
        'event_id': 'grant:' + pool, 'op': 'grant', 'id': 'grant:' + pool,
        'instance': instance, 'tenant': 'bench', 'generation': 1, 'actor': 'fitter',
    })
    run(db, 'attest', {
        'event_id': 'challenge:' + pool, 'op': 'challenge', 'id': 'challenge:' + pool,
        'instance': instance, 'node_uid': node_uid, 'boot_generation': 1,
        'nonce': 'nonce:' + pool + ':' + board['digest'][:12], 'issued': 10, 'expires': 20,
    })
    return 'challenge:' + pool


def _recheck_native(db, artifact, source, target):
    """Cold re-read of the stored measurement/attestation and the live board."""
    verified = board_fit.verify_artifact(
        artifact, source, target, board_fit.active_baseline(db, artifact['pool']))
    witness = artifact.get('witness') or {}
    measurement = board_fit.one(db, 'SELECT * FROM measurements WHERE id=?',
                                (witness.get('measurement'),)) if witness else None
    attestation = board_fit.one(db, 'SELECT * FROM attestations WHERE id=?',
                                (witness.get('attestation'),)) if witness else None
    challenge = board_fit.one(db, 'SELECT * FROM challenges WHERE id=?',
                              (artifact.get('challenge'),))
    checks = {
        'artifact_replayed': verified['decision'] == 'verified',
        'readback_matches_digest': bool(measurement) and
        measurement['digest'] == artifact.get('readback_digest'),
        'native_trusted': bool(attestation) and attestation['status'] == 'trusted',
        'challenge_consumed': bool(challenge) and challenge['status'] == 'consumed',
    }
    return {
        'decision': 'confirmed' if all(checks.values()) else 'unconfirmed',
        'checks': checks,
        'verification': verified,
        'measurement': measurement,
        'attestation': attestation,
        'challenge_status': challenge['status'] if challenge else None,
    }


def _isolated_failure(source, targets, base, name):
    """Run one deliberate failure in its own scratch database."""
    with TemporaryDirectory() as folder:
        path = Path(folder) / (name + '.sqlite')
        db = connect(str(path))
        _install(db, base)
        if name == 'class-only':
            # Class match alone: the directed-wiring check must refuse it
            # before any attest event touches the challenge.
            result = board_fit.submit_patch(
                db, source, targets['plant'], 'plant', _fitter(db, 'plant', base['source']),
                CLASS_ONLY, event_prefix='class-only:')
            result['challenge_status'] = board_fit.one(
                db, 'SELECT status FROM challenges WHERE id=?', ('challenge:plant',))['status']
        else:
            result = board_fit.submit_patch(
                db, source, targets['plant'], 'plant', _fitter(db, 'plant', base['source']),
                WRONG_ISOMORPHISM, event_prefix='wrong-isomorphism:')
        if result.get('witness'):
            result['cold_recheck'] = _recheck_native(db, result, source, targets['plant'])
        else:
            result['cold_recheck'] = None
        db.close()
        result['replay'] = replay(str(path))
        return result


def _stale_checks(source, targets, base, artifact):
    """Old tables must be refused once the board or baseline generation moves."""
    newer_board = dict(source, generation=int(source.get('generation', 1)) + 1)
    stale_board = board_fit.verify_artifact(
        artifact, newer_board, targets['plant'], base['baselines']['plant'])

    rotated = dict(base['baselines']['plant'],
                   id='baseline-plant-next',
                   generation=int(base['baselines']['plant']['generation']) + 1,
                   digest=sha256(b'rotated-plant-baseline').hexdigest())
    stale_baseline = board_fit.verify_artifact(
        artifact, source, targets['plant'], rotated)
    return {'stale_board': stale_board, 'stale_baseline': stale_baseline}


def _selection_checks(source, targets, base):
    """Same inputs must pick the same table; the first qualifying slot order wins."""
    plant_digest = base['baselines']['plant']['digest']
    first = board_fit.select_patch(source, targets['plant'], plant_digest, pool='plant')
    second = board_fit.select_patch(source, targets['plant'], plant_digest, pool='plant')
    qualifying = sorted(first.get('qualifying') or [])
    return {
        'deterministic': first == second,
        'chosen': first.get('patch'),
        'qualifying': qualifying,
        'first_by_contact_id': bool(qualifying) and first.get('patch') == qualifying[0],
    }


def exercise(fixture=FIXTURE, db_path=None, base=None):
    body = json.loads(Path(fixture).read_text(encoding='utf-8')) if isinstance(fixture, (str, Path)) else fixture
    source, targets = body['source'], body['targets']
    source.setdefault('id', 'source-board')
    source.setdefault('generation', 1)
    provided = base is not None
    base = _normalise_base(base) if provided else _fixture_base(source, targets)

    with TemporaryDirectory() as folder:
        main_path = Path(db_path) if db_path else Path(folder) / 'board-fit.sqlite'
        db = connect(str(main_path))
        _install(db, base)
        artifacts = {}
        for pool in ('plant', 'depot'):
            challenge = _fitter(db, pool, base['source'])
            artifacts[pool] = board_fit.issue(
                db, source, targets[pool], pool, challenge,
                event_prefix='issue:%s:' % pool)
        artifacts['plant']['native_recheck'] = _recheck_native(
            db, artifacts['plant'], source, targets['plant'])
        artifacts['depot']['native_recheck'] = _recheck_native(
            db, artifacts['depot'], source, targets['depot'])
        db.close()

        isolated = {
            'wrong_isomorphism': _isolated_failure(source, targets, base, 'wrong-isomorphism'),
            'class_only': _isolated_failure(source, targets, base, 'class-only'),
        }
        replay_report = replay(str(main_path))

        cold = connect(str(main_path))
        cold_verify = {
            pool: _recheck_native(cold, artifacts[pool], source, targets[pool])
            for pool in ('plant', 'depot')
        }
        cold.close()

    selection = _selection_checks(source, targets, base)
    stale = _stale_checks(source, targets, base, artifacts['plant'])
    expected = {
        'plant': {'patch': PLANT_PATCH, 'readback': [17, 23, 37, 31]},
        'depot': {'patch': DEPOT_PATCH, 'readback': [17, 23, 31, 37]},
    }
    acceptance = {
        'plant_attested': artifacts['plant'].get('decision') == 'issued' and
        artifacts['plant']['patch'] == expected['plant']['patch'] and
        artifacts['plant']['readback'] == expected['plant']['readback'],
        'depot_attested': artifacts['depot'].get('decision') == 'issued' and
        artifacts['depot']['patch'] == expected['depot']['patch'] and
        artifacts['depot']['readback'] == expected['depot']['readback'],
        'distinct_readbacks': artifacts['plant']['readback'] != artifacts['depot']['readback'],
        'wrong_isomorphism_isolated':
            isolated['wrong_isomorphism'].get('decision') == 'quarantined',
        'class_only_rejected':
            isolated['class_only'].get('decision') == 'unroutable',
        'no_retry_on_isolation': isolated['wrong_isomorphism'].get('consumed') is True,
        'selection_stable': selection['deterministic'] and selection['first_by_contact_id'],
        'stale_board_rejected': stale['stale_board']['decision'] == 'stale_board',
        'stale_baseline_rejected': stale['stale_baseline']['decision'] == 'stale_baseline',
        'cold_verified': replay_report['verified'] and
            all(cold_verify[pool]['decision'] == 'confirmed' for pool in ('plant', 'depot')),
    }
    return {
        'ok': all(acceptance.values()),
        'base_source': 'provided' if provided else 'fixture_reference_preload_only',
        'base': base,
        'plant': artifacts['plant'],
        'depot': artifacts['depot'],
        'selection': selection,
        'stale': stale,
        'isolated': isolated,
        'replay': replay_report,
        'cold_verify': cold_verify,
        'acceptance': acceptance,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--fixture', default=str(FIXTURE))
    parser.add_argument('--db', default=None)
    parser.add_argument('--base', default=None,
                        help='JSON identity record with explicit source/target/baseline generations')
    args = parser.parse_args(argv)
    base = json.loads(Path(args.base).read_text(encoding='utf-8')) if args.base else None
    report = exercise(args.fixture, db_path=args.db, base=base)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    if not report['ok']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
