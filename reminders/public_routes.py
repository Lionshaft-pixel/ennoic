"""V2 routes installed on the existing reminder blueprint/security boundaries."""
import base64
import json
from flask import abort,jsonify,request,render_template
from flask_login import current_user,login_required
import database
from . import policy,service,transport,enrollment,content,preferences_chat


def install(bp):
    from .routes import data,device,device_token,capabilities,visible
    def guard():
        if not policy.v2():abort(404)

    @bp.post('/native/enroll/start')
    def enroll_start():
        guard();value=data()
        return jsonify(enrollment.start(value,capabilities(value.get('capabilities'))))

    @bp.post('/native/enroll/claim')
    def enroll_claim():
        guard();result=enrollment.claim(data())
        return jsonify(result),202 if result['state']=='awaiting_signin' else 200

    @bp.route('/connect',methods=['GET','POST'])
    @login_required
    def connect():
        guard()
        flow=request.args.get('flow','') if request.method=='GET' else request.form.get('flow','')
        if not isinstance(flow,str) or not 20<=len(flow)<=100:abort(400)
        saved=False
        if request.method=='POST':
            if request.form.get('connect')!='yes':abort(400)
            enrollment.approve(current_user.id,flow);saved=True
        return render_template('reminder_connect.html',flow=flow,saved=saved)

    @bp.post('/native/invitations/<invitation_id>/audio')
    def audio(invitation_id):
        guard()
        with service.transaction(shared_runtime=True) as db:
            bound=service.authenticate_locked(db,device_token(),lock_user=True)
            expected=data().get("device_zone");policy.zone(expected)
            if service.preferences(db,bound["user_id"])["zone"]!=expected:
                raise ValueError("Device time zone changed. Refresh reminders first.")
            audio=content.audio_for(db,bound,invitation_id,service.now())
        return jsonify(audio_base64=base64.b64encode(audio).decode(),mime='audio/wav')

    @bp.post('/proposals/<proposal_id>/confirm')
    @login_required
    def confirm(proposal_id):
        guard();return jsonify(saved=True,message=preferences_chat.confirm(current_user.id,proposal_id))

    @bp.post('/timezone')
    @login_required
    def timezone():
        guard();value=data();policy.zone(value.get('zone'))
        with database.connection() as db:pref=service.preferences(db,current_user.id)
        if pref['zone']!=value['zone']:service.save_preferences(current_user.id,{'zone':value['zone']})
        return jsonify(saved=True)

    return [enroll_start,enroll_claim,audio],[connect,confirm,timezone]
