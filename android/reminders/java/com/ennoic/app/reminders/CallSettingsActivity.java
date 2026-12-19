package com.ennoic.app.reminders;

import android.Manifest;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.widget.*;
import com.google.firebase.FirebaseApp;
import com.google.firebase.messaging.FirebaseMessaging;
import org.json.JSONObject;

/** One-app onboarding. Browser owns sign-in; no cookies or account passwords enter native code. */
public final class CallSettingsActivity extends Activity {
    private TextView status;
    private CheckBox calls;
    private CallStore store;
    private volatile boolean inFlight;
    private void show(String text){runOnUiThread(()->status.setText(text));}
    private void button(LinearLayout layout,String text,Runnable action){Button b=new Button(this);b.setText(text);b.setOnClickListener(v->action.run());layout.addView(b);}
    @Override protected void onCreate(Bundle saved){
        super.onCreate(saved);getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        store=new CallStore(this);
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);layout.setPadding(32,48,32,32);layout.setBackgroundColor(0xff171411);
        TextView title=new TextView(this);title.setText("Ennoic reminders");title.setTextSize(28);title.setTextColor(0xffffa05a);layout.addView(title);
        status=new TextView(this);status.setTextColor(0xfff5ede7);status.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);layout.addView(status);
        ScrollView scroll=new ScrollView(this);scroll.addView(layout);setContentView(scroll);
        if(!com.ennoic.app.BuildConfig.REMINDER_INTEGRATION_ENABLED){show("Reminders are not available in this build yet.");return;}
        if(Build.VERSION.SDK_INT<26){show("Ennoic reminder calls need Android 8 or newer.");return;}
        calls=new CheckBox(this);calls.setText("Allow incoming Ennoic reminder calls on this device");calls.setTextColor(0xfff5ede7);calls.setChecked(store.read().optBoolean("native_calls",false));layout.addView(calls);
        TextView help=new TextView(this);help.setText("Notifications come first. Calls also require your explicit account consent in Ennoic Settings. Android controls whether calls can appear over the lock screen.");help.setTextColor(0xffd5c6bb);layout.addView(help);
        button(layout,"Connect with my Ennoic account",this::connect);
        button(layout,"Done",()->{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(com.ennoic.app.BuildConfig.REMINDER_ORIGIN+"/settings#reminders")));finish();});
        button(layout,"Android notification permission",()->startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(android.provider.Settings.EXTRA_APP_PACKAGE,getPackageName())));
        if(Build.VERSION.SDK_INT>=34&&!getSystemService(NotificationManager.class).canUseFullScreenIntent())button(layout,"Optional lock-screen call display",()->new android.app.AlertDialog.Builder(this).setMessage("Android controls full-screen access. Answer and Decline remain available in the call notification if access is unavailable.").setNegativeButton("Cancel",null).setPositiveButton("Open Android settings",(d,w)->startActivity(new Intent(android.provider.Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT,Uri.parse("package:"+getPackageName())))).show());
        button(layout,"Disconnect reminders",this::disable);
        calls.setOnCheckedChangeListener((view,checked)->{
            JSONObject state=store.read();if(!CallStore.enabled(state))return;
            try{if(checked)CallConnectionService.register(this);state.put("native_calls",checked);store.write(state);if(!checked)CallConnectionService.disable(this);sync();}catch(Exception e){show("Calls are unavailable on this device. Task notifications remain available.");}
        });
        if(CallStore.enabled(store.read())){show("Connected. Your Ennoic preferences control reminders.");sync();}
        else if(!store.read().optString("flow").isEmpty())claim();
        else show("Connect to your signed-in Ennoic account to receive task reminders.");
    }
    @Override protected void onNewIntent(Intent intent){super.onNewIntent(intent);setIntent(intent);Uri uri=intent.getData();if(uri!=null&&"ennoic".equals(uri.getScheme())&&"reminders".equals(uri.getHost())&&"/finish".equals(uri.getPath())&&store.read().optString("flow").equals(uri.getQueryParameter("flow")))claim();}
    private boolean permission(){
        if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},70);return false;}
        return getSystemService(NotificationManager.class).areNotificationsEnabled();
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){super.onRequestPermissionsResult(code,permissions,results);if(code==70&&results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED)connect();else show("Notification permission is needed. You can enable it in Android app settings.");}
    private String random(){byte[] bytes=new byte[32];new java.security.SecureRandom().nextBytes(bytes);return android.util.Base64.encodeToString(bytes,android.util.Base64.NO_WRAP|android.util.Base64.URL_SAFE|android.util.Base64.NO_PADDING);}
    private void connect(){
        if(inFlight)return;
        if(CallStore.enabled(store.read())){show("Already connected. Your settings control when Ennoic may call.");return;}
        if(!permission()){show("Allow Android notifications to continue.");return;}
        if(calls.isChecked()){try{CallConnectionService.register(this);}catch(Exception unavailable){calls.setChecked(false);show("Calls are unavailable on this device. You can still connect task notifications.");}}
        final boolean nativeCalls=calls.isChecked();
        try{FirebaseApp.initializeApp(this);FirebaseMessaging.getInstance().setAutoInitEnabled(true);}catch(Exception e){show("Device setup unavailable. Please try again later.");return;}
        inFlight=true;show("Connecting securely to Ennoic?");final long generation=CallStore.generation();
        FirebaseMessaging.getInstance().getToken().addOnFailureListener(e->{inFlight=false;show("Notification connection unavailable. Please try again.");}).addOnSuccessListener(token->CallApi.SETUP.execute(()->{
            try{
                JSONObject state=new JSONObject().put("origin",com.ennoic.app.BuildConfig.REMINDER_ORIGIN).put("claim_secret",random()).put("device_token",random()).put("native_calls",nativeCalls);
                JSONObject response=CallApi.post(state,"/api/reminders/native/enroll/start",new JSONObject().put("fcm_token",token).put("device_token",state.getString("device_token")).put("claim_secret",state.getString("claim_secret")).put("zone",java.util.TimeZone.getDefault().getID()).put("capabilities",capabilities(this).put("calls",nativeCalls)),false);
                state.put("flow",response.getString("flow")).put("expires",response.getLong("expires"));store.writeIfCurrent(state,generation);
                runOnUiThread(()->{show("Continue with your signed-in Ennoic account.");startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(com.ennoic.app.BuildConfig.REMINDER_ORIGIN+"/api/reminders/connect?flow="+Uri.encode(response.optString("flow")))));});
            }catch(Exception e){show("Could not connect. No calls were enabled.");}finally{inFlight=false;}
        }));
    }
    private void claim(){
        if(inFlight)return;JSONObject state=store.read();if(state.optLong("expires")<=System.currentTimeMillis()/1000){store.clear();show("Connection expired. Tap Connect to try again.");return;}
        inFlight=true;long generation=CallStore.generation();show("Finishing your secure connection?");
        CallApi.SETUP.execute(()->{try{JSONObject result=CallApi.post(state,"/api/reminders/native/enroll/claim",new JSONObject().put("flow",state.getString("flow")).put("claim_secret",state.getString("claim_secret")).put("device_token",state.getString("device_token")),false);
            if("awaiting_signin".equals(result.optString("state"))){show("Finish connecting in your Ennoic account, then return here.");return;}
            result.put("device_token",state.getString("device_token")).put("native_calls",state.optBoolean("native_calls"));store.writeIfCurrent(result,generation);show("Connected. Call consent is controlled in Ennoic Settings.");sync();
        }catch(Exception e){show("Could not finish connecting. Please try Connect again.");}finally{inFlight=false;}});
    }
    private void sync(){
        try{FirebaseMessaging.getInstance().getToken().addOnSuccessListener(token->CallApi.SETUP.execute(()->{long generation=CallStore.generation();try{CallApi.post(store.read(),"/api/reminders/native/device/sync",new JSONObject().put("fcm_token",token).put("capabilities",capabilities(this)).put("zone",java.util.TimeZone.getDefault().getID()),true);}catch(CallApi.HttpFailure e){if(e.status==401&&store.clearIfCurrent(generation)!=null){CallConnectionService.disable(this);show("Signed out or disconnected. Connect your account again.");}}catch(Exception e){show("Could not refresh the connection. Reminders will wait for authorization.");}}));}catch(Exception e){show("Notification service unavailable.");}
    }
    private void disable(){JSONObject previous=store.clearIfCurrent(CallStore.generation());CallConnectionService.disable(this);PreparedAudio.clear();if(previous!=null&&CallStore.enabled(previous))CallApi.SETUP.execute(()->{try{CallApi.post(previous,"/api/reminders/native/device/revoke",new JSONObject(),true);}catch(Exception ignored){}});try{FirebaseMessaging.getInstance().setAutoInitEnabled(false);}catch(Exception ignored){}show("Disconnected. This device cannot receive reminder calls.");}
    static JSONObject capabilities(Context context) throws Exception {
        NotificationManager manager=context.getSystemService(NotificationManager.class);
        boolean notifications=manager.areNotificationsEnabled()&&(Build.VERSION.SDK_INT<33||context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED);
        android.app.NotificationChannel normal=Build.VERSION.SDK_INT>=26?manager.getNotificationChannel("ennoic_task_reminders_v1"):null;
        if(Build.VERSION.SDK_INT>=26&&normal!=null&&normal.getImportance()==NotificationManager.IMPORTANCE_NONE)notifications=false;
        PackageManager packages=context.getPackageManager();
        boolean telecom=CallPolicy.supportsTelecom(Build.VERSION.SDK_INT,packages.hasSystemFeature("android.software.connectionservice"),packages.hasSystemFeature("android.software.telecom"));
        return new JSONObject().put("protocol",2).put("notifications",notifications).put("telecom",telecom).put("calls",new CallStore(context).read().optBoolean("native_calls",false)).put("full_screen",Build.VERSION.SDK_INT<34||manager.canUseFullScreenIntent());
    }
}
