package com.ennoic.app.reminders;

import java.util.function.BooleanSupplier;

/** Owns one asynchronously prepared ringtone, independent of activity visibility. */
final class CallRinger {
    interface Player {
        void prepare(Runnable ready, Runnable failed) throws Exception;
        void start() throws Exception;
        void release();
    }
    interface Factory { Player create() throws Exception; }
    private Player current;
    private boolean failed;

    void keepRinging(Factory factory, BooleanSupplier allowed) {
        if (!allowed.getAsBoolean()) { stop(); return; }
        if (current != null || failed) return;
        try {
            Player candidate = factory.create();
            current = candidate;
            candidate.prepare(() -> {
                if (current != candidate) return;
                if (!allowed.getAsBoolean()) { stop(); return; }
                try { candidate.start(); }
                catch (Exception error) { fail(candidate); }
            }, () -> fail(candidate));
        } catch (Exception error) { failed = true; stop(); }
    }
    private void fail(Player candidate) {
        if (current != candidate) return;
        failed = true; stop(); // No repeated retries on an inaccessible ringtone.
    }
    void stop() {
        Player previous = current;
        current = null; // Invalidate queued prepare/error callbacks before release.
        if (previous != null) {
            try { previous.release(); } catch (Exception ignored) { }
        }
    }
}
