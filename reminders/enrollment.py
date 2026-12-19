"""Browser-authenticated enrollment with a native-held proof secret.

Flow IDs in browser URLs are not credentials. Only native-held secret + chosen
bearer can claim. Bearer is never in a URL/browser/response or stored in plaintext.
"""
import json
import secrets
import database
from . import policy, service, transport


def start(value, caps):
    token=value.get('fcm_token');bearer=value.get('device_token');secret=value.get('claim_secret')
    if not isinstance(token,str) or not 20<=len(token)<=4096:
        raise ValueError('Notification registration unavailable.')
    service.validate_device_token(bearer);service.validate_device_token(secret)
    zone=value.get('zone');policy.zone(zone)
    transport.origin();public_key=transport.public_key()
    with service.transaction() as db:
        at=service.now()
        db.execute('DELETE FROM reminder_enrollments WHERE expires<=?',(at,))
        if db.execute('SELECT COUNT(*) AS n FROM reminder_enrollments').fetchone()['n']>=100:
            raise ValueError('Please try connecting later.')
        flow=service.uid()
        db.execute('INSERT INTO reminder_enrollments(id,secret_hash,token_hash,fcm,fcm_hash,capabilities,zone,expires) VALUES(?,?,?,?,?,?,?,?)',
          (flow,service.digest(secret),service.digest(bearer),transport.encrypt(token),service.digest(token),caps,zone,at+300))
    return {'flow':flow,'expires':at+300}


def approve(user_id,flow):
    with service.transaction(user_id) as db:
        user=service.account(db,user_id)
        row=db.execute('SELECT * FROM reminder_enrollments WHERE id=? AND expires>?',(flow,service.now())).fetchone()
        if not user or not row or row['device_id'] or row['user_id'] not in (None,user_id):
            raise ValueError('Connection expired. Return to Ennoic and try again.')
        db.execute('UPDATE reminder_enrollments SET user_id=?,auth_version=? WHERE id=?',(user_id,user['auth_version'],flow))


def claim(value):
    bearer=value.get('device_token');secret=value.get('claim_secret')
    service.validate_device_token(bearer);service.validate_device_token(secret)
    key=transport.public_key()
    with service.transaction() as db:
        at=service.now()
        row=db.execute('SELECT * FROM reminder_enrollments WHERE id=? AND secret_hash=? AND token_hash=? AND expires>?',(value.get('flow'),service.digest(secret),service.digest(bearer),at)).fetchone()
        if not row:
            raise PermissionError()
        if not row['user_id']:
            return {'state':'awaiting_signin'}
        user=service.account(db,row['user_id'])
        if not user or user['auth_version']!=row['auth_version']:
            raise PermissionError()
        if row['device_id']:
            device=db.execute('SELECT * FROM reminder_devices WHERE id=? AND revoked=0 AND token_hash=?',(row['device_id'],service.digest(bearer))).fetchone()
            if not device:
                raise PermissionError()
        else:
            # Only one receiving device per account for this release. Switching
            # accounts on the same token also revokes the previous registration.
            old=db.execute('SELECT DISTINCT user_id FROM reminder_devices WHERE revoked=0 AND (user_id=? OR fcm_hash=?)',(user['id'],row['fcm_hash'])).fetchall()
            for item in old:
                service.cancel(db,item['user_id'],reason='device_replaced')
            db.execute('UPDATE reminder_devices SET revoked=1 WHERE user_id=? OR fcm_hash=?',(user['id'],row['fcm_hash']))
            device_id,generation=service.uid(),service.uid()
            db.execute('INSERT INTO reminder_devices(id,user_id,token_hash,fcm,fcm_hash,auth_version,generation,capabilities,created_at,last_seen) VALUES(?,?,?,?,?,?,?,?,?,?)',(device_id,user['id'],row['token_hash'],row['fcm'],row['fcm_hash'],user['auth_version'],generation,row['capabilities'],at,at))
            db.execute('UPDATE reminder_enrollments SET device_id=? WHERE id=?',(device_id,row['id']))
            db.execute('INSERT INTO reminder_preferences(user_id,zone) VALUES(?,?) ON CONFLICT(user_id) DO NOTHING',(user['id'],row['zone']))
            device=db.execute('SELECT * FROM reminder_devices WHERE id=?',(device_id,)).fetchone()
        return {'state':'connected','device_id':device['id'],'generation':device['generation'],'public_key':key,'origin':transport.origin(),'consent':True,'zone':service.preferences(db,user['id'])['zone']}
