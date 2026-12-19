package com.ennoic.app.reminders;

/** Only a live, human-readable pairing code may enter the clipboard. */
final class PairingCodePolicy {
    private PairingCodePolicy() {}
    static boolean available(String code, long expires, long now) {
        return code != null && code.matches("[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{10}")
                && now >= 0 && expires > now;
    }
}
