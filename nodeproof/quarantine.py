from .store import one

SCHEMA='''
CREATE TABLE IF NOT EXISTS quarantine_cases(id TEXT PRIMARY KEY,instance TEXT,attestation TEXT,status TEXT,reason TEXT);
CREATE TABLE IF NOT EXISTS review_votes(id TEXT PRIMARY KEY,case_id TEXT,actor TEXT,role TEXT,at INTEGER,decision TEXT);
CREATE TABLE IF NOT EXISTS placement_grants(id TEXT PRIMARY KEY,instance TEXT,attestation TEXT,tenant TEXT,pool TEXT,starts INTEGER,expires INTEGER,status TEXT);
'''

def handle(db,x):
    op=x['op']
    if op=='case':
        a=one(db,'SELECT * FROM attestations WHERE id=?',(x['attestation'],))
        if not a:return {'decision':'case_denied'}
        db.execute('INSERT INTO quarantine_cases VALUES(?,?,?,?,?)',(x['id'],a['instance'],a['id'],'open',x['reason']))
        return {'decision':'case_opened'}
    if op=='vote':
        c=one(db,'SELECT * FROM quarantine_cases WHERE id=?',(x['case'],))
        if not c or c['status']!='open' or x['role'] not in ('security','operator') or one(db,'SELECT 1 FROM review_votes WHERE case_id=? AND actor=?',(x['case'],x['actor'])):return {'decision':'vote_denied'}
        db.execute('INSERT INTO review_votes VALUES(?,?,?,?,?,?)',(x['id'],x['case'],x['actor'],x['role'],x['at'],x['decision']))
        return {'decision':'vote_recorded'}
    if op=='release':
        c=one(db,'SELECT * FROM quarantine_cases WHERE id=?',(x['case'],))
        a=one(db,'SELECT * FROM attestations WHERE id=?',(x.get('attestation',c['attestation']),)) if c else None
        i=one(db,'SELECT * FROM instances WHERE id=?',(c['instance'],)) if c else None
        votes=[dict(v) for v in db.execute('SELECT * FROM review_votes WHERE case_id=?',(x['case'],))]
        latest=one(db,'SELECT MAX(boot_generation) g FROM challenges WHERE instance=?',(c['instance'],)) if c else None
        baseline=one(db,'SELECT status FROM baselines WHERE id=?',(a['baseline'],)) if a else None
        owner=one(db,"SELECT 1 FROM owner_grants WHERE instance=? AND tenant=? AND generation=? AND status='active'",(i['id'],i['tenant'],i['generation'])) if i else None
        if not c or c['status']!='open' or not a or not i or not owner or a['instance']!=c['instance'] or i['status']!='active' or i['generation']!=a['owner_generation'] or a['boot_generation']!=latest['g'] or not baseline or baseline['status']!='active' or a['status']!='trusted' or x['tenant']!=i['tenant'] or x['expires']<=x['starts'] or x['starts']<max([v['at'] for v in votes],default=0) or {v['role'] for v in votes if v['decision']=='approve'}!={'security','operator'}:
            return {'decision':'release_denied'}
        db.execute('INSERT INTO placement_grants VALUES(?,?,?,?,?,?,?,?)',(x['id'],i['id'],a['id'],x['tenant'],x['pool'],x['starts'],x['expires'],'active'))
        db.execute("UPDATE quarantine_cases SET status='released' WHERE id=?",(c['id'],))
        return {'decision':'node_released'}
    if op=='place':
        g=one(db,'SELECT * FROM placement_grants WHERE id=?',(x['grant'],))
        i=one(db,'SELECT * FROM instances WHERE id=?',(g['instance'],)) if g else None
        a=one(db,'SELECT * FROM attestations WHERE id=?',(g['attestation'],)) if g else None
        owner=one(db,"SELECT 1 FROM owner_grants WHERE instance=? AND tenant=? AND generation=? AND status='active'",(i['id'],i['tenant'],i['generation'])) if i else None
        if not g or not i or not a or not owner or g['status']!='active' or i['status']!='active' or i['tenant']!=x['tenant'] or g['tenant']!=x['tenant'] or g['pool']!=x['pool'] or a['status']!='trusted' or a['owner_generation']!=i['generation'] or not g['starts']<=x['at']<g['expires']:
            return {'decision':'placement_denied'}
        return {'decision':'placement_allowed'}
    return {'decision':'unknown_operation'}
