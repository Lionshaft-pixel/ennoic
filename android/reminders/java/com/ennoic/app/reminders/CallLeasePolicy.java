package com.ennoic.app.reminders;

/** A transport problem is not a new grant, a rejection, or an expiry extension. */
final class CallLeasePolicy {
    enum Outcome { AUTHORIZED, NETWORK_FAILURE, REJECTED }
    private CallLeasePolicy() {}
    static Outcome failure(Exception error) {
        return error instanceof java.io.IOException && !(error instanceof javax.net.ssl.SSLException)
            ? Outcome.NETWORK_FAILURE : Outcome.REJECTED;
    }
    static long renewal(long current,long offered,long now,Outcome outcome) {
        // Never revive an expired/closed call, even with a late valid response.
        if(!CallPolicy.leaseValid(current,now))return 0;
        if(outcome==Outcome.NETWORK_FAILURE)return current;
        if(outcome!=Outcome.AUTHORIZED || offered<=0 || offered>now+5)return 0;
        // A delayed older response cannot truncate a newer Answer/renew grant.
        if(offered<=now)return current;
        return Math.max(current,offered);
    }
    static long answer(long current,long offered,long now,boolean authorized) {
        if(!authorized || !CallPolicy.leaseValid(offered,now))return 0;
        return renewal(current,offered,now,Outcome.AUTHORIZED);
    }
}
