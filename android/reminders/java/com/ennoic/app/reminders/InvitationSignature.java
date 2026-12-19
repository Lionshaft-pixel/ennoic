package com.ennoic.app.reminders;

import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.interfaces.RSAPublicKey;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;

/** Pure verification shared by the FCM receiver and JVM authenticity tests. */
@androidx.annotation.RequiresApi(26)
public final class InvitationSignature {
    private InvitationSignature() {}
    public static boolean valid(String publicKey, String body, String signature) {
        if (publicKey == null || body == null || signature == null || publicKey.length() > 2048
                || body.length() > 2048 || signature.length() > 1024) return false;
        try {
            RSAPublicKey key = (RSAPublicKey) KeyFactory.getInstance("RSA").generatePublic(
                new X509EncodedKeySpec(Base64.getDecoder().decode(publicKey)));
            if (key.getModulus().bitLength() < 2048) return false;
            Signature verifier = Signature.getInstance("SHA256withRSA"); verifier.initVerify(key);
            verifier.update(body.getBytes(StandardCharsets.UTF_8));
            return verifier.verify(Base64.getDecoder().decode(signature));
        } catch (Exception invalid) { return false; }
    }
}
