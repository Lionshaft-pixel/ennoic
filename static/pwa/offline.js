"use strict";
window.addEventListener("online", () => {
  document.getElementById("network-status").textContent = "Connection restored. Tap Try again to return to Ennoic.";
});
window.addEventListener("offline", () => {
  document.getElementById("network-status").textContent = "You're offline. Check your connection and try again.";
});
