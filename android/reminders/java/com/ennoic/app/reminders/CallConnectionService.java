package com.ennoic.app.reminders;

import android.Manifest;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.telecom.Connection;
import android.telecom.ConnectionRequest;
import android.telecom.ConnectionService;
import android.telecom.DisconnectCause;
import android.telecom.PhoneAccount;
import android.telecom.PhoneAccountHandle;
import android.telecom.TelecomManager;
import android.net.Uri;
import org.json.JSONObject;

/** Framework self-managed Telecom calling. No default-dialer role or call-log access. */
public final class CallConnectionService extends ConnectionService {
    static volatile ReminderConnection current;
    static PhoneAccountHandle handle(Context context) {
        return new PhoneAccountHandle(new ComponentName(context, CallConnectionService.class), "ennoic-reminder-calls-v1");
    }
    static void register(Context context) {
        if (Build.VERSION.SDK_INT < 26) throw new IllegalStateException("Call test requires Android 8+");
        PackageManager packages = context.getPackageManager();
        if (!CallPolicy.supportsTelecom(Build.VERSION.SDK_INT,
                packages.hasSystemFeature("android.software.connectionservice"),
                packages.hasSystemFeature("android.software.telecom")))
            throw new IllegalStateException("Telecom is unavailable on this device");
        context.getSystemService(TelecomManager.class).registerPhoneAccount(
            PhoneAccount.builder(handle(context), "Ennoic reminder calls")
                .setCapabilities(PhoneAccount.CAPABILITY_SELF_MANAGED).build());
    }
    static boolean ready(Context context) {
        if (Build.VERSION.SDK_INT < 26 || current != null) return false;
        if (Build.VERSION.SDK_INT >= 33 && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return false;
        android.app.NotificationManager manager = context.getSystemService(android.app.NotificationManager.class);
        if (!manager.areNotificationsEnabled()) return false;
        android.app.NotificationChannel channel = manager.getNotificationChannel(CallSessionService.CHANNEL);
        android.app.NotificationChannel display = manager.getNotificationChannel(CallSessionService.DISPLAY_CHANNEL);
        return (channel == null || channel.getImportance() >= android.app.NotificationManager.IMPORTANCE_HIGH)
            && (display == null || display.getImportance() >= android.app.NotificationManager.IMPORTANCE_HIGH);
    }
    static void disable(Context context) {
        ReminderConnection call = current;
        if (call != null) new android.os.Handler(android.os.Looper.getMainLooper()).post(() -> call.finish(DisconnectCause.LOCAL));
        context.stopService(new Intent(context, CallSessionService.class));
        context.getSystemService(android.app.NotificationManager.class).cancel(CallSessionService.NOTIFICATION);
    }
    @Override public Connection onCreateIncomingConnection(PhoneAccountHandle account, ConnectionRequest request) {
        if (Build.VERSION.SDK_INT < 26) return Connection.createFailedConnection(new DisconnectCause(DisconnectCause.ERROR));
        long lease=0;
        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.CONNECTION_CREATING);
        try {
            JSONObject invitation = new JSONObject(request.getExtras().getString("invitation", ""));
            lease=invitation.optLong("lease_until");
            JSONObject state = new CallStore(this).read();
            if (!handle(this).equals(account) || current != null || !CallStore.callsEnabled(state) || CallStore.quiet(state)
                || !state.getString("device_id").equals(invitation.getString("device_id"))
                || !CallPolicy.leaseValid(invitation.optLong("lease_until"), System.currentTimeMillis()/1000)
                || !CallPolicy.validWindow(invitation.getLong("iat"), invitation.getLong("exp"), System.currentTimeMillis()/1000))
                throw new SecurityException();
            ReminderConnection connection = new ReminderConnection(this, invitation);
            current = connection;
            connection.setConnectionProperties(Connection.PROPERTY_SELF_MANAGED);
            connection.setAudioModeIsVoip(true);
            connection.setCallerDisplayName("Ennoic reminder", TelecomManager.PRESENTATION_ALLOWED);
            connection.setAddress(Uri.parse("ennoic:reminder"), TelecomManager.PRESENTATION_ALLOWED);
            connection.setInitializing(); connection.setRinging();
            DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.CONNECTION_CREATED,0,null,lease);
            return connection;
        } catch (Exception error) {
            DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.CONNECTION_REJECTED,0,error,lease);
            current = null;
            return Connection.createFailedConnection(new DisconnectCause(DisconnectCause.ERROR));
        }
    }
    @Override public void onCreateIncomingConnectionFailed(PhoneAccountHandle account, ConnectionRequest request) {
        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.TELECOM_REJECTED);
        disable(this);
    }
    static final class ReminderConnection extends Connection {
        final Context context;
        final JSONObject invite;
        final android.os.Handler timer = new android.os.Handler(android.os.Looper.getMainLooper());
        boolean answering, finished, ringSilenced;
        volatile long leaseUntil;
        ReminderConnection(Context context, JSONObject invite) {
            this.context = context.getApplicationContext(); this.invite = invite; this.leaseUntil = invite.optLong("lease_until");
            timer.postDelayed(() -> {
                if (!finished && getState() != STATE_ACTIVE) {
                    DeliveryTrace.record(this.context,DeliveryDiagnosticPolicy.Event.CALL_EXPIRED,0,null,leaseUntil);
                    CallSessionService.report(context, invite.optString("id"), "missed"); finish(DisconnectCause.MISSED);
                }
            }, Math.max(0, invite.optLong("exp") * 1000 - System.currentTimeMillis()));
        }
        @Override public void onShowIncomingCallUi() {
            // Wait for Telecom to authorize our own incoming-call UI. During
            // conflicting calls Android may instead show its own UI.
            if (Build.VERSION.SDK_INT < 26) { finish(DisconnectCause.ERROR); return; }
            DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.CALL_UI_REQUESTED,0,null,leaseUntil);
            try {
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.FOREGROUND_REQUESTED,0,null,leaseUntil);
                context.startForegroundService(new Intent(context, CallSessionService.class));
            } catch (Exception denied) {
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.FOREGROUND_FAILED,0,denied,leaseUntil);
                finish(DisconnectCause.ERROR);
            }
        }
        @Override public void onAnswer() { answerOnce(); }
        @Override public void onAnswer(int videoState) { answerOnce(); }
        void answerOnce() {
            if (answering || finished) return;
            if(!CallStore.callsEnabled(new CallStore(context).read())){finish(DisconnectCause.CANCELED);return;}
            if (Build.VERSION.SDK_INT < 26) { finish(DisconnectCause.ERROR); return; }
            answering = true;
            DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.ANSWER_REQUESTED,0,null,leaseUntil);
            CallSessionService.stopRinging(this);
            try { context.startForegroundService(new Intent(context, CallSessionService.class).setAction("answer")); }
            catch (Exception denied) {
                DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.FOREGROUND_FAILED,0,denied,leaseUntil);
                finish(DisconnectCause.ERROR);
            }
        }
        @Override public void onReject() {
            CallSessionService.report(context, invite.optString("id"), "decline"); finish(DisconnectCause.REJECTED);
        }
        @Override public void onDisconnect() {
            CallSessionService.report(context, invite.optString("id"), getState() == STATE_ACTIVE ? "ended" : "decline");
            finish(DisconnectCause.LOCAL);
        }
        @Override public void onAbort() { finish(DisconnectCause.CANCELED); }
        @Override public void onSilence() { silenceRinging(); }
        void silenceRinging() {
            DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.CALL_SILENCED,0,null,leaseUntil);
            ringSilenced = true; CallSessionService.silenceIncoming(this);
        }
        void finish(int reason) {
            if (finished) return;
            DeliveryTrace.record(context,DeliveryDiagnosticPolicy.Event.CALL_FINISHED,0,null,leaseUntil);
            finished = true; leaseUntil=0; CallSessionService.stopRinging(this);
            timer.removeCallbacksAndMessages(null); setDisconnected(new DisconnectCause(reason)); destroy();
            if (current == this) current = null;
            context.stopService(new Intent(context, CallSessionService.class));
        }
    }
}
