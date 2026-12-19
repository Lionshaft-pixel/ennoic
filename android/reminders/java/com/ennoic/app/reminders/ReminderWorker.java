package com.ennoic.app.reminders;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.telecom.TelecomManager;
import androidx.annotation.NonNull;
import androidx.core.app.NotificationCompat;
import androidx.work.Worker;
import androidx.work.WorkerParameters;
import org.json.JSONObject;

/** Bounded authorization in a managed lifecycle. Offline/stale invitations fail closed. */
public final class ReminderWorker extends Worker {
    public ReminderWorker(@NonNull Context context,@NonNull WorkerParameters parameters){super(context,parameters);}
    static boolean valid(JSONObject state, JSONObject packet) {
        long now=System.currentTimeMillis()/1000;
        String type=packet.optString("type");
        int ttl="reminder".equals(type)?300:30;
        return CallStore.enabled(state) && packet.optInt("v")==2
            && com.ennoic.app.BuildConfig.REMINDER_ORIGIN.equals(packet.optString("origin"))
            && state.optString("device_id").equals(packet.optString("device_id"))
            && !state.optString("generation").isEmpty() && state.optString("generation").equals(packet.optString("generation"))
            && packet.optLong("iat")>0 && packet.optLong("iat")<=now+5 && packet.optLong("exp")>now
            && packet.optLong("exp")>packet.optLong("iat") && packet.optLong("exp")-packet.optLong("iat")<=ttl
            && ("reminder".equals(type)||"invite".equals(type)||"cancel".equals(type))
            && "reminder_v1".equals(packet.optString("audio"));
    }
    @NonNull @Override public Result doWork() {
        if(Build.VERSION.SDK_INT<26) return Result.success();
        Context context=getApplicationContext(); CallStore store=new CallStore(context);
        JSONObject state=store.read();
        DeliveryDiagnosticPolicy.Event stage=DeliveryDiagnosticPolicy.Event.WORK_STARTED;
        long started=android.os.SystemClock.elapsedRealtime();
        DeliveryTrace.record(context,stage);
        try {
            String body=getInputData().getString("body"), signature=getInputData().getString("signature");
            if(!CallStore.enabled(state)||!InvitationSignature.valid(state.getString("public_key"),body,signature)) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.SIGNATURE_REJECTED);return Result.success();}
            JSONObject packet=new JSONObject(body);
            if(!valid(state,packet)) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.PACKET_REJECTED);return Result.success();}
            if(!CallSettingsActivity.capabilities(context).optBoolean("notifications")) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.PERMISSION_BLOCKED);return Result.success();}
            if(!store.claim(packet.getString("type")+":"+packet.getString("id"),packet.getLong("exp"))) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.DUPLICATE);return Result.success();}
            if("invite".equals(packet.getString("type"))) {
                if(!CallConnectionService.ready(context)||!state.optBoolean("native_calls",false)) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.CALL_NOT_READY);return Result.success();}
                CallApi.post(state,"/api/reminders/native/device/sync",new JSONObject().put("zone",java.util.TimeZone.getDefault().getID()).put("capabilities",CallSettingsActivity.capabilities(context)),true);
                // Fetch bounded private audio BEFORE obtaining the short live
                // lease. No cached audio can play without fresh Answer authority.
                try {
                    JSONObject media=CallApi.post(state,"/api/reminders/native/invitations/"+packet.getString("id")+"/audio",new JSONObject(),true);
                    byte[] bytes=android.util.Base64.decode(media.optString("audio_base64"),android.util.Base64.NO_WRAP);
                    PreparedAudio.put(packet.getString("id"),bytes,packet.getLong("exp"));
                }catch(Exception ignored){PreparedAudio.clear();}
                stage=DeliveryDiagnosticPolicy.Event.PREPARING_CALL;started=android.os.SystemClock.elapsedRealtime();DeliveryTrace.record(context,stage);
                JSONObject result=CallApi.post(state,"/api/reminders/native/invitations/"+packet.getString("id")+"/prepare",new JSONObject(),true);
                if(!CallStore.callsEnabled(store.read())||!"ringing".equals(result.optString("state"))||!CallPolicy.leaseValid(result.optLong("lease_until"),System.currentTimeMillis()/1000)) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.EXPIRED_OR_DISABLED);return Result.success();}
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.CALL_AUTHORIZED,android.os.SystemClock.elapsedRealtime()-started,null,result.getLong("lease_until"));
                packet.put("lease_until",result.getLong("lease_until"));
                Bundle extras=new Bundle();extras.putString("invitation",packet.toString());
                stage=DeliveryDiagnosticPolicy.Event.CALL_SUBMITTED;
                context.getSystemService(TelecomManager.class).addNewIncomingCall(CallConnectionService.handle(context),extras);
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.CALL_SUBMITTED,0,null,packet.getLong("lease_until"));
            } else if("reminder".equals(packet.getString("type"))) {
                stage=DeliveryDiagnosticPolicy.Event.VALIDATING_NOTIFICATION;started=android.os.SystemClock.elapsedRealtime();DeliveryTrace.record(context,stage);
                JSONObject validated=CallApi.post(state,"/api/reminders/native/deliveries/"+packet.getString("id")+"/validate",new JSONObject(),true);
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.NOTIFICATION_VALIDATED,android.os.SystemClock.elapsedRealtime()-started,null);
                if(!CallStore.enabled(store.read()) || packet.getLong("exp")<=System.currentTimeMillis()/1000) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.EXPIRED_OR_DISABLED);return Result.success();}
                stage=DeliveryDiagnosticPolicy.Event.POSTING_NOTIFICATION;started=android.os.SystemClock.elapsedRealtime();
                NotificationManager manager=context.getSystemService(NotificationManager.class);
                String channel="ennoic_task_reminders_v1";
                manager.createNotificationChannel(new NotificationChannel(channel,"Task reminders",NotificationManager.IMPORTANCE_DEFAULT));
                NotificationChannel actual=manager.getNotificationChannel(channel);
                if(actual==null || actual.getImportance()==NotificationManager.IMPORTANCE_NONE) {DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.PERMISSION_BLOCKED);return Result.success();}
                Intent action=new Intent(context,ReminderActionActivity.class).setAction("ack").putExtra("delivery_id",packet.getString("id"));
                PendingIntent open=PendingIntent.getActivity(context,packet.getString("id").hashCode(),action,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
                Intent snoozeIntent=new Intent(context,ReminderActionActivity.class).setAction("snooze").putExtra("delivery_id",packet.getString("id"));
                PendingIntent snooze=PendingIntent.getActivity(context,("snooze:"+packet.getString("id")).hashCode(),snoozeIntent,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
                manager.notify(packet.getString("id"),0,new NotificationCompat.Builder(context,channel)
                    .setSmallIcon(android.R.drawable.ic_popup_reminder).setContentTitle("Ennoic task reminder")
                    .setContentText(validated.optBoolean("warning")?"Your task still needs attention. A reminder call may follow. Tap to acknowledge.":"A task deadline is coming up. Tap to acknowledge.")
                    .setContentIntent(open).addAction(0,"Got it",open).addAction(0,"Snooze 15 min",snooze).setAutoCancel(true)
                    .setVisibility(NotificationCompat.VISIBILITY_PRIVATE).build());
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.NOTIFICATION_POSTED);
                // Receipt confirms posting only, never that the person read it.
                stage=DeliveryDiagnosticPolicy.Event.REPORTING_POSTED;started=android.os.SystemClock.elapsedRealtime();
                CallApi.post(state,"/api/reminders/native/deliveries/"+packet.getString("id")+"/posted",new JSONObject(),true);
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.RECEIPT_CONFIRMED,android.os.SystemClock.elapsedRealtime()-started,null);
            }
        } catch(Exception error) {DeliveryTrace.record(context,stage,android.os.SystemClock.elapsedRealtime()-started,error);}
        // No Result.retry(): uncertain effects must not be replayed.
        return Result.success();
    }
}
