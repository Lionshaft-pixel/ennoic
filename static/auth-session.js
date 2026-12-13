/* A restored document is not evidence that its authentication is still valid. */
(() => {
  "use strict";
  let checking = false;
  async function revalidate() {
    if (checking || document.visibilityState === "hidden"
      || document.querySelector('meta[name="ennoic-authenticated"]')?.content !== "true") return;
    checking = true;
    try {
      const response = await fetch("/api/auth/me", { credentials: "same-origin", cache: "no-store" });
      if (!response.ok) return;
      const state = await response.json();
      if (state.authenticated === false) window.location.replace("/login");
    } catch { /* Preserve existing offline recovery when the network is unavailable. */ }
    finally { checking = false; }
  }
  window.addEventListener("pageshow", event => { if (event.persisted) void revalidate(); });
  document.addEventListener("visibilitychange", () => { void revalidate(); });
})();
