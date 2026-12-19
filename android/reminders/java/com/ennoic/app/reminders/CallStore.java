package com.ennoic.app.reminders;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Pair credentials encrypted using a non-exportable installation Keystore key. */
final class CallStore {
    private static final String ALIAS = "ennoic.reminder-integration.v1";
    private static long generation;
    private final SharedPreferences prefs;
    CallStore(Context context) { prefs = context.getSharedPreferences("reminder_integration_v1", Context.MODE_PRIVATE); }
    private SecretKey key() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore"); store.load(null);
        if (!store.containsAlias(ALIAS)) {
            KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            generator.generateKey();
        }
        return (SecretKey) store.getKey(ALIAS, null);
    }
    JSONObject read() { synchronized (CallStore.class) {
        try {
            String[] envelope = prefs.getString("encrypted", "").split(":");
            if (envelope.length != 2) return new JSONObject();
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(envelope[0], Base64.NO_WRAP)));
            return new JSONObject(new String(cipher.doFinal(Base64.decode(envelope[1], Base64.NO_WRAP)), StandardCharsets.UTF_8));
        } catch (Exception ignored) { return new JSONObject(); } // Fail closed after key loss/reinstall.
    } }
    void write(JSONObject value) throws Exception { synchronized (CallStore.class) {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding"); cipher.init(Cipher.ENCRYPT_MODE, key());
        String envelope = Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + ":"
            + Base64.encodeToString(cipher.doFinal(value.toString().getBytes(StandardCharsets.UTF_8)), Base64.NO_WRAP);
        if (!prefs.edit().putString("encrypted", envelope).commit()) throw new IllegalStateException("Storage unavailable");
    } }
    static synchronized long generation() { return generation; }
    void writeIfCurrent(JSONObject value, long expectedGeneration) throws Exception {
        synchronized (CallStore.class) {
            if (generation != expectedGeneration) throw new SecurityException("Pairing was disabled");
            write(value);
        }
    }
    void clear() { synchronized (CallStore.class) { generation++; prefs.edit().clear().commit(); } }
    JSONObject clearIfCurrent(long expectedGeneration) { synchronized (CallStore.class) {
        if(generation != expectedGeneration) return null;
        JSONObject previous=read(); clear(); return previous;
    } }
    static boolean enabled(JSONObject state) {
        return com.ennoic.app.BuildConfig.REMINDER_INTEGRATION_ENABLED && state.optBoolean("consent", false) && !state.optString("device_token").isEmpty();
    }
    static boolean callsEnabled(JSONObject state) { return enabled(state) && state.optBoolean("native_calls",false) && !quiet(state); }
    static boolean quiet(JSONObject state) { return state.optBoolean("paused", false); }
    boolean claim(String id, long expires) { synchronized (CallStore.class) {
        try {
            JSONObject state = read(), seen = state.optJSONObject("seen");
            if (!enabled(state)) return false;
            if (seen == null) seen = new JSONObject();
            if (seen.has(id)) return false;
            // Retain tombstones well past the 30-second signed validity window.
            long now = System.currentTimeMillis() / 1000;
            java.util.ArrayList<String> old = new java.util.ArrayList<>();
            java.util.Iterator<String> iterator = seen.keys();
            while (iterator.hasNext()) { String k = iterator.next(); if (seen.optLong(k) < now - 86400) old.add(k); }
            for (String k : old) seen.remove(k);
            if (seen.length() >= 100) return false;
            seen.put(id, expires); state.put("seen", seen); write(state); return true;
        } catch (Exception ignored) { return false; }
    } }
}
