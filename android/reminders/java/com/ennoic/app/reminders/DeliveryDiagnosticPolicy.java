package com.ennoic.app.reminders;

/** Only controlled events, timing, status and exception class; never exception text. */
final class DeliveryDiagnosticPolicy {
    enum Event { PUSH_RECEIVED, UNPAIRED, SIGNATURE_REJECTED, PACKET_REJECTED,
        WORK_ENQUEUED, WORK_STARTED, PERMISSION_BLOCKED, DUPLICATE,
        VALIDATING_NOTIFICATION, NOTIFICATION_VALIDATED, POSTING_NOTIFICATION,
        NOTIFICATION_POSTED, REPORTING_POSTED, RECEIPT_CONFIRMED,
        PREPARING_CALL, CALL_AUTHORIZED, CALL_SUBMITTED, CALL_NOT_READY,
        EXPIRED_OR_DISABLED, ACKNOWLEDGING, ACKNOWLEDGED,
        CONNECTION_CREATING, CONNECTION_CREATED, CONNECTION_REJECTED, TELECOM_REJECTED,
        CALL_UI_REQUESTED, FOREGROUND_REQUESTED, FOREGROUND_FAILED,
        SESSION_STARTED, CALL_CHANNELS_READY, CALL_NOTIFICATION_POSTED,
        FULL_SCREEN_REQUESTED, NOTIFICATION_FALLBACK, CALL_SCREEN_OPENED,
        NO_CURRENT_CALL, LOCAL_CALLS_DISABLED, LEASE_RENEW_QUEUED, LEASE_RENEWING,
        LEASE_RENEWED, LEASE_RENEW_FAILED, LEASE_RESPONSE_IGNORED, LEASE_RESPONSE_EXPIRED,
        LEASE_EXPIRED, LEASE_STILL_VALID, LEASE_REJECTED, ANSWER_REQUESTED, ANSWER_AUTHORIZED, ANSWER_FAILED,
        PLAYBACK_STARTED, PLAYBACK_FINISHED, PLAYBACK_FAILED,
        RINGTONE_READY, RINGTONE_STARTED, RINGTONE_FAILED,
        CALL_SILENCED, CALL_EXPIRED, CALL_FINISHED, SESSION_DESTROYED }
    static final int HISTORY_LIMIT=64;
    private DeliveryDiagnosticPolicy() {}
    static String line(Event event,long elapsed,Exception error,int status) {
        return event.name()+" elapsed_ms="+Math.max(0,elapsed)
            +(error==null?"":" failed="+error.getClass().getSimpleName())
            +(status>=100&&status<=599?" http="+status:"");
    }
    static String leaseLine(Event event,long elapsed,Exception error,int status,long remainingMillis) {
        // Relative time only. Never expose server epochs, invitation IDs or payloads.
        return line(event,elapsed,error,status)+" lease_remaining_ms="+Math.max(-30000,Math.min(5000,remainingMillis));
    }
    static int firstRetainedIndex(int oldCount) { return Math.max(0,oldCount-(HISTORY_LIMIT-1)); }
}
