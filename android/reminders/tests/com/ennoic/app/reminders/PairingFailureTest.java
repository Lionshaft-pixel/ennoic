package com.ennoic.app.reminders;

import java.net.SocketTimeoutException;
import org.junit.Test;
import static org.junit.Assert.*;

public class PairingFailureTest {
    @Test public void timeoutReportsUncertaintyWithoutPretendingApprovalFailed() {
        String message=PairingFailure.message(PairingFailure.Stage.SERVER,new SocketTimeoutException("fixture-secret"),0);
        assertTrue(message.contains("uncertain"));assertTrue(message.contains("no automatic retry"));
        assertFalse(message.contains("fixture-secret"));
    }
    @Test public void storageAndTelecomFailuresIdentifyTheFailedLocalStep() {
        Exception error=new Exception("fixture-secret");
        assertTrue(PairingFailure.message(PairingFailure.Stage.STORAGE,error,0).contains("secure storage failed"));
        assertTrue(PairingFailure.message(PairingFailure.Stage.TELECOM,error,0).contains("before claiming the code"));
    }
    @Test public void expiredAuthorizationAndRateLimitAreDistinct() {
        Exception error=new Exception("fixture-secret");
        assertTrue(PairingFailure.message(PairingFailure.Stage.SERVER,error,404).contains("already used"));
        assertTrue(PairingFailure.message(PairingFailure.Stage.SERVER,error,401).contains("authorization"));
        assertTrue(PairingFailure.message(PairingFailure.Stage.SERVER,error,429).contains("one minute"));
    }
    @Test public void noFailurePathLeaksExceptionTextOrClaimsCallsAreEnabled() {
        for(PairingFailure.Stage stage:PairingFailure.Stage.values())
            for(int status:new int[]{0,401,403,404,409,429,500}) {
                String message=PairingFailure.message(stage,new Exception("fixture-secret bearer credential code"),status);
                assertFalse(message.contains("fixture-secret"));assertFalse(message.contains("Calls enabled"));
            }
    }
}
