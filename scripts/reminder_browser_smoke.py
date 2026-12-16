"""Local Chromium settings/CSRF smoke test; no non-loopback requests allowed."""
import json
import logging
import os
from pathlib import Path
import sys
from threading import Thread
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]


def main():
    import dotenv
    dotenv.load_dotenv=lambda *a,**k:False
    for key in list(os.environ):
        if key.startswith(('ENNOIC_','GOOGLE_','GROQ_','PADDLE_','RAZORPAY_','SMTP_','RESEND_')) or key in {'DATABASE_URL','DISCORD_WEBHOOK_URL'}:
            os.environ.pop(key,None)
    os.environ['ENNOIC_SECRET_KEY']='local-reminder-browser-fixture-only-2026'
    from test_reminders import ReminderTests
    from playwright.sync_api import sync_playwright,expect
    from werkzeug.serving import make_server,WSGIRequestHandler
    import app
    class QuietHandler(WSGIRequestHandler):
        def log(self,*args,**kwargs):pass
    fixture=ReminderTests();server=None
    with patch('requests.sessions.Session.request',side_effect=AssertionError('External API forbidden in browser smoke')):
        try:
            fixture.setUp();task,cycle=fixture.cycle('Browser fixture task')
            app.app.config['WTF_CSRF_ENABLED']=True
            logging.getLogger('werkzeug').setLevel(logging.ERROR)
            server=make_server('127.0.0.1',0,app.app,request_handler=QuietHandler)
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            origin=f'http://127.0.0.1:{server.server_port}'
            with sync_playwright() as playwright:
                try:browser=playwright.chromium.launch(headless=True)
                except Exception:browser=playwright.chromium.launch(channel='msedge',headless=True)
                context=browser.new_context()
                context.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                page=context.new_page();errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
                page.goto(origin+'/app');token=page.locator('meta[name="csrf-token"]').get_attribute('content')
                response=context.request.post(origin+'/auth/login',form={'email':fixture.user['email'],'password':'fixture-password-123','csrf_token':token})
                assert response.ok
                page.goto(origin+'/settings');page.locator('[data-section="reminders"]').click()
                expect(page.locator('#reminder-mode')).to_contain_text('External delivery: disabled')
                expect(page.locator('#reminder-tasks')).to_contain_text('Browser fixture task')
                page.locator('#reminder-calls').uncheck();page.locator('#reminder-zone').fill('Asia/Kolkata')
                page.locator('#reminder-add-block').click();page.locator('#reminder-preferences button[type="submit"]').click()
                expect(page.locator('#reminder-feedback')).to_contain_text('Settings saved')
                expect(page.locator('#reminder-calls')).not_to_be_checked()
                expect(page.locator('#reminder-zone')).to_have_value('Asia/Kolkata')
                expect(page.locator('#reminder-tasks button').first).to_have_text('Arm reminder')
                page.get_by_role('button',name='Schedule a fresh reminder').click()
                expect(page.locator('#reminder-feedback')).to_contain_text('Fresh reminder scheduled')
                page.screenshot(path=str(ROOT/'instance/reminder-integration/settings-browser.png'),full_page=True)
                for width in (1280, 390):
                    page.set_viewport_size({'width':width,'height':844})
                    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), 'Horizontal settings overflow'
                    for checkbox in page.locator('[data-settings-panel="reminders"] input[type="checkbox"]').all():
                        size=checkbox.bounding_box()
                        assert size and 16<=size['width']<=20 and 16<=size['height']<=20, 'Checkbox size must match settings controls'
                    assert page.locator('#reminder-enabled').evaluate('(element)=>getComputedStyle(element).accentColor')=='rgb(167, 139, 250)'
                    page.screenshot(path=str(ROOT/f'instance/reminder-integration/settings-{width}.png'),full_page=True)
                page.locator('#reminder-stop-calls').click()
                expect(page.locator('#reminder-feedback')).to_contain_text('Calls stopped and consent revoked')
                expect(page.locator('#reminder-enabled')).to_be_checked()
                assert context.request.post(origin+'/api/reminders/settings',data={'enabled':False}).status==400
                # Separate account cannot reveal settings via DOM or direct API.
                other=browser.new_context()
                other.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                other_page=other.new_page();other_page.goto(origin+'/app')
                token=other_page.locator('meta[name="csrf-token"]').get_attribute('content')
                other.request.post(origin+'/auth/login',form={'email':fixture.other['email'],'password':'fixture-password-123','csrf_token':token})
                other_page.goto(origin+'/settings');expect(other_page.locator('[data-section="reminders"]')).to_have_count(0)
                assert other.request.get(origin+'/api/reminders/settings').status==404
                assert not errors,errors
                print(json.dumps({'browser':'Chromium','checks':['gated UI','disabled delivery feedback','settings save','quiet interval','task disarm on change','desktop/mobile checkbox size and purple accent','no horizontal overflow','immediate call stop preserves normal reminders','CSRF rejection','other-account exclusion','no JavaScript errors'],'database':'temporary','real_calls':0,'real_notifications':0},indent=2))
                browser.close()
        finally:
            if server:server.shutdown();thread.join(timeout=10)
            fixture.doCleanups()


if __name__=='__main__':main()
