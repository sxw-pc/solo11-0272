import json
import tempfile
import unittest
from pathlib import Path

from nodeproof import board_fit
from nodeproof.store import connect, one, run
from tools import board_fit as harness

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / 'fixtures' / 'board-orientation.json').read_text(encoding='utf-8'))


def _board(*, contacts=None, wires=None, bytes_=None, ident='source-board', generation=1):
    return {
        'id': ident,
        'generation': generation,
        'contacts': contacts if contacts is not None else ['probe', 'probe', 'link', 'link'],
        'wires': wires if wires is not None else [[0, 2, 'control'], [1, 3, 'control'],
                                                  [2, 1, 'alarm'], [3, 0, 'alarm']],
        'bytes': bytes_ if bytes_ is not None else [17, 23, 31, 37],
    }


class BoardFitHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = harness.exercise(FIXTURE)

    def test_plant_and_depot_are_installed_with_distinct_readbacks(self):
        report = self.report
        self.assertTrue(report['ok'], report['acceptance'])
        self.assertEqual([0, 1, 3, 2], report['plant']['patch'])
        self.assertEqual([17, 23, 37, 31], report['plant']['readback'])
        self.assertEqual('issued', report['plant']['decision'])
        self.assertEqual({'decision': 'attested'}, report['plant']['native'])
        self.assertEqual('trusted', report['plant']['witness']['attestation_row']['status'])
        self.assertEqual([0, 1, 2, 3], report['depot']['patch'])
        self.assertEqual([17, 23, 31, 37], report['depot']['readback'])
        self.assertEqual('issued', report['depot']['decision'])
        self.assertEqual({'decision': 'attested'}, report['depot']['native'])
        self.assertEqual('trusted', report['depot']['witness']['attestation_row']['status'])
        self.assertNotEqual(report['plant']['readback'], report['depot']['readback'])
        self.assertNotEqual(report['plant']['artifact_id'], report['depot']['artifact_id'])

    def test_wrong_isomorphism_is_really_isolated(self):
        verdict = self.report['isolated']['wrong_isomorphism']
        self.assertEqual([1, 0, 2, 3], verdict['patch'])
        self.assertEqual([23, 17, 31, 37], verdict['readback'])
        self.assertEqual('quarantined', verdict['decision'])
        self.assertEqual('isolated', verdict['witness']['attestation_row']['status'])
        self.assertEqual('measurement_mismatch', verdict['witness']['case_row']['reason'])
        self.assertTrue(verdict['replay']['verified'])

    def test_class_only_table_is_rejected_without_touching_challenge(self):
        verdict = self.report['isolated']['class_only']
        self.assertEqual([0, 1, 2, 3], verdict['patch'])
        self.assertEqual('unroutable', verdict['decision'])
        self.assertEqual('physical wire mismatch', verdict['reason'])
        self.assertIsNone(verdict['native'])
        self.assertIsNone(verdict['witness'])
        self.assertFalse(verdict['consumed'])
        self.assertEqual('open', verdict['challenge_status'])
        self.assertTrue(verdict['replay']['verified'])

    def test_cold_replay_reconfirms_real_readback_and_native_proof(self):
        self.assertTrue(self.report['replay']['verified'])
        for pool, expected in (('plant', [17, 23, 37, 31]), ('depot', [17, 23, 31, 37])):
            cold = self.report['cold_verify'][pool]
            self.assertEqual('confirmed', cold['decision'])
            self.assertTrue(all(cold['checks'].values()))
            self.assertEqual(expected, cold['verification']['readback'])
            self.assertEqual(cold['measurement']['digest'],
                             self.report['base']['baselines'][pool]['digest'])

    def test_selection_is_deterministic_and_uses_active_digest(self):
        selection = self.report['selection']
        self.assertTrue(selection['deterministic'])
        self.assertEqual([0, 1, 3, 2], selection['chosen'])
        self.assertTrue(selection['first_by_contact_id'])
        # Plant's fixture reference is [17,23,37,31]; when the *active* baseline
        # instead names the other legitimate readback, selection must follow the
        # baseline digest rather than back-filling from the reference.
        other = board_fit.digest_bytes([23, 17, 31, 37])
        picked = board_fit.select_patch(
            FIXTURE['source'], FIXTURE['targets']['plant'], other, pool='plant')
        self.assertEqual('ready', picked['decision'])
        self.assertEqual([1, 0, 2, 3], picked['patch'])
        self.assertEqual([23, 17, 31, 37], picked['readback'])


class BoardFitUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'fit.sqlite'
        self.db = connect(str(self.path))

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def _prepare(self, pool='plant', digest=None):
        source = FIXTURE['source']
        base = harness._fixture_base(source, FIXTURE['targets'])
        if digest is not None:
            base['baselines'][pool] = dict(base['baselines'][pool], digest=digest)
        harness._install(self.db, base)
        challenge = harness._fitter(self.db, pool, base['source'])
        return source, challenge, base

    def _events(self):
        return [dict(row) for row in self.db.execute('SELECT * FROM events ORDER BY seq')]

    def test_no_topology_leaves_reason_and_open_challenge(self):
        source, challenge, _ = self._prepare()
        reversed_target = {
            'id': 'plant-reversed',
            'generation': 1,
            'contacts': ['probe', 'probe', 'link', 'link'],
            'wires': [[2, 0, 'control'], [3, 1, 'control'],
                      [1, 2, 'alarm'], [0, 3, 'alarm']],
        }
        before = len(self._events())
        result = board_fit.issue(self.db, source, reversed_target, 'plant', challenge)
        self.assertEqual('unroutable', result['decision'])
        self.assertEqual('no_topology', result['reason_code'])
        self.assertFalse(result['consumed'])
        self.assertEqual('open', one(self.db, 'SELECT status FROM challenges WHERE id=?',
                                     (challenge,))['status'])
        self.assertIsNone(one(self.db, 'SELECT * FROM attestations'))
        self.assertEqual(before, len(self._events()))

    def test_topology_without_baseline_match_leaves_challenge_open(self):
        source, challenge, _ = self._prepare(
            digest=board_fit.digest_bytes([99, 98, 97, 96]))
        before = len(self._events())
        result = board_fit.issue(self.db, source, FIXTURE['targets']['plant'], 'plant', challenge)
        self.assertEqual('no_baseline_match', result['decision'])
        self.assertEqual('no_matching_readback', result['reason_code'])
        self.assertFalse(result['consumed'])
        self.assertIsNone(result['native'])
        self.assertEqual('open', one(self.db, 'SELECT status FROM challenges WHERE id=?',
                                     (challenge,))['status'])
        self.assertIsNone(one(self.db, 'SELECT * FROM attestations'))
        self.assertEqual(before, len(self._events()))
        self.assertEqual([0, 1, 3, 2], result['candidates'][0]['patch'])

    def test_missing_baseline_does_not_consume_challenge(self):
        source, challenge, _ = self._prepare(digest=board_fit.digest_bytes([1, 2, 3, 4]))
        self.db.execute("UPDATE baselines SET status='replaced' WHERE pool='plant'")
        result = board_fit.issue(self.db, source, FIXTURE['targets']['plant'], 'plant', challenge)
        self.assertEqual('baseline_missing', result['decision'])
        self.assertFalse(result['consumed'])
        self.assertEqual('open', one(self.db, 'SELECT status FROM challenges WHERE id=?',
                                     (challenge,))['status'])

    def test_old_patch_is_refused_after_board_or_baseline_generation(self):
        source, challenge, base = self._prepare()
        artifact = board_fit.issue(self.db, source, FIXTURE['targets']['plant'], 'plant', challenge)
        self.assertEqual('issued', artifact['decision'])

        newer_board = dict(source, generation=source['generation'] + 1)
        self.assertEqual('stale_board', board_fit.verify_artifact(
            artifact, newer_board, FIXTURE['targets']['plant'],
            board_fit.active_baseline(self.db, 'plant'))['decision'])

        run(self.db, 'attest', {
            'event_id': 'baseline:plant:2', 'op': 'baseline', 'id': 'baseline-plant-2',
            'pool': 'plant', 'digest': board_fit.digest_bytes([23, 17, 37, 31]),
            'generation': 2,
        })
        active = board_fit.active_baseline(self.db, 'plant')
        self.assertEqual(2, active['generation'])
        self.assertEqual('stale_baseline', board_fit.verify_artifact(
            artifact, source, FIXTURE['targets']['plant'], active)['decision'])
        self.assertEqual('stale', one(self.db, "SELECT status FROM attestations WHERE id=?",
                                      (artifact['witness']['attestation'],))['status'])

    def test_equivalent_artifacts_are_sorted_by_physical_contact_id(self):
        contacts = ['probe', 'probe', 'link', 'link']
        wires = [[0, 2, 'control'], [1, 3, 'control'], [2, 1, 'alarm'], [3, 0, 'alarm']]
        source = _board(contacts=contacts, wires=wires, bytes_=[17, 17, 31, 31])
        target = {'id': 'twin', 'generation': 1, 'contacts': contacts, 'wires': wires}
        digest = board_fit.digest_bytes([17, 17, 31, 31])
        first = board_fit.select_patch(source, target, digest, pool='twin')
        second = board_fit.select_patch(source, target, digest, pool='twin')
        self.assertEqual('ready', first['decision'])
        self.assertEqual(first, second)
        self.assertEqual([[0, 1, 2, 3], [1, 0, 3, 2]], first['qualifying'])
        self.assertEqual([0, 1, 2, 3], first['patch'])
        self.assertEqual([17, 17, 31, 31], first['readback'])

    def test_board_and_target_identity_track_content(self):
        source = _board()
        changed = _board(bytes_=[17, 23, 31, 38])
        self.assertNotEqual(board_fit.board_identity(source), board_fit.board_identity(changed))
        self.assertNotEqual(board_fit.board_identity(source),
                            board_fit.board_identity(dict(source, generation=2)))

    def test_contact_limits_are_enforced(self):
        many = _board(contacts=['probe'] * 4 + ['link'], wires=[], bytes_=[0] * 5)
        target = {'contacts': many['contacts'], 'wires': []}
        result = board_fit.select_patch(many, target, '0' * 64)
        self.assertEqual('invalid_board', result['decision'])
        thirteen = _board(contacts=['a'] * 13, wires=[], bytes_=[0] * 13)
        result = board_fit.select_patch(
            thirteen, {'contacts': ['a'] * 13, 'wires': []}, '0' * 64)
        self.assertEqual('invalid_board', result['decision'])


if __name__ == '__main__':
    unittest.main()
