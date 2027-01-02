#!/usr/bin/env node
// Drives VS Code with the Claude Code extension, started by vscode.ps1 on a hidden desktop, over the
// Chrome DevTools Protocol: what a learner of the course does with the mouse and the keyboard.
//   reset [file...] [--mode auto]   close every tab, open the files, start one Claude Code session beside them
//   open <file>... [--line N]       open files in the editor (workspace-relative), line N revealed near the top
//   diff <file> [--line N]          the file's changes against git HEAD, in VS Code's diff view
//   locate <file> <text>...         screen boxes of the editor lines holding each text, in percent of the
//                                   screenshot (--clip as for shot): the pills of annotate.mjs
//   plocate <text>...               screen boxes of the panel elements holding each text ("text^N": N
//                                   parents up, a whole message), in percent and pixels (--clip as for shot)
//   command "<title>"               run a command of the palette by its exact title ("View: Move Editor
//                                   Group Left": the file left of a panel opened first)
//   mode <manual|acceptEdits|plan|auto>  the session's permission mode (the learner default is auto)
//   ask "<prompt>" | --file <f>     send the prompt, accept permission prompts, wait for the end of the turn
//   answer "<label>"...             answer the agent's question: one option label per question, or free text
//   wait                            wait for the end of the turn again (after a timeout)
//   stop                            interrupt the agent (the panel's Stop button)
//   dialog ["<button>"]             show the workbench's modal dialog, or click one of its buttons
//   state                           what the panel shows now: busy, question, permission prompt
//   scrollto "<text>" [--offset N]  scroll the conversation to the first message or tool holding the text,
//                                   N pixels below the top of the panel (default 60, under the sticky prompt)
//   shot <out.png> [--clip window|panel|editor|x,y,w,h]
//   transcript [--session <id>] [--json]   the session, from its file in the learner Claude configuration
//   panel                           open a Claude Code tab (vscode.ps1 signin)
//   dom [out.html]                  dump the panel's DOM, to fix SELECTORS after an extension update
// Options: --port 9224, --size 1600x950, --timeout <seconds> (900), --deny (refuse permission prompts)
// ask, answer and wait print one JSON object and exit 0 when the turn ended, 10 when the agent asks a
// question (answer it with `answer`), 11 when a plan waits for approval, 12 when a VS Code dialog waits
// (`dialog`), 2 on timeout, 3 when the same permission prompt comes back, 1 on error.
// As a module: import { connect } from "./drive.mjs" (on Windows, import it through a file:// URL)
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

// Every selector of the Claude Code panel, in one place: the extension updates often. Checked against
// Claude Code 2.1.337 for VS Code. Its CSS classes carry a build hash (`permissionRequestContainer_qlaBag`):
// match their stable prefix with [class^="name_"]. `node drive.mjs dom` dumps the panel to find new ones
export const SELECTORS = {
  // The prompt box: a contenteditable="plaintext-only" div. The panel is a webview, two nested iframes
  // deep, and every Claude Code tab keeps its webview loaded: see Driver.panel()
  input: '[aria-label="Message input"]',
  // Holds data-permission-mode: default (shown "Manual"), acceptEdits, plan, auto
  inputForm: "fieldset[data-permission-mode]",
  // The Stop button replaces the send button while the agent works: the end of the turn is its absence
  stop: 'button[aria-label="Stop"]',
  // Screen reader status: "Claude is working.", "Ready for your input.", or a message being announced
  statusPolite: '[aria-live="polite"]',
  statusAssertive: '[aria-live="assertive"]',
  working: "Claude is working.",
  // The card replacing the prompt box when the agent needs the learner: a permission prompt, a question
  // (AskUserQuestion) or a plan to approve. [class^=] skips its sibling "...ContainerBackground_"
  decision: 'div[class^="permissionRequestContainer_"]',
  decisionHeader: '[class^="permissionRequestHeader_"]',
  // Its buttons: ids ending in -yes ("Yes", or "Submit answers"), -save ("Yes, allow ... this session"), -no
  decisionYes: 'button[id$="-yes"]',
  decisionNo: 'button[id$="-no"]',
  decisionButtons: '[class^="buttonContainer_"] button',
  // AskUserQuestion: one block per question, a tab per question header, radios (or checkboxes) per option,
  // and an "Other" option that opens a free text box
  questions: '[class^="questionsContainer_"]',
  questionBlock: '[class^="questionBlock_"]',
  questionTab: '[class^="navTab_"]',
  questionText: '[class^="questionText"]',
  option: '[role="radio"], [role="checkbox"]',
  optionLabel: '[class^="optionLabel_"]',
  optionDescription: '[class^="optionDescription_"]',
  otherText: '[aria-label="Type your answer…"]',
  // The conversation: one article per message, aria-label "You", "Claude" or "Claude, thinking", and its
  // uuid, the same as in the session file
  message: "[data-transcript-message]",
  messageId: "data-bookmark-uuid",
  // Notices of the panel ("Prefer the Terminal experience?"): their close buttons
  banners: 'button[aria-label="Close banner"], button[aria-label="Dismiss"]',
  // Workbench (not in the webview): command palette, quick open, editor groups, the Monaco editors
  quickInput: ".quick-input-widget",
  quickInputBox: ".quick-input-widget input",
  quickInputRow: ".quick-input-widget .monaco-list-row",
  editorGroup: ".editor-group-container",
  dialog: ".monaco-dialog-box",
  dialogMessage: ".dialog-message-text",
  dialogDetail: ".dialog-message-detail",
  dialogButton: ".dialog-buttons .monaco-button",
  activeTab: ".tab.active",
  textEditor: ".monaco-editor",
  editorLine: ".view-lines .view-line",
  lineNumber: ".margin-view-overlays .line-numbers",
};

