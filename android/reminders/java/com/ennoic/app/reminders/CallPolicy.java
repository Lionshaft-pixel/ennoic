package com.ennoic.app.reminders;

import java.util.Calendar;
import java.util.TimeZone;

/** Pure policy, exercised on the JVM without Android or Firebase. */
public final class CallPolicy {
    private CallPolicy() {}
    public static boolean supportsTelecom(int sdk, boolean connectionService, boolean telecom) {
        // Android 13 renamed the advertised platform capability. Android 8-12L
        // must be checked using android.software.connectionservice instead.
        return sdk >= 26 && (sdk >= 33 ? telecom : connectionService);
    }
    public static boolean validWindow(long issued, long expires, long now) {
        return issued > 0 && issued <= now + 5 && expires > now && expires > issued
                && expires - issued <= 30;
    }
    public static boolean quiet(int hour, int start, int end) {
        return start < end ? hour >= start && hour < end
                : start > end && (hour >= start || hour < end);
    }
    public static boolean quietNow(String zone, int start, int end) {
        Calendar time = Calendar.getInstance(TimeZone.getTimeZone(zone));
        return quiet(time.get(Calendar.HOUR_OF_DAY), start, end);
    }
    public static boolean testOrigin(String value) {
        return com.ennoic.app.BuildConfig.REMINDER_INTEGRATION_ENABLED
            && com.ennoic.app.BuildConfig.REMINDER_ORIGIN.equals(value);
    }
    public static boolean leaseValid(long until, long now) { return until > now && until <= now + 5; }
}
