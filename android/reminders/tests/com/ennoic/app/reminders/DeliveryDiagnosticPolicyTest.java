package com.ennoic.app.reminders;

import org.junit.Test;
import static org.junit.Assert.*;
import java.net.SocketTimeoutException;

public class DeliveryDiagnosticPolicyTest {
    @Test public void failureShowsStageTypeAndElapsedTimeWithoutExceptionText() {
        Exception error=new SocketTimeoutException("Bearer fixture-token pairing-code private-key server-body");
        String value=DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.VALIDATING_NOTIFICATION,2034,error,0);
        assertEquals("VALIDATING_NOTIFICATION elapsed_ms=2034 failed=SocketTimeoutException",value);
        assertFalse(value.contains("fixture-token"));assertFalse(value.contains("pairing-code"));
    }
    @Test public void serverStatusIsNumericAndCannotEmbedResponseBody() {
        Exception error=new IllegalStateException("fixture-private-response");
        String value=DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.REPORTING_POSTED,1500,error,401);
        assertTrue(value.endsWith("http=401"));assertFalse(value.contains("fixture-private-response"));
    }
    @Test public void successfulStagesRemainDistinguishableAndInvalidTimingIsBounded() {
        assertEquals("NOTIFICATION_POSTED elapsed_ms=0",DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.NOTIFICATION_POSTED,-1,null,0));
        assertEquals("RECEIPT_CONFIRMED elapsed_ms=4300",DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.RECEIPT_CONFIRMED,4300,null,999));
    }
    @Test public void leaseDiagnosticsUseBoundedRelativeTimeAndNeverExceptionText() {
        Exception error=new SocketTimeoutException("Bearer private-fixture-token server-response-body");
        String value=DeliveryDiagnosticPolicy.leaseLine(DeliveryDiagnosticPolicy.Event.LEASE_RENEW_FAILED,2120,error,0,-120);
        assertEquals("LEASE_RENEW_FAILED elapsed_ms=2120 failed=SocketTimeoutException lease_remaining_ms=-120",value);
        assertFalse(value.contains("private-fixture-token"));assertFalse(value.contains("server-response-body"));
        assertTrue(DeliveryDiagnosticPolicy.leaseLine(DeliveryDiagnosticPolicy.Event.CONNECTION_CREATED,0,null,0,Long.MAX_VALUE).endsWith("lease_remaining_ms=5000"));
        assertTrue(DeliveryDiagnosticPolicy.leaseLine(DeliveryDiagnosticPolicy.Event.LEASE_EXPIRED,0,null,0,Long.MIN_VALUE).endsWith("lease_remaining_ms=-30000"));
    }
    @Test public void boundedHistoryRetainsTheLatestCallLifecycleWithoutGrowing() {
        assertEquals(64,DeliveryDiagnosticPolicy.HISTORY_LIMIT);
        for(int count=0;count<=1000;count++){
            int first=DeliveryDiagnosticPolicy.firstRetainedIndex(count);
            assertTrue(first>=0);assertTrue(first<=count);
            assertEquals(Math.min(count+1,64),count-first+1);
        }
    }
    @Test public void lifecycleStagesSeparatePlatformDenialFromLeaseAndMediaFailures() {
        assertTrue(DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.FOREGROUND_FAILED,0,new SecurityException("private-message"),0).startsWith("FOREGROUND_FAILED "));
        assertTrue(DeliveryDiagnosticPolicy.leaseLine(DeliveryDiagnosticPolicy.Event.LEASE_RESPONSE_IGNORED,3,null,0,1400).startsWith("LEASE_RESPONSE_IGNORED "));
        assertTrue(DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.CALL_NOTIFICATION_POSTED,0,null,0).startsWith("CALL_NOTIFICATION_POSTED "));
        assertTrue(DeliveryDiagnosticPolicy.line(DeliveryDiagnosticPolicy.Event.PLAYBACK_STARTED,0,null,0).startsWith("PLAYBACK_STARTED "));
    }
}
