package com.ennoic.app.calls;
import org.junit.Test;
import static org.junit.Assert.*;

public class CallPolicyTest {
    @Test public void callingCapabilityUsesTheFlagAvailableOnEachAndroidVersion() {
        // Realme Pad X / Android 12: old flag present, Android 13 flag absent.
        assertTrue(CallPolicy.supportsTelecom(31, true, false));
        assertTrue(CallPolicy.supportsTelecom(26, true, false));
        assertTrue(CallPolicy.supportsTelecom(32, true, false));
        assertFalse(CallPolicy.supportsTelecom(25, true, true));
        assertFalse(CallPolicy.supportsTelecom(31, false, true));
        assertFalse(CallPolicy.supportsTelecom(32, false, false));
        assertTrue(CallPolicy.supportsTelecom(33, false, true));
        assertTrue(CallPolicy.supportsTelecom(36, false, true));
        assertFalse(CallPolicy.supportsTelecom(33, true, false));
    }
    @Test public void expiredOrExcessiveInvitationsNeverRing() {
        assertTrue(CallPolicy.validWindow(100,130,100));
        assertFalse(CallPolicy.validWindow(100,130,130));
        assertFalse(CallPolicy.validWindow(100,131,110));
        assertFalse(CallPolicy.validWindow(110,130,100));
        assertFalse(CallPolicy.validWindow(0,30,10));
    }
    @Test public void quietHoursCrossMidnightAndRespectBoundaries() {
        assertTrue(CallPolicy.quiet(22,22,8)); assertTrue(CallPolicy.quiet(0,22,8));
        assertTrue(CallPolicy.quiet(7,22,8)); assertFalse(CallPolicy.quiet(8,22,8));
        assertFalse(CallPolicy.quiet(21,22,8)); assertFalse(CallPolicy.quiet(12,0,0));
        assertTrue(CallPolicy.quiet(12,10,14)); assertFalse(CallPolicy.quiet(14,10,14));
    }
    @Test public void credentialsNeverTargetProductionCleartextOrAmbiguousOrigins() {
        assertTrue(CallPolicy.testOrigin("https://ennoic-private.example"));
        assertFalse(CallPolicy.testOrigin("https://ennoic.onrender.com"));
        assertFalse(CallPolicy.testOrigin("https://ENNOIC.ONRENDER.COM"));
        assertFalse(CallPolicy.testOrigin("http://localhost:5000"));
        assertFalse(CallPolicy.testOrigin("https://user:secret@example.test"));
        assertFalse(CallPolicy.testOrigin("https://example.test/api"));
        assertFalse(CallPolicy.testOrigin("https://example.test?next=production"));
        assertFalse(CallPolicy.testOrigin("https://example.test#fragment"));
    }
}
