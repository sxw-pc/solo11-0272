from .store import one

SCHEMA='''
CREATE TABLE IF NOT EXISTS instances(id TEXT PRIMARY KEY,node_uid TEXT,tenant TEXT,cluster TEXT,generation INTEGER,status TEXT);
CREATE TABLE IF NOT EXISTS owner_grants(id TEXT PRIMARY KEY,instance TEXT,tenant TEXT,generation INTEGER,actor TEXT,status TEXT);
CREATE TABLE IF NOT EXISTS instance_revisions(id TEXT PRIMARY KEY,instance TEXT,old_tenant TEXT,new_tenant TEXT,generation INTEGER,reason TEXT);
'''

def handle(db,x):
    op=x['op']
    if op=='register':
        old=one(db,'SELECT * FROM instances WHERE id=?',(x['id'],))
        if old and x['generation']<=old['generation']:return {'decision':'stale_instance'}
        if old and x['node_uid']!=old['node_uid']:return {'decision':'instance_uid_conflict'}
        db.execute('INSERT INTO instances VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tenant=excluded.tenant,cluster=excluded.cluster,generation=excluded.generation,status=excluded.status',(x['id'],x['node_uid'],x['tenant'],x['cluster'],x['generation'],'active'))
        return {'decision':'instance_active'}
    if op=='grant':
        i=one(db,'SELECT * FROM instances WHERE id=?',(x['instance'],))
        if not i or i['tenant']!=x['tenant'] or i['generation']!=x['generation'] or i['status']!='active':return {'decision':'grant_denied'}
        db.execute('INSERT INTO owner_grants VALUES(?,?,?,?,?,?)',(x['id'],x['instance'],x['tenant'],x['generation'],x['actor'],'active'))
        return {'decision':'owner_granted'}
    if op=='transfer':
        i=one(db,'SELECT * FROM instances WHERE id=?',(x['instance'],))
        if not i or i['status']!='active' or x['generation']<=i['generation'] or x['tenant']==i['tenant']:return {'decision':'transfer_denied'}
        db.execute('INSERT INTO instance_revisions VALUES(?,?,?,?,?,?)',(x['id'],x['instance'],i['tenant'],x['tenant'],x['generation'],x['reason']))
        db.execute('UPDATE instances SET tenant=?,generation=? WHERE id=?',(x['tenant'],x['generation'],x['instance']))
        db.execute("UPDATE owner_grants SET status='revoked' WHERE instance=? AND status='active'",(x['instance'],))
        db.execute("UPDATE challenges SET status='revoked' WHERE instance=? AND status='open'",(x['instance'],))
        db.execute("UPDATE attestations SET status='stale' WHERE instance=? AND status='trusted'",(x['instance'],))
        db.execute("UPDATE placement_grants SET status='revoked' WHERE instance=? AND status='active'",(x['instance'],))
        db.execute("UPDATE challenges SET status='revoked' WHERE instance=? AND status='open'",(x['instance'],))
        return {'decision':'ownership_transferred'}
    if op=='retire':
        i=one(db,'SELECT * FROM instances WHERE id=?',(x['instance'],))
        if not i or x['generation']<=i['generation']:return {'decision':'retire_denied'}
        db.execute("UPDATE instances SET status='retired',generation=? WHERE id=?",(x['generation'],x['instance']))
        db.execute("UPDATE placement_grants SET status='revoked' WHERE instance=? AND status='active'",(x['instance'],))
        return {'decision':'instance_retired'}
    return {'decision':'unknown_operation'}
