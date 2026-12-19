package com.ennoic.app;

/** Bounded retries for a verified channel after document/provider navigation. */
public final class ChannelRecoveryState {
    private static final long[] DELAYS = {0, 150, 400, 900, 1800, 3000, 5000, 8000};
    private int attempt;
    private boolean confirmed;

    public void reset() { attempt = 0; confirmed = false; }
    public void confirm() { confirmed = true; }
    public boolean isConfirmed() { return confirmed; }
    public long nextDelayMillis() {
        if (confirmed || attempt >= DELAYS.length) return -1;
        return DELAYS[attempt++];
    }
}
