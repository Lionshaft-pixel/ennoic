package com.ennoic.app.reminders;
import org.junit.Test;
import static org.junit.Assert.*;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public class InvitationSignatureTest {
    @Test public void authenticPayloadPassesButChangedPayloadAndOtherServerFail() throws Exception {
        KeyPairGenerator generator = KeyPairGenerator.getInstance("RSA"); generator.initialize(2048);
        KeyPair server = generator.generateKeyPair(), attacker = generator.generateKeyPair();
        String body = "{\"type\":\"invite\",\"device_id\":\"own-device\",\"exp\":130}";
        Signature signer = Signature.getInstance("SHA256withRSA"); signer.initSign(server.getPrivate());
        signer.update(body.getBytes(StandardCharsets.UTF_8));
        String signature = Base64.getEncoder().encodeToString(signer.sign());
        String publicKey = Base64.getEncoder().encodeToString(server.getPublic().getEncoded());
        assertTrue(InvitationSignature.valid(publicKey, body, signature));
        assertFalse(InvitationSignature.valid(publicKey, body.replace("own-device", "other-device"), signature));
        assertFalse(InvitationSignature.valid(publicKey, body.replace("130", "999"), signature));
        assertFalse(InvitationSignature.valid(Base64.getEncoder().encodeToString(attacker.getPublic().getEncoded()), body, signature));
        assertFalse(InvitationSignature.valid(publicKey, body, "not-a-signature"));
    }
    @Test public void malformedAndOversizedMessagesFailClosed() {
        assertFalse(InvitationSignature.valid(null, "{}", ""));
        assertFalse(InvitationSignature.valid("bad-key", "{}", "bad-signature"));
        assertFalse(InvitationSignature.valid("", new String(new char[2049]), ""));
    }
}