// Command palette titles (F1), as a learner finds them
const COMMANDS = {
  closeAll: "View: Close All Editor Groups",
  openClaude: "Claude Code: Open in New Tab",
  evenWidths: "View: Reset Editor Group Sizes",
  clearNotifications: "Notifications: Clear All Notifications",
  openChanges: "Git: Open Changes",
};

// Claude Code's dialog for a folder it has never seen
const TRUST_DIALOG = "Trust this folder in Claude Code?";
const TRUST_BUTTON = "Trust folder";
const REVIEW_TRUST = "Review trust";

const MODES = { manual: "default", default: "default", acceptedits: "acceptEdits", plan: "plan", auto: "auto" };

const LOCALAPPDATA = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
const CLAUDE_CONFIG = process.env.E2E_CLAUDE_CONFIG || path.join(LOCALAPPDATA, "megalinter-e2e-claude");
const TOOLS_DIR = process.env.E2E_TOOLS_DIR || path.join(LOCALAPPDATA, "megalinter-e2e-tools");

async function loadPlaywright() {
  try {
    return await import("playwright-core");
  } catch {
    try {
      return createRequire(path.join(TOOLS_DIR, "index.js"))("playwright-core");
    } catch {
      throw new Error(`playwright-core not found: npm install --prefix "${TOOLS_DIR}" playwright-core`);
    }
  }
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const log = (...args) => console.error("[drive]", ...args);
const normalize = (text) => text.replace(/ /g, " ").replace(/\s+/g, " ").trim();

export async function connect({ port = 9224, size = "1600x950" } = {}) {
  const { chromium } = await loadPlaywright();
  const browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`);
  const page = browser
    .contexts()
    .flatMap((context) => context.pages())
    .find((candidate) => candidate.url().includes("workbench"));
  if (!page) {
    await browser.close();
    throw new Error(`no VS Code window on port ${port}: start it with vscode.ps1 start`);
  }
  const [width, height] = size.split("x").map(Number);
  // The size is emulated for this connection only: VS Code lays itself out again at each command
  await page.setViewportSize({ width, height });
  await sleep(300);
  return new Driver(browser, page, { width, height });
}

export class Driver {
  constructor(browser, page, viewport) {
    this.browser = browser;
    this.page = page;
    this.viewport = viewport;
  }

  async close() {
    await this.browser.close();
  }

  // The panel ignores a click whose pointer did not move onto the button first ("Click ignored. Move to
  // a button, then click."), so that a card appearing under a still pointer is not answered by accident:
  // every click in the panel comes from a short real mouse movement
  async humanClick(locator) {
    await locator.waitFor({ state: "visible", timeout: 10000 });
    const box = await locator.boundingBox();
    const x = box.x + Math.min(24, box.width / 2);
    const y = box.y + box.height / 2;
    await this.page.mouse.move(Math.max(0, x - 120), Math.max(0, y - 80));
    await this.page.mouse.move(x, y, { steps: 10 });
    await sleep(300);
    await this.page.mouse.down();
    await sleep(60);
    await this.page.mouse.up();
    await sleep(500);
  }

  // ---- workbench ----

  async command(title) {
    const { page } = this;
    await page.keyboard.press("Escape");
    await page.keyboard.press("F1");
    await page.locator(SELECTORS.quickInputBox).first().waitFor({ state: "visible", timeout: 5000 });
    await page.keyboard.type(title);
    // The exact title: "recently used" commands come first, and similar ones match the same words
    const row = page.locator(SELECTORS.quickInputRow).filter({ has: page.locator(".label-name", { hasText: new RegExp(`^${escapeRegExp(title)}$`) }) });
    await row.first().waitFor({ state: "visible", timeout: 5000 });
    await row.first().click();
    await page.locator(SELECTORS.quickInput).first().waitFor({ state: "hidden", timeout: 5000 }).catch(() => {});
    await sleep(500);
  }

  async open(files, { line } = {}) {
    const { page } = this;
    for (const file of files) {
      await page.keyboard.press("Escape");
      await page.keyboard.press("Control+P");
      await page.locator(SELECTORS.quickInputBox).first().waitFor({ state: "visible", timeout: 5000 });
      // The line is revealed after the file opens: quick open lists no file row for a dot-file
      // typed as `path:line` (".pre-commit-config.yaml:1" found only the Claude Code tab)
      await page.keyboard.type(file);
      await page.locator(SELECTORS.quickInputRow).first().waitFor({ state: "visible", timeout: 10000 });
      // The rows follow the typed text with a delay: Enter on the first row before they caught up opened
      // .gitignore for ".github/workflows/mega-linter.yml". Wait for the row naming the file and its folder
      // A row reads "<name> <folder>, <kind>" ("<name>, <kind>" at the root), and a recently opened file of
      // the same name can come first: pick the row of this file, wherever it is
      const base = path.posix.basename(file).toLowerCase();
      const folder = path.posix.dirname(file.replace(/\\/g, "/")).toLowerCase();
      const expected = folder === "." ? base : `${base} ${folder}`;
      let index = -1;
      let labels = [];
      for (let i = 0; i < 40 && index < 0; i++) {
        await sleep(250);
        labels = await page
          .locator(SELECTORS.quickInputRow)
          .evaluateAll((rows) => rows.map((row) => row.getAttribute("aria-label") || ""))
          .catch(() => []);
        index = labels.findIndex((label) => label.toLowerCase().replace(/\\/g, "/").split(",")[0].trim() === expected);
      }
      if (index < 0) {
        await page.keyboard.press("Escape");
        throw new Error(`quick open did not find ${file} (${JSON.stringify(expected)}) in ${JSON.stringify(labels.slice(0, 4))}`);
      }
      for (let i = 0; i < index; i++) {
        await page.keyboard.press("ArrowDown");
      }
      await page.keyboard.press("Enter");
      await page.locator(SELECTORS.quickInput).first().waitFor({ state: "hidden", timeout: 5000 }).catch(() => {});
      await sleep(700);
    }
    if (line) {
      // Go to Line puts the cursor on it, then the line is scrolled to the top of the editor
      await page.keyboard.press("Control+G");
      await page.locator(SELECTORS.quickInputBox).first().waitFor({ state: "visible", timeout: 5000 });
      await page.keyboard.type(String(line));
      await page.keyboard.press("Enter");
      await page.locator(SELECTORS.quickInput).first().waitFor({ state: "hidden", timeout: 5000 }).catch(() => {});
      await sleep(300);
      await this.revealTop(Number(line));
    }
    return { opened: files, line: line ? Number(line) : undefined };
  }

  async diff(file, { line } = {}) {
    await this.open([file]);
    await this.command(COMMANDS.openChanges);
    await sleep(1200);
    if (line) {
      await this.page.keyboard.press("Control+G");
      await this.page.keyboard.type(String(line));
      await this.page.keyboard.press("Enter");
      await sleep(500);
      await this.revealTop(Number(line));
    }
    const tab = await this.page.locator(`${SELECTORS.editorGroup} ${SELECTORS.activeTab}`).first().innerText().catch(() => "");
    return { diff: file, tab: normalize(tab) };
  }

  // The focused editor (text or diff), its cursor line scrolled to the third line of the view: what changed
  // reads from the top of the screenshot, with two lines of context above it
  async revealTop() {
    // Monaco scrolls by whole notches whatever the wheel delta: scroll, measure again, until it is there
    this.lastCursor = undefined;
    for (let i = 0; i < 60; i++) {
      if (!(await this.scrollCursorTowardsTop())) {
        return;
      }
    }
  }

  async scrollCursorTowardsTop() {
    const geometry = await this.page.evaluate((sel) => {
      const editor = document.querySelector(`${sel.textEditor}.focused`) || document.querySelector(sel.textEditor);
      const cursor = editor?.querySelector(".cursors-layer .cursor");
      const line = editor?.querySelector(sel.editorLine);
      if (!editor || !cursor || !line) {
        return null;
      }
      const view = editor.getBoundingClientRect();
      return { x: view.x + view.width / 2, y: view.y + view.height / 2, top: view.y, cursor: cursor.getBoundingClientRect().y, lineHeight: line.getBoundingClientRect().height };
    }, SELECTORS);
    if (!geometry) {
      return false;
    }
    // Close enough: the line is among the first five of the view
    const delta = geometry.cursor - (geometry.top + 2 * geometry.lineHeight);
    if (delta > -2 * geometry.lineHeight && delta < 2.5 * geometry.lineHeight) {
      return false;
    }
    // No movement since the last notch: the end of the file is on screen
    if (this.lastCursor !== undefined && Math.abs(this.lastCursor - geometry.cursor) < 1) {
      this.lastCursor = undefined;
      return false;
    }
    this.lastCursor = geometry.cursor;
    await this.page.mouse.move(geometry.x, geometry.y);
    await this.page.mouse.wheel(0, Math.sign(delta) * Math.min(Math.abs(delta), 3 * geometry.lineHeight));
    await sleep(300);
    return true;
  }

  // Boxes of the rendered editor lines holding each text, in the editor whose active tab names the file
  async locate(file, texts, clipName) {
    const area = (await this.clip(clipName)) || { x: 0, y: 0, ...this.viewport };
    const name = path.basename(file);
    const found = await this.page.evaluate(
      ({ sel, name, texts }) => {
        const clean = (text) => text.replace(/ /g, " ");
        const group = [...document.querySelectorAll(sel.editorGroup)].find((candidate) =>
          (candidate.querySelector(sel.activeTab)?.textContent || "").includes(name),
        );
        if (!group) {
          return { error: `no editor tab named ${name} is active: open it first` };
        }
        // A diff view holds two editors: the modified one is the last (and the only one in inline mode)
        const editors = [...group.querySelectorAll(sel.textEditor)].filter((editor) => editor.getBoundingClientRect().width > 0);
        const editor = editors.at(-1);
        const numbers = [...editor.querySelectorAll(sel.lineNumber)].map((node) => ({ top: Math.round(node.getBoundingClientRect().top), n: Number(node.textContent) }));
        const lines = [...editor.querySelectorAll(sel.editorLine)].map((node) => {
          const span = node.firstElementChild || node;
          const box = span.getBoundingClientRect();
          const top = Math.round(node.getBoundingClientRect().top);
          return { text: clean(node.textContent), line: numbers.find((number) => Math.abs(number.top - top) <= 2)?.n, box: { x: box.x, y: box.y, width: box.width, height: box.height } };
        });
        lines.sort((a, b) => a.box.y - b.box.y);
        return { matches: texts.map((text) => ({ text, lines: lines.filter((line) => line.text.includes(text)) })) };
      },
      { sel: SELECTORS, name, texts },
    );
    if (found.error) {
      throw new Error(found.error);
    }
    const pct = (value, total) => Math.round((value / total) * 1000) / 10;
    return {
      file,
      clip: clipName || "window",
      matches: found.matches.map(({ text, lines }) => ({
        text,
        found: lines.length,
        hint: lines.length ? undefined : "not on screen: open the file with --line N first",
        boxes: lines.map((line) => ({
          line: line.line,
          content: line.text.trim().slice(0, 120),
          // Same shape as annotate.mjs pills: percent of the screenshot
          x: pct(line.box.x - area.x, area.width),
          y: pct(line.box.y - area.y, area.height),
          w: pct(line.box.width, area.width),
          h: pct(line.box.height, area.height),
        })),
      })),
    };
  }

  // ---- Claude Code panel ----

  // The visible panel's frame. Every Claude Code tab keeps its webview loaded, hidden when it is not the
  // active tab: only the frame whose whole iframe chain is visible is the one on screen
  async panel() {
    const frames = this.page.frames().filter((frame) => frame.url().startsWith("vscode-webview"));
    for (const frame of frames.reverse()) {
      if (!(await frame.locator(SELECTORS.input).count().catch(() => 0))) {
        continue;
      }
      let shown = true;
      for (let child = frame; child.parentFrame(); child = child.parentFrame()) {
        const element = await child.frameElement().catch(() => null);
        if (!element || !(await element.isVisible())) {
          shown = false;
          break;
        }
      }
      if (shown) {
        return frame;
      }
    }
    return null;
  }

  async waitPanel(timeoutMs = 30000) {
    const end = Date.now() + timeoutMs;
    while (Date.now() < end) {
      const frame = await this.panel();
      if (frame) {
        return frame;
      }
      await sleep(500);
    }
    throw new Error("no Claude Code panel visible (sign-in screen, or the webview failed to load: see `shot`)");
  }

  async openPanel() {
    await this.command(COMMANDS.openClaude);
    return this.waitPanel();
  }

  // A new session starts in the mode of the last one: mode puts the learner default back (auto, with
  // Claude Code 2.1.337 and no claudeCode.initialPermissionMode setting)
  async reset(files = [], { mode = "auto" } = {}) {
    await this.command(COMMANDS.closeAll);
    await this.command(COMMANDS.clearNotifications).catch(() => {});
    if (files.length) {
      await this.open(files);
    }
    const frame = await this.openPanel();
    await this.command(COMMANDS.evenWidths).catch(() => {});
    for (const banner of await frame.locator(SELECTORS.banners).all()) {
      await this.humanClick(banner).catch(() => {});
    }
    await this.setMode(mode);
    return { panel: "ready", files, mode: await this.currentMode() };
  }

  async currentMode() {
    const frame = await this.waitPanel();
    return frame.locator(SELECTORS.inputForm).first().getAttribute("data-permission-mode");
  }

  // Shift+Tab in the prompt box cycles the modes, as the panel's hint says
  async setMode(name) {
    const wanted = MODES[String(name).toLowerCase()];
    if (!wanted) {
      throw new Error(`unknown mode ${name}: manual, acceptEdits, plan or auto`);
    }
    const frame = await this.waitPanel();
    await frame.locator(SELECTORS.input).click();
    // Auto joins the cycle only once the panel has checked the account, a few seconds after it opens
    for (let i = 0; i < 40; i++) {
      if ((await this.currentMode()) === wanted) {
        return { mode: wanted };
      }
      await this.page.keyboard.press("Shift+Tab");
      await sleep(500);
    }
    throw new Error(`mode ${wanted} not reached (the account may not offer it)`);
  }

  async state() {
    const frame = await this.waitPanel();
    const panel = await frame.evaluate((sel) => {
      const text = (selector) => [...document.querySelectorAll(selector)].map((node) => node.textContent.trim()).join(" ");
      const card = document.querySelector(sel.decision);
      let decision = null;
      if (card) {
        const header = card.querySelector(sel.decisionHeader)?.innerText.trim() || "";
        const buttons = [...card.querySelectorAll(sel.decisionButtons)].map((button) => ({
          id: button.id.replace(/^.*-/, ""),
          label: button.innerText.replace(/^\d+\s*/, "").trim(),
          disabled: button.disabled,
        }));
        let kind = "permission";
        if (card.querySelector(sel.questions)) {
          kind = "question";
        } else if (/plan/i.test(header) || buttons.some((button) => /planning/i.test(button.label))) {
          kind = "plan";
        }
        decision = { kind, header, text: card.innerText.trim().slice(0, 2000), buttons };
      }
      const messages = [...document.querySelectorAll(sel.message)];
      return {
        busy: !!document.querySelector(sel.stop) || text(sel.statusPolite).includes(sel.working),
        status: text(sel.statusPolite).slice(0, 200),
        mode: document.querySelector(sel.inputForm)?.getAttribute("data-permission-mode") || null,
        messages: messages.length,
        lastMessageId: messages.at(-1)?.getAttribute(sel.messageId) || null,
        decision,
        // The last message was refused before reaching the agent (folder not trusted yet)
        notSent: /This message wasn.t sent/.test(document.body.innerText),
      };
    }, SELECTORS);
    panel.dialog = await this.dialog();
    return panel;
  }

  // A modal dialog of the workbench. window.dialogStyle is "custom" in the e2e profile: a native dialog
  // would open on the hidden desktop, out of reach, and block the window
  async dialog() {
    return this.page.evaluate((sel) => {
      const box = [...document.querySelectorAll(sel.dialog)].find((node) => node.offsetParent !== null);
      if (!box) {
        return null;
      }
      return {
        message: box.querySelector(sel.dialogMessage)?.innerText.trim() || "",
        detail: box.querySelector(sel.dialogDetail)?.innerText.trim().slice(0, 1000) || "",
        buttons: [...box.querySelectorAll(sel.dialogButton)].map((button) => button.innerText.trim()),
      };
    }, SELECTORS);
  }

  async clickDialog(label) {
    await this.page.locator(SELECTORS.dialog).locator(SELECTORS.dialogButton, { hasText: label }).first().click();
    await sleep(1000);
    return { clicked: label };
  }

  async send(prompt) {
    const state = await this.state();
    if (state.busy || state.decision) {
      throw new Error("the agent is still working or waits for an answer: wait, answer or stop first");
    }
    const frame = await this.waitPanel();
    const box = frame.locator(SELECTORS.input);
    await box.click();
    // Text left by a key that went to the wrong place
    if ((await box.evaluate((node) => node.innerText)).trim()) {
      await this.page.keyboard.press("Control+A");
      await this.page.keyboard.press("Backspace");
    }
    // Line by line: insertText of a whole prompt drops its new lines in this plaintext-only box ("it,\nand"
    // arrived as "it,and"), and Enter would send half of it. Shift+Enter is the new line a learner types
    const lines = prompt.split(/\r?\n/);
    for (const [index, line] of lines.entries()) {
      if (index > 0) {
        await this.page.keyboard.press("Shift+Enter");
      }
      if (line) {
        await this.page.keyboard.insertText(line);
      }
    }
    const typed = await box.evaluate((node) => node.innerText);
    const keepLines = (text) => text.replace(/[  \t]+/g, " ").replace(/ *\n[ \n]*/g, "\n").trim();
    if (keepLines(typed) !== keepLines(prompt)) {
      throw new Error(`the prompt box holds something else than the prompt: ${typed.slice(0, 200)}`);
    }
    await this.page.keyboard.press("Enter");
  }

  // Waits for the end of the agent's turn: the Stop button gone for two polls in a row, after the agent
  // started. Permission prompts get "Yes" (allow once), as a learner does, or "No" with deny. Returns at
  // once when the agent asks a question or shows a plan
  // The first prompt in a folder Claude Code has never seen opens its trust dialog: a learner trusts the
  // clone of their own fork ("Trust folder"), and the prompt, refused meanwhile, is sent again
  async waitTurn({ timeoutSec = 900, deny = false, started = false, prompt } = {}) {
    const end = Date.now() + timeoutSec * 1000;
    const permissions = [];
    let sawBusy = started;
    let idle = 0;
    let lastPrompt = "";
    let sameTwice = 0;
    let trusted = false;
    while (Date.now() < end) {
      await sleep(1000);
      const state = await this.state();
      if (state.dialog) {
        if (state.dialog.message === TRUST_DIALOG && !deny) {
          log(`dialog: ${state.dialog.message} -> ${TRUST_BUTTON}`);
          permissions.push({ request: state.dialog.message, choice: TRUST_BUTTON });
          await this.clickDialog(TRUST_BUTTON);
          trusted = true;
          continue;
        }
        return { state: "dialog", dialog: state.dialog, permissions, ...(await this.summary()) };
      }
      // The dialog does not open by itself when it was closed once (the Escape of "reset"): the banner of the
      // panel opens it again
      if (!trusted && !deny && state.notSent && !state.busy) {
        const review = (await this.waitPanel()).getByText(REVIEW_TRUST, { exact: true }).first();
        if (await review.count()) {
          await this.humanClick(review);
          await sleep(2000);
          continue;
        }
      }
      if (trusted && state.notSent && prompt && !state.busy) {
        // The panel takes a few seconds to start the session after the trust is given
        await sleep(3000);
        log("the prompt was refused before the folder was trusted: sent again");
        await this.send(prompt);
        trusted = false;
        sawBusy = false;
        idle = 0;
        continue;
      }
      if (state.decision) {
        sawBusy = true;
        idle = 0;
        if (state.decision.kind !== "permission") {
          const question = state.decision.kind === "question" ? await this.readQuestion() : { text: state.decision.text };
          return { state: state.decision.kind, question, permissions, ...(await this.summary()) };
        }
        const key = state.decision.text;
        sameTwice = key === lastPrompt ? sameTwice + 1 : 0;
        lastPrompt = key;
        if (sameTwice >= 3) {
          return { state: "stuck", decision: state.decision, permissions, ...(await this.summary()) };
        }
        if (sameTwice === 0) {
          const choice = deny ? "no" : "yes";
          log(`permission: ${state.decision.header} -> ${choice}`);
          permissions.push({ request: state.decision.header, choice, options: state.decision.buttons.map((button) => button.label) });
          const frame = await this.waitPanel();
          await this.humanClick(frame.locator(`${SELECTORS.decision} ${deny ? SELECTORS.decisionNo : SELECTORS.decisionYes}`).first());
        }
        continue;
      }
      if (state.busy) {
        sawBusy = true;
        idle = 0;
      } else if (sawBusy || state.messages > 0) {
        idle += 1;
        if (idle >= 2 && sawBusy) {
          return { state: "done", permissions, ...(await this.summary()) };
        }
        // A very short turn can end between two polls: the reply is there and nothing runs
        if (idle >= 4) {
          return { state: "done", permissions, ...(await this.summary()) };
        }
      }
    }
    return { state: "timeout", permissions, ...(await this.summary()) };
  }

  // The questions of an AskUserQuestion card, with their options
  async readQuestion() {
    const frame = await this.waitPanel();
    return frame.locator(SELECTORS.decision).first().evaluate((card, sel) => {
      const tabs = [...card.querySelectorAll(sel.questionTab)].map((tab) => tab.innerText.trim());
      const questions = [...card.querySelectorAll(sel.questionBlock)].map((block, index) => {
        const options = [...block.querySelectorAll(sel.option)];
        return {
          header: tabs[index] || null,
          question: block.querySelector(sel.questionText)?.innerText.trim() || "",
          multiSelect: options.some((option) => option.getAttribute("role") === "checkbox"),
          visible: block.offsetParent !== null,
          options: options.map((option) => ({
            label: option.querySelector(sel.optionLabel)?.innerText.trim() || option.innerText.trim(),
            description: option.querySelector(sel.optionDescription)?.innerText.trim() || undefined,
          })),
        };
      });
      return { tabs, questions };
    }, SELECTORS);
  }

  // One label per question, in order: an option's label, or free text typed in "Other"
  async answer(labels) {
    const frame = await this.waitPanel();
    const card = frame.locator(SELECTORS.decision).first();
    if (!(await card.locator(SELECTORS.questions).count())) {
      throw new Error("no question waits for an answer");
    }
    // Several questions show one at a time, a tab each: the tab of each question is clicked first, since
    // free text does not move to the next question by itself
    const tabs = card.locator(SELECTORS.questionTab);
    const tabCount = await tabs.count();
    for (const [index, label] of labels.entries()) {
      if (tabCount > 1 && index < tabCount) {
        await this.humanClick(tabs.nth(index));
      }
      const options = card.locator(`${SELECTORS.questionBlock}:visible ${SELECTORS.option}`);
      const option = options.filter({ has: frame.locator(SELECTORS.optionLabel, { hasText: new RegExp(`^\\s*${escapeRegExp(label)}\\s*$`, "i") }) }).first();
      if (await option.count()) {
        const checked = (await option.getAttribute("aria-checked")) === "true";
        if (!checked) {
          await this.humanClick(option);
        }
      } else {
        await this.humanClick(options.filter({ has: frame.locator(SELECTORS.optionLabel, { hasText: /^\s*Other\s*$/ }) }).first());
        await this.humanClick(card.locator(`${SELECTORS.otherText}:visible`).first());
        // Replaces what the box holds
        await this.page.keyboard.press("Control+A");
        await this.page.keyboard.insertText(label);
      }
      await sleep(400);
    }
    const submit = card.locator(SELECTORS.decisionYes).first();
    if (!(await submit.count()) || (await submit.isDisabled())) {
      throw new Error(`"Submit answers" stays disabled: give one answer per question (${tabCount || 1})`);
    }
    await this.humanClick(submit);
    return { answered: labels };
  }

  async interrupt() {
    const frame = await this.waitPanel();
    const stop = frame.locator(SELECTORS.stop).first();
    if (await stop.count()) {
      await this.humanClick(stop);
    } else {
      // A question or a permission card is dismissed with Escape ("Esc to cancel")
      await frame.locator(SELECTORS.decision).first().focus().catch(() => {});
      await this.page.keyboard.press("Escape");
    }
    await sleep(1500);
    return this.state();
  }

  // The agent's last answer, as the panel shows it
  async summary() {
    const frame = await this.waitPanel();
    return frame.evaluate((sel) => {
      const messages = [...document.querySelectorAll(sel.message)];
      const last = messages.filter((node) => node.getAttribute("aria-label") === "Claude").at(-1);
      const reply = last ? last.innerText.trim().replace(/^\d{1,2}:\d{2}\s*[AP]M\s*/, "") : "";
      return { reply: reply.slice(0, 4000), lastMessageId: messages.at(-1)?.getAttribute(sel.messageId) || null };
    }, SELECTORS);
  }

  // ---- screenshots ----

  async clip(name) {
    if (!name || name === "window") {
      return undefined;
    }
    if (/^\d+,\d+,\d+,\d+$/.test(name)) {
      const [x, y, width, height] = name.split(",").map(Number);
      return { x, y, width, height };
    }
    const groups = await this.page.locator(SELECTORS.editorGroup).evaluateAll((nodes) =>
      nodes.map((node) => {
        const box = node.getBoundingClientRect();
        return { x: box.x, y: box.y, width: box.width, height: box.height, claude: /claude/i.test(node.querySelector(".tab.active")?.textContent || "") || !node.querySelector(".monaco-editor") };
      }),
    );
    const frame = await this.panel();
    let panelBox = null;
    if (frame) {
      let top = frame;
      while (top.parentFrame() && top.parentFrame().parentFrame()) {
        top = top.parentFrame();
      }
      const webview = await (await top.frameElement()).boundingBox();
      const center = webview.x + webview.width / 2;
      panelBox = groups.find((group) => center > group.x && center < group.x + group.width) || webview;
    }
    if (name === "panel") {
      if (!panelBox) {
        throw new Error("no Claude Code panel visible");
      }
      return panelBox;
    }
    if (name === "editor") {
      const editor = groups.find((group) => (!panelBox || group.x !== panelBox.x) && !group.claude);
      if (!editor) {
        throw new Error("no text editor open");
      }
      return editor;
    }
    throw new Error(`unknown clip ${name}: window, panel, editor or x,y,w,h`);
  }

  async shot(out, clipName) {
    // The pointer parks on the empty title bar: no hover tooltip in the picture
    await this.page.mouse.move(this.viewport.width * 0.62, 8);
    await sleep(400);
    const clip = await this.clip(clipName);
    await this.neutralizePaths();
    fs.mkdirSync(path.dirname(path.resolve(out)), { recursive: true });
    await this.page.screenshot({ path: out, clip });
    return { shot: path.resolve(out), clip: clipName || "window", area: clip || { x: 0, y: 0, ...this.viewport } };
  }

  // A published picture never shows the machine: the learner's home folder (C:\Users\<name>, /c/Users/<name>,
  // and the e2e folder under it) reads "~" in every frame, as render-transcript does for the course pictures.
  // Only the rendered text changes, for the picture: VS Code redraws it at the next change
  async neutralizePaths() {
    for (const frame of this.page.frames()) {
      await frame
        .evaluate(() => {
          const patterns = [
            /[A-Za-z]:[\\/]Users[\\/][^\\/\s"'`]+(?:[\\/]megalinter-e2e)?/gi,
            /\/[a-z]\/Users\/[^/\s"'`]+(?:\/megalinter-e2e)?/gi,
            // The learner clone outside the home folder (see preflight.sh): C:\megalinter-e2e, or
            // C:\megalinter-e2e-<walk> when another walk uses the first one
            /[A-Za-z]:[\\/]megalinter-e2e(?:-[\w-]+)?(?=[\\/])/gi,
            /\/[a-z]\/megalinter-e2e(?:-[\w-]+)?(?=\/)/gi,
          ];
          const walker = document.createTreeWalker(document.body || document, NodeFilter.SHOW_TEXT);
          for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            let text = node.nodeValue;
            for (const pattern of patterns) {
              text = text.replace(pattern, "~");
            }
            // Windows-only cache folders, as the course's other pictures show them on Linux and macOS
            text = text
              .replace(/AppData([\\/])Local\1npm-cache/gi, ".npm")
              .replace(/AppData([\\/])Local/gi, ".local")
              .replace(/AppData([\\/])Roaming/gi, ".config");
            if (text !== node.nodeValue) {
              node.nodeValue = text;
            }
          }
        })
        .catch(() => {});
    }
  }

  // Older parts of a long conversation are scrolled away: brings the first element whose own text holds
  // the text back near the top of its scrolling container, for the picture
  // Screen boxes of the panel elements holding each text (the innermost one; "text^N" climbs N parents,
  // to box a whole message or table row), in percent of the screenshot taken with the same clip
  async plocate(texts, clipName) {
    const frame = await this.waitPanel();
    const area = (await this.clip(clipName)) || { x: 0, y: 0, ...this.viewport };
    const pct = (value, total) => Math.round((value / total) * 1000) / 10;
    const matches = [];
    for (const spec of texts) {
      const [, text, up] = spec.match(/^(.*?)(?:\^(\d+))?$/s);
      const handle = await frame.evaluateHandle(
        ({ text, up }) => {
          const needle = text.toLowerCase();
          const visible = (node) => {
            const box = node.getBoundingClientRect();
            return box.width > 0 && box.height > 0 && box.bottom > 0 && box.top < window.innerHeight;
          };
          const candidates = [...document.querySelectorAll("body *")].filter(
            (node) => (node.innerText || "").toLowerCase().includes(needle) && visible(node),
          );
          let target = candidates.find((node) => ![...node.children].some((child) => (child.innerText || "").toLowerCase().includes(needle)));
          for (let i = 0; target && i < up; i++) {
            target = target.parentElement;
          }
          return target || null;
        },
        { text, up: Number(up || 0) },
      );
      const element = handle.asElement();
      // boundingBox() is relative to the main page, through the nested webview frames
      const box = element ? await element.boundingBox() : null;
      matches.push(
        box
          ? {
              text: spec,
              content: ((await element.innerText()) || "").trim().slice(0, 100),
              px: { x: Math.round(box.x - area.x), y: Math.round(box.y - area.y), w: Math.round(box.width), h: Math.round(box.height) },
              x: pct(box.x - area.x, area.width),
              y: pct(box.y - area.y, area.height),
              w: pct(box.width, area.width),
              h: pct(box.height, area.height),
            }
          : { text: spec, found: 0, hint: "not visible in the panel: scrollto first" },
      );
    }
    return { clip: clipName || "window", matches };
  }

  async scrollTo(text, offset = 60) {
    const frame = await this.waitPanel();
    const found = await frame.evaluate(
      ({ text, offset }) => {
        const needle = text.toLowerCase();
        const candidates = [...document.querySelectorAll("body *")].filter(
          (node) => node.children.length < 8 && (node.innerText || "").toLowerCase().includes(needle),
        );
        // The innermost element holding the text
        const target = candidates.find((node) => ![...node.children].some((child) => (child.innerText || "").toLowerCase().includes(needle)));
        if (!target) {
          return null;
        }
        let scroller = target.parentElement;
        while (scroller && !(scroller.scrollHeight > scroller.clientHeight + 4 && /(auto|scroll)/.test(getComputedStyle(scroller).overflowY))) {
          scroller = scroller.parentElement;
        }
        if (!scroller) {
          target.scrollIntoView({ block: "start" });
          return { text: target.innerText.slice(0, 80), scrolled: "page" };
        }
        const top = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - offset;
        scroller.scrollTop = Math.max(0, top);
        return { text: target.innerText.slice(0, 80), scrollTop: scroller.scrollTop };
      },
      { text, offset },
    );
    if (!found) {
      throw new Error(`no element of the panel holds "${text}"`);
    }
    await sleep(600);
    return { scrolledTo: found };
  }

  async dom(out) {
    const frame = await this.waitPanel();
    const html = await frame.evaluate(() => document.body.outerHTML);
    fs.writeFileSync(out, html.replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").replace(/></g, ">\n<"));
    return { dom: path.resolve(out) };
  }
}

