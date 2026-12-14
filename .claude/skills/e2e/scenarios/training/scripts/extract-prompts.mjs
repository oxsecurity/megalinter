#!/usr/bin/env node
// Lists, per lab, every "Ask your agent" prompt in order, with the "You should now see" text of its step
//   node extract-prompts.mjs --lab 1.3 [--course ../megalinter-training] [--json] [--write DIR]
//   node extract-prompts.mjs --file path/to/lab.md
import fs from "node:fs";
import path from "node:path";

const args = process.argv.slice(2);
const option = (name) => {
  const index = args.indexOf(name);
  return index >= 0 ? args[index + 1] : undefined;
};

const course = path.resolve(option("--course") || process.env.COURSE || "../megalinter-training");
const labId = option("--lab");
let file = option("--file");

if (!file) {
  if (!labId || !/^\d+\.\d+$/.test(labId)) {
    console.error("usage: extract-prompts.mjs --lab N.M | --file lab.md [--course DIR] [--json] [--write DIR]");
    process.exit(2);
  }
  const [level, lab] = labId.split(".");
  const labsDir = path.join(course, "labs", "en");
  const levelDir = fs.readdirSync(labsDir).find((name) => name.startsWith(`level-${level}-`));
  if (!levelDir) {
    console.error(`no level ${level} folder in ${labsDir}`);
    process.exit(1);
  }
  const labFile = fs.readdirSync(path.join(labsDir, levelDir)).find((name) => name.startsWith(`${level}-${lab}-`));
  if (!labFile) {
    console.error(`no lab ${labId} in ${path.join(labsDir, levelDir)}`);
    process.exit(1);
  }
  file = path.join(labsDir, levelDir, labFile);
}

const PROMPT_TITLE = "Ask your agent";
const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);

const steps = [];
let step = null;
let section = "";
for (let i = 0; i < lines.length; i++) {
  const line = lines[i];
  const stepMatch = line.match(/^###\s+(\d+)\.\s+(.*)$/);
  if (stepMatch) {
    step = { number: Number(stepMatch[1]), title: stepMatch[2].trim(), prompts: [], expected: [] };
    steps.push(step);
    section = "";
    continue;
  }
  if (/^##\s/.test(line) && !/^###/.test(line)) {
    // "Check your work" holds prompts too (the course check, the badge claim): it is walked as a last step
    step = /^##\s+Check your work/i.test(line) ? { number: 99, title: "Check your work", prompts: [], expected: [] } : null;
    if (step) steps.push(step);
    continue;
  }
  if (!step) continue;
  const headingMatch = line.match(/^####\s+(.*)$/);
  if (headingMatch) {
    section = headingMatch[1].trim().toLowerCase();
    continue;
  }
  const fenceMatch = line.match(/^(\s*)(`{3,})(\w*)\s+title="([^"]+)"/);
  if (fenceMatch) {
    const [, indent, ticks, , title] = fenceMatch;
    const body = [];
    i++;
    while (i < lines.length && !lines[i].startsWith(`${indent}${ticks}`)) {
      body.push(lines[i].startsWith(indent) ? lines[i].slice(indent.length) : lines[i]);
      i++;
    }
    if (title === PROMPT_TITLE) step.prompts.push(body.join("\n").trim());
    continue;
  }
  if (section === "you should now see" && line.trim()) step.expected.push(line.trim());
}

const withPrompts = steps.filter((one) => one.prompts.length > 0);
const result = { file: path.relative(course, file).replace(/\\/g, "/"), steps: withPrompts };

if (args.includes("--json")) {
  console.log(JSON.stringify(result, null, 2));
} else {
  console.log(`# ${result.file}`);
  for (const one of withPrompts) {
    console.log(`\n## Step ${one.number}. ${one.title}`);
    one.prompts.forEach((prompt, index) => console.log(`\n[prompt ${index + 1}]\n${prompt}`));
    if (one.expected.length) console.log(`\n[you should now see]\n${one.expected.join("\n")}`);
  }
  if (!withPrompts.length) console.log("\n(no prompt in this lab)");
}

const writeDir = option("--write");
if (writeDir) {
  fs.mkdirSync(writeDir, { recursive: true });
  const base = path.basename(file, ".md").split("-").slice(0, 2).join("-");
  for (const one of withPrompts) {
    one.prompts.forEach((prompt, index) => {
      const target = path.join(writeDir, `${base}-step${one.number}-${index + 1}.txt`);
      fs.writeFileSync(target, `${prompt}\n`);
      console.error(`wrote ${target}`);
    });
  }
}
