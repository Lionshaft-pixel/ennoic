package com.ennoic.app;

public final class ChannelRecoveryStateTest {
    public static void main(String[] args) {
        ChannelRecoveryState state = new ChannelRecoveryState();
        long duration = 0;
        int attempts = 0;
        for (long delay = state.nextDelayMillis(); delay >= 0; delay = state.nextDelayMillis()) {
            duration += delay;
            attempts++;
        }
        if (attempts != 8 || duration > 20000) throw new AssertionError("Recovery must be bounded");
        if (state.nextDelayMillis() != -1) throw new AssertionError("Exhaustion must remain stopped");
        state.reset();
        if (state.nextDelayMillis() != 0) throw new AssertionError("Navigation starts a fresh immediate attempt");
        state.confirm();
        if (!state.isConfirmed() || state.nextDelayMillis() != -1) throw new AssertionError("Live handshake stops retries");
        state.reset();
        if (state.isConfirmed() || state.nextDelayMillis() != 0) throw new AssertionError("OAuth return must reestablish trust");
        System.out.println("ChannelRecoveryState: 5 checks passed");
    }
}
