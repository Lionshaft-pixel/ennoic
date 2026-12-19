package com.ennoic.app.reminders;

/** Setup may wait for a sleeping host. Live call authorization must fail fast. */
final class CallRequestPolicy {
    private CallRequestPolicy() {}
    static boolean setup(String path) {
        return "/api/reminders/native/enroll/start".equals(path)
            || "/api/reminders/native/enroll/claim".equals(path)
            || "/api/reminders/native/pair/start".equals(path)
            || "/api/reminders/native/pair/claim".equals(path)
            || "/api/reminders/native/device/sync".equals(path)
            || "/api/reminders/native/device/revoke".equals(path);
    }
    static boolean notification(String path) {
        return path != null && path.matches("/api/reminders/native/deliveries/[A-Za-z0-9_-]+/(validate|posted|ack|snooze)");
    }
    static boolean media(String path) { return path != null && path.matches("/api/reminders/native/invitations/[A-Za-z0-9_-]+/audio"); }
    static boolean liveAuthorization(String path) {
        return path != null && path.matches("/api/reminders/native/invitations/[A-Za-z0-9_-]+/(prepare|renew|answer)");
    }
    static int connectTimeout(String path) { return setup(path) ? 15000 : notification(path)||media(path) ? 10000 : 2000; }
    // HTTP wait does not authorize UI/audio. The independent lease guard still
    // stops at the server's unchanged five-second deadline, including in flight.
    static int readTimeout(String path) { return setup(path) ? 90000 : notification(path) ? 30000 : media(path) ? 10000 : liveAuthorization(path) ? 3000 : 2000; }
}
