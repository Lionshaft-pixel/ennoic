package com.ennoic.app.reminders;

import org.junit.Test;
import java.util.concurrent.atomic.AtomicBoolean;
import static org.junit.Assert.*;

public class CallRingerTest {
    static final class FakePlayer implements CallRinger.Player {
        Runnable ready, error;
        int prepares, starts, releases;
        boolean rejectPrepare, rejectStart;
        @Override public void prepare(Runnable ready, Runnable error) throws Exception {
            this.ready = ready; this.error = error; prepares++;
            if (rejectPrepare) throw new Exception("fixture");
        }
        @Override public void start() throws Exception {
            if (rejectStart) throw new Exception("fixture");
            starts++;
        }
        @Override public void release() { releases++; }
    }
    @Test public void repeatedChecksKeepOnePlayerWhileTheCallIsPending() {
        CallRinger ringer = new CallRinger(); FakePlayer player = new FakePlayer();
        ringer.keepRinging(() -> player, () -> true);
        ringer.keepRinging(() -> { fail("duplicate allocation"); return null; }, () -> true);
        player.ready.run();
        ringer.keepRinging(() -> { fail("duplicate allocation"); return null; }, () -> true);
        assertEquals(1, player.prepares); assertEquals(1, player.starts); assertEquals(0, player.releases);
    }
    @Test public void answerOrDeclineBeforePreparationCannotPlayLateAudio() {
        CallRinger ringer = new CallRinger(); FakePlayer player = new FakePlayer();
        ringer.keepRinging(() -> player, () -> true);
        ringer.stop(); player.ready.run(); player.error.run(); ringer.stop();
        assertEquals(0, player.starts); assertEquals(1, player.releases);
    }
    @Test public void expiryOrMuteWhilePreparingIsRecheckedBeforePlayback() {
        CallRinger ringer = new CallRinger(); FakePlayer player = new FakePlayer();
        AtomicBoolean allowed = new AtomicBoolean(true);
        ringer.keepRinging(() -> player, allowed::get);
        allowed.set(false); player.ready.run();
        assertEquals(0, player.starts); assertEquals(1, player.releases);
    }
    @Test public void disabledConsentDndOrVolumeGateStopsAnAlreadyPlayingRingtone() {
        CallRinger ringer = new CallRinger(); FakePlayer player = new FakePlayer();
        ringer.keepRinging(() -> player, () -> true); player.ready.run();
        ringer.keepRinging(() -> { fail("not allowed"); return null; }, () -> false);
        assertEquals(1, player.starts); assertEquals(1, player.releases);
    }
    @Test public void oldPrepareCallbackCannotStartOrStopANewerPlayer() {
        CallRinger ringer = new CallRinger(); FakePlayer old = new FakePlayer(), next = new FakePlayer();
        ringer.keepRinging(() -> old, () -> true); ringer.stop();
        ringer.keepRinging(() -> next, () -> true);
        old.ready.run(); old.error.run(); next.ready.run();
        assertEquals(0, old.starts); assertEquals(1, next.starts); assertEquals(0, next.releases);
    }
    @Test public void prepareFailureReleasesAndDoesNotRetryEveryCheck() {
        CallRinger ringer = new CallRinger(); FakePlayer player = new FakePlayer(); player.rejectPrepare = true;
        ringer.keepRinging(() -> player, () -> true);
        ringer.keepRinging(() -> { fail("automatic retry"); return null; }, () -> true);
        assertEquals(1, player.releases); assertEquals(0, player.starts);
    }
    @Test public void startFailureAndAsyncFailureBothReleaseOnce() {
        CallRinger first = new CallRinger(); FakePlayer startError = new FakePlayer(); startError.rejectStart = true;
        first.keepRinging(() -> startError, () -> true); startError.ready.run(); first.stop();
        assertEquals(1, startError.releases);
        CallRinger second = new CallRinger(); FakePlayer asyncError = new FakePlayer();
        second.keepRinging(() -> asyncError, () -> true); asyncError.error.run(); asyncError.ready.run();
        assertEquals(1, asyncError.releases); assertEquals(0, asyncError.starts);
    }
}
