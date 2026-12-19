package com.ennoic.app.calls;

import android.os.Build;
import android.os.Bundle;
import android.telecom.TelecomManager;
import android.util.Base64;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;

public final class CallPushService extends FirebaseMessagingService {
    @Override public void onMessageReceived(RemoteMessage message) {
        if (Build.VERSION.SDK_INT < 26) return;
        CallStore store = new CallStore(this);
        JSONObject state = store.read();
        if (!CallStore.enabled(state)) return;
        try {
            String body = message.getData().get("body"), signature = message.getData().get("signature");
            if (!InvitationSignature.valid(state.getString("public_key"), body, signature)) return;
            JSONObject invite = new JSONObject(body);
            if (invite.getInt("v") != 1 || !state.getString("device_id").equals(invite.getString("device_id"))
                || !CallPolicy.validWindow(invite.getLong("iat"), invite.getLong("exp"), System.currentTimeMillis()/1000)) return;
            if ("revoke".equals(invite.getString("type"))) {
                store.clear(); CallConnectionService.disable(this); return;
            }
            if (!"invite".equals(invite.getString("type")) || !"reminder_v1".equals(invite.getString("audio"))
                || CallStore.quiet(state) || message.getPriority() != RemoteMessage.PRIORITY_HIGH
                || !CallConnectionService.ready(this) || !store.claim(invite.getString("id"), invite.getLong("exp"))) return;
            Bundle extras = new Bundle(); extras.putString("invitation", body);
            getSystemService(TelecomManager.class).addNewIncomingCall(CallConnectionService.handle(this), extras);
        } catch (Exception ignored) { /* Invalid/unsupported calls fail closed; never log payloads. */ }
    }
    @Override public void onNewToken(String token) {
        JSONObject state = new CallStore(this).read();
        if (!CallStore.enabled(state)) return;
        try { CallApi.post(state, "/calls-test/device/token", new JSONObject().put("fcm_token", token), true); }
        catch (Exception ignored) { /* Native settings retries token synchronization on next open. */ }
    }
}
