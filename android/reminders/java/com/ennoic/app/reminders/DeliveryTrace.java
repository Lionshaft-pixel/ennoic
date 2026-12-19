package com.ennoic.app.reminders;

import android.content.Context;
import org.json.JSONArray;

/** Bounded private status history. No packet, identifier, token or credential IO. */
final class DeliveryTrace {
    private DeliveryTrace() {}
    private static android.content.SharedPreferences preferences(Context context) {
        return context.getSharedPreferences("reminder_delivery_diagnostics_v1",Context.MODE_PRIVATE);
    }
    static void record(Context context,DeliveryDiagnosticPolicy.Event event) { record(context,event,0,null); }
    static synchronized void record(Context context,DeliveryDiagnosticPolicy.Event event,long elapsed,Exception error) {
        record(context,event,elapsed,error,0);
    }
    static synchronized void record(Context context,DeliveryDiagnosticPolicy.Event event,long elapsed,Exception error,long leaseUntil) {
        try {
            int status=error instanceof CallApi.HttpFailure?((CallApi.HttpFailure)error).status:0;
            String detail=leaseUntil>0
                ?DeliveryDiagnosticPolicy.leaseLine(event,elapsed,error,status,leaseUntil*1000-System.currentTimeMillis())
                :DeliveryDiagnosticPolicy.line(event,elapsed,error,status);
            String line=System.currentTimeMillis()/1000+" "+detail;
            JSONArray old=new JSONArray(preferences(context).getString("events","[]")),next=new JSONArray();
            for(int i=DeliveryDiagnosticPolicy.firstRetainedIndex(old.length());i<old.length();i++)next.put(old.getString(i));
            next.put(line);preferences(context).edit().putString("events",next.toString()).apply();
            if(error!=null)android.util.Log.w("EnnoicReminders",line);
        }catch(Exception ignored){ /* Diagnostics must never interrupt authorization. */ }
    }
    static synchronized String report(Context context) {
        StringBuilder result=new StringBuilder("Ennoic ").append(com.ennoic.app.BuildConfig.VERSION_NAME)
            .append("\nAndroid API ").append(android.os.Build.VERSION.SDK_INT)
            .append("\nPaired: ").append(CallStore.enabled(new CallStore(context).read()))
            .append("\nNotifications permitted: ").append(context.getSystemService(android.app.NotificationManager.class).areNotificationsEnabled());
        try {
            android.app.NotificationManager manager=context.getSystemService(android.app.NotificationManager.class);
            android.media.AudioManager audio=context.getSystemService(android.media.AudioManager.class);
            result.append("\nRinger mode: ").append(audio.getRingerMode())
                .append("\nRing volume audible: ").append(audio.getStreamVolume(android.media.AudioManager.STREAM_RING)>0)
                .append("\nInterruption filter: ").append(manager.getCurrentInterruptionFilter());
            if(android.os.Build.VERSION.SDK_INT>=26) {
                android.app.NotificationChannel display=manager.getNotificationChannel(CallSessionService.DISPLAY_CHANNEL);
                android.app.NotificationChannel sound=manager.getNotificationChannel(CallSessionService.CHANNEL);
                result.append("\nCall display importance: ").append(display==null?"not_created":Integer.toString(display.getImportance()))
                    .append("\nCall ringtone enabled: ").append(sound!=null&&sound.getSound()!=null);
            }
            if(android.os.Build.VERSION.SDK_INT>=34)result.append("\nFull-screen permitted: ").append(manager.canUseFullScreenIntent());
        }catch(Exception ignored){result.append("\nCall presentation state unavailable.");}
        try {
            JSONArray rows=new JSONArray(preferences(context).getString("events","[]"));
            if(rows.length()==0)result.append("\nNo delivery events recorded in this build yet.");
            for(int i=0;i<rows.length();i++)result.append('\n').append(rows.getString(i));
        }catch(Exception ignored){result.append("\nDiagnostic history unavailable.");}
        return result.toString();
    }
}
