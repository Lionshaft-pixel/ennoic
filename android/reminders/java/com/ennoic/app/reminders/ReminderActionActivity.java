package com.ennoic.app.reminders;

import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import org.json.JSONObject;

/** Explicit user action. Uses a device-scoped credential, never a browser cookie. */
public final class ReminderActionActivity extends Activity {
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout layout=new LinearLayout(this);layout.setOrientation(LinearLayout.VERTICAL);layout.setPadding(32,48,32,32);
        TextView status=new TextView(this);status.setText("Acknowledging reminder…");layout.addView(status);
        Button close=new Button(this);close.setText("Close");close.setOnClickListener(v->finish());layout.addView(close);setContentView(layout);
        JSONObject state=new CallStore(this).read();String id=getIntent().getStringExtra("delivery_id");
        if(!CallStore.enabled(state)||id==null||!id.matches("[A-Za-z0-9_-]{16,64}")){status.setText("Reminder is unavailable. Open Ennoic settings.");return;}
        final boolean snooze="snooze".equals(getIntent().getAction());
        CallApi.NORMAL_ACTIONS.execute(()->{
            long started=android.os.SystemClock.elapsedRealtime();
            boolean success=false;
            try { CallApi.post(state,"/api/reminders/native/deliveries/"+id+(snooze?"/snooze":"/ack"),new JSONObject(),true);success=true; }
            catch(Exception error) {DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.ACKNOWLEDGING,android.os.SystemClock.elapsedRealtime()-started,error);}
            if(success)DeliveryTrace.record(this,DeliveryDiagnosticPolicy.Event.ACKNOWLEDGED,android.os.SystemClock.elapsedRealtime()-started,null);
            final boolean ok=success;
            runOnUiThread(()->status.setText(ok?(snooze?"Snoozed for at least 15 minutes, respecting your quiet hours.":"Reminder acknowledged. Your task has not been completed."):"Could not acknowledge. Open Ennoic settings when online."));
        });
    }
}
