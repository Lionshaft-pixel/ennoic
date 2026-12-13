(() => {
  "use strict";
  if (window.__ennoicPwaStarted || !window.isSecureContext) return;
  window.__ennoicPwaStarted = true;
  let installPrompt = null;
  let iosHelpExpanded = false;
  let androidHelpExpanded = false;
  const displayMode = window.matchMedia("(display-mode: standalone)");
  const isInstalled = () => displayMode.matches || navigator.standalone === true;
  // A presentation preference only: /app and shared session cookies are not
  // evidence of installation. Reapply after the saved auth/landing replaces HTML.
  function syncInstalledMode() {
    document.documentElement.classList.toggle("ennoic-installed", isInstalled());
  }
  syncInstalledMode();
  // Upgrade older installations whose saved start URL is still '/'. New PWAs
  // and the TWA use /app explicitly; ordinary browser visits keep their landing.
  let legacyAndroidLaunch = false;
  try {
    const referrer = new URL(document.referrer);
    legacyAndroidLaunch = referrer.protocol === "android-app:" && referrer.hostname === "com.ennoic.app";
  } catch { /* Most browser visits have no referrer. */ }
  if (window.location.pathname === "/" && (isInstalled() || legacyAndroidLaunch)) {
    window.location.replace("/app" + window.location.search + window.location.hash);
    return;
  }
  const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
    || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const isAndroid = !isIOS && /Android/i.test(navigator.userAgent);

  function renderInstallOption() {
    const host = document.querySelector("[data-pwa-install-slot]");
    if (!host) return;
    host.replaceChildren();
    host.hidden = isInstalled() || (!installPrompt && !isIOS && !isAndroid);
    if (host.hidden) return;
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.ennoicPwaAction = isIOS ? "ios-help" : installPrompt ? "install" : "android-help";
    button.textContent = isIOS ? "Add to Home Screen" : "Install Web App";
    host.append(button);
    if (isIOS) {
      const instructions = document.createElement("p");
      instructions.id = "ennoic-ios-install-help";
      instructions.hidden = !iosHelpExpanded;
      instructions.textContent = "In Safari, tap Share, then Add to Home Screen. Keep Open as Web App enabled if shown, then tap Add. If you're using another browser, open this page in Safari first.";
      button.setAttribute("aria-controls", instructions.id);
      button.setAttribute("aria-expanded", String(iosHelpExpanded));
      host.append(instructions);
    }
    if (isAndroid) {
      if (!installPrompt) {
        const instructions = document.createElement("p");
        instructions.id = "ennoic-android-install-help";
        instructions.hidden = !androidHelpExpanded;
        instructions.textContent = "Open Ennoic in Chrome and use its menu to choose Install app or Add to Home screen, if available.";
        button.setAttribute("aria-controls", instructions.id);
        button.setAttribute("aria-expanded", String(androidHelpExpanded));
        host.append(instructions);
      }
      const download = document.createElement("a");
      download.className = "ennoic-apk-download";
      download.textContent = "Download for Android";
      download.href = "/downloads/ennoic-0.3.1.apk";
      download.download = "ennoic-0.3.1.apk";
      download.setAttribute("aria-describedby", "ennoic-android-release-help");
      // Same-origin native download; no login, pop-up or JavaScript handoff.
      // This exact signed file was checked before enabling the public link.
      host.append(download);
      const help = document.createElement("p");
      help.id = "ennoic-android-release-help";
      help.textContent = host.dataset.pwaLanding === "true"
        ? "Android may show a Google Play Protect warning because Ennoic isn't available on the Play Store yet. Download the APK, open it, and follow Android's installation prompts. Only proceed if you've verified the download is from Ennoic's official website."
        : "APK v0.3.1 requires Android 7.0 or later. Open the downloaded file, review Android’s installation and security prompts, and allow installation from your browser only if you trust the source. Android or Play Protect may warn or block installation. The Back-after-Google-sign-in issue remains open; physical-device testing is pending.";
      host.append(help);
      const notes = document.createElement("a");
      notes.href = "/downloads/ennoic-0.3.1.txt";
      notes.textContent = "Release notes & SHA-256 checksum";
      host.append(notes);
    }
  }

  // The landing renderer can recreate nodes while mounting. Delegation survives
  // both its rendering and the saved-page document replacement.
  document.addEventListener("click", async (event) => {
    const button = event.target instanceof Element
      ? event.target.closest("button[data-ennoic-pwa-action]") : null;
    if (!button || !button.closest("[data-pwa-install-slot]")) return;
    if (button.dataset.ennoicPwaAction === "android-help") {
      androidHelpExpanded = !androidHelpExpanded;
      const instructions = document.getElementById("ennoic-android-install-help");
      if (instructions) instructions.hidden = !androidHelpExpanded;
      button.setAttribute("aria-expanded", String(androidHelpExpanded));
      return;
    }
    if (button.dataset.ennoicPwaAction === "ios-help") {
      iosHelpExpanded = !iosHelpExpanded;
      const instructions = document.getElementById("ennoic-ios-install-help");
      if (instructions) instructions.hidden = !iosHelpExpanded;
      button.setAttribute("aria-expanded", String(iosHelpExpanded));
      return;
    }
    const prompt = installPrompt;
    installPrompt = null;
    button.disabled = true;
    try {
      if (prompt) {
        await prompt.prompt();
        await prompt.userChoice;
      }
    } catch (error) {
      console.info("Ennoic installation was not completed.");
    } finally {
      renderInstallOption();
    }
  }, true);

  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    installPrompt = event;
    renderInstallOption();
  });
  window.addEventListener("appinstalled", () => {
    installPrompt = null;
    renderInstallOption();
  });
  displayMode.addEventListener?.("change", () => {
    syncInstalledMode();
    renderInstallOption();
  });
  // The saved landing/auth bundles replace the DOM, but window listeners survive.
  window.addEventListener("ennoic:page-ready", () => {
    syncInstalledMode();
    renderInstallOption();
  });
  window.addEventListener("pageshow", syncInstalledMode);
  renderInstallOption();

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/service-worker.js", {scope: "/", updateViaCache: "none"})
      .then((registration) => {
        const checkForUpdate = () => registration.update().catch(() => {});
        checkForUpdate();
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "visible") checkForUpdate();
        });
        window.addEventListener("online", checkForUpdate);
      })
      .catch(() => console.info("Ennoic offline support is unavailable in this browser session."));
  }
})();
