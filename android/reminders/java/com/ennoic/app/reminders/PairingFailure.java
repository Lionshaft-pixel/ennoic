package com.ennoic.app.reminders;

import java.net.SocketTimeoutException;

/** Fixed messages only: never display server bodies, credentials or exception text. */
final class PairingFailure {
    enum Stage { SERVER, STORAGE, TELECOM }
    private PairingFailure() {}
    static String message(Stage stage, Exception error, int status) {
        if (stage == Stage.TELECOM)
            return "Android Telecom registration failed before claiming the code. Calls remain disabled.";
        if (stage == Stage.STORAGE)
            return "Ennoic accepted pairing, but Android secure storage failed. Calls remain disabled. Start a fresh pairing when ready.";
        if (error instanceof SocketTimeoutException)
            return "Ennoic did not respond in time. Pairing outcome is uncertain; no automatic retry was sent. Calls remain disabled. Start a fresh pairing when ready.";
        if (status == 404)
            return "The pairing code expired or was already used. Start a fresh pairing and approve its new code.";
        if (status == 401 || status == 403)
            return "Pairing authorization was rejected. Sign in to your approved Ennoic account and start a fresh pairing.";
        if (status == 429)
            return "Pairing was rate limited. Wait at least one minute before starting a fresh pairing.";
        if (status != 0)
            return "Ennoic rejected pairing (HTTP " + status + "). Calls remain disabled. No automatic retry was sent.";
        return "Could not receive pairing confirmation from Ennoic. Check your connection. Calls remain disabled; start a fresh pairing when ready.";
    }
}
