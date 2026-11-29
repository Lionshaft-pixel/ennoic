"use strict";
(() => {
  const name = document.getElementById("n");
  const form = document.getElementById("f");
  const go = document.getElementById("go");
  const skip = document.getElementById("skip");
  const feedback = document.getElementById("feedback");
  const heading = document.getElementById("t");
  const controls = document.querySelector("#s1 .rest");
  const skipAnimation = document.getElementById("skip-animation");
  const root = document.documentElement;
  // This welcome intentionally plays the supplied prototype's full sequence.
  // Skipping motion is an explicit page action, rather than an OS-level bypass.
  let reduce = false;
  let busy = false;
  let palette = 0;
  let paletteTarget = 0;
  let paletteFrame = null;
  let typingTimer = null;
  let cursorTimer = null;

  // Interpolate the shared palette, so both horizon layers and their glow move
  // continuously even when a name is pasted or typing changes direction.
  function setPalette(value, immediate = reduce) {
    if (value === paletteTarget && !immediate) return;
    paletteTarget = value;
    cancelAnimationFrame(paletteFrame);
    if (immediate) {
      palette = value; root.style.setProperty("--p", palette); return;
    }
    const from = palette;
    const start = performance.now();
    function step(now) {
      const progress = Math.min((now - start) / 1100, 1);
      palette = from + (value - from) * (1 - (1 - progress) ** 3);
      root.style.setProperty("--p", palette);
      if (progress < 1) paletteFrame = requestAnimationFrame(step);
    }
    paletteFrame = requestAnimationFrame(step);
  }

  function revealControls() {
    document.body.classList.add("ready");
    controls.inert = false;
    skipAnimation.hidden = true;
    name.focus();
  }

  function typeHeading() {
    const text = heading.textContent;
    heading.setAttribute("aria-label", text);
    const characters = [...text].map(character => {
      const span = document.createElement("span");
      span.className = "ch"; span.textContent = character;
      span.setAttribute("aria-hidden", "true");
      return span;
    });
    heading.replaceChildren(...characters);
    controls.inert = true;
    let index = 0;
    function step() {
      characters[index - 1]?.classList.remove("cur");
      if (index === characters.length) {
        revealControls();
        // Keep the prototype's final cursor briefly after the sentence lands.
        characters.at(-1)?.classList.add("cur");
        cursorTimer = setTimeout(() => characters.at(-1)?.classList.remove("cur"), 1600);
        return;
      }
      const character = characters[index++];
      character.classList.add("on", "cur");
      typingTimer = setTimeout(step, /[!?]/.test(character.textContent) ? 280 : 55);
    }
    typingTimer = setTimeout(step, 900);
  }

  function updateInput() {
    go.disabled = busy || !name.value.trim();
    setPalette(Math.min([...name.value.trim()].length / 3, 1));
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
      setPalette(1);
      document.body.classList.add("done"); name.blur();
      let left = false;
      function goToDashboard() {
        if (left) return;
        left = true;
        location.replace(data.next);
      }
      document.querySelector(".bar i").addEventListener("animationend", goToDashboard, {once: true});
      setTimeout(goToDashboard, 3800);
    } catch (error) {
      feedback.textContent = error.message;
      busy = false; go.disabled = !name.value.trim(); skip.disabled = false;
    }
  }
  form.addEventListener("submit", event => {event.preventDefault(); void submit(false);});
  skip.addEventListener("click", () => void submit(true));
  skipAnimation.addEventListener("click", () => {
    reduce = true;
    clearTimeout(typingTimer); clearTimeout(cursorTimer);
    document.body.classList.add("motion-reduced");
    document.body.classList.remove("intro");
    heading.querySelectorAll(".ch").forEach(character => {
      character.classList.add("on"); character.classList.remove("cur");
    });
    setPalette(paletteTarget, true);
    revealControls();
  });
  typeHeading();
  // Establish the lowered circle before releasing its entrance transition.
  document.querySelector(".arc").getBoundingClientRect();
  requestAnimationFrame(() => requestAnimationFrame(() => document.body.classList.remove("intro")));
  window.addEventListener("pagehide", () => {
    clearTimeout(typingTimer); clearTimeout(cursorTimer); cancelAnimationFrame(paletteFrame);
  });
  window.addEventListener("pageshow", event => {
    if (!event.persisted) return;
    heading.querySelectorAll(".ch").forEach(character => { character.classList.add("on"); character.classList.remove("cur"); });
    document.body.classList.remove("intro");
    revealControls(); setPalette(paletteTarget, true);
  });
})();
