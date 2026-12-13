const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const test = require("node:test");

function setup() {
  const listeners = {}, timers = new Map();
  let nextTimer = 0;
  const button = {textContent: "Continue", disabled: false};
  const attributes = new Map();
  const form = {
    querySelectorAll: () => [button], getAttribute: name => attributes.get(name) ?? null,
    setAttribute: (name, value) => attributes.set(name, value), removeAttribute: name => attributes.delete(name),
    matches: () => true,
  };
  const input = {type: "password", value: "synthetic-private-password", disabled: false};
  const window = {addEventListener: (name, fn) => {listeners[name] = fn;}};
  const document = {addEventListener: (name, fn) => {listeners["document:" + name] = fn;}, getElementById: () => input};
  vm.runInNewContext(fs.readFileSync(require.resolve("../static/auth-forms.js"), "utf8"), {
    window, document, Map,
    setTimeout(fn) {const id = ++nextTimer; timers.set(id, fn); return id;}, clearTimeout(id) {timers.delete(id);},
  });
  return { api: window.EnnoicAuthForms, form, button, input, listeners, timers, attributes };
}

test("submit acknowledges once, keeps native fields usable and restores exact controls", () => {
  const s = setup();
  assert.equal(s.api.begin(s.form), true);
  assert.equal(s.api.begin(s.form), false);
  assert.equal(s.button.textContent, "Continuing...");
  assert.equal(s.button.disabled, true);
  assert.equal(s.input.disabled, false);
  assert.equal(s.attributes.get("aria-busy"), "true");
  s.api.end(s.form);
  assert.equal(s.button.textContent, "Continue");
  assert.equal(s.button.disabled, false);
  assert.equal(s.attributes.has("aria-busy"), false);
});

test("prevented local steps stay idle; duplicate native submission is canceled", () => {
  const s = setup();
  s.listeners.submit({target: s.form, defaultPrevented: true});
  assert.equal(s.button.disabled, false);
  s.listeners.submit({target: s.form, defaultPrevented: false});
  let canceled = false;
  s.listeners.submit({target: s.form, defaultPrevented: false, preventDefault() {canceled = true;}});
  assert.equal(canceled, true);
});

test("BFCache and canceled navigation timeout restore a usable form", () => {
  const s = setup();
  s.api.begin(s.form);
  s.listeners.pageshow();
  assert.equal(s.button.disabled, false);
  s.api.begin(s.form);
  [...s.timers.values()][0]();
  assert.equal(s.button.disabled, false);
});

test("password visibility has accessible state and preserves the exact field value", () => {
  const s = setup();
  const attributes = new Map([["aria-controls", "password"]]);
  const toggle = {getAttribute: name => attributes.get(name), setAttribute: (name, value) => attributes.set(name, value)};
  const event = {target: {closest: () => toggle}};
  s.listeners["document:click"](event);
  assert.equal(s.input.type, "text");
  assert.equal(attributes.get("aria-pressed"), "true");
  s.listeners["document:click"](event);
  assert.equal(s.input.type, "password");
  assert.equal(s.input.value.length, 26);
  assert.equal(attributes.get("aria-pressed"), "false");
});
