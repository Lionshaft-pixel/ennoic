package com.ennoic.app.calls;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.PersistableBundle;
import android.provider.Settings;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import com.google.firebase.FirebaseApp;
import com.google.firebase.messaging.FirebaseMessaging;
import org.json.JSONObject;

/** Separate private-test entry point; the released TWA launcher stays unchanged. */
public final class CallSettingsActivity extends Activity {
    private CallStore store;
    private TextView status;
    private EditText origin, quietStart, quietEnd;
    private CheckBox consent;
    private TextView pairingCode;
    private Button copyCode;
    private boolean approvalStatusInFlight;
    private final Handler pairingTimer = new Handler(Looper.getMainLooper());
    private final Runnable expireCode = () -> refreshPairingCode(true);
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved); getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        if (Build.VERSION.SDK_INT < 26) {
            TextView unsupported = new TextView(this);
            unsupported.setText("Private call tests require Android 8 or newer. Use the normal Ennoic icon for the existing app.");
            setContentView(unsupported); return;
        }
        store = new CallStore(this);
        ScrollView scroll = new ScrollView(this);
        LinearLayout layout = new LinearLayout(this); layout.setOrientation(LinearLayout.VERTICAL); layout.setPadding(32, 32, 32, 32); scroll.addView(layout);
        TextView heading = new TextView(this); heading.setText("Ennoic — private call test"); heading.setTextSize(24); layout.addView(heading);
        TextView notice = new TextView(this); notice.setText("Isolated test account only. No microphone or AI. Android permissions and quiet hours apply. The normal Ennoic icon continues to open the existing website."); layout.addView(notice);
        status = new TextView(this); status.setTextSize(18); status.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE); layout.addView(status);
        JSONObject savedState = store.read();
        origin = new EditText(this); origin.setHint("Non-production HTTPS test backend"); origin.setSingleLine(true); origin.setText(savedState.optString("origin")); layout.addView(origin);
        consent = new CheckBox(this); consent.setText("I want incoming Ennoic test calls on this installation");
        consent.setChecked(CallStore.enabled(savedState) || (savedState.optBoolean("pairing_consent", false)
            && PairingCodePolicy.available(savedState.optString("pair_code"), savedState.optLong("pair_expires"), System.currentTimeMillis() / 1000)));
        layout.addView(consent);
        consent.setOnCheckedChangeListener((button, checked) -> { if (!checked) disable(); });
        quietStart = new EditText(this); quietStart.setHint("Quiet hours start, 0–23"); quietStart.setInputType(2); quietStart.setText(String.valueOf(savedState.optInt("quiet_start", 22))); layout.addView(quietStart);
        quietEnd = new EditText(this); quietEnd.setHint("Quiet hours end, 0–23; equal means disabled"); quietEnd.setInputType(2); quietEnd.setText(String.valueOf(savedState.optInt("quiet_end", 8))); layout.addView(quietEnd);
        pairingCode = new TextView(this); pairingCode.setTextSize(24); pairingCode.setTypeface(android.graphics.Typeface.MONOSPACE); layout.addView(pairingCode);
        copyCode = new Button(this); copyCode.setText("Copy code"); copyCode.setEnabled(false); copyCode.setOnClickListener(v -> copyPairingCode()); layout.addView(copyCode);
        add(layout, "1. Start pairing", this::startPair);
        add(layout, "2. Open test account approval page", () -> {
            try { String server = store.read().getString("origin"); startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(server + "/calls-test/"))); }
            catch (Exception ignored) { show("Start pairing first."); }
        });
        add(layout, "3. Finish pairing / enable", this::claimPair);
        add(layout, "Refresh pairing status", this::refreshApprovalStatus);
        add(layout, "Save quiet hours", this::savePreferences);
        add(layout, "Android notification settings", () -> startActivity(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName())));
        if (Build.VERSION.SDK_INT >= 34) add(layout, "Optional full-screen call access", () -> new AlertDialog.Builder(this)
            .setMessage("Android controls this optional permission. Without it, use the call notification. Enable it only if you want full-screen test calls; this does not establish Google Play eligibility.")
            .setNegativeButton("Cancel", null).setPositiveButton("Open Android settings", (d,w) -> startActivity(new Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:" + getPackageName())))).show());
        add(layout, "Disable calls / sign out of call test", () -> { consent.setChecked(false); disable(); });
        setContentView(scroll);
        show(CallStore.enabled(savedState) ? "Paired. Calls enabled subject to permissions and quiet hours." : "Calls disabled. Pair only with your isolated test account.");
        refreshPairingCode(false);
        if (CallStore.enabled(savedState)) synchronizeToken();
    }
    private void add(LinearLayout layout, String label, Runnable action) {
        Button button = new Button(this); button.setText(label); button.setOnClickListener(v -> action.run()); layout.addView(button);
    }
    private void show(String text) { runOnUiThread(() -> status.setText(text)); }
    @Override protected void onResume() { super.onResume(); if (store != null) { refreshPairingCode(false); refreshApprovalStatus(); } }
    @Override protected void onDestroy() { pairingTimer.removeCallbacks(expireCode); super.onDestroy(); }
    private void refreshPairingCode(boolean expiredMessage) {
        if (pairingCode == null || copyCode == null) return;
        pairingTimer.removeCallbacks(expireCode);
        JSONObject state = store.read();
        String code = state.optString("pair_code"); long expires = state.optLong("pair_expires");
        long now = System.currentTimeMillis() / 1000;
        boolean available = !CallStore.enabled(state) && PairingCodePolicy.available(code, expires, now);
        copyCode.setEnabled(available);
        pairingCode.setText(available ? "Pairing code: " + code : "No active pairing code");
        if (available) pairingTimer.postDelayed(expireCode, Math.min(300000L, (expires - now) * 1000L));
        else if (expiredMessage && !code.isEmpty()) show("Pairing code expired. Tap Start pairing for a fresh code.");
    }
    private void copyPairingCode() {
        JSONObject state = store.read(); String code = state.optString("pair_code");
        if (CallStore.enabled(state) || !PairingCodePolicy.available(code, state.optLong("pair_expires"), System.currentTimeMillis() / 1000)) {
            refreshPairingCode(true); return;
        }
        try {
            ClipboardManager clipboard = getSystemService(ClipboardManager.class);
            if (clipboard == null) throw new IllegalStateException();
            ClipData clip = ClipData.newPlainText("Ennoic pairing code", code);
            PersistableBundle extras = new PersistableBundle();
            extras.putBoolean("android.content.extra.IS_SENSITIVE", true);
            clip.getDescription().setExtras(extras);
            clipboard.setPrimaryClip(clip);
            show("Pairing code copied. Paste it into the isolated test approval page, approve it, then return here and tap Finish pairing / enable.");
        } catch (Exception ignored) { show("Clipboard unavailable. The pairing code remains visible above."); }
    }
    private void refreshApprovalStatus() {
        JSONObject state = store.read();
        if (CallStore.enabled(state)) { show("Paired. Calls enabled subject to permissions and quiet hours."); return; }
        if (approvalStatusInFlight || !PairingCodePolicy.available(state.optString("pair_code"), state.optLong("pair_expires"), System.currentTimeMillis() / 1000)) return;
        approvalStatusInFlight = true;
        final long generation = CallStore.generation();
        final String pairId = state.optString("pair_id");
        CallSessionService.NETWORK.execute(() -> {
            String message;
            try {
                JSONObject result = CallApi.post(state, "/calls-test/pair/status", new JSONObject()
                    .put("pair_id", pairId).put("poll_secret", state.getString("poll_secret")), false);
                switch (result.optString("state")) {
                    case "approved": message = "Browser approval saved. To complete device pairing, tap 3. Finish pairing / enable now. Calls are not enabled until that step succeeds."; break;
                    case "expired": message = "Pairing code expired before completion. Tap Start pairing for a fresh code."; break;
                    default: message = "Waiting for browser approval. Copy the code, approve it on the test page, then return and tap 3. Finish pairing / enable.";
                }
            } catch (Exception ignored) { message = "Approval status could not be refreshed. You can tap Finish pairing / enable after approving the code, or retry Refresh pairing status."; }
            final String display = message;
            runOnUiThread(() -> {
                approvalStatusInFlight = false;
                JSONObject current = store.read();
                if (generation == CallStore.generation() && pairId.equals(current.optString("pair_id")) && !CallStore.enabled(current)) show(display);
            });
        });
    }
    private boolean permission() {
        if (Build.VERSION.SDK_INT < 26) { show("This call proof of concept requires Android 8 or newer; the normal Ennoic app remains available."); return false; }
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 70); show("After granting notifications, tap Start pairing again."); return false;
        }
        return true;
    }
    private void startPair() {
        if (!consent.isChecked()) { show("Check the explicit call consent box first."); return; }
        if (!permission()) return;
        String server = origin.getText().toString().trim().replaceAll("/+$", "");
        if (!CallPolicy.testOrigin(server)) { show("Enter a non-production HTTPS origin, without a path."); return; }
        if (CallStore.enabled(store.read())) { show("Disable the current pairing before pairing again."); return; }
        show("Requesting an installation token…");
        final long generation = CallStore.generation();
        try {
            if (FirebaseApp.initializeApp(this) == null) throw new IllegalStateException();
            FirebaseMessaging.getInstance().setAutoInitEnabled(true);
            FirebaseMessaging.getInstance().getToken().addOnSuccessListener(token -> CallSessionService.NETWORK.execute(() -> {
                try {
                    JSONObject state = new JSONObject().put("origin", server).put("consent", false);
                    JSONObject pair = CallApi.post(state, "/calls-test/pair/start", new JSONObject().put("fcm_token", token), false);
                    state.put("pair_id", pair.getString("pair_id")).put("poll_secret", pair.getString("poll_secret"));
                    state.put("pair_code", pair.getString("code")).put("pairing_consent", true)
                        .put("pair_expires", Math.min(pair.optLong("expires", System.currentTimeMillis() / 1000 + 300), System.currentTimeMillis() / 1000 + 300));
                    store.writeIfCurrent(state, generation);
                    runOnUiThread(() -> { refreshPairingCode(false); show("Code ready for five minutes. Tap Copy code, open the approval page, approve it, then return and tap Finish pairing / enable. Calls are not enabled yet."); });
                } catch (CallApi.HttpFailure error) { show("Start pairing was rejected by the test backend (HTTP " + error.status + "). Check the test URL and retry later if rate limited."); }
                catch (Exception ignored) { show("Pairing failed. Check the HTTPS test backend and connection."); }
            })).addOnFailureListener(error -> show("FCM token unavailable. Check Google Play services and internet access."));
        } catch (Exception ignored) { show("Firebase client configuration is unavailable."); }
    }
    private void claimPair() {
        if (!consent.isChecked() || !permission()) { show("Explicit call consent and notification permission are required."); return; }
        final long generation = CallStore.generation();
        CallSessionService.NETWORK.execute(() -> {
            try {
                JSONObject state = store.read();
                JSONObject result = CallApi.post(state, "/calls-test/pair/claim", new JSONObject()
                    .put("pair_id", state.getString("pair_id")).put("poll_secret", state.getString("poll_secret")), false);
                if (!"paired".equals(result.optString("state"))) { show("Not approved yet. Approve the code in the test account first."); return; }
                if (!"native-call-poc-v1".equals(result.getString("consent_version"))) throw new SecurityException();
                result.put("origin", state.getString("origin")).put("consent", true)
                    .put("zone", "Asia/Kolkata").put("quiet_start", 22).put("quiet_end", 8);
                store.writeIfCurrent(result, generation);
                runOnUiThread(() -> {
                    try { CallConnectionService.register(this); CallSessionService.channels(this); refreshPairingCode(false); show("Paired. Calls enabled. Quiet hours: 22:00–08:00 Asia/Kolkata.\nDevice: " + result.optString("device_id")); }
                    catch (Exception ignored) { disable(); show("Android Telecom registration failed. Calls remain disabled."); }
                });
            } catch (CallApi.HttpFailure error) {
                if (error.status == 410) show("Pairing code expired or was already consumed. Tap Start pairing and approve the fresh code, then tap Finish pairing within five minutes.");
                else if (error.status == 429) show("Too many pairing requests. Wait at least one minute, then try Finish pairing again if the code is still valid.");
                else show("Finish pairing was rejected by the test backend (HTTP " + error.status + "). Refresh pairing status before retrying.");
            } catch (Exception ignored) { show("Finish pairing could not complete. Check connectivity, then Refresh pairing status. Browser approval alone does not finish native pairing."); }
        });
    }
    private void savePreferences() {
        try {
            long generation = CallStore.generation();
            int start = Integer.parseInt(quietStart.getText().toString()), end = Integer.parseInt(quietEnd.getText().toString());
            if (start < 0 || start > 23 || end < 0 || end > 23) throw new IllegalArgumentException();
            JSONObject state = store.read();
            if (!CallStore.enabled(state)) { show("Finish pairing first."); return; }
            state.put("quiet_start", start).put("quiet_end", end); store.writeIfCurrent(state, generation);
            if (CallStore.quiet(state)) CallConnectionService.disable(this);
            CallSessionService.NETWORK.execute(() -> {
                try { CallApi.post(state, "/calls-test/device/preferences", new JSONObject().put("zone", "Asia/Kolkata").put("quiet_start", start).put("quiet_end", end), true); show("Quiet hours saved in Asia/Kolkata."); }
                catch (Exception ignored) { show("Quiet hours applied locally. Server synchronization failed; save again when online."); }
            });
        } catch (Exception ignored) { show("Enter hours from 0 through 23."); }
    }
    private void synchronizeToken() {
        try {
            FirebaseMessaging.getInstance().getToken().addOnSuccessListener(token -> CallSessionService.NETWORK.execute(() -> {
                try { CallApi.post(store.read(), "/calls-test/device/token", new JSONObject().put("fcm_token", token), true); }
                catch (Exception ignored) { show("Device authorization could not be refreshed. Re-pair if the test account was signed out."); }
            }));
        } catch (Exception ignored) { }
    }
    private void disable() {
        JSONObject state = store.read();
        store.clear(); CallConnectionService.disable(this);
        refreshPairingCode(false);
        try { FirebaseMessaging.getInstance().setAutoInitEnabled(false); } catch (Exception ignored) { }
        if (CallStore.enabled(state)) CallSessionService.NETWORK.execute(() -> {
            try { CallApi.post(state, "/calls-test/device/revoke", new JSONObject(), true); }
            catch (Exception ignored) { /* Local disabling remains immediate, even offline. */ }
        });
        if (status != null) show("Calls disabled locally; call-test credentials cleared. The browser's test-account session is separate.");
    }
}