function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// ---- transcript, from the session file the panel writes ----

export function findSession({ session, messageId } = {}) {
  const projects = path.join(CLAUDE_CONFIG, "projects");
  const files = fs
    .readdirSync(projects, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .flatMap((entry) =>
      fs
        .readdirSync(path.join(projects, entry.name))
        .filter((name) => name.endsWith(".jsonl"))
        .map((name) => path.join(projects, entry.name, name)),
    )
    .sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs);
  if (session) {
    return files.find((file) => path.basename(file, ".jsonl") === session);
  }
  // The panel's messages carry the uuids of the session file's entries
  if (messageId) {
    const match = files.find((file) => fs.readFileSync(file, "utf8").includes(messageId));
    if (match) {
      return match;
    }
  }
  return files[0];
}

export function readTranscript(file) {
  const lines = [];
  const pending = new Map();
  for (const raw of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    let event;
    try {
      event = JSON.parse(raw);
    } catch {
      continue;
    }
    // Only the conversation: the request blobs hold the system prompt, sub-agents have their own lines
    if (event.isSidechain || !["user", "assistant"].includes(event.type) || event.isMeta) {
      continue;
    }
    const content = typeof event.message?.content === "string" ? [{ type: "text", text: event.message.content }] : event.message?.content || [];
    for (const part of content) {
      if (event.type === "user" && part.type === "text" && !part.text.trimStart().startsWith("<")) {
        lines.push({ role: "you", text: part.text.trim() });
      } else if (event.type === "assistant" && part.type === "text" && part.text.trim()) {
        lines.push({ role: "claude", text: part.text.trim() });
      } else if (part.type === "tool_use") {
        const input = part.input || {};
        const detail =
          part.name === "AskUserQuestion"
            ? (input.questions || []).map((q) => `${q.question} [${(q.options || []).map((o) => o.label).join(" | ")}]`).join(" ")
            : input.command || input.skill || input.subagent_type || input.file_path || input.pattern || input.url || input.description || JSON.stringify(input).slice(0, 200);
        pending.set(part.id, lines.length);
        lines.push({ role: "tool", tool: part.name, text: String(detail).replace(/\s+/g, " ").slice(0, 500) });
      } else if (part.type === "tool_result") {
        const index = pending.get(part.tool_use_id);
        const text = typeof part.content === "string" ? part.content : (part.content || []).map((piece) => piece.text || "").join(" ");
        // Errors (refusals, failures) and the learner's answers to questions are kept
        if (index !== undefined && (part.is_error || lines[index].tool === "AskUserQuestion")) {
          lines[index].result = text.replace(/\s+/g, " ").slice(0, 300);
          lines[index].error = !!part.is_error;
        }
      }
    }
  }
  return lines;
}

