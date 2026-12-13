"""Render verification HTML at email client widths, without sending mail.

This checks browser layout and inline-style fallback, not Gmail's actual renderer.
Screenshots stay in ignored instance/email-qa. No real account/token is created.
"""
import base64
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import dotenv
from playwright.sync_api import sync_playwright, expect


def main():
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "BREVO_", "RESEND_", "SMTP_", "GOOGLE_", "PADDLE_")) or key == "DATABASE_URL":
            os.environ.pop(key, None)
    import app
    from flask import render_template
    output = ROOT / "instance/email-qa"
    output.mkdir(parents=True, exist_ok=True)
    with app.app.test_request_context():
        html = render_template("verification_email.html", verification_url="https://ennoic.example/auth/verify/" + "sample" * 60)
    logo = base64.b64encode((ROOT / "static/email/ennoic-logo.png").read_bytes()).decode()
    html = html.replace("cid:ennoic-logo", "data:image/png;base64," + logo)
    with sync_playwright() as playwright:
        edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
        browser = playwright.chromium.launch(**({"executable_path": str(edge)} if edge.exists() else {}))
        for width in (320, 375, 414, 768):
            page = browser.new_page(viewport={"width": width, "height": 950})
            page.set_content(html)
            button = page.get_by_role("link", name="Verify Email Address", exact=True)
            expect(button).to_be_visible()
            assert button.bounding_box()["height"] >= 44
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            expect(page.get_by_alt_text("Ennoic")).to_be_visible()
            expect(page.get_by_text("This link expires in one hour.", exact=False)).to_be_visible()
            page.screenshot(path=str(output / f"verification-{width}.png"), full_page=True)
            # Images can be blocked in mail clients: text/CTA must still work.
            page.get_by_alt_text("Ennoic").evaluate("e => e.remove()")
            expect(button).to_be_visible()
            page.close()
        browser.close()
    print("PASS: verification email at 320/375/414/768px; inline styles, long URL wrapping, 44px CTA, image-blocked fallback. Actual mail clients pending.")


if __name__ == "__main__":
    main()
