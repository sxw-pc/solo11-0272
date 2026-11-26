import json,tempfile,unittest
from pathlib import Path
import nodeproof
from nodeproof.store import connect,run,replay,one,rows

ROOT=Path(__file__).resolve().parents[1]
class SourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'db.sqlite';self.db=connect(str(self.path))
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def apply(self,command,kind):
        values=json.loads((ROOT/'fixtures'/f'{command}_{kind}.json').read_text(encoding='utf-8'))
        return [run(self.db,command,x) for x in values]
    def normal(self):
        for command in ['instance', 'attest', 'quarantine']:self.apply(command,'normal')
    def test_six_fixtures_change_business_outcomes(self):
        actual=[]
        for command in ['instance', 'attest', 'quarantine']:actual += [x['decision'] for x in self.apply(command,'normal')]
        for command in ['instance', 'attest', 'quarantine']:actual += [x['decision'] for x in self.apply(command,'failure')]
        self.assertEqual(actual,['instance_active', 'owner_granted', 'baseline_active', 'challenge_issued', 'attested', 'case_opened', 'vote_recorded', 'vote_recorded', 'node_released', 'placement_allowed', 'ownership_transferred', 'grant_denied', 'measurement_denied', 'placement_denied'])
        report=replay(str(self.path));self.assertTrue(report['verified'],report['divergences'])
    def test_demo_path_replay_and_identity_conflict(self):
        path=json.loads((ROOT/'fixtures'/'path.json').read_text(encoding='utf-8'))
        for item in path:run(self.db,item['command'],item['input'])
        self.assertEqual(replay(str(self.path))['decisions'],len(path))
        first=path[0];self.assertEqual(run(self.db,first['command'],first['input'])['decision'],'instance_active')
        self.assertEqual(run(self.db,first['command'],dict(first['input'],op='unknown'))['decision'],'event_identity_conflict')
    def test_module_is_local(self):
        print('module_file',nodeproof.__file__)
        self.assertEqual(Path(nodeproof.__file__).resolve().parents[1],ROOT)

    def test_transfer_revokes_existing_placement(self):
        self.normal();self.assertEqual(one(self.db,"SELECT status FROM placement_grants WHERE id='r1'")['status'],'active')
        self.apply('instance','failure')
        self.assertEqual(one(self.db,"SELECT status FROM placement_grants WHERE id='r1'")['status'],'revoked')
        self.assertEqual(run(self.db,'quarantine',{'event_id':'late-place','op':'place','grant':'r1','tenant':'A','pool':'restricted','at':21})['decision'],'placement_denied')
    def test_one_time_challenge_and_distinct_votes(self):
        self.normal();self.assertEqual(run(self.db,'attest',{'event_id':'duplicate-measure','op':'measure','id':'m2','challenge':'c1','nonce':'nonce1','pool':'restricted','digest':'good','at':16,'attestation':'a2','case':'q2'})['decision'],'measurement_denied')
        self.assertEqual(run(self.db,'quarantine',{'event_id':'duplicate-vote','op':'vote','id':'v3','case':'q1','actor':'sue','role':'operator','at':19,'decision':'approve'})['decision'],'vote_denied')
    def test_failed_boot_requires_new_proof_before_release(self):
        self.apply('instance','normal');self.apply('attest','normal')
        self.assertEqual(run(self.db,'attest',{'event_id':'c2','op':'challenge','id':'c2','instance':'i1','node_uid':'n1','boot_generation':2,'nonce':'nonce2','issued':30,'expires':40})['decision'],'challenge_issued')
        self.assertEqual(run(self.db,'attest',{'event_id':'m2','op':'measure','id':'m2','challenge':'c2','nonce':'nonce2','pool':'restricted','digest':'bad','at':32,'attestation':'a2','case':'q2'})['decision'],'quarantined')
        self.assertEqual(run(self.db,'quarantine',{'event_id':'premature','op':'release','id':'premature','case':'q2','tenant':'A','pool':'restricted','starts':35,'expires':60})['decision'],'release_denied')
        run(self.db,'attest',{'event_id':'c3','op':'challenge','id':'c3','instance':'i1','node_uid':'n1','boot_generation':3,'nonce':'nonce3','issued':40,'expires':50})
        run(self.db,'attest',{'event_id':'m3','op':'measure','id':'m3','challenge':'c3','nonce':'nonce3','pool':'restricted','digest':'good','at':45,'attestation':'a3','case':'unused'})
        run(self.db,'quarantine',{'event_id':'vs','op':'vote','id':'vs','case':'q2','actor':'sec','role':'security','at':46,'decision':'approve'})
        run(self.db,'quarantine',{'event_id':'vo','op':'vote','id':'vo','case':'q2','actor':'ops','role':'operator','at':47,'decision':'approve'})
        self.assertEqual(run(self.db,'quarantine',{'event_id':'recovered','op':'release','id':'recovered','case':'q2','attestation':'a3','tenant':'A','pool':'restricted','starts':48,'expires':60})['decision'],'node_released')
    def test_owner_grant_and_challenge_generation_are_binding(self):
        register={'event_id':'reg','op':'register','id':'i1','node_uid':'n1','tenant':'A','cluster':'east','generation':1}
        run(self.db,'instance',register)
        run(self.db,'attest',{'event_id':'base','op':'baseline','id':'base','pool':'restricted','digest':'good','generation':1})
        challenge={'event_id':'c-old','op':'challenge','id':'c-old','instance':'i1','node_uid':'n1','boot_generation':1,'nonce':'nonce-old','issued':10,'expires':30}
        self.assertEqual(run(self.db,'attest',challenge)['decision'],'challenge_denied')
        run(self.db,'instance',{'event_id':'grant','op':'grant','id':'grant','instance':'i1','tenant':'A','generation':1,'actor':'owner'})
        self.assertEqual(run(self.db,'attest',dict(challenge,event_id='c-real',id='c-real'))['decision'],'challenge_issued')
        run(self.db,'instance',{'event_id':'transfer','op':'transfer','id':'transfer','instance':'i1','tenant':'B','generation':2,'reason':'move'})
        run(self.db,'instance',{'event_id':'grant-b','op':'grant','id':'grant-b','instance':'i1','tenant':'B','generation':2,'actor':'owner-b'})
        self.assertEqual(run(self.db,'attest',{'event_id':'late-proof','op':'measure','id':'late-proof','challenge':'c-real','nonce':'nonce-old','pool':'restricted','digest':'good','at':20,'attestation':'late','case':'late-case'})['decision'],'measurement_denied')
        self.assertIsNone(one(self.db,"SELECT * FROM attestations WHERE id='late'"))
    def test_retire_revokes_placement_and_open_challenge(self):
        self.normal()
        self.assertEqual(run(self.db,'instance',{'event_id':'retire','op':'retire','instance':'i1','generation':2})['decision'],'instance_retired')
        self.assertEqual(one(self.db,"SELECT status FROM placement_grants WHERE id='r1'")['status'],'revoked')
        self.assertEqual(run(self.db,'quarantine',{'event_id':'retired-place','op':'place','grant':'r1','tenant':'A','pool':'restricted','at':21})['decision'],'placement_denied')