function formatTranscript(lines) {
  return lines
    .map((line) => {
      if (line.role === "tool") {
        const result = line.result ? `\n    ${line.error ? "ERROR " : "-> "}${line.result}` : "";
        return `  ${line.tool}: ${line.text}${result}`;
      }
      return `${line.role === "you" ? "## you" : "## claude"}\n${line.text}`;
    })
    .join("\n");
}

// ---- CLI ----

function parseArgs(argv) {
  const options = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--deny" || arg === "--json") {
      options[arg.slice(2)] = true;
    } else if (arg.startsWith("--")) {
      options[arg.slice(2)] = argv[++i];
    } else {
      options._.push(arg);
    }
  }
  return options;
}

const EXIT = { done: 0, question: 10, plan: 11, dialog: 12, timeout: 2, stuck: 3 };

async function transcriptCommand(options) {
  const driver = await connect({ port: options.port }).catch(() => null);
  const messageId = driver ? (await driver.summary().catch(() => ({}))).lastMessageId : undefined;
  await driver?.close();
  const file = findSession({ session: options.session, messageId });
  if (!file) {
    throw new Error(`no session file in ${CLAUDE_CONFIG}`);
  }
  const session = path.basename(file, ".jsonl");
  const lines = readTranscript(file);
  console.log(options.json ? JSON.stringify({ session, file, lines }, null, 2) : `# session ${session}\n${formatTranscript(lines)}`);
  return 0;
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const [command, ...rest] = options._;
  if (!command || command === "help") {
    const source = fs.readFileSync(fileURLToPath(import.meta.url), "utf8").split(/\r?\n/);
    console.log(source.slice(1, source.findIndex((line) => line.startsWith("import "))).join("\n"));
    return 0;
  }
  if (command === "transcript") {
    return transcriptCommand(options);
  }
  const driver = await connect({ port: options.port, size: options.size });
  const timeoutSec = Number(options.timeout || 900);
  let result;
  try {
    switch (command) {
      case "reset":
        result = await driver.reset(rest, { mode: options.mode });
        break;
      case "open":
        result = await driver.open(rest, { line: options.line });
        break;
      case "diff":
        result = await driver.diff(rest[0], { line: options.line });
        break;
      case "locate":
        result = await driver.locate(rest[0], rest.slice(1), options.clip);
        break;
      case "command":
        await driver.command(rest.join(" "));
        result = { command: rest.join(" ") };
        break;
      case "plocate":
        result = await driver.plocate(rest, options.clip);
        break;
      case "mode":
        result = await driver.setMode(rest[0]);
        break;
      case "panel":
        await driver.openPanel();
        result = { panel: "open" };
        break;
      case "ask": {
        const prompt = options.file ? fs.readFileSync(options.file, "utf8").trim() : rest.join(" ");
        await driver.send(prompt);
        result = await driver.waitTurn({ timeoutSec, deny: options.deny, prompt });
        break;
      }
      case "answer":
        await driver.answer(rest);
        result = await driver.waitTurn({ timeoutSec, deny: options.deny, started: true });
        break;
      case "wait":
        result = await driver.waitTurn({ timeoutSec, deny: options.deny, started: true });
        break;
      case "dialog":
        result = rest[0] ? await driver.clickDialog(rest[0]) : { dialog: await driver.dialog() };
        break;
      case "stop":
        result = await driver.interrupt();
        break;
      case "state":
        result = await driver.state();
        break;
      case "scrollto":
        result = await driver.scrollTo(rest[0], Number(options.offset ?? 60));
        break;
      case "shot":
        result = await driver.shot(rest[0] || "shot.png", options.clip);
        break;
      case "dom":
        result = await driver.dom(rest[0] || "panel-dom.html");
        break;
      default:
        throw new Error(`unknown command ${command}: node drive.mjs help`);
    }
  } finally {
    await driver.close();
  }
  console.log(JSON.stringify(result, null, 2));
  return EXIT[result?.state] ?? 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().then(
    (code) => process.exit(code),
    (error) => {
      console.error(`[drive] ${error.message}`);
      process.exit(1);
    },
  );
}
