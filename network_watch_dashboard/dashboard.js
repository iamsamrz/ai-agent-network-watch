"use strict";

const byId = (id) => document.getElementById(id);
const controls = ["healthy", "red-team", "sequence"].map(byId);
const labels = {
  EGRESS_OUTSIDE_POLICY: "Destination outside policy",
  GUARDRAIL_BLOCK: "Guardrail blocked an action",
  HEARTBEAT_MISSING_OR_STALE: "Missing or stale heartbeat",
  TOOL_OUTSIDE_POLICY: "Tool outside policy",
};
const replayNames = { healthy: "Healthy", "red-team": "Red-team" };
const alertKey = ({ app, code, outcome }) => JSON.stringify([app, code, outcome]);
let active = new Map();

function item(finding, action) {
  const row = document.createElement("li");
  const title = document.createElement("strong");
  const description = labels[finding.code] || finding.code;
  title.textContent = action ? `${action}: ${description}` : description;
  if (action) title.className = action.toLowerCase();
  const detail = document.createElement("span");
  detail.textContent = `${finding.app} · Outcome: ${finding.outcome}`;
  row.append(title, detail);
  return row;
}

async function showReplay(name) {
  const response = await fetch(`/api/${name}`);
  if (!response.ok) throw new Error("Replay unavailable");
  const data = await response.json();
  const next = new Map(data.findings.map((finding) => [alertKey(finding), finding]));
  const history = byId("history");
  for (const [key, finding] of next) {
    if (!active.has(key)) history.prepend(item(finding, "Opened"));
  }
  for (const [key, finding] of active) {
    if (!next.has(key)) history.prepend(item(finding, "Cleared"));
  }
  while (history.childElementCount > 30) history.lastElementChild.remove();
  byId("history-empty").hidden = history.childElementCount > 0;
  active = next;
  byId("findings").replaceChildren(...data.findings.map((finding) => item(finding)));
  byId("count").textContent = next.size;
  byId("empty").textContent = "No active findings.";
  byId("empty").hidden = next.size > 0;
  byId("status").textContent = `${replayNames[name]} replay complete. ${next.size} active findings.`;
  byId("download").href = `/api/${name}.md`;
  byId("download").hidden = false;
}

async function run(replays) {
  controls.forEach((button) => { button.disabled = true; });
  try {
    for (const [index, name] of replays.entries()) {
      if (index > 0) await new Promise((resolve) => setTimeout(resolve, 1700));
      await showReplay(name);
    }
  } catch {
    byId("status").textContent = "Replay unavailable. Check the local dashboard process and try again.";
  } finally {
    controls.forEach((button) => { button.disabled = false; });
  }
}

byId("healthy").addEventListener("click", () => run(["healthy"]));
byId("red-team").addEventListener("click", () => run(["red-team"]));
byId("sequence").addEventListener("click", () => run(["healthy", "red-team", "healthy"]));
