package com.ennoic.app.reminders;

import org.junit.Test;
import static org.junit.Assert.*;
import java.net.URL;
import java.security.cert.Certificate;
import javax.net.ssl.HttpsURLConnection;

public class CallRequestPolicyTest {
    private static final class FixtureConnection extends HttpsURLConnection {
        FixtureConnection() throws Exception { super(new URL("https://fixture.ennoic.invalid")); }
        public void connect() {}
        public void disconnect() {}
        public boolean usingProxy() { return false; }
        public String getCipherSuite() { return "fixture"; }
        public Certificate[] getLocalCertificates() { return null; }
        public Certificate[] getServerCertificates() { return null; }
    }
    @Test public void setupWaitsPastObservedFourSecondProductionResponse() throws Exception {
        for(String operation:new String[]{"enroll/start","enroll/claim","pair/start","pair/claim","device/sync","device/revoke"}) {
            FixtureConnection connection=new FixtureConnection();
            CallApi.configureConnection(connection,"/api/reminders/native/"+operation);
            assertEquals(15000,connection.getConnectTimeout());
            assertEquals(90000,connection.getReadTimeout());
            assertTrue(connection.getReadTimeout()>4200);
        }
    }
    @Test public void liveAuthorizationResponseBudgetIsBelowIndependentFiveSecondLease() throws Exception {
        for(String operation:new String[]{"invitations/fixture/prepare","invitations/fixture/renew",
                "invitations/fixture/answer"}) {
            FixtureConnection connection=new FixtureConnection();
            CallApi.configureConnection(connection,"/api/reminders/native/"+operation);
            assertEquals(2000,connection.getConnectTimeout());
            assertEquals(3000,connection.getReadTimeout());
            assertTrue(connection.getReadTimeout()<5000);
        }
    }
    @Test public void longerLiveReadBudgetDoesNotMatchTerminalOrForeignNestedRoutes() {
        for(String path:new String[]{"/api/reminders/native/invitations/fixture/decline",
                "/api/reminders/native/invitations/fixture/ended","/api/reminders/native/invitations/a/b/renew",
                "/api/reminders/native/invitations/fixture/renew/more","/calls-test/invitations/fixture/renew",null}){
            assertFalse(CallRequestPolicy.liveAuthorization(path));assertEquals(2000,CallRequestPolicy.readTimeout(path));
        }
    }
    @Test public void ordinaryNotificationValidationAndReceiptHaveIndependentBudget() throws Exception {
        for(String action:new String[]{"validate","posted","ack"}) {
            FixtureConnection connection=new FixtureConnection();
            CallApi.configureConnection(connection,"/api/reminders/native/deliveries/fixture_123456789/"+action);
            assertEquals(10000,connection.getConnectTimeout());
            assertEquals(30000,connection.getReadTimeout());
            assertTrue(connection.getReadTimeout()<300000); // Original notification TTL unchanged.
        }
    }
    @Test public void notificationBudgetDoesNotMatchOtherActionsOrNestedIds() {
        for(String path:new String[]{"/api/reminders/native/deliveries/fixture/renew",
                "/api/reminders/native/deliveries/fixture/posted/more","/api/reminders/native/deliveries/a/b/validate",
                "/calls-test/deliveries/fixture/validate",null}) {
            assertFalse(CallRequestPolicy.notification(path));assertEquals(2000,CallRequestPolicy.readTimeout(path));
        }
    }
    @Test public void setupClassificationIsExactAndDoesNotAcceptSuffixOrForeignRoutes() {
        for(String path:new String[]{"/api/reminders/native/pair/claim/renew","/api/reminders/native/device/sync/extra",
                "/api/reminders/native/invitations/pair/claim","/calls-test/pair/claim","/pair/claim","",null})
            assertFalse(CallRequestPolicy.setup(path));
    }
    @Test public void setupKeepsTlsDefaultsAndRejectsRedirects() throws Exception {
        FixtureConnection connection=new FixtureConnection();
        Object tls=connection.getSSLSocketFactory(),hostname=connection.getHostnameVerifier();
        CallApi.configureConnection(connection,"/api/reminders/native/pair/claim");
        assertSame(tls,connection.getSSLSocketFactory());assertSame(hostname,connection.getHostnameVerifier());
        assertFalse(connection.getInstanceFollowRedirects());assertEquals("POST",connection.getRequestMethod());
        assertEquals("application/json",connection.getRequestProperty("Content-Type"));
    }
}
