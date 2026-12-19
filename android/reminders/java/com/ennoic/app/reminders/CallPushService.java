package com.ennoic.app.reminders;

import android.os.Build;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;
import androidx.work.Data;
import androidx.work.ExistingWorkPolicy;
import androidx.work.OneTimeWorkRequest;
import androidx.work.OutOfQuotaPolicy;
import androidx.work.WorkManager;
import org.json.JSONObject;

/** Signed hints only. Fresh task/consent authorization is required before ringing. */
public final class CallPushService extends FirebaseMessagingService {
    @Override public void onMessageReceived(RemoteMessage message) {
        if (Build.VERSION.SDK_INT < 26) return;
        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.PUSH_RECEIVED);
        JSONObject state = new CallStore(this).read();
        if (!CallStore.enabled(state)) {DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.UNPAIRED);return;}
        try {
            String body=message.getData().get("body"), signature=message.getData().get("signature");
            if (!InvitationSignature.valid(state.getString("public_key"),body,signature)) {DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.SIGNATURE_REJECTED);return;}
            JSONObject packet=new JSONObject(body);
            if (!ReminderWorker.valid(state,packet)) {DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.PACKET_REJECTED);return;}
            if ("cancel".equals(packet.getString("type"))) {
                CallConnectionService.ReminderConnection call=CallConnectionService.current;
                if(call!=null && call.invite.optString("id").equals(packet.getString("id")))
                    new android.os.Handler(android.os.Looper.getMainLooper()).post(()->call.finish(android.telecom.DisconnectCause.CANCELED));
                return;
            }
            OneTimeWorkRequest.Builder request=new OneTimeWorkRequest.Builder(ReminderWorker.class)
                .setInputData(new Data.Builder().putString("body",body).putString("signature",signature).build());
            if (message.getPriority()==RemoteMessage.PRIORITY_HIGH)
                request.setExpedited(OutOfQuotaPolicy.DROP_WORK_REQUEST);
            else if ("invite".equals(packet.getString("type"))) return;
            WorkManager.getInstance(this).enqueueUniqueWork("ennoic-reminder:"+packet.getString("type")+":"+packet.getString("id"),ExistingWorkPolicy.KEEP,request.build());
            DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.WORK_ENQUEUED);
        } catch(Exception error) {DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.WORK_ENQUEUED,0,error);}
    }
    @Override public void onNewToken(String token) {
        if(Build.VERSION.SDK_INT<26) return;
        JSONObject state=new CallStore(this).read();
        if(!CallStore.enabled(state)) return;
        CallApi.SETUP.execute(()->{
            try { CallApi.post(state,"/api/reminders/native/device/sync",new JSONObject().put("fcm_token",token).put("capabilities",CallSettingsActivity.capabilities(this)).put("zone",java.util.TimeZone.getDefault().getID()),true); }
            catch(Exception ignored) { /* Settings retries token synchronization on next open. */ }
        });
    }
}
