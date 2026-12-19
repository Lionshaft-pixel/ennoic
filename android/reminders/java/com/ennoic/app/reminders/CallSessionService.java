package com.ennoic.app.reminders;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Person;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioAttributes;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.provider.Settings;
import android.telecom.DisconnectCause;
import androidx.core.app.NotificationCompat;
import androidx.core.app.Person.Builder;
import com.ennoic.app.R;
import org.json.JSONObject;

public final class CallSessionService extends Service {
    static final String CHANNEL = "ennoic_reminder_incoming_calls_v1";
    static final String ACTIVE_CHANNEL = "ennoic_reminder_active_calls_v1";
    static final String DISPLAY_CHANNEL = "ennoic_reminder_incoming_display_v1";
    static final int NOTIFICATION = 4301;
    static final CallNetworkQueues NETWORK = new CallNetworkQueues();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private MediaPlayer audio;
    private boolean renewalPending;
    private long nextRenew;
    private final Runnable leaseGuard = new Runnable() {
        @Override public void run() {
            CallConnectionService.ReminderConnection call = sessionCall;
            if (call == null || call.finished || CallConnectionService.current != call) return;
            long now = System.currentTimeMillis()/1000;
            if (!CallStore.callsEnabled(new CallStore(CallSessionService.this).read())) {
                DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LOCAL_CALLS_DISABLED,0,null,call.leaseUntil);
                call.finish(DisconnectCause.CANCELED); return;
            }
            if (!CallPolicy.leaseValid(call.leaseUntil,now)) {
                DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_EXPIRED,0,null,call.leaseUntil);
                call.finish(DisconnectCause.CANCELED); return;
            }
            if (!renewalPending && now >= nextRenew) {
                renewalPending = true; nextRenew = now + 2;
                JSONObject state = new CallStore(CallSessionService.this).read();
                long queuedAt=android.os.SystemClock.elapsedRealtime();
                DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_RENEW_QUEUED,0,null,call.leaseUntil);
                NETWORK.renewals.execute(() -> {
                    long lease = 0;
                    CallLeasePolicy.Outcome outcome=CallLeasePolicy.Outcome.REJECTED;
                    long started=android.os.SystemClock.elapsedRealtime();
                    DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_RENEWING,started-queuedAt,null,call.leaseUntil);
                    try {
                        JSONObject response=CallApi.post(state, "/api/reminders/native/invitations/" + call.invite.optString("id") + "/renew", new JSONObject(), true);
                        lease=response.optLong("lease_until");
                        if("ringing".equals(response.optString("state"))||"answered".equals(response.optString("state")))outcome=CallLeasePolicy.Outcome.AUTHORIZED;
                        DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_RENEWED,android.os.SystemClock.elapsedRealtime()-started,null,lease);
                    } catch (Exception error) {
                        outcome=CallLeasePolicy.failure(error);
                        DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_RENEW_FAILED,android.os.SystemClock.elapsedRealtime()-started,error,call.leaseUntil);
                    }
                    final long until = lease;
                    final CallLeasePolicy.Outcome result=outcome;
                    handler.post(() -> {
                        renewalPending = false;
                        if (sessionCall != call || call.finished) {
                            DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_RESPONSE_IGNORED,0,null,until);return;
                        }
                        JSONObject current=new CallStore(CallSessionService.this).read();
                        if(!CallStore.callsEnabled(current)||!state.optString("device_id").equals(current.optString("device_id"))
                                ||!state.optString("generation").equals(current.optString("generation"))) {
                            DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LOCAL_CALLS_DISABLED,0,null,call.leaseUntil);
                            call.finish(DisconnectCause.CANCELED);return;
                        }
                        long next=CallLeasePolicy.renewal(call.leaseUntil,until,System.currentTimeMillis()/1000,result);
                        if(next==0) {
                            DeliveryTrace.record(CallSessionService.this,result==CallLeasePolicy.Outcome.REJECTED?DeliveryDiagnosticPolicy.Event.LEASE_REJECTED:DeliveryDiagnosticPolicy.Event.LEASE_RESPONSE_EXPIRED,0,null,call.leaseUntil);
                            call.finish(DisconnectCause.CANCELED);
                        } else {
                            call.leaseUntil=next;
                            if(result==CallLeasePolicy.Outcome.NETWORK_FAILURE)DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.LEASE_STILL_VALID,0,null,next);
                        }
                    });
                });
            }
            handler.postDelayed(this, 200);
        }
    };
    private boolean active;
    private static volatile CallSessionService running;
    private CallConnectionService.ReminderConnection sessionCall;
    private CallRinger ringer = new CallRinger();
    private final Runnable ringingCheck = new Runnable() {
        @Override public void run() {
            CallConnectionService.ReminderConnection call = sessionCall;
            if (call == null || CallConnectionService.current != call || call.finished || call.answering || active) {
                ringer.stop(); return;
            }
            ringer.keepRinging(() -> ringtonePlayer(), () -> mayRing(call));
            handler.postDelayed(this, 250);
        }
    };
    private final Runnable timeout = () -> {
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        if (call != null && !active) {
            DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.CALL_EXPIRED,0,null,call.leaseUntil);
            report(this, call.invite.optString("id"), "missed"); call.finish(DisconnectCause.MISSED);
        }
    };
    @Override public IBinder onBind(Intent intent) { return null; }
    @Override public void onCreate() { super.onCreate(); running = this; }
    static void stopRinging(CallConnectionService.ReminderConnection expected) {
        CallSessionService service = running;
        if (service != null) service.handler.post(() -> {
            if (service.sessionCall == expected) service.ringer.stop();
        });
    }
    static void silenceIncoming(CallConnectionService.ReminderConnection expected) {
        CallSessionService service = running;
        if (service != null) service.handler.post(() -> {
            if (service.sessionCall != expected) return;
            service.ringer.stop();
            if (!expected.finished && !expected.answering && !service.active)
                service.getSystemService(NotificationManager.class).notify(NOTIFICATION, service.notification(false));
        });
    }
    static void channels(android.content.Context context) {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationChannel incoming = new NotificationChannel(CHANNEL, "Ennoic reminder calls", NotificationManager.IMPORTANCE_HIGH);
        incoming.setDescription("Opt-in prerecorded calls for your Ennoic task reminders");
        incoming.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        incoming.setSound(Settings.System.DEFAULT_RINGTONE_URI, new AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(incoming);
        // Retain the existing incoming channel and its user-controlled settings.
        // Answered calls must never start another ringtone when reposted.
        NotificationChannel ongoing = new NotificationChannel(ACTIVE_CHANNEL,
            "Ennoic private call in progress", NotificationManager.IMPORTANCE_LOW);
        ongoing.setDescription("Status while answering or playing a prerecorded reminder");
        ongoing.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        ongoing.setSound(null, null); ongoing.enableVibration(false);
        manager.createNotificationChannel(ongoing);
        // Presentation has no sound; the service owns looping audio so opening
        // the call screen/Home does not accidentally silence a pending call.
        // Keep the original channel as the user's ringtone/mute preference.
        NotificationChannel display = new NotificationChannel(DISPLAY_CHANNEL,
            "Ennoic incoming call display", NotificationManager.IMPORTANCE_HIGH);
        display.setDescription("Incoming call screen; ringtone settings use Ennoic reminder calls");
        display.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        display.setSound(null, null); display.enableVibration(false);
        manager.createNotificationChannel(display);
    }
    private PendingIntent action(String action) {
        Intent intent = new Intent(this, CallActivity.class).setAction(action);
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        intent.putExtra("id", call == null ? "" : call.invite.optString("id"));
        return PendingIntent.getActivity(this, action.hashCode(), intent,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }
    private Notification notification(boolean ongoing) {
        androidx.core.app.Person person = new Builder().setName("Ennoic reminder").setImportant(true).build();
        CallConnectionService.ReminderConnection call = sessionCall;
        boolean silenced = call != null && call.ringSilenced;
        NotificationCompat.Builder builder = new NotificationCompat.Builder(this, ongoing ? ACTIVE_CHANNEL : DISPLAY_CHANNEL)
            .setSmallIcon(android.R.drawable.sym_call_incoming).setContentTitle("Ennoic reminder")
            .setContentText(ongoing ? "Playing prerecorded reminder" : "Incoming reminder call")
            .setCategory(NotificationCompat.CATEGORY_CALL).setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPriority(ongoing ? NotificationCompat.PRIORITY_LOW : NotificationCompat.PRIORITY_MAX)
            .setOngoing(true).setOnlyAlertOnce(ongoing || silenced).setSilent(ongoing)
            .setContentIntent(action("show"));
        builder.setStyle(ongoing
            ? NotificationCompat.CallStyle.forOngoingCall(person, action("hangup"))
            : NotificationCompat.CallStyle.forIncomingCall(person, action("decline"), action("answer")));
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (!ongoing && !silenced) {
            boolean permitted=Build.VERSION.SDK_INT < 34 || manager.canUseFullScreenIntent();
            DeliveryTrace.record(this,permitted?DeliveryDiagnosticPolicy.Event.FULL_SCREEN_REQUESTED:DeliveryDiagnosticPolicy.Event.NOTIFICATION_FALLBACK,0,null,call==null?0:call.leaseUntil);
            if(permitted)builder.setFullScreenIntent(action("show"), true);
        }
        Notification notification = builder.build();
        if (!ongoing && !silenced) notification.flags |= Notification.FLAG_INSISTENT;
        return notification;
    }
    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (Build.VERSION.SDK_INT < 26) { stopSelf(); return START_NOT_STICKY; }
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        if (call == null || !CallStore.callsEnabled(new CallStore(this).read())) {
            DeliveryTrace.record(this,call==null?DeliveryDiagnosticPolicy.Event.NO_CURRENT_CALL:DeliveryDiagnosticPolicy.Event.LOCAL_CALLS_DISABLED);
            stopSelf(); return START_NOT_STICKY;
        }
        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.SESSION_STARTED,0,null,call.leaseUntil);
        if (sessionCall != call) {
            ringer.stop(); ringer = new CallRinger();
            sessionCall = call; active = false; nextRenew = 0; renewalPending = false;
            handler.removeCallbacks(leaseGuard); handler.post(leaseGuard);
        }
        channels(this);
        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.CALL_CHANNELS_READY,0,null,call.leaseUntil);
        boolean answering = intent != null && "answer".equals(intent.getAction());
        // A delayed incoming-UI callback must not restore the audible incoming
        // notification while server-side Answer authorization is in flight.
        boolean ongoing = active || call.answering || answering;
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIFICATION, notification(ongoing), ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL);
            else startForeground(NOTIFICATION, notification(ongoing));
            DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.CALL_NOTIFICATION_POSTED,0,null,call.leaseUntil);
        } catch (Exception denied) {
            DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.FOREGROUND_FAILED,0,denied,call.leaseUntil);
            call.finish(DisconnectCause.ERROR); return START_NOT_STICKY;
        }
        if (answering) answer(call);
        else if (!ongoing) {
            handler.removeCallbacks(ringingCheck); ringingCheck.run();
            handler.removeCallbacks(timeout);
            long remaining = call.invite.optLong("exp") * 1000 - System.currentTimeMillis();
            handler.postDelayed(timeout, Math.max(0, Math.min(30000, remaining)));
        } else { handler.removeCallbacks(ringingCheck); ringer.stop(); }
        return START_NOT_STICKY;
    }
    private void answer(CallConnectionService.ReminderConnection call) {
        if (active) return;
        handler.removeCallbacks(ringingCheck); ringer.stop();
        handler.removeCallbacks(timeout);
        // Stop ringing immediately. Play only after server authorization, so a
        // logout, expired invitation or revoked account cannot release audio.
        getSystemService(NotificationManager.class).cancel(NOTIFICATION);
        startForeground(NOTIFICATION, notification(true));
        JSONObject credentials = new CallStore(this).read();
        NETWORK.answers.execute(() -> {
            boolean allowed = false;
            long answerLease=0;
            long started=android.os.SystemClock.elapsedRealtime();
            try {
                JSONObject response = CallApi.post(credentials,
                    "/api/reminders/native/invitations/" + call.invite.getString("id") + "/answer", new JSONObject(), true);
                answerLease=response.optLong("lease_until");
                allowed = "answered".equals(response.optString("state")) && CallPolicy.leaseValid(answerLease, System.currentTimeMillis()/1000);
            } catch (Exception error) {
                DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.ANSWER_FAILED,android.os.SystemClock.elapsedRealtime()-started,error,call.leaseUntil);
            }
            final boolean accepted = allowed;
            final long until=answerLease;
            handler.post(() -> {
                if (CallConnectionService.current != call || call.finished) return;
                JSONObject state = new CallStore(this).read();
                long now=System.currentTimeMillis()/1000;
                long next=CallLeasePolicy.answer(call.leaseUntil,until,now,accepted);
                if (next==0 || !CallStore.callsEnabled(state) || CallStore.quiet(state)
                        || !credentials.optString("device_id").equals(state.optString("device_id"))
                        || !credentials.optString("generation").equals(state.optString("generation"))) {
                    DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.ANSWER_FAILED,0,null,call.leaseUntil);
                    call.finish(DisconnectCause.ERROR); return;
                }
                call.leaseUntil=next;
                DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.ANSWER_AUTHORIZED,0,null,next);
                try {
                    ringer.stop(); // No ringtone may survive into reminder playback.
                    active = true; call.setActive();
                    byte[] generated=PreparedAudio.take(call.invite.optString("id"),System.currentTimeMillis()/1000);
                    audio = new MediaPlayer();
                    audio.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
                    if(generated!=null&&generated.length>44){
                        java.io.File file=java.io.File.createTempFile("ennoic-voice-",".wav",getCacheDir());
                        try {try(java.io.FileOutputStream out=new java.io.FileOutputStream(file)){out.write(generated);}
                            try(java.io.FileInputStream in=new java.io.FileInputStream(file)){audio.setDataSource(in.getFD());}
                        }finally{file.delete();}
                    }else{
                        android.content.res.AssetFileDescriptor recording=getResources().openRawResourceFd(R.raw.ennoic_reminder);
                        audio.setDataSource(recording.getFileDescriptor(),recording.getStartOffset(),recording.getLength());recording.close();
                    }
                    audio.setOnCompletionListener(player -> {
                        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.PLAYBACK_FINISHED,0,null,call.leaseUntil);
                        report(this, call.invite.optString("id"), "ended"); call.finish(DisconnectCause.LOCAL);
                    });
                    audio.setOnErrorListener((player, what, extra) -> {
                        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.PLAYBACK_FAILED,0,null,call.leaseUntil);
                        call.finish(DisconnectCause.ERROR); return true;
                    });
                    audio.prepare();
                    if(!CallPolicy.leaseValid(call.leaseUntil,System.currentTimeMillis()/1000)) {
                        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.LEASE_EXPIRED,0,null,call.leaseUntil);
                        call.finish(DisconnectCause.CANCELED);return;
                    }
                    audio.start();
                    DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.PLAYBACK_STARTED,0,null,call.leaseUntil);
                    // Safety limit even if the local media callbacks fail.
                    handler.postDelayed(() -> { if (CallConnectionService.current == call) call.finish(DisconnectCause.LOCAL); }, 45000);
                } catch (Exception error) {
                    DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.PLAYBACK_FAILED,0,error,call.leaseUntil);
                    call.finish(DisconnectCause.ERROR);
                }
            });
        });
    }
    private boolean mayRing(CallConnectionService.ReminderConnection call) {
        if (Build.VERSION.SDK_INT < 26) return false;
        try {
            if (CallConnectionService.current != call || call.finished || call.answering || call.ringSilenced || active
                || call.getState() != android.telecom.Connection.STATE_RINGING
                || !CallPolicy.leaseValid(call.leaseUntil,System.currentTimeMillis()/1000)
                || call.invite.optLong("exp") <= System.currentTimeMillis() / 1000) return false;
            JSONObject state = new CallStore(this).read();
            if (!CallStore.callsEnabled(state) || CallStore.quiet(state)) return false;
            NotificationManager manager = getSystemService(NotificationManager.class);
            AudioManager volume = getSystemService(AudioManager.class);
            if (!manager.areNotificationsEnabled() || manager.getCurrentInterruptionFilter() != NotificationManager.INTERRUPTION_FILTER_ALL
                || volume.getRingerMode() != AudioManager.RINGER_MODE_NORMAL || volume.getStreamVolume(AudioManager.STREAM_RING) == 0) return false;
            NotificationChannel preferences = manager.getNotificationChannel(CHANNEL);
            NotificationChannel display = manager.getNotificationChannel(DISPLAY_CHANNEL);
            return preferences != null && preferences.getImportance() >= NotificationManager.IMPORTANCE_HIGH && preferences.getSound() != null
                && display != null && display.getImportance() >= NotificationManager.IMPORTANCE_HIGH && display.getSound() == null;
            // If the user makes the display channel audible, Android owns its
            // sound instead. Never add a second ringtone over that selection.
        } catch (Exception ignored) { return false; }
    }
    private CallRinger.Player ringtonePlayer() {
        if (Build.VERSION.SDK_INT < 26) throw new IllegalStateException("Native calls require Android 8+");
        android.net.Uri sound = getSystemService(NotificationManager.class).getNotificationChannel(CHANNEL).getSound();
        return new CallRinger.Player() {
            private MediaPlayer player;
            @Override public void prepare(Runnable ready, Runnable failed) throws Exception {
                try {
                player = new MediaPlayer();
                player.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
                player.setDataSource(CallSessionService.this, sound); player.setLooping(true);
                player.setOnPreparedListener(ignored -> {
                    DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.RINGTONE_READY);
                    ready.run();
                });
                player.setOnErrorListener((ignored, what, extra) -> {
                    DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.RINGTONE_FAILED);
                    failed.run(); return true;
                });
                player.prepareAsync();
                }catch(Exception error){
                    DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.RINGTONE_FAILED,0,error);
                    throw error;
                }
            }
            @Override public void start() {
                try {
                    player.start();
                    DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.RINGTONE_STARTED);
                }catch(RuntimeException error){
                    DeliveryTrace.record(CallSessionService.this,DeliveryDiagnosticPolicy.Event.RINGTONE_FAILED,0,error);
                    throw error;
                }
            }
            @Override public void release() { if (player != null) { player.release(); player = null; } }
        };
    }
    static void report(android.content.Context context, String id, String action) {
        JSONObject state = new CallStore(context).read();
        if (!CallStore.enabled(state)) return;
        if(Build.VERSION.SDK_INT>=26 && "missed".equals(action) && new CallStore(context).claim("missed:"+id,System.currentTimeMillis()/1000+86400)) {
            NotificationManager manager=context.getSystemService(NotificationManager.class);
            if(manager.areNotificationsEnabled()) {
                manager.createNotificationChannel(new NotificationChannel("ennoic_missed_calls_v1","Missed reminder calls",NotificationManager.IMPORTANCE_DEFAULT));
                Intent open=new Intent(context,com.ennoic.app.LauncherActivity.class);
                PendingIntent tap=PendingIntent.getActivity(context,id.hashCode(),open,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
                manager.notify("missed:"+id,0,new NotificationCompat.Builder(context,"ennoic_missed_calls_v1").setSmallIcon(android.R.drawable.sym_call_missed).setContentTitle("Missed Ennoic reminder call").setContentText("Open Ennoic to review your reminders.").setContentIntent(tap).setAutoCancel(true).setVisibility(NotificationCompat.VISIBILITY_PRIVATE).build());
            }
        }
        NETWORK.reports.execute(() -> {
            try { CallApi.post(state, "/api/reminders/native/invitations/" + id + "/" + action, new JSONObject(), true); }
            catch (Exception ignored) { /* No automatic invitation retry. */ }
        });
    }
    @Override public void onDestroy() {
        DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.SESSION_DESTROYED,0,null,sessionCall==null?0:sessionCall.leaseUntil);
        if (running == this) running = null;
        handler.removeCallbacksAndMessages(null);
        ringer.stop();PreparedAudio.clear();
        if (audio != null) { audio.release(); audio = null; }
        stopForeground(STOP_FOREGROUND_REMOVE);
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        if (call != null && call == sessionCall) call.finish(DisconnectCause.ERROR);
        super.onDestroy();
    }
}
