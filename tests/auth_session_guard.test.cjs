const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

function setup({ authenticated = true, online = true, protectedPage = true } = {}) {
  const events = {}, requests = [], redirects = [];
  const window = {
    addEventListener(name, handler) { events[name] = handler; },
    location: { replace(path) { redirects.push(path); } },
  };
  const document = {
    visibilityState: 'visible',
    querySelector() { return { content: String(protectedPage) }; },
    addEventListener(name, handler) { events[name] = handler; },
  };
  vm.runInNewContext(fs.readFileSync(require.resolve('../static/auth-session.js'), 'utf8'), {
    window, document, async fetch(path, options) {
      requests.push({ path, options });
      if (!online) throw Error('offline');
      return { ok: true, async json() { return { authenticated }; } };
    },
  });
  return { events, requests, redirects, document };
}

test('restored private page checks the server without a cached auth response', async () => {
  const s = setup({ authenticated: false });
  s.events.pageshow({ persisted: true });
  await new Promise(setImmediate);
  assert.equal(s.requests[0].path, '/api/auth/me');
  assert.equal(s.requests[0].options.cache, 'no-store');
  assert.equal(s.requests[0].options.credentials, 'same-origin');
  assert.deepEqual(s.redirects, ['/login']);
});

test('fresh/public pages do not redirect or automatically start OAuth', async () => {
  const s = setup();
  s.events.pageshow({ persisted: false });
  assert.equal(s.requests.length, 0);
  s.events.visibilitychange();
  await new Promise(setImmediate);
  assert.equal(s.requests.length, 1);
  assert.deepEqual(s.redirects, []);
  const publicPage = setup({ protectedPage: false, authenticated: false });
  publicPage.events.pageshow({ persisted: true });
  assert.equal(publicPage.requests.length, 0);
});

test('offline failure and hidden tabs preserve existing offline/navigation behavior', async () => {
  const s = setup({ online: false });
  s.document.visibilityState = 'hidden';
  s.events.visibilitychange();
  assert.equal(s.requests.length, 0);
  s.document.visibilityState = 'visible';
  s.events.visibilitychange();
  await new Promise(setImmediate);
  assert.deepEqual(s.redirects, []);
});
