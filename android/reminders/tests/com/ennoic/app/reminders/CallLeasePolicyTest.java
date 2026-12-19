package com.ennoic.app.reminders;

import org.junit.Test;
import static org.junit.Assert.*;
import java.net.SocketTimeoutException;
import javax.net.ssl.SSLHandshakeException;

public class CallLeasePolicyTest {
    @Test public void observedRenewTimeoutKeepsOnlyTheExistingGrant() {
        // Reproduces the trace: renewal failed with time still on its old lease.
        assertEquals(132,CallLeasePolicy.renewal(132,0,130,CallLeasePolicy.Outcome.NETWORK_FAILURE));
        assertEquals(132,CallLeasePolicy.renewal(132,0,131,CallLeasePolicy.Outcome.NETWORK_FAILURE));
        assertEquals(0,CallLeasePolicy.renewal(132,0,132,CallLeasePolicy.Outcome.NETWORK_FAILURE));
    }
    @Test public void onlyNetworkErrorsAreTransientAndAuthTlsMalformedResponsesDeny() {
        assertEquals(CallLeasePolicy.Outcome.NETWORK_FAILURE,CallLeasePolicy.failure(new SocketTimeoutException("fixture-private-text")));
        assertEquals(CallLeasePolicy.Outcome.REJECTED,CallLeasePolicy.failure(new CallApi.HttpFailure(401)));
        assertEquals(CallLeasePolicy.Outcome.REJECTED,CallLeasePolicy.failure(new CallApi.HttpFailure(409)));
        assertEquals(CallLeasePolicy.Outcome.REJECTED,CallLeasePolicy.failure(new SSLHandshakeException("fixture-private-text")));
        assertEquals(CallLeasePolicy.Outcome.REJECTED,CallLeasePolicy.failure(new IllegalStateException("malformed response")));
        assertEquals(0,CallLeasePolicy.renewal(105,0,101,CallLeasePolicy.Outcome.REJECTED));
    }
    @Test public void lateAuthorizedReplyNeverRevivesExpiredOrClosedCall() {
        assertEquals(0,CallLeasePolicy.renewal(103,108,103,CallLeasePolicy.Outcome.AUTHORIZED));
        assertEquals(0,CallLeasePolicy.renewal(0,105,100,CallLeasePolicy.Outcome.AUTHORIZED));
    }
    @Test public void outOfOrderRenewalCannotTruncateNewerAnswerGrant() {
        assertEquals(108,CallLeasePolicy.renewal(108,106,103,CallLeasePolicy.Outcome.AUTHORIZED));
        assertEquals(108,CallLeasePolicy.renewal(108,102,103,CallLeasePolicy.Outcome.AUTHORIZED));
    }
    @Test public void successfulRenewRequiresBoundedGrantAndNeverSynthesizesTime() {
        assertEquals(105,CallLeasePolicy.renewal(103,105,100,CallLeasePolicy.Outcome.AUTHORIZED));
        assertEquals(0,CallLeasePolicy.renewal(103,106,100,CallLeasePolicy.Outcome.AUTHORIZED));
        assertEquals(0,CallLeasePolicy.renewal(103,0,100,CallLeasePolicy.Outcome.AUTHORIZED));
        assertEquals(0,CallLeasePolicy.renewal(106,105,100,CallLeasePolicy.Outcome.AUTHORIZED));
    }
    @Test public void answerRequiresItsOwnCurrentFreshAuthorization() {
        assertEquals(105,CallLeasePolicy.answer(103,105,100,true));
        assertEquals(0,CallLeasePolicy.answer(103,105,100,false));
        assertEquals(0,CallLeasePolicy.answer(0,105,100,true));
        assertEquals(0,CallLeasePolicy.answer(103,100,100,true));
        assertEquals(0,CallLeasePolicy.answer(103,106,100,true));
    }
    @Test public void completeNetworkLossHasNoGraceOrOfflineRinging() {
        long lease=105;
        for(long now=100;now<=130;now++) {
            lease=CallLeasePolicy.renewal(lease,0,now,CallLeasePolicy.Outcome.NETWORK_FAILURE);
            assertEquals(now<105,CallPolicy.leaseValid(lease,now));
        }
        assertEquals(0,CallLeasePolicy.renewal(lease,135,130,CallLeasePolicy.Outcome.AUTHORIZED));
    }
    @Test public void healthyRenewalsKeepRingingOnlyUntilInvitationDeadline() {
        long lease=105;
        for(long now=101;now<=130;now++) {
            lease=CallLeasePolicy.renewal(lease,Math.min(now+5,130),now,CallLeasePolicy.Outcome.AUTHORIZED);
            assertEquals(now<130,CallPolicy.leaseValid(lease,now));
        }
    }
}
