package com.ennoic.app.reminders;
import org.junit.Test;
import static org.junit.Assert.*;

public class PairingCodePolicyTest {
    @Test public void onlyLivePairingCodesCanBeCopied() {
        assertTrue(PairingCodePolicy.available("ABCD234567", 400, 100));
        assertFalse(PairingCodePolicy.available("ABCD234567", 400, 400));
        assertFalse(PairingCodePolicy.available("ABCD234567", 400, 401));
        assertFalse(PairingCodePolicy.available("ABCD234567", 0, 100));
    }
    @Test public void credentialsAndMalformedTextNeverBecomeClipboardCodes() {
        assertFalse(PairingCodePolicy.available(null, 400, 100));
        assertFalse(PairingCodePolicy.available("", 400, 100));
        assertFalse(PairingCodePolicy.available("device-bearer-token-123456789", 400, 100));
        assertFalse(PairingCodePolicy.available("ABCD 234567", 400, 100));
        assertFalse(PairingCodePolicy.available("abcd234567", 400, 100));
        assertFalse(PairingCodePolicy.available("ABCD012345", 400, 100));
    }
}
