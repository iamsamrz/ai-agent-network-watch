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
let opened = 0;
let cleared = 0;
let replaysRun = 0;
const snapshots = [];
const activity = [];

function renderHistory() {
  const filter = byId("activity-filter").value;
  const visible = activity.filter(({ action }) => filter === "all" || action.toLowerCase() === filter);
  byId("history").replaceChildren(...visible.map(({ finding, action }) => item(finding, action)));
  byId("history-empty").hidden = visible.length > 0;
}

function renderTelemetry(name, apps, findings) {
  replaysRun += 1;
  snapshots.push({ name, count: findings.length });
  if (snapshots.length > 8) snapshots.shift();
  const max = Math.max(1, ...snapshots.map(({ count }) => count));
  byId("timeline").replaceChildren(...snapshots.map((snapshot) => {
    const row = document.createElement("li");
    const meter = document.createElement("meter");
    meter.max = max;
    meter.value = snapshot.count;
    const label = replayNames[snapshot.name];
    meter.setAttribute("aria-label", `${label}: ${snapshot.count} findings`);
    row.append(`${snapshot.count}`, meter, label);
    return row;
  }));
  const counts = new Map(apps.map((app) => [app, 0]));
  for (const { app } of findings) counts.set(app, (counts.get(app) ?? 0) + 1);
  byId("applications").replaceChildren(...Array.from(counts, ([app, count]) => {
    const row = document.createElement("li");
    const name = document.createElement("strong");
    name.textContent = app;
    const detail = document.createElement("span");
    detail.textContent = count ? `${count} active findings` : "No active findings";
    row.append(name, detail);
    return row;
  }));
  byId("apps-empty").hidden = true;
  byId("timeline-empty").hidden = true;
  byId("opened-count").textContent = opened;
  byId("cleared-count").textContent = cleared;
  byId("replay-count").textContent = replaysRun;
}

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
  for (const [key, finding] of next) {
    if (!active.has(key)) {
      activity.unshift({ finding, action: "Opened" });
      opened += 1;
    }
  }
  for (const [key, finding] of active) {
    if (!next.has(key)) {
      activity.unshift({ finding, action: "Cleared" });
      cleared += 1;
    }
  }
  if (activity.length > 30) activity.length = 30;
  renderHistory();
  renderTelemetry(name, data.applications, data.findings);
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
byId("activity-filter").addEventListener("change", renderHistory);
