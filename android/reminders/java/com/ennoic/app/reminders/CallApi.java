package com.ennoic.app.reminders;

import org.json.JSONObject;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;

final class CallApi {
    private CallApi() {}
    // Setup/sync must never queue ahead of short, safety-critical call renewals.
    static final java.util.concurrent.ExecutorService SETUP = java.util.concurrent.Executors.newSingleThreadExecutor();
    static final java.util.concurrent.ExecutorService NORMAL_ACTIONS = java.util.concurrent.Executors.newSingleThreadExecutor();
    static final class HttpFailure extends Exception {
        final int status;
        HttpFailure(int value) { super("Ennoic HTTP " + value); status = value; }
    }
    static void configureConnection(HttpsURLConnection connection, String path) throws java.net.ProtocolException {
        connection.setInstanceFollowRedirects(false); // Never forward credentials across redirects.
        connection.setConnectTimeout(CallRequestPolicy.connectTimeout(path));
        connection.setReadTimeout(CallRequestPolicy.readTimeout(path));
        connection.setRequestMethod("POST"); connection.setDoOutput(true);
        connection.setRequestProperty("Content-Type", "application/json");
    }
    static JSONObject post(JSONObject state, String path, JSONObject data, boolean authenticated) throws Exception {
        String origin = state.getString("origin");
        if (!CallPolicy.testOrigin(origin) || !path.startsWith("/api/reminders/native/")) throw new SecurityException();
        HttpsURLConnection connection = (HttpsURLConnection) new URL(origin + path).openConnection();
        configureConnection(connection, path);
        if (authenticated) connection.setRequestProperty("Authorization", "Bearer " + state.getString("device_token"));
        try {
            if(authenticated)data.put("device_zone",java.util.TimeZone.getDefault().getID());
            byte[] payload = data.toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(payload.length);
            try (java.io.OutputStream output = connection.getOutputStream()) { output.write(payload); }
            int status = connection.getResponseCode();
            if (status != 200 && status != 202) throw new HttpFailure(status);
            java.io.ByteArrayOutputStream bytes = new java.io.ByteArrayOutputStream();
            try (java.io.InputStream input = connection.getInputStream()) {
                byte[] buffer = new byte[1024]; int size;
                while ((size = input.read(buffer)) != -1) {
                    if (bytes.size() + size > (path.matches("/api/reminders/native/invitations/[A-Za-z0-9_-]{20,100}/audio") ? 1100000 : 16384)) throw new SecurityException();
                    bytes.write(buffer, 0, size);
                }
            }
            return new JSONObject(bytes.toString("UTF-8"));
        } finally { connection.disconnect(); }
    }
}
