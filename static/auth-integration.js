"use strict";

const integrationScript = document.currentScript;
const authContext = JSON.parse(decodeURIComponent(integrationScript.dataset.authContext));
const card = document.querySelector('section[aria-label="Account access"]');
const csrfToken = authContext.csrfToken;

function addMessage(container, message, isError) {
  if (!message) return;
  const notice = document.createElement("p");
  notice.setAttribute("role", isError ? "alert" : "status");
  notice.dataset.authMessage = isError ? "error" : "notice";
  notice.textContent = message;
  notice.style.cssText = [
    "margin: 0 0 16px",
    "padding: 11px 14px",
    "border: 1px solid " + (isError ? "rgba(255, 128, 118, 0.5)" : "rgba(255, 206, 160, 0.4)"),
    "border-radius: 12px",
    "background: " + (isError ? "rgba(100, 22, 18, 0.45)" : "rgba(255, 206, 160, 0.1)"),
    "color: #fff",
    "font-size: 14px",
    "line-height: 1.45",
  ].join(";");
  container.insertBefore(notice, container.firstChild);
}

function closeModal(overlay) {
  overlay.remove();
  overlay.authReturnFocus?.focus();
}

function openEmailModal({ title, action, submitLabel }) {
  const overlay = document.createElement("div");
  overlay.authReturnFocus = document.activeElement;
  overlay.style.cssText = "position:fixed;inset:0;z-index:10000;display:grid;place-items:center;padding:20px;background:rgba(0,0,0,.72)";
  const dialog = document.createElement("section");
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-modal", "true");
  dialog.setAttribute("aria-label", title);
  dialog.style.cssText = "width:min(100%,420px);padding:28px;border:1px solid rgba(255,190,120,.35);border-radius:24px;background:#180803;color:#fff;box-shadow:0 30px 80px rgba(0,0,0,.55)";

  const heading = document.createElement("h2");
  heading.textContent = title;
  heading.style.cssText = "margin:0 0 18px;font:italic 400 36px/1.1 'Instrument Serif',Georgia,serif";

  const form = document.createElement("form");
  form.method = "post";
  form.action = action;
  form.style.cssText = "display:flex;flex-direction:column;gap:12px";
  const token = document.createElement("input");
  token.type = "hidden";
  token.name = "csrf_token";
  token.value = csrfToken;
  const label = document.createElement("label");
  label.htmlFor = "auth-email-action";
  label.textContent = "Email";
  label.style.cssText = "font-size:13px;font-weight:600;color:rgba(255,238,226,.92)";
  const email = document.createElement("input");
  email.id = "auth-email-action";
  email.name = "email";
  email.type = "email";
  email.autocomplete = "email";
  email.maxLength = 254;
  email.required = true;
  email.value = card.querySelector("#email")?.value || "";
  email.style.cssText = "height:48px;box-sizing:border-box;padding:0 16px;border-radius:14px;border:1px solid rgba(255,206,160,.3);background:rgba(8,3,1,.55);color:#fff;font-family:inherit;font-size:16px";
  const controls = document.createElement("div");
  controls.style.cssText = "display:flex;gap:10px;margin-top:6px";
  const submit = document.createElement("button");
  submit.type = "submit";
  submit.textContent = submitLabel;
  submit.style.cssText = "flex:1;height:48px;border:0;border-radius:999px;background:#f6e73b;color:#1a1200;font-weight:700";
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = "Cancel";
  cancel.style.cssText = "height:48px;padding:0 18px;border:1px solid rgba(255,206,160,.4);border-radius:999px;background:transparent;color:#fff;font-weight:600";
  cancel.addEventListener("click", () => closeModal(overlay));
  controls.append(submit, cancel);
  form.append(token, label, email, controls);
  dialog.append(heading, form);
  overlay.append(dialog);
  overlay.addEventListener("click", (event) => {
    if (event.target === overlay) closeModal(overlay);
  });
  overlay.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeModal(overlay);
    } else if (event.key === "Tab") {
      if (event.shiftKey && document.activeElement === email) {
        event.preventDefault();
        cancel.focus();
      } else if (!event.shiftKey && document.activeElement === cancel) {
        event.preventDefault();
        email.focus();
      }
    }
  });
  document.body.append(overlay);
  email.focus();
}

