// Storyboard of the MegaLinter tour: every frame is computed from the captures of real runs
// (scene-data.js, written by render.py), then shown by ?frame=<index> or listed by ?list
"use strict";

const DATA = window.SCENE_DATA;
const NATIVE_COMMAND = "npx mega-linter-runner@beta --native";
const CAPTIONS = {
  native:
    "<b>Native mode</b> <i>beta</i> · 7 linters in 8 seconds on your machine, no Docker",
  pr: "<b>In your CI</b> · MegaLinter reports on the pull request",
  agent:
    "<b>Your coding agent</b> · fixes the errors, then runs MegaLinter again",
};

function prompt(text, cursor) {
  return `<span class="prompt">$</span> ${text}${cursor ? '<span class="cursor"> </span>' : ""}`;
}

// Text typed a few characters at a time
function typing(text, step) {
  const states = [];
  for (let length = 0; length <= text.length; length += step) {
    states.push(text.slice(0, length));
  }
  if (states[states.length - 1] !== text) {
    states.push(text);
  }
  return states;
}

function fade(scene, hold) {
  return [0.35, 0.7]
    .map((opacity) => ({ scene, opacity, duration: 80 }))
    .concat([{ scene, opacity: 1, duration: hold }]);
}

function nativeFrames() {
  const frames = [];
  const base = {
    scene: "terminal",
    caption: CAPTIONS.native,
    title: "megalinter-demo — bash",
  };
  for (const typed of typing(NATIVE_COMMAND, 4)) {
    frames.push({ ...base, console: [prompt(typed, true)], duration: 60 });
  }
  const [header, ...rest] = DATA.nativeRun;
  const linted = rest.filter((line) => line.includes("Linted ["));
  const summary = rest.filter(
    (line) => !line.includes("Linted [") && line.trim() !== "",
  );
  const table = summary.slice(0, -1);
  const result = summary[summary.length - 1];
  let lines = [prompt(NATIVE_COMMAND, false), header, ""];
  frames.push({ ...base, console: lines, duration: 350 });
  for (const line of linted) {
    lines = lines.concat([line]);
    frames.push({ ...base, console: lines, duration: 220 });
  }
  lines = lines.concat([""], table);
  frames.push({ ...base, console: lines, duration: 1800 });
  frames.push({ ...base, console: lines.concat([result]), duration: 1600 });
  return frames;
}

function prFrames() {
  const base = { scene: "browser", caption: CAPTIONS.pr };
  return [0, 0, 130, 260].map((scroll, index) => ({
    ...base,
    scroll,
    duration: index === 0 ? 1600 : index === 3 ? 2200 : 700,
  }));
}

function agentFrames() {
  const frames = [];
  const base = {
    scene: "terminal",
    caption: CAPTIONS.agent,
    title: "Coding agent — megalinter-fix",
    agent: true,
  };
  for (const typed of typing(DATA.agentPrompt, 4)) {
    frames.push({
      ...base,
      console: [
        `<span class="prompt">&gt;</span> ${escapeHtml(typed)}<span class="cursor"> </span>`,
      ],
      duration: 60,
    });
  }
  let lines = [`<span class="prompt">&gt;</span> ${escapeHtml(DATA.agentPrompt)}`, ""];
  const steps = DATA.agentSteps.map(
    (step) => `<span class="step">●</span> ${escapeHtml(step)}`,
  );
  // The first steps, then the diff of the main file, then the last steps and the new run
  lines = lines.concat(steps.slice(0, 2));
  frames.push({ ...base, console: lines.slice(0, 3), duration: 500 });
  frames.push({ ...base, console: lines, duration: 600 });
  frames.push({
    ...base,
    console: lines,
    side: DATA.agentDiff,
    sideTitle: "app/alerts.py",
    duration: 2300,
  });
  for (const step of steps.slice(2, -1)) {
    lines = lines.concat([step]);
    frames.push({
      ...base,
      console: lines,
      side: DATA.agentDiff,
      sideTitle: "app/alerts.py",
      duration: 450,
    });
  }
  lines = lines.concat([steps[steps.length - 1]]);
  const rerun = DATA.nativeRerun.filter(
    (line) => line.includes("Linted [") || line.includes("Successfully"),
  );
  for (let count = 1; count <= rerun.length; count += 1) {
    frames.push({
      ...base,
      console: lines,
      side: rerun.slice(0, count),
      sideTitle: "npx mega-linter-runner@beta --native",
      duration: count === rerun.length ? 2600 : 140,
    });
  }
  return frames;
}

function escapeHtml(text) {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function buildFrames() {
  return [
    ...fade("title", 1900),
    ...nativeFrames(),
    ...prFrames(),
    ...agentFrames(),
    ...fade("end", 2600),
  ];
}

function show(frame) {
  for (const section of document.querySelectorAll("#stage > section")) {
    section.style.display = "none";
  }
  const caption = document.getElementById("caption");
  caption.innerHTML = frame.caption || "";
  caption.style.display = frame.caption ? "block" : "none";
  if (frame.scene === "title" || frame.scene === "end") {
    const card = document.getElementById(frame.scene);
    card.style.display = "flex";
    card.style.opacity = frame.opacity;
    return;
  }
  if (frame.scene === "terminal") {
    const terminal = document.getElementById("terminal");
    terminal.style.display = "flex";
    terminal.classList.toggle("agent", Boolean(frame.agent));
    terminal.querySelector(".window-title").textContent = frame.title;
    const side = frame.side
      ? `<div class="side"><div class="side-title">${frame.sideTitle}</div>${frame.side.join("\n")}</div>`
      : "";
    terminal.querySelector(".console").innerHTML =
      `<div class="main">${frame.console.join("\n")}</div>${side}`;
    return;
  }
  const browser = document.getElementById("browser");
  browser.style.display = "flex";
  browser.querySelector(".comment-body").innerHTML = DATA.prComment;
  browser.querySelector(".page").style.transform =
    `translateY(-${frame.scroll}px)`;
}

const FRAMES = buildFrames();
const params = new URLSearchParams(window.location.search);
if (params.has("list")) {
  document.getElementById("frames").textContent = JSON.stringify(
    FRAMES.map((frame) => frame.duration),
  );
} else {
  show(FRAMES[Number(params.get("frame") || 0)]);
}
