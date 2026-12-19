package com.ennoic.app.reminders;
import org.junit.Test;
import static org.junit.Assert.*;
public class ReminderPolicyTest {
    @Test public void buildGateAndFixedOriginAreBothRequired(){assertEquals(com.ennoic.app.BuildConfig.REMINDER_INTEGRATION_ENABLED,CallPolicy.testOrigin("https://ennoic.onrender.com"));assertFalse(CallPolicy.testOrigin("https://lionshaft.pythonanywhere.com"));assertFalse(CallPolicy.testOrigin("https://ennoic.onrender.com.attacker.invalid"));assertFalse(CallPolicy.testOrigin("http://ennoic.onrender.com"));assertFalse(CallPolicy.testOrigin(null));}
    @Test public void boundedLeaseRejectsExpiredAndUnbounded(){assertFalse(CallPolicy.leaseValid(100,100));assertFalse(CallPolicy.leaseValid(106,100));assertTrue(CallPolicy.leaseValid(105,100));}
    @Test public void platformCapabilityBoundary(){assertTrue(CallPolicy.supportsTelecom(31,true,false));assertFalse(CallPolicy.supportsTelecom(34,true,false));assertTrue(CallPolicy.supportsTelecom(34,false,true));}
}
