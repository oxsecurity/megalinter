#!/usr/bin/env node
// Per lab, every image with its pills, the text that cites them and the file to open
//   node review-lab.mjs --lab 1.3 [--course ../megalinter-training] [--lang en]
// A pill is the "(n)" a lab cites in bold and an annotated image draws. The check fails when an image
// is missing, when the lab cites a pill the image does not draw, or when a drawn pill is never cited.
// It never says an image is right: open every file it lists with the Read tool.
import fs from "node:fs";
import path from "node:path";

const args = process.argv.slice(2);
const option = (name) => {
  const index = args.indexOf(name);
  return index >= 0 ? args[index + 1] : undefined;
};

const course = path.resolve(option("--course") || process.env.COURSE || "../megalinter-training");
const lang = option("--lang") || "en";
const labId = option("--lab");
if (!labId || !/^\d+\.\d+$/.test(labId)) {
  console.error("usage: review-lab.mjs --lab N.M [--course DIR] [--lang en]");
  process.exit(2);
}
const [level, lab] = labId.split(".");
const labsDir = path.join(course, "labs", lang);
const levelDir = fs.readdirSync(labsDir).find((name) => name.startsWith(`level-${level}-`));
const labFile = levelDir && fs.readdirSync(path.join(labsDir, levelDir)).find((name) => name.startsWith(`${level}-${lab}-`));
if (!labFile) {
  console.error(`no lab ${labId} in ${labsDir}`);
  process.exit(1);
}
const file = path.join(labsDir, levelDir, labFile);
const lines = fs.readFileSync(file, "utf8").split(/\r?\n/);

const annotationsPath = path.join(course, "labs", "_assets", "annotations.json");
const annotations = fs.existsSync(annotationsPath) ? JSON.parse(fs.readFileSync(annotationsPath, "utf8")).images || {} : {};

const IMAGE_REGEX = /!\[([^\]]*)\]\(([^)]+)\)/g;
const PILL_REGEX = /\*\*\((\d+)\)\*\*/g;

let step = "(before the steps)";
const stepText = {};
for (const line of lines) {
  const stepMatch = line.match(/^###\s+(\d+\..*)$/) || line.match(/^##\s+(.*)$/);
  if (stepMatch) step = stepMatch[1].trim();
  stepText[step] = (stepText[step] || "") + line + "\n";
}

// Pills are numbered through the whole lab: a step citing (n) may draw it on any of its pictures
const imageKey = (target) => {
  const resolved = path.resolve(path.dirname(file), target.split("#")[0]);
  return [resolved, path.relative(path.join(course, "labs", "_assets"), resolved).replace(/\\/g, "/").replace(/^annotated\//, "")];
};
const drawnInStep = {};
let scanStep = "(before the steps)";
for (const line of lines) {
  const stepMatch = line.match(/^###\s+(\d+\..*)$/) || line.match(/^##\s+(.*)$/);
  if (stepMatch) scanStep = stepMatch[1].trim();
  for (const match of line.matchAll(IMAGE_REGEX)) {
    for (const pill of (annotations[imageKey(match[2])[1]] || {}).pills || []) {
      (drawnInStep[scanStep] ||= new Set()).add(pill.n);
    }
  }
}

let failures = 0;
console.log(`# ${path.relative(course, file).replace(/\\/g, "/")}\n`);
let currentStep = "(before the steps)";
lines.forEach((line, index) => {
  const stepMatch = line.match(/^###\s+(\d+\..*)$/) || line.match(/^##\s+(.*)$/);
  if (stepMatch) currentStep = stepMatch[1].trim();
  for (const match of line.matchAll(IMAGE_REGEX)) {
    const [, alt, target] = match;
    const resolved = path.resolve(path.dirname(file), target.split("#")[0]);
    const exists = fs.existsSync(resolved);
    const key = path.relative(path.join(course, "labs", "_assets"), resolved).replace(/\\/g, "/").replace(/^annotated\//, "");
    const drawn = (annotations[key] || annotations[`${key}`] || {}).pills || [];
    const drawnNumbers = drawn.map((pill) => pill.n).sort((a, b) => a - b);
    const cited = [...new Set([...(stepText[currentStep] || "").matchAll(PILL_REGEX)].map((one) => Number(one[1])))].sort((a, b) => a - b);
    const problems = [];
    if (!exists) problems.push("FILE MISSING");
    const stepDrawn = drawnInStep[currentStep] || new Set();
    for (const number of cited) if (stepDrawn.size && !stepDrawn.has(number)) problems.push(`cites (${number}), drawn on no picture of the step`);
    for (const number of drawnNumbers) if (!cited.includes(number)) problems.push(`draws (${number}), never cited`);
    if (problems.length) failures++;
    console.log(`- line ${index + 1}, step "${currentStep}"`);
    console.log(`  alt: ${alt || "(empty)"}`);
    console.log(`  open: ${resolved}`);
    console.log(`  drawn pills: ${drawnNumbers.length ? drawnNumbers.join(", ") : "none"}; cited in the step: ${cited.length ? cited.join(", ") : "none"}`);
    console.log(`  ${problems.length ? "[FAIL] " + problems.join("; ") : "[ok] numbers agree (still open the image)"}`);
  }
});
if (failures) {
  console.log(`\n${failures} image(s) with a problem`);
  process.exit(1);
}
console.log("\nAll images listed. Open each one.");
