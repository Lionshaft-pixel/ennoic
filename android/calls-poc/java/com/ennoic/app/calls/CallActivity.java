package com.ennoic.app.calls;

import android.app.Activity;
import android.os.Bundle;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.telecom.Connection;
import android.view.WindowManager;
import android.view.KeyEvent;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Only entered by Android's permitted full-screen intent or an explicit tap. */
public final class CallActivity extends Activity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private TextView status;
    private final Runnable update = new Runnable() {
        @Override public void run() {
            CallConnectionService.ReminderConnection call = CallConnectionService.current;
            if (call == null) { finish(); return; }
            status.setText(call.getState() == Connection.STATE_ACTIVE ? "Playing prerecorded reminder" : call.answering ? "Answering…" : "Incoming private test call");
            handler.postDelayed(this, 250);
        }
    };
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (Build.VERSION.SDK_INT >= 27) { setShowWhenLocked(true); setTurnScreenOn(true); }
        else getWindow().addFlags(WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED | WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout layout = new LinearLayout(this); layout.setOrientation(LinearLayout.VERTICAL); layout.setPadding(40, 70, 40, 40);
        TextView caller = new TextView(this); caller.setText("Ennoic reminder"); caller.setTextSize(28); layout.addView(caller);
        status = new TextView(this); layout.addView(status);
        Button answer = new Button(this); answer.setText("Answer"); layout.addView(answer);
        Button decline = new Button(this); decline.setText("Decline / Hang up"); layout.addView(decline);
        answer.setOnClickListener(v -> { CallConnectionService.ReminderConnection c = call(); if (c != null) c.onAnswer(); });
        decline.setOnClickListener(v -> { CallConnectionService.ReminderConnection c = call(); if (c != null) c.onDisconnect(); finish(); });
        setContentView(layout); processAction(); handler.post(update);
    }
    private CallConnectionService.ReminderConnection call() {
        CallConnectionService.ReminderConnection call = CallConnectionService.current;
        return call != null && call.invite.optString("id").equals(getIntent().getStringExtra("id")) ? call : null;
    }
    private void processAction() {
        CallConnectionService.ReminderConnection call = call();
        if (call == null) { finish(); return; }
        String action = getIntent().getAction();
        if ("answer".equals(action)) call.onAnswer();
        if ("decline".equals(action)) { call.onReject(); finish(); }
        if ("hangup".equals(action)) { call.onDisconnect(); finish(); }
    }
    @Override public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN || keyCode == KeyEvent.KEYCODE_VOLUME_UP) {
            CallConnectionService.ReminderConnection c = call();
            if (c != null && !c.answering && c.getState() == Connection.STATE_RINGING) c.silenceRinging();
        }
        return super.onKeyDown(keyCode, event);
    }
    @Override protected void onDestroy() { handler.removeCallbacksAndMessages(null); super.onDestroy(); }
}
