import os
import traceback
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import requests

import app


class AccountEmailDeliveryTests(unittest.TestCase):
    def setUp(self):
        # Isolate all providers from local credentials. Every transport is mocked.
        environment = {
            name: "" for name in os.environ
            if name.startswith(("BREVO_", "RESEND_", "SMTP_", "ENNOIC_SMTP_"))
            or name == "ENNOIC_EMAIL_FROM"
        }
        environment.update({
            "BREVO_API_KEY": "private-brevo-key",
            "ENNOIC_PUBLIC_ORIGIN": "https://ennoic.example.com",
        })
        environment_patch = patch.dict(os.environ, environment)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        post_patch = patch("app.requests.post", return_value=SimpleNamespace(status_code=201))
        self.post = post_patch.start()
        self.addCleanup(post_patch.stop)
        smtp_patch = patch("app.smtplib.SMTP")
        self.smtp = smtp_patch.start()
        self.addCleanup(smtp_patch.stop)
        ssl_patch = patch("app.smtplib.SMTP_SSL")
        self.smtp_ssl = ssl_patch.start()
        self.addCleanup(ssl_patch.stop)

    def test_brevo_key_alone_configures_account_delivery(self):
        self.assertTrue(app._email_delivery_configured())
        with patch.dict(os.environ, {"BREVO_API_KEY": ""}):
            self.assertFalse(app._email_delivery_configured())
            self.assertFalse(app._send_account_email("recipient@example.com", "Verify", "Body"))
        self.post.assert_not_called()
        self.smtp.assert_not_called()

    def test_brevo_success_uses_verified_sender_and_stops_before_fallbacks(self):
        body = "Verify <your> account & continue:\n\nhttps://ennoic.example.com/auth/verify/private-token\n"
        with patch.dict(os.environ, {
            "RESEND_API_KEY": "private-resend-key", "RESEND_FROM_EMAIL": "fallback@example.com",
            "SMTP_HOST": "smtp.example.com", "SMTP_FROM_EMAIL": "smtp@example.com",
        }):
            self.assertTrue(app._send_account_email("recipient@example.com", "Verify account", body))
        self.post.assert_called_once()
        call = self.post.call_args
        self.assertEqual(call.args, ("https://api.brevo.com/v3/smtp/email",))
        self.assertEqual(call.kwargs["headers"]["api-key"], "private-brevo-key")
        self.assertEqual(call.kwargs["timeout"], 15)
        self.assertFalse(call.kwargs["allow_redirects"])
        payload = call.kwargs["json"]
        self.assertEqual(payload["sender"], {"name": "Ennoic", "email": "ennoic.app@gmail.com"})
        self.assertEqual(payload["to"], [{"email": "recipient@example.com"}])
        self.assertEqual(payload["subject"], "Verify account")
        self.assertEqual(payload["textContent"], body)
        self.assertIn("Verify &lt;your&gt; account &amp; continue:", payload["htmlContent"])
        self.assertIn('<a href="https://ennoic.example.com/auth/verify/private-token">', payload["htmlContent"])
        self.smtp.assert_not_called()
        self.smtp_ssl.assert_not_called()

    def test_brevo_reset_preserves_html_and_link_with_hosted_logo(self):
        html = '<img src="cid:ennoic-logo"><a href="https://ennoic.example.com/auth/password-reset/private-token">Reset</a>'
        self.assertTrue(app._send_account_email(
            "recipient@example.com", "Reset password", "Reset with private-token", html_body=html,
            inline_images=(("ennoic-logo", os.path.join(app.app.static_folder, "email", "ennoic-logo.png"), "png"),),
        ))
        payload = self.post.call_args.kwargs["json"]
        self.assertEqual(payload["htmlContent"], html.replace(
            "cid:ennoic-logo", "https://ennoic.example.com/static/email/ennoic-logo.png"
        ))
        self.assertNotIn("attachment", payload)

    def test_brevo_http_errors_are_sanitized_and_fall_back_to_resend(self):
        secrets = "private-brevo-key private-resend-key private-token private-recipient@example.com"
        for status in (302, 400, 401, 403, 429, 500, 503):
            with self.subTest(status=status), patch.dict(os.environ, {
                "RESEND_API_KEY": "private-resend-key", "RESEND_FROM_EMAIL": "fallback@example.com",
            }), self.assertLogs(app.app.logger, level="ERROR") as logs:
                self.post.reset_mock()
                self.post.side_effect = [
                    SimpleNamespace(status_code=status, text=secrets), SimpleNamespace(status_code=200),
                ]
                self.assertTrue(app._send_account_email(
                    "private-recipient@example.com", "Verify", "private-token"
                ))
            self.assertEqual([call.args[0] for call in self.post.call_args_list], [
                "https://api.brevo.com/v3/smtp/email", "https://api.resend.com/emails",
            ])
            resend = self.post.call_args.kwargs
            self.assertEqual(resend["headers"]["Authorization"], "Bearer private-resend-key")
            self.assertEqual(resend["json"]["text"], "private-token")
            diagnostic = "\n".join(logs.output)
            self.assertIn(f"provider=brevo stage=send status_code={status}", diagnostic)
            for secret in secrets.split():
                self.assertNotIn(secret, diagnostic)
        self.smtp.assert_not_called()

    def test_network_failure_falls_back_to_smtp_without_logging_exception_contents(self):
        for error in (requests.Timeout, requests.ConnectionError):
            with self.subTest(error=error.__name__), patch.dict(os.environ, {
                "SMTP_HOST": "smtp.example.com", "SMTP_FROM_EMAIL": "smtp@example.com",
                "SMTP_PORT": "587", "SMTP_USE_SSL": "false",
            }), self.assertLogs(app.app.logger, level="ERROR") as logs:
                self.post.side_effect = error("private-brevo-key private-token")
                self.smtp.reset_mock()
                self.assertTrue(app._send_account_email("recipient@example.com", "Verify", "private-token"))
            message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
            self.assertEqual(message["From"], "smtp@example.com")
            self.assertIn("private-token", message.get_content())
            diagnostic = "\n".join(logs.output)
            self.assertIn(f"provider=brevo stage=request error_type={error.__name__}", diagnostic)
            self.assertNotIn("private-brevo-key", diagnostic)
            self.assertNotIn("private-token", diagnostic)

    def test_both_api_failures_fall_back_to_smtp_and_preserve_inline_images(self):
        with patch.dict(os.environ, {
            "RESEND_API_KEY": "private-resend-key", "RESEND_FROM_EMAIL": "fallback@example.com",
            "SMTP_HOST": "smtp.example.com", "SMTP_FROM_EMAIL": "smtp@example.com",
            "SMTP_PORT": "587", "SMTP_USE_SSL": "false",
        }), self.assertLogs(app.app.logger, level="ERROR"):
            self.post.side_effect = [SimpleNamespace(status_code=500), requests.Timeout("private-resend-key")]
            self.assertTrue(app._send_account_email(
                "recipient@example.com", "Reset", "private-token", html_body='<img src="cid:ennoic-logo">',
                inline_images=(("ennoic-logo", os.path.join(app.app.static_folder, "email", "ennoic-logo.png"), "png"),),
            ))
        resend = self.post.call_args.kwargs["json"]
        self.assertEqual(resend["html"], '<img src="cid:ennoic-logo">')
        self.assertEqual(resend["attachments"][0]["content_id"], "ennoic-logo")
        message = self.smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertTrue(any(part["Content-ID"] == "<ennoic-logo>" for part in message.walk()))

    def test_exhausted_api_transports_raise_sanitized_error(self):
        with patch.dict(os.environ, {
            "RESEND_API_KEY": "private-resend-key", "RESEND_FROM_EMAIL": "fallback@example.com",
        }), self.assertLogs(app.app.logger, level="ERROR") as logs:
            self.post.side_effect = [
                requests.Timeout("private-brevo-key private-token"),
                requests.ConnectionError("private-resend-key private-token"),
            ]
            recipient, subject, body = "private-recipient@example.com", "Verify", "private-token"
            try:
                app._send_account_email(recipient, subject, body)
            except OSError as error:
                diagnostic = "\n".join(logs.output) + "".join(traceback.format_exception(error))
                self.assertEqual(str(error), "Email delivery failed.")
            else:
                self.fail("Delivery failure must be reported to the token email flow")
        for secret in ("private-brevo-key", "private-resend-key", "private-token", "private-recipient"):
            self.assertNotIn(secret, diagnostic)


if __name__ == "__main__":
    unittest.main()
