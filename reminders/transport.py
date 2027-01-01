"""Signed payloads and an explicitly armed FCM adapter. No import-time I/O."""
import base64
import json
import os
import time
import re
from pathlib import Path
from urllib.parse import urlsplit


def origin():
    value = os.environ.get("ENNOIC_REMINDER_ORIGIN", "").rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        raise RuntimeError("Configure a canonical reminder HTTPS origin.")
    return value


def encryption():
    from cryptography.fernet import Fernet
    return Fernet(os.environ["ENNOIC_REMINDER_ENCRYPTION_KEY"].encode())


def encrypt(value):
    return encryption().encrypt(value.encode()).decode()


def decrypt(value):
    return encryption().decrypt(value.encode()).decode()


def signing_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = serialization.load_pem_private_key(Path(os.environ["ENNOIC_REMINDER_SIGNING_KEY"]).read_bytes(), password=None)
    if not isinstance(key, rsa.RSAPrivateKey) or key.key_size < 2048:
        raise RuntimeError("Reminder signing requires RSA 2048 bits or stronger.")
    return key


def public_key():
    from cryptography.hazmat.primitives import serialization
    return base64.b64encode(signing_key().public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()


def sign(payload):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    body = json.dumps({"v": 2, "origin": origin(), "audio": "reminder_v1", **payload}, sort_keys=True, separators=(",", ":"))
    return {"body": body, "signature": base64.b64encode(signing_key().sign(body.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()}


class SimulationTransport:
    """Inject explicitly from tests/local simulation; never selected for live sends."""
    def __init__(self):
        self.messages = []

    def send(self, device, payload):
        self.messages.append({"device": device["id"], "payload": dict(payload)})


class InvalidDevice(Exception):
    """A definitive FCM rejection. Exception never includes provider/token data."""


def firebase_sender(device):
    """The shared POC broker is allowed only in an explicitly scoped owner pilot.

    This does not allow staging credentials, staging account data or unsigned POC
    payloads into the production integration. Ordinary/limited releases still
    require a separate Firebase project.
    """
    private_pilot = os.environ.get("ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT") == "true"
    from . import service
    import database
    with database.connection() as db:
        runtime_mode = service.mode(db)

    if runtime_mode == "owner_pilot":
        if not private_pilot:
            raise PermissionError("Owner-pilot sender requires the private Firebase pilot gate.")
        project = os.environ.get("ENNOIC_REMINDER_OWNER_PILOT_FIREBASE_PROJECT", "")
        credential_path = os.environ.get("ENNOIC_REMINDER_OWNER_PILOT_FCM_CREDENTIALS", "")
        if project != "ennoic-test":
            raise RuntimeError("Owner-pilot Firebase project must be ennoic-test.")
        if not credential_path:
            raise RuntimeError("Owner-pilot Firebase credentials are not configured.")
        if not re.fullmatch(r"[a-z][a-z0-9-]{4,62}", project):
            raise RuntimeError("Invalid owner-pilot Firebase project configuration.")
        from . import policy
        owners = {v.strip() for v in os.environ.get("ENNOIC_REMINDER_ACCOUNT_IDS", "").split(",") if v.strip()}
        if (not policy.enabled() or len(owners) != 1 or device.get("user_id") not in owners
                or origin() != "https://ennoic.onrender.com"):
            raise PermissionError("Shared Firebase requires an explicitly scoped single-owner pilot.")
        return project, credential_path, True

    project = os.environ.get("ENNOIC_REMINDER_FIREBASE_PROJECT", "")
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,62}", project):
        raise RuntimeError("Invalid Firebase project configuration.")
    if project == "ennoic-test":
        from . import policy
        owners = {v.strip() for v in os.environ.get("ENNOIC_REMINDER_ACCOUNT_IDS", "").split(",") if v.strip()}
        if (os.environ.get("ENNOIC_REMINDER_PRIVATE_FIREBASE_PILOT") != "true"
                or not policy.enabled() or len(owners) != 1 or device.get("user_id") not in owners
                or origin() != "https://ennoic.onrender.com" or runtime_mode != "owner_pilot"):
            raise PermissionError("Shared Firebase requires an explicitly scoped single-owner pilot.")
        raise PermissionError("Shared Firebase is forbidden outside owner-pilot mode.")
    return project, os.environ.get("ENNOIC_REMINDER_FCM_CREDENTIALS", ""), False


def firebase_project(device):
    """Compatibility helper returning the selected sender's Firebase project."""
    return firebase_sender(device)[0]


class FcmTransport:
    def send(self, device, payload):
        if os.environ.get("ENNOIC_REMINDER_SEND_APPROVED") != "true":
            raise PermissionError("External reminder delivery is not approved.")
        if payload["exp"] <= int(time.time()):
            raise RuntimeError("Expired payload; no network request made.")
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        project, credential_path, owner_pilot = firebase_sender(device)
        if not credential_path:
            raise RuntimeError("Firebase sender credentials are not configured.")
        credentials = service_account.Credentials.from_service_account_file(
            credential_path, scopes=["https://www.googleapis.com/auth/firebase.messaging"])
        if credentials.project_id != project:
            raise RuntimeError("Firebase project mismatch.")
        if owner_pilot and credentials.service_account_email != "ennoic-owner-pilot@ennoic-test.iam.gserviceaccount.com":
            raise PermissionError("A dedicated owner-pilot sender is required; staging credentials are forbidden.")
        data = sign(payload)
        with AuthorizedSession(credentials, refresh_timeout=5) as client:
            result = client.post(f"https://fcm.googleapis.com/v1/projects/{project}/messages:send", json={"message": {
                "token": decrypt(device["fcm"]), "data": data,
                "android": {"priority": "HIGH" if payload["type"] in {"invite", "reminder"} else "NORMAL",
                            "ttl": f"{max(0, payload['exp'] - payload['iat'])}s"}}}, timeout=5)
            if result.status_code != 200:
                # Do not log provider response bodies, FCM tokens or credentials.
                try:
                    codes = [entry.get("errorCode") for entry in result.json().get("error", {}).get("details", []) if isinstance(entry, dict)]
                except (ValueError, AttributeError):
                    codes = []
                if "UNREGISTERED" in codes or "SENDER_ID_MISMATCH" in codes:
                    raise InvalidDevice("Device registration rejected.")
                raise RuntimeError("Provider did not confirm delivery.")
