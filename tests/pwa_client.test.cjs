const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

const source = fs.readFileSync(require.resolve("../static/pwa/pwa.js"), "utf8");

function setup({ standalone = false, iosStandalone = false, pathname = "/app", userAgent = "", installSlot = false } = {}) {
  const events = {};
  const modeEvents = {};
  const documentEvents = [];
  const redirects = [];
  const host = { dataset: {}, children: [], replaceChildren() { this.children = []; }, append(node) { this.children.push(node); } };
  const mode = { matches: standalone, addEventListener: (name, fn) => { modeEvents[name] = fn; } };
  function root() {
    const classes = new Set();
    return { classes, classList: { toggle(name, enabled) { enabled ? classes.add(name) : classes.delete(name); } } };
  }
  const document = {
    documentElement: root(), referrer: "", querySelector: () => installSlot ? host : null,
    createElement: tag => ({ tag, dataset: {}, attributes: {}, setAttribute(name, value) { this.attributes[name] = value; } }),
    addEventListener: name => documentEvents.push(name),
  };
  const window = {
    isSecureContext: true, matchMedia: () => mode,
    addEventListener: (name, fn) => { events[name] = fn; },
    location: { pathname, search: "?source=icon", hash: "#chat", replace: url => redirects.push(url) },
  };
  vm.runInNewContext(source, { window, document, navigator: { standalone: iosStandalone, userAgent }, URL });
  return { window, document, mode, events, modeEvents, documentEvents, redirects, root, host };
}

test("visiting /app in a browser never opts into installed-only scroll policy", () => {
  const { document, documentEvents, redirects } = setup();
  assert.equal(document.documentElement.classes.has("ennoic-installed"), false);
  assert.deepEqual(redirects, []);
  assert.equal(documentEvents.some(name => name.startsWith("touch")), false);
});

test("installed mode follows actual display state and survives saved-document replacement/BFCache", () => {
  const env = setup({ standalone: true });
  assert.equal(env.document.documentElement.classes.has("ennoic-installed"), true);
  env.document.documentElement = env.root();
  env.events["ennoic:page-ready"]();
  assert.equal(env.document.documentElement.classes.has("ennoic-installed"), true);
  env.mode.matches = false;
  env.modeEvents.change();
  assert.equal(env.document.documentElement.classes.has("ennoic-installed"), false);
  env.mode.matches = true;
  env.events.pageshow();
  assert.equal(env.document.documentElement.classes.has("ennoic-installed"), true);
});

test("iOS standalone fallback applies the same policy and legacy root bridge stays local", () => {
  const app = setup({ iosStandalone: true });
  assert.equal(app.document.documentElement.classes.has("ennoic-installed"), true);
  const legacy = setup({ iosStandalone: true, pathname: "/" });
  assert.deepEqual(legacy.redirects, ["/app?source=icon#chat"]);
  assert.deepEqual(setup({ pathname: "/" }).redirects, []);
});

test("Android offers web installation and the verified public APK through a native link", () => {
  const env = setup({ userAgent: "Android", installSlot: true });
  assert.equal(env.host.hidden, false);
  const buttons = () => env.host.children.filter(node => node.tag === "button");
  assert.equal(buttons()[0].textContent, "Install Web App");
  assert.equal(buttons()[0].dataset.ennoicPwaAction, "android-help");
  const checkDownload = () => {
    const download = env.host.children.find(node => node.textContent === "Download for Android");
    assert.equal(download.tag, "a");
    assert.equal(download.href, "/downloads/ennoic-0.3.1.apk");
    assert.equal(download.download, "ennoic-0.3.1.apk");
    assert.equal(download.dataset.ennoicPwaAction, undefined);
    const help = env.host.children.find(node => node.id === "ennoic-android-release-help");
    assert.match(help.textContent, /Play Protect may warn or block/);
    assert.match(help.textContent, /Back-after-Google-sign-in issue remains open/);
    const notes = env.host.children.find(node => node.textContent === "Release notes & SHA-256 checksum");
    assert.equal(notes.href, "/downloads/ennoic-0.3.1.txt");
  };
  checkDownload();
  let prevented = false;
  env.events.beforeinstallprompt({ preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(buttons()[0].dataset.ennoicPwaAction, "install");
  checkDownload();
  env.events["ennoic:page-ready"]();
  checkDownload();
  env.mode.matches = true;
  env.modeEvents.change();
  assert.equal(env.host.hidden, true);
});

test("iOS receives only Add to Home Screen guidance; no APK control", () => {
  const { host } = setup({ userAgent: "iPhone", installSlot: true });
  const buttons = host.children.filter(node => node.tag === "button");
  assert.equal(buttons.length, 1);
  assert.equal(buttons[0].textContent, "Add to Home Screen");
  assert.equal(buttons[0].dataset.ennoicPwaAction, "ios-help");
  assert.match(host.children.find(node => node.tag === "p").textContent, /Safari.*Share.*Add to Home Screen/);
  assert.equal(host.children.some(node => node.tag === "a"), false);
});
