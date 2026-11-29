"use strict";
(() => {
  const name = document.getElementById("n");
  const form = document.getElementById("f");
  const go = document.getElementById("go");
  const skip = document.getElementById("skip");
  const feedback = document.getElementById("feedback");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let busy = false;
  function updateInput() {
    go.disabled = busy || !name.value.trim();
    document.documentElement.style.setProperty("--p", Math.min([...name.value.trim()].length / 3, 1));
  }
  name.addEventListener("input", updateInput);
  window.addEventListener("pageshow", updateInput);
  updateInput();
  async function submit(skipped) {
    if (busy) return;
    busy = true; go.disabled = true; skip.disabled = true; feedback.textContent = "";
    try {
      const response = await fetch("/api/account/nickname", {
        method: "POST", credentials: "same-origin",
        headers: {"Content-Type": "application/json", "X-CSRFToken": document.querySelector('meta[name="csrf-token"]').content},
        body: JSON.stringify(skipped ? {skip: true} : {nickname: name.value.trim()}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "Couldn't save your nickname. Please try again.");
      if (skipped || reduce) { location.replace(data.next); return; }
      document.getElementById("hi").textContent = `Nice to meet you, ${data.nickname}.`;
      document.documentElement.style.setProperty("--p", 1);
      document.body.classList.add("done"); name.blur();
      setTimeout(() => location.replace(data.next), 3400);
    } catch (error) {
      feedback.textContent = error.message;
      busy = false; go.disabled = !name.value.trim(); skip.disabled = false;
    }
  }
  form.addEventListener("submit", event => {event.preventDefault(); void submit(false);});
  skip.addEventListener("click", () => void submit(true));
  requestAnimationFrame(() => requestAnimationFrame(() => {
    document.body.classList.remove("intro"); document.body.classList.add("ready"); name.focus();
  }));
})();
