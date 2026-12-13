"""Server-side validity for signed authentication cookies, without storing tokens."""

import hashlib
import re

from flask.sessions import SecureCookieSessionInterface

import account_store

SESSION_KEY = "_auth_session"


def session_hash(value):
    if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9_-]{43}", value) is None:
        return None
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def forget_authentication(session):
    for key in ("_user_id", "_fresh", "_id", "account_auth_version", SESSION_KEY,
                "password_setup_grant"):
        session.pop(key, None)
    session["_remember"] = "clear"


class RevocableCookieSessionInterface(SecureCookieSessionInterface):
    def save_session(self, app, session, response):
        digest = session_hash(session.get(SESSION_KEY))
        if digest and session.get("_user_id") and self.should_set_cookie(app, session):
            if not account_store.auth_session_valid(session["_user_id"], digest):
                # A response that began before logout must not overwrite the
                # logout deletion (or a newer login) with its stale cookie.
                return
        super().save_session(app, session, response)
