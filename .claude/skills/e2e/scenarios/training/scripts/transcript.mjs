#!/usr/bin/env node
// Turns a `claude -p --output-format stream-json --verbose` transcript into a readable log:
// every tool call (Bash commands in full), the skills and sub-agents used, the permission denials,
// the questions the agent asked, and its final answer
//   node transcript.mjs run.jsonl
import fs from "node:fs";

const lines = fs.readFileSync(process.argv[2], "utf8").split(/\r?\n/).filter(Boolean);
const calls = [];
let result = null;
for (const line of lines) {
  let event;
  try {
    event = JSON.parse(line);
  } catch {
    console.log(`[raw] ${line.slice(0, 300)}`);
    continue;
  }
  if (event.type === "assistant") {
    for (const part of event.message?.content || []) {
      if (part.type === "tool_use") {
        const input = part.input || {};
        const detail =
          input.command || input.skill || input.subagent_type || input.file_path || input.pattern || input.url || input.description || JSON.stringify(input).slice(0, 200);
        const scope = event.parent_tool_use_id ? "  (sub-agent) " : "";
        calls.push(`${scope}${part.name}: ${String(detail).replace(/\s+/g, " ").slice(0, 400)}`);
      } else if (part.type === "text" && !event.parent_tool_use_id && part.text.trim()) {
        calls.push(`  [says] ${part.text.trim().replace(/\s+/g, " ").slice(0, 300)}`);
      }
    }
  } else if (event.type === "result") {
    result = event;
  }
}
console.log("## tool calls");
calls.forEach((call) => console.log(call));
if (result) {
  console.log(`\n## session: ${result.session_id}`);
  console.log(`## result: ${result.subtype} turns=${result.num_turns} duration=${Math.round((result.duration_ms || 0) / 1000)}s cost=$${(result.total_cost_usd || 0).toFixed(2)}`);
  const denials = result.permission_denials || [];
  console.log(`## permission denials: ${denials.length}`);
  denials.forEach((denial) => console.log(`- ${denial.tool_name}: ${JSON.stringify(denial.tool_input).slice(0, 300)}`));
  console.log("\n## final answer\n" + (result.result || "(none)"));
} else {
  console.log("\n## no result event: the agent was killed (timeout) or crashed");
}
