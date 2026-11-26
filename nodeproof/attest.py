from .store import one

SCHEMA='''
CREATE TABLE IF NOT EXISTS baselines(id TEXT PRIMARY KEY,pool TEXT,digest TEXT,generation INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY,instance TEXT,node_uid TEXT,owner_generation INTEGER,boot_generation INTEGER,nonce TEXT UNIQUE,issued INTEGER,expires INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS measurements(id TEXT PRIMARY KEY,challenge TEXT,digest TEXT,at INTEGER);
CREATE TABLE IF NOT EXISTS attestations(id TEXT PRIMARY KEY,instance TEXT,node_uid TEXT,boot_generation INTEGER,owner_generation INTEGER,baseline TEXT,measurement TEXT,status TEXT);
'''

def handle(db,x):
    op=x['op']
    if op=='baseline':
        old=one(db,'SELECT * FROM baselines WHERE pool=? AND status="active" ORDER BY generation DESC LIMIT 1',(x['pool'],))
        if old and x['generation']<=old['generation']:return {'decision':'stale_baseline'}
        db.execute("UPDATE baselines SET status='replaced' WHERE pool=? AND status='active'",(x['pool'],))
        db.execute('INSERT INTO baselines VALUES(?,?,?,?,?)',(x['id'],x['pool'],x['digest'],x['generation'],'active'))
        if old:
            db.execute("UPDATE attestations SET status='stale' WHERE baseline=? AND status='trusted'",(old['id'],))
            db.execute("UPDATE placement_grants SET status='revoked' WHERE attestation IN (SELECT id FROM attestations WHERE baseline=?) AND status='active'",(old['id'],))
        return {'decision':'baseline_active'}
    if op=='challenge':
        i=one(db,'SELECT * FROM instances WHERE id=?',(x['instance'],))
        prev=one(db,'SELECT MAX(boot_generation) g FROM challenges WHERE instance=?',(x['instance'],))
        grant=one(db,"SELECT 1 FROM owner_grants WHERE instance=? AND tenant=? AND generation=? AND status='active'",(x['instance'],i['tenant'],i['generation'])) if i else None
        if not i or i['status']!='active' or not grant or i['node_uid']!=x['node_uid'] or x['expires']<=x['issued'] or (prev['g'] is not None and x['boot_generation']<=prev['g']):return {'decision':'challenge_denied'}
        db.execute('INSERT INTO challenges VALUES(?,?,?,?,?,?,?,?,?)',(x['id'],x['instance'],x['node_uid'],i['generation'],x['boot_generation'],x['nonce'],x['issued'],x['expires'],'open'))
        db.execute("UPDATE attestations SET status='stale' WHERE instance=? AND boot_generation<? AND status='trusted'",(x['instance'],x['boot_generation']))
        db.execute("UPDATE placement_grants SET status='revoked' WHERE instance=? AND status='active'",(x['instance'],))
        return {'decision':'challenge_issued'}
    if op=='measure':
        c=one(db,'SELECT * FROM challenges WHERE id=?',(x['challenge'],))
        i=one(db,'SELECT * FROM instances WHERE id=?',(c['instance'],)) if c else None
        b=one(db,"SELECT * FROM baselines WHERE pool=? AND status='active' ORDER BY generation DESC LIMIT 1",(x['pool'],))
        latest=one(db,'SELECT MAX(boot_generation) g FROM challenges WHERE instance=?',(c['instance'],)) if c else None
        grant=one(db,"SELECT 1 FROM owner_grants WHERE instance=? AND tenant=? AND generation=? AND status='active'",(i['id'],i['tenant'],i['generation'])) if i else None
        if not c or c['status']!='open' or not i or not grant or i['generation']!=c['owner_generation'] or i['node_uid']!=c['node_uid'] or c['boot_generation']!=latest['g'] or not b or not c['issued']<=x['at']<=c['expires'] or x['nonce']!=c['nonce']:
            return {'decision':'measurement_denied'}
        trusted=x['digest']==b['digest']
        db.execute('INSERT INTO measurements VALUES(?,?,?,?)',(x['id'],c['id'],x['digest'],x['at']))
        db.execute("UPDATE challenges SET status='consumed' WHERE id=?",(c['id'],))
        db.execute('INSERT INTO attestations VALUES(?,?,?,?,?,?,?,?)',(x['attestation'],i['id'],i['node_uid'],c['boot_generation'],c['owner_generation'],b['id'],x['id'],'trusted' if trusted else 'isolated'))
        if not trusted:
            db.execute('INSERT INTO quarantine_cases VALUES(?,?,?,?,?)',(x['case'],i['id'],x['attestation'],'open','measurement_mismatch'))
        return {'decision':'attested' if trusted else 'quarantined'}
    return {'decision':'unknown_operation'}
