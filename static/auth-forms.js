/* Progressive enhancement only: native POST fields and CSRF remain enabled. */
(() => {
  "use strict";
  if (window.EnnoicAuthForms) return;
  const pending = new Map();
  function end(form) {
    const state = pending.get(form);
    if (!state) return;
    clearTimeout(state.timer);
    state.buttons.forEach(({ button, text, disabled }) => {
      button.textContent = text;
      button.disabled = disabled;
    });
    if (state.busy === null) form.removeAttribute("aria-busy");
    else form.setAttribute("aria-busy", state.busy);
    pending.delete(form);
  }
  function begin(form) {
    if (pending.has(form)) return false;
    const buttons = [...form.querySelectorAll('button[type="submit"]')].map(button => ({
      button, text: button.textContent, disabled: button.disabled,
    }));
    const state = { buttons, busy: form.getAttribute("aria-busy"), timer: null };
    pending.set(form, state);
    form.setAttribute("aria-busy", "true");
    buttons.forEach(({ button }) => { button.disabled = true; button.textContent = "Continuing..."; });
    // Canceled navigation must not strand a usable native form indefinitely.
    state.timer = setTimeout(() => end(form), 30000);
    return true;
  }
  function addPasswordToggle(input) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "password-visibility";
    button.dataset.passwordToggle = "";
    button.setAttribute("aria-controls", input.id);
    button.setAttribute("aria-label", "Show password");
    button.setAttribute("aria-pressed", "false");
    button.textContent = "Show";
    input.insertAdjacentElement("afterend", button);
    return button;
  }
  window.EnnoicAuthForms = { begin, end, addPasswordToggle };
  // Bubbling runs after local validation/reveal handlers; it never submits a
  // prevented form. The credential integration calls begin before native submit.
  window.addEventListener("submit", event => {
    const form = event.target;
    if (event.defaultPrevented || !form.matches?.("[data-auth-submit]")) return;
    if (!begin(form)) event.preventDefault();
  });
  document.addEventListener("click", event => {
    const button = event.target.closest?.("[data-password-toggle]");
    if (!button) return;
    const input = document.getElementById(button.getAttribute("aria-controls"))
      || button.closest("form")?.querySelector('input[name="password"]');
    if (!input) return;
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    button.textContent = show ? "Hide" : "Show";
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    button.setAttribute("aria-pressed", String(show));
  });
  window.addEventListener("pageshow", () => { for (const form of pending.keys()) end(form); });
})();
