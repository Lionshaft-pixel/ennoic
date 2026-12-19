package com.ennoic.app.calls;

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
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class CallSessionService extends Service {
    static final String CHANNEL = "ennoic_private_incoming_calls_v1";
    static final String ACTIVE_CHANNEL = "ennoic_private_active_calls_v1";
    static final String DISPLAY_CHANNEL = "ennoic_private_incoming_display_v1";
    static final int NOTIFICATION = 4201;
    static final ExecutorService NETWORK = Executors.newSingleThreadExecutor();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private MediaPlayer audio;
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
        NotificationChannel incoming = new NotificationChannel(CHANNEL, "Ennoic private test calls", NotificationManager.IMPORTANCE_HIGH);
        incoming.setDescription("Opt-in call invitations from the isolated Ennoic test backend");
        incoming.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        incoming.setSound(Settings.System.DEFAULT_RINGTONE_URI, new AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        manager.createNotificationChannel(incoming);
        // Retain the existing incoming channel and its user-controlled settings.
        // Answered calls must never start another ringtone when reposted.
        NotificationChannel ongoing = new NotificationChannel(ACTIVE_CHANNEL,
            "Ennoic private call in progress", NotificationManager.IMPORTANCE_LOW);
        ongoing.setDescription("Status while answering or playing a private test reminder");
        ongoing.setLockscreenVisibility(Notification.VISIBILITY_PRIVATE);
        ongoing.setSound(null, null); ongoing.enableVibration(false);
        manager.createNotificationChannel(ongoing);
        // Presentation has no sound; the service owns looping audio so opening
        // the call screen/Home does not accidentally silence a pending call.
        // Keep the original channel as the user's ringtone/mute preference.
        NotificationChannel display = new NotificationChannel(DISPLAY_CHANNEL,
            "Ennoic incoming call display", NotificationManager.IMPORTANCE_HIGH);
        display.setDescription("Incoming call screen; ringtone settings use Ennoic private test calls");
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
            .setContentText(ongoing ? "Playing private test reminder" : "Incoming private test call")
            .setCategory(NotificationCompat.CATEGORY_CALL).setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setPriority(ongoing ? NotificationCompat.PRIORITY_LOW : NotificationCompat.PRIORITY_MAX)
            .setOngoing(true).setOnlyAlertOnce(ongoing || silenced).setSilent(ongoing)
            .setContentIntent(action("show"));
        builder.setStyle(ongoing
            ? NotificationCompat.CallStyle.forOngoingCall(person, action("hangup"))
            : NotificationCompat.CallStyle.forIncomingCall(person, action("decline"), action("answer")));
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (!ongoing && !silenced && (Build.VERSION.SDK_INT < 34 || manager.canUseFullScreenIntent())) {
            builder.setFullScreenIntent(action("show"), true);
        }
        Notification notification = builder.build();
        if (!ongoing && !silenced) notification.flags |= Notification.FLAG_INSISTENT;
        return notification;
    }
    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (Build.VERSION.SDK_INT < 26) { stopSelf(); return START_NOT_STICKY; }
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        if (call == null || !CallStore.enabled(new CallStore(this).read())) { stopSelf(); return START_NOT_STICKY; }
        if (sessionCall != call) {
            ringer.stop(); ringer = new CallRinger();
            sessionCall = call; active = false;
        }
        channels(this);
        boolean answering = intent != null && "answer".equals(intent.getAction());
        // A delayed incoming-UI callback must not restore the audible incoming
        // notification while server-side Answer authorization is in flight.
        boolean ongoing = active || call.answering || answering;
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(NOTIFICATION, notification(ongoing), ServiceInfo.FOREGROUND_SERVICE_TYPE_PHONE_CALL);
            else startForeground(NOTIFICATION, notification(ongoing));
        } catch (Exception denied) { call.finish(DisconnectCause.ERROR); return START_NOT_STICKY; }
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
        NETWORK.execute(() -> {
            boolean allowed = false;
            try {
                JSONObject response = CallApi.post(credentials,
                    "/calls-test/invites/" + call.invite.getString("id") + "/answer", new JSONObject(), true);
                allowed = "answered".equals(response.optString("state"));
            } catch (Exception ignored) { }
            final boolean accepted = allowed;
            handler.post(() -> {
                if (CallConnectionService.current != call || call.finished) return;
                JSONObject state = new CallStore(this).read();
                if (!accepted || !CallStore.enabled(state) || CallStore.quiet(state)
                        || !credentials.optString("device_id").equals(state.optString("device_id"))) {
                    call.finish(DisconnectCause.ERROR); return;
                }
                try {
                    ringer.stop(); // No ringtone may survive into reminder playback.
                    active = true; call.setActive();
                    android.content.res.AssetFileDescriptor recording = getResources().openRawResourceFd(R.raw.ennoic_reminder);
                    audio = new MediaPlayer();
                    audio.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build());
                    audio.setDataSource(recording.getFileDescriptor(), recording.getStartOffset(), recording.getLength()); recording.close();
                    audio.setOnCompletionListener(player -> { report(this, call.invite.optString("id"), "ended"); call.finish(DisconnectCause.LOCAL); });
                    audio.setOnErrorListener((player, what, extra) -> { call.finish(DisconnectCause.ERROR); return true; });
                    audio.prepare(); audio.start();
                    // Safety limit even if the local media callbacks fail.
                    handler.postDelayed(() -> { if (CallConnectionService.current == call) call.finish(DisconnectCause.LOCAL); }, 45000);
                } catch (Exception ignored) { call.finish(DisconnectCause.ERROR); }
            });
        });
    }
    private boolean mayRing(CallConnectionService.ReminderConnection call) {
        if (Build.VERSION.SDK_INT < 26) return false;
        try {
            if (CallConnectionService.current != call || call.finished || call.answering || call.ringSilenced || active
                || call.getState() != android.telecom.Connection.STATE_RINGING
                || call.invite.optLong("exp") <= System.currentTimeMillis() / 1000) return false;
            JSONObject state = new CallStore(this).read();
            if (!CallStore.enabled(state) || CallStore.quiet(state)) return false;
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
                player = new MediaPlayer();
                player.setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_NOTIFICATION_RINGTONE)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build());
                player.setDataSource(CallSessionService.this, sound); player.setLooping(true);
                player.setOnPreparedListener(ignored -> ready.run());
                player.setOnErrorListener((ignored, what, extra) -> { failed.run(); return true; });
                player.prepareAsync();
            }
            @Override public void start() { player.start(); }
            @Override public void release() { if (player != null) { player.release(); player = null; } }
        };
    }
    static void report(android.content.Context context, String id, String action) {
        JSONObject state = new CallStore(context).read();
        if (!CallStore.enabled(state)) return;
        NETWORK.execute(() -> {
            try { CallApi.post(state, "/calls-test/invites/" + id + "/" + action, new JSONObject(), true); }
            catch (Exception ignored) { /* No automatic invitation retry. */ }
        });
    }
    @Override public void onDestroy() {
        if (running == this) running = null;
        handler.removeCallbacksAndMessages(null);
        ringer.stop();
        if (audio != null) { audio.release(); audio = null; }
        stopForeground(STOP_FOREGROUND_REMOVE);
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        if (call != null && call == sessionCall) call.finish(DisconnectCause.ERROR);
        super.onDestroy();
    }
}
