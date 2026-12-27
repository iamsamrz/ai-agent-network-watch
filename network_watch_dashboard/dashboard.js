"use strict";

const byId = (id) => document.getElementById(id);
const controls = ["healthy", "red-team", "sequence", "language", "run-language"].map(byId);
const labels = {
  EGRESS_OUTSIDE_POLICY: "Destination outside policy",
  GUARDRAIL_BLOCK: "Guardrail blocked an action",
  HEARTBEAT_MISSING_OR_STALE: "Missing or stale heartbeat",
  TOOL_OUTSIDE_POLICY: "Tool outside policy",
};
const replayNames = {
  healthy: "Healthy", "red-team": "Red-team",
  shell: "Linux shell", java: "Java", cpp: "C++", flex: "Lex/Flex",
};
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

function showResult(name, data, report) {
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
  byId("download").href = report;
  byId("download").hidden = false;
}

async function run(replays) {
  controls.forEach((button) => { button.disabled = true; });
  try {
    for (const [index, name] of replays.entries()) {
      if (index > 0) await new Promise((resolve) => setTimeout(resolve, 1700));
      const response = await fetch(`/api/${name}`);
      if (!response.ok) throw new Error("Replay unavailable");
      showResult(name, await response.json(), `/api/${name}.md`);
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
byId("run-language").addEventListener("click", async () => {
  const name = byId("language").value;
  controls.forEach((control) => { control.disabled = true; });
  byId("status").textContent = `Running the ${replayNames[name]} example…`;
  try {
    const response = await fetch(`/api/language/${name}`, { method: "POST" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    showResult(name, data, data.download);
  } catch (error) {
    byId("status").textContent = error instanceof SyntaxError
      ? "The language example is unavailable. Try again when the dashboard is ready."
      : error.message;
  } finally {
    controls.forEach((control) => { control.disabled = false; });
  }
});

function incidentRow(incident) {
  const row = item(incident, incident.cleared_at ? "Cleared" : "Opened");
  const dates = document.createElement("span");
  dates.textContent = `Opened: ${incident.opened_at}` +
    (incident.cleared_at ? ` · Cleared: ${incident.cleared_at}` : "");
  const download = document.createElement("a");
  download.href = `/api/incidents/${incident.id}.md`;
  download.download = `incident-${incident.id}.md`;
  download.textContent = `Download incident #${incident.id}`;
  row.append(dates, download);
  return row;
}

async function updateLive() {
  let delay = 5;
  try {
    const response = await fetch("/api/live");
    if (!response.ok) throw new Error("Live monitor unavailable");
    const data = await response.json();
    if (!data.enabled) return;
    delay = Math.min(30, data.interval);
    byId("mode-label").textContent = "REPLAY + LIVE AUDIT";
    byId("live").hidden = false;
    byId("live-nav").hidden = false;
    byId("live-count").textContent = `${data.active} active`;
    const last = data.updated ? `Last successful check: ${data.updated}` : "Waiting for the first valid snapshot.";
    const status = data.error ? `Telemetry error: ${data.error}. ${last}` : last;
    if (byId("live-status").textContent !== status) byId("live-status").textContent = status;
    const list = byId("incident-list");
    const rows = JSON.stringify(data.incidents);
    if (list.dataset.rows !== rows) {
      list.replaceChildren(...data.incidents.map(incidentRow));
      list.dataset.rows = rows;
    }
    byId("live-empty").hidden = data.incidents.length > 0;
  } catch {
    if (!byId("live").hidden) {
      byId("live-status").textContent = "Live monitor unavailable. Retrying.";
    }
  }
  setTimeout(updateLive, delay * 1000);
}

updateLive();

function collectorRow(event) {
  const row = document.createElement("li");
  const title = document.createElement("strong");
  title.textContent = event.finding ? (labels[event.finding] || event.finding) : "Within policy";
  const detail = document.createElement("span");
  detail.textContent = `${event.received_at} · ${event.app} · Request ${event.request_id} · ${event.kind}: ${event.target} · App outcome: ${event.outcome}`;
  row.append(title, detail);
  if (event.finding) {
    for (const [extension, label] of [["md", "Markdown"], ["json", "JSON"]]) {
      const link = document.createElement("a");
      link.href = `/api/collector/incidents/${event.id}.${extension}`;
      link.textContent = `Download incident #${event.id} as ${label}`;
      row.append(link);
    }
  }
  return row;
}

async function updateCollector() {
  try {
    const response = await fetch("/api/collector/timeline");
    if (!response.ok) throw new Error("Collector unavailable");
    const { enabled, events } = await response.json();
    if (!enabled) return;
    byId("collector").hidden = false;
    byId("collector-nav").hidden = false;
    const list = byId("collector-events");
    const rows = JSON.stringify(events);
    if (rows !== list.dataset.rows) {
      list.replaceChildren(...events.map(collectorRow));
      list.dataset.rows = rows;
    }
    byId("collector-count").textContent = `${events.filter((event) => event.finding).length} alerts in view`;
    byId("collector-status").textContent = events.length
      ? "Showing up to 100 recent events. Incident exports include all recorded events for the same app and request."
      : "Waiting for audit events.";
  } catch {
    byId("collector-status").textContent = "Collector unavailable. Retrying.";
  }
  setTimeout(updateCollector, 2000);
}

updateCollector();
