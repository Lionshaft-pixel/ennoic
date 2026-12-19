"""Public settings visual/security check against disposable loopback fixtures only."""
import json,logging,os,sys,re
from pathlib import Path
from threading import Thread
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]

def main():
 import dotenv
 dotenv.load_dotenv=lambda *a,**k:False
 for key in list(os.environ):
  if key.startswith(('ENNOIC_','GOOGLE_','GROQ_','PADDLE_','RAZORPAY_','SMTP_','RESEND_')) or key in {'DATABASE_URL','DISCORD_WEBHOOK_URL'}:os.environ.pop(key,None)
 os.environ['ENNOIC_SECRET_KEY']='local-public-browser-fixture-not-production-2026'
 from test_reminder_public import PublicReminders
 from playwright.sync_api import sync_playwright,expect
 from werkzeug.serving import make_server,WSGIRequestHandler
 import app
 class QuietHandler(WSGIRequestHandler):
  def log(self,*args,**kwargs):pass
 fixture=PublicReminders();server=None
 with patch('requests.sessions.Session.request',side_effect=AssertionError('External API forbidden')):
  try:
   fixture.setUp();app.app.config['WTF_CSRF_ENABLED']=True
   server=make_server('127.0.0.1',0,app.app,request_handler=QuietHandler,threaded=True);thread=Thread(target=server.serve_forever,daemon=True);thread.start()
   origin=f'http://127.0.0.1:{server.server_port}'
   with sync_playwright() as pw:
    try:browser=pw.chromium.launch(headless=True)
    except Exception:browser=pw.chromium.launch(channel='msedge',headless=True)
    context=browser.new_context(timezone_id='Asia/Kolkata')
    context.route('**/*',lambda r:r.continue_() if r.request.url.startswith(origin+'/') else r.abort())
    page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(origin+'/app');token=page.locator('meta[name="csrf-token"]').get_attribute('content')
    assert context.request.post(origin+'/auth/login',form={'email':fixture.user['email'],'password':'fixture-password-123','csrf_token':token},max_redirects=0).status==302
    page.goto(origin+'/settings');page.locator('[data-section="reminders"]').click()
    expect(page.locator('#reminder-zone-label')).to_contain_text(re.compile(r'Asia/(Kolkata|Calcutta)'))
    assert page.locator('#reminder-mode').count()==0
    assert page.locator('#reminder-zone').count()==0
    assert page.locator('#reminder-delay').count()==0
    page.locator('#reminder-calls').uncheck();page.locator('#reminder-intensity').select_option('gentle');page.locator('#reminder-add-block').click()
    page.locator('#reminder-preferences button[type="submit"]').click();expect(page.locator('#reminder-feedback')).to_contain_text('Preferences saved')
    expect(page.locator('#reminder-intensity')).to_have_value('gentle')
    for width in (1280,390):
     page.set_viewport_size({'width':width,'height':844})
     assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'),'Horizontal overflow'
     for checkbox in page.locator('[data-settings-panel="reminders"] input[type="checkbox"]:visible').all():
      size=checkbox.bounding_box();assert size and 16<=size['width']<=20 and 16<=size['height']<=20
     assert page.locator('#reminder-enabled').evaluate('(e)=>getComputedStyle(e).accentColor')=='rgb(167, 139, 250)'
     page.screenshot(path=str(ROOT/f'instance/public-settings-{width}.png'),full_page=True)
    page.locator('#reminder-calls').check();page.locator('#reminder-preferences button[type="submit"]').click();expect(page.locator('#reminder-feedback')).to_contain_text('confirm call consent')
    page.locator('#reminder-consent').check();page.locator('#reminder-preferences button[type="submit"]').click();expect(page.locator('#reminder-feedback')).to_contain_text('Preferences saved')
    page.locator('#reminder-stop-calls').click();expect(page.locator('#reminder-feedback')).to_contain_text('Calls are off')
    expect(page.locator('#reminder-enabled')).to_be_checked()
    assert context.request.post(origin+'/api/reminders/settings',data={'enabled':False}).status==400
    assert not errors,errors
    browser.close()
    print(json.dumps({'passed':True,'checks':['public nontechnical settings','automatic timezone','saving quiet hours/intensity','checkbox parity','desktop/mobile no overflow','explicit call consent','immediate off','CSRF','no JavaScript errors'],'real_calls':0,'provider_requests':0}))
  finally:
   if server:server.shutdown();thread.join(timeout=10)
   fixture.doCleanups()
if __name__=='__main__':main()
