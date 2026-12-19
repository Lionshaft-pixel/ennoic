package com.ennoic.app.calls;

import org.json.JSONObject;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;

final class CallApi {
    private CallApi() {}
    static final class HttpFailure extends Exception {
        final int status;
        HttpFailure(int value) { super("Test server HTTP " + value); status = value; }
    }
    static JSONObject post(JSONObject state, String path, JSONObject data, boolean authenticated) throws Exception {
        String origin = state.getString("origin");
        if (!CallPolicy.testOrigin(origin) || !path.startsWith("/calls-test/")) throw new SecurityException();
        HttpsURLConnection connection = (HttpsURLConnection) new URL(origin + path).openConnection();
        connection.setInstanceFollowRedirects(false); // Never forward credentials across redirects.
        connection.setConnectTimeout(8000); connection.setReadTimeout(8000);
        connection.setRequestMethod("POST"); connection.setDoOutput(true);
        connection.setRequestProperty("Content-Type", "application/json");
        if (authenticated) connection.setRequestProperty("Authorization", "Bearer " + state.getString("device_token"));
        try {
            byte[] payload = data.toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(payload.length);
            try (java.io.OutputStream output = connection.getOutputStream()) { output.write(payload); }
            int status = connection.getResponseCode();
            if (status != 200 && status != 202) throw new HttpFailure(status);
            java.io.ByteArrayOutputStream bytes = new java.io.ByteArrayOutputStream();
            try (java.io.InputStream input = connection.getInputStream()) {
                byte[] buffer = new byte[1024]; int size;
                while ((size = input.read(buffer)) != -1) {
                    if (bytes.size() + size > 16384) throw new SecurityException();
                    bytes.write(buffer, 0, size);
                }
            }
            return new JSONObject(bytes.toString("UTF-8"));
        } finally { connection.disconnect(); }
    }
}
