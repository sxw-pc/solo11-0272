"""Load a manual harness and perform a native proof on the actual readback."""
import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from nodeproof.patchboard import read_patch
from nodeproof.store import connect, replay, run

FIXTURE = Path('fixtures/board-orientation.json')


def exercise(source, targets, trials):
    report = {}
    with TemporaryDirectory() as folder:
        for name, body in trials.items():
            pool, patch = body
            template = targets[pool]
            path = Path(folder) / (name + '.sqlite')
            try:
                observed = read_patch(source, template, patch)
            except ValueError as error:
                report[name] = {'decision':'fixture_rejected','reason':str(error)}
                continue
            db = connect(path)

            def send(command, op, key, **data):
                return run(db, command, {'op':op, 'id':key, 'event_id':key, **data})

            send('instance','register','node',node_uid='physical-board',tenant='lab',cluster='island',generation=1)
            send('instance','grant','owner',instance='node',tenant='lab',generation=1,actor='bench')
            send('attest','baseline','fixture',pool=pool,digest=sha256(bytes(template['reference'])).hexdigest(),generation=1)
            send('attest','challenge','challenge',instance='node',node_uid='physical-board',boot_generation=1,
                 nonce='n',issued=1,expires=2)
            verdict = send('attest','measure','measurement',challenge='challenge',at=1,nonce='n',pool=pool,
                           digest=sha256(observed).hexdigest(),attestation='a',case='isolation')
            db.close()
            report[name] = {'bytes': list(observed), 'verdict': verdict, 'replay': replay(path)}
    return report


if __name__ == '__main__':
    print(json.dumps(exercise(**json.loads(FIXTURE.read_text())), indent=2, sort_keys=True))