function showResetForm() {
  if (!card || !authContext.resetToken) return;
  card.replaceChildren();
  const heading = document.createElement("h2");
  heading.textContent = "Choose a new password";
  heading.style.cssText = "margin:0 0 20px;font:italic 400 38px/1.08 'Instrument Serif',Georgia,serif;color:#fff";
  const form = document.createElement("form");
  form.method = "post";
  form.action = "/auth/password-reset/" + encodeURIComponent(authContext.resetToken);
  form.style.cssText = "display:flex;flex-direction:column;gap:12px";
  const token = document.createElement("input");
  token.type = "hidden";
  token.name = "csrf_token";
  token.value = csrfToken;
  const label = document.createElement("label");
  label.htmlFor = "new-auth-password";
  label.textContent = "New password";
  label.style.cssText = "font-size:13px;font-weight:600;color:rgba(255,238,226,.92)";
  const password = document.createElement("input");
  password.id = "new-auth-password";
  password.name = "password";
  password.type = "password";
  password.autocomplete = "new-password";
  password.minLength = 12;
  password.maxLength = 128;
  password.required = true;
  password.placeholder = "Use 12 to 128 characters";
  password.style.cssText = "height:48px;box-sizing:border-box;padding:0 16px;border-radius:14px;border:1px solid rgba(255,206,160,.3);background:rgba(8,3,1,.55);color:#fff;font-family:inherit;font-size:16px";
  const submit = document.createElement("button");
  submit.type = "submit";
  submit.textContent = "Change password";
  submit.style.cssText = "height:52px;margin-top:8px;border:0;border-radius:999px;background:#f6e73b;color:#1a1200;font-size:16px;font-weight:700";
  form.append(token, label, password, submit);
  card.append(heading, form);
  addMessage(card, authContext.error, true);
  addMessage(card, authContext.notice, false);
  password.focus();
}

if (card && authContext.resetToken) {
  showResetForm();
} else if (card) {
  const email = card.querySelector("#email");
  const password = card.querySelector("#password");
  const credentialForm = email?.closest("form");
  if (credentialForm && credentialForm.contains(password)) {
    // Submit the visible credential fields so browsers associate saved and
    // updated passwords with this form. Never copy a password into hidden inputs.
    credentialForm.method = "post";
    credentialForm.action = "/auth/continue";
    email.name = "email";
    email.autocomplete = "username";
    password.name = "password";
    password.autocomplete = authContext.activeForm === "register" ? "new-password" : "current-password";
    const token = credentialForm.querySelector('input[name="csrf_token"]') || document.createElement("input");
    token.type = "hidden";
    token.name = "csrf_token";
    token.value = csrfToken;
    credentialForm.append(token);
  }
  const passwordToggle = card.querySelector("[data-password-toggle]");
  if (password && passwordToggle) {
    passwordToggle.addEventListener("click", () => {
      const showPassword = password.type === "password";
      password.type = showPassword ? "text" : "password";
      passwordToggle.textContent = showPassword ? "Hide" : "Show";
      passwordToggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
    });
  }

  addMessage(card, authContext.error, true);
  addMessage(card, authContext.notice, false);

  // Verification is recovery for an attempted email flow, rather than another
  // sign-in method. The server sends this flag with the same generic response
  // for registration, unknown addresses, and incorrect passwords.
  if (authContext.verificationHelp) {
    const resend = document.createElement("button");
    resend.type = "button";
    resend.dataset.verificationHelp = "";
    resend.textContent = "Resend verification email";
    resend.style.cssText = "margin:12px 0;min-height:44px;padding:8px 0;border:0;background:transparent;color:#ffd9a8;font-family:inherit;font-size:13px;font-weight:600;line-height:1.4;text-align:left;text-decoration:underline;cursor:pointer";
    resend.addEventListener("click", () => openEmailModal({
      title: "Resend verification email",
      action: "/auth/resend-verification",
      submitLabel: "Send verification link",
    }));
    card.append(resend);
  }

  function ensureAuthMessages() {
    if (authContext.error && !card.querySelector('[data-auth-message="error"]')) {
      addMessage(card, authContext.error, true);
    }
    if (authContext.notice && !card.querySelector('[data-auth-message="notice"]')) {
      addMessage(card, authContext.notice, false);
    }
  }

  const linkObserver = new MutationObserver(() => {
    ensureAuthMessages();
  });
  linkObserver.observe(card, { childList: true, subtree: true });
  ensureAuthMessages();

  document.addEventListener("click", (event) => {
    const link = event.target instanceof Element ? event.target.closest("a") : null;
    if (!link || !card.contains(link)) return;
    const label = link.textContent.trim();
    if (label === "Forgot password?") {
      event.preventDefault();
      event.stopImmediatePropagation();
      openEmailModal({
        title: "Reset your password",
        action: "/auth/password-reset",
        submitLabel: "Send reset link",
      });
    }
  }, true);

  document.addEventListener("submit", (event) => {
    const visibleForm = event.target;
    if (
      !(visibleForm instanceof HTMLFormElement) ||
      !card.contains(visibleForm) ||
      !visibleForm.querySelector("#email") ||
      !visibleForm.querySelector("#password")
    ) return;
    event.preventDefault();
    event.stopImmediatePropagation();

    const email = visibleForm.querySelector("#email");
    const password = visibleForm.querySelector("#password");
    if (!email || !password || !email.value || !email.reportValidity()) return;
    if (!password.value || password.value.length > 128) {
      password.setCustomValidity("Enter a password using no more than 128 characters.");
      password.reportValidity();
      password.addEventListener("input", () => password.setCustomValidity(""), { once: true });
      return;
    }
    HTMLFormElement.prototype.submit.call(visibleForm);
  }, true);
}
