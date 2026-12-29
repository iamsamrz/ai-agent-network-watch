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
    if (byId("collector").hidden) byId("mode-label").textContent = "REPLAY + LIVE AUDIT";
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

function resolutionForm(event) {
  const form = document.createElement("form");
  form.className = "incident-resolution";
  const reason = document.createElement("textarea");
  reason.required = true;
  reason.maxLength = 500;
  const evidence = document.createElement("input");
  evidence.required = true;
  evidence.inputMode = "numeric";
  evidence.pattern = "[1-9][0-9]{0,15}";
  for (const [caption, input] of [["Resolution reason", reason], ["Newer blocked evidence event ID", evidence]]) {
    const label = document.createElement("label");
    label.append(caption, input);
    form.append(label);
  }
  const submit = document.createElement("button");
  submit.textContent = "Resolve incident";
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  form.append(submit, status);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    submit.disabled = true;
    try {
      const response = await fetch(`/api/collector/incidents/${event.id}/resolve`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason.value, evidence_id: Number(evidence.value) }),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.error || "Could not resolve. Try again.");
      }
      const resolution = await response.json();
      Object.assign(event, resolution);
      const current = collectorEvents.find((item) => item.id === event.id);
      if (current) Object.assign(current, resolution);
      renderCollector();
    } catch (error) {
      status.textContent = error.message;
      submit.disabled = false;
    }
  });
  return form;
}

function collectorRow(event) {
  const row = document.createElement("li");
  if (event.finding) row.classList.add("collector-finding");
  const title = document.createElement("strong");
  title.textContent = event.finding ? (labels[event.finding] || event.finding) : "Within policy";
  const detail = document.createElement("span");
  detail.textContent = `${event.received_at} · ${event.app} · Request ${event.request_id} · ${event.kind}: ${event.target} · App outcome: ${event.outcome}`;
  row.append(title, detail);
  if (event.finding) {
    if (event.acknowledged_at) {
      const acknowledgement = document.createElement("span");
      acknowledgement.textContent = `Acknowledged by ${event.acknowledged_by} at ${event.acknowledged_at}`;
      row.append(acknowledgement);
    } else if (event.acknowledged_at === null) {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Acknowledge incident";
      const feedback = document.createElement("span");
      feedback.setAttribute("role", "status");
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          const response = await fetch(`/api/collector/incidents/${event.id}/acknowledge`, { method: "POST" });
          if (!response.ok) throw new Error("Acknowledgement unavailable");
          Object.assign(event, await response.json());
          renderCollector();
        } catch {
          feedback.textContent = "Could not acknowledge. Try again.";
          button.disabled = false;
        }
      });
      row.append(button, feedback);
    }
    if (event.prior_incident_id) {
      const recurrent = document.createElement("strong");
      recurrent.textContent = "This happened again";
      const decision = document.createElement("span");
      decision.textContent = `Incident #${event.prior_incident_id} was resolved at ${event.prior_resolved_at} · ${event.prior_resolution_reason}`;
      const evidence = document.createElement("a");
      evidence.href = `/api/collector/incidents/${event.prior_evidence_id}.json`;
      evidence.textContent = `Review prior blocked evidence #${event.prior_evidence_id}`;
      row.append(recurrent, decision, evidence);
    }
    if (event.reminder) {
      const state = document.createElement("strong");
      state.textContent = `Reminder: ${event.reminder.state}`;
      const times = document.createElement("span");
      times.textContent = `Deadline: ${event.reminder.deadline} · Last attempt: ${event.reminder.last_attempt ?? "None recorded"}`;
      row.append(state, times);
    }
    if (event.recurrence_count > 0) {
      const count = document.createElement("span");
      count.textContent = `Later matching alerts: ${event.recurrence_count}`;
      row.append(count);
    }
    if (event.resolved_at) {
      const resolution = document.createElement("span");
      resolution.textContent = `Resolved by ${event.resolved_by} at ${event.resolved_at} · ${event.resolution_reason}`;
      const evidence = document.createElement("a");
      evidence.href = `/api/collector/incidents/${event.evidence_id}.json`;
      evidence.textContent = `Review blocked evidence #${event.evidence_id} · ${event.evidence_received_at}`;
      row.append(resolution, evidence);
    } else if (event.acknowledged_at) {
      row.append(resolutionForm(event));
    }
    for (const [extension, label] of [["md", "Markdown"], ["json", "JSON"]]) {
      const link = document.createElement("a");
      link.href = `/api/collector/incidents/${event.id}.${extension}`;
      link.textContent = `Download incident #${event.id} as ${label}`;
      row.append(link);
    }
  }
  return row;
}

let collectorEvents = [];
const focusedIncident = location.pathname.match(/^\/incidents\/([1-9][0-9]{0,17})$/)?.[1];

function renderCollector() {
  const app = byId("collector-app-filter").value;
  const alertsOnly = byId("collector-alerts-only").checked;
  const visible = collectorEvents.filter((event) => (
    (!app || event.app === app) && (!alertsOnly || event.finding)
  ));
  const list = byId("collector-events");
  const rows = JSON.stringify(visible);
  if (rows !== list.dataset.rows) {
    list.replaceChildren(...visible.map(collectorRow));
    list.dataset.rows = rows;
  }
  byId("collector-count").textContent = `${visible.length} of ${collectorEvents.length} events shown`;
  byId("collector-status").textContent = focusedIncident
    ? (visible.length ? "Showing the linked incident." : "This incident is unavailable or outside retention.")
    : visible.length
    ? "Showing up to 100 recent events. Incident exports include all recorded events for the same app and request."
    : collectorEvents.length ? "No events match these filters." : "Waiting for audit events.";
}

byId("collector-app-filter").addEventListener("change", renderCollector);
byId("collector-alerts-only").addEventListener("change", renderCollector);

async function updateCollector() {
  try {
    const response = await fetch(focusedIncident
      ? `/api/collector/incidents/${focusedIncident}` : "/api/collector/timeline");
    if (!response.ok) throw new Error("Collector unavailable");
    const { enabled, events, private: privateMonitor } = await response.json();
    if (!enabled) return;
    const panel = byId("collector");
    const firstDisplay = panel.hidden;
    panel.hidden = false;
    byId("collector-nav").hidden = false;
    byId("mode-label").textContent = "COLLECTOR CONNECTED";
    if (privateMonitor && firstDisplay) {
      byId("collector-title").textContent = "Private Incident Monitor";
      byId("collector-nav").textContent = "Incident Monitor";
      byId("collector-alerts-only").checked = true;
    }
    if (focusedIncident && firstDisplay) {
      const title = byId("collector-title");
      title.textContent = `Incident #${focusedIncident}`;
      title.tabIndex = -1;
      panel.querySelector(".collector-filters").hidden = true;
      panel.querySelector(".collector-overview").hidden = true;
      const back = document.createElement("a");
      back.href = "/#collector";
      back.textContent = "Back to Incident Monitor";
      title.after(back);
      title.focus();
    }
    collectorEvents = events;
    byId("collector-connection").textContent = "Connected";
    byId("collector-total").textContent = events.length;
    byId("collector-alerts").textContent = events.filter((event) => event.finding).length;
    const apps = [...new Set(events.map((event) => event.app))].sort();
    byId("collector-apps").textContent = apps.length;
    const select = byId("collector-app-filter");
    const selected = select.value;
    if (JSON.stringify(apps) !== select.dataset.apps) {
      select.replaceChildren(new Option("All apps", ""), ...apps.map((app) => new Option(app, app)));
      select.value = apps.includes(selected) ? selected : "";
      select.dataset.apps = JSON.stringify(apps);
    }
    if (!document.activeElement?.closest(".incident-resolution")) renderCollector();
  } catch {
    byId("collector-connection").textContent = "Reconnecting";
    if (!byId("collector").hidden) byId("mode-label").textContent = "COLLECTOR RECONNECTING";
    byId("collector-status").textContent = "Collector unavailable. Retrying.";
  }
  setTimeout(updateCollector, 2000);
}

updateCollector();

async function setupPolicyLab() {
  const response = await fetch("/api/collector/policy-lab");
  if (!response.ok) return;
  const { current, example } = await response.json();
  const editor = byId("proposed-policy");
  const results = byId("policy-lab-results");
  const status = byId("policy-lab-status");
  const run = byId("policy-lab-run");
  const app = byId("policy-lab-app");
  const start = byId("policy-lab-start");
  const end = byId("policy-lab-end");
  let review = null;
  let revision = 0;

  for (const name of Object.keys(current).sort()) app.add(new Option(name, name));

  function invalidate() {
    revision += 1;
    review = null;
    results.hidden = true;
    status.textContent = "";
  }

  function load(policy) {
    editor.value = JSON.stringify(policy, null, 2);
    invalidate();
  }

  function filters() {
    const params = new URLSearchParams();
    if (app.value) params.set("app", app.value);
    if (start.value) params.set("start", `${start.value}Z`);
    if (end.value) params.set("end", `${end.value}Z`);
    return params;
  }

  byId("policy-lab-download").addEventListener("click", () => {
    if (!review) return;
    const file = new Blob([JSON.stringify(review, null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(file);
    const link = document.createElement("a");
    link.href = url;
    link.download = "policy-review.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  load(current);
  byId("policy-lab").hidden = false;
  byId("policy-lab-nav").hidden = false;
  byId("policy-lab-current").addEventListener("click", () => load(current));
  if (Object.keys(current).sort().join() === Object.keys(example).sort().join()) {
    const sample = byId("policy-lab-sample");
    sample.hidden = false;
    sample.addEventListener("click", () => load(example));
  }
  editor.addEventListener("input", invalidate);
  for (const filter of [app, start, end]) filter.addEventListener("change", invalidate);

  byId("policy-lab-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    invalidate();
    const submitted = revision;
    run.disabled = true;
    results.hidden = true;
    status.textContent = "Comparing saved events…";
    try {
      const comparison = await fetch(`/api/collector/policy-lab?${filters()}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: editor.value,
      });
      const data = await comparison.json();
      if (!comparison.ok) throw new Error(data.error || "Comparison unavailable");
      if (submitted !== revision) return;
      review = data;
      status.textContent = `${data.evaluated} ${data.evaluated === 1 ? "event" : "events"} evaluated · ${data.new.length} new · ${data.cleared.length} cleared · ${data.unchanged.length} unchanged`;
      for (const category of ["new", "cleared", "unchanged"]) {
        const rows = data[category].slice(0, 100).map((record) => {
          const row = document.createElement("li");
          const title = document.createElement("strong");
          title.textContent = `${record.app} · ${record.target}`;
          const detail = document.createElement("span");
          const describe = (code) => code ? (labels[code] || code) : "No alert";
          detail.textContent = `Current: ${describe(record.current_finding)} → Proposed: ${describe(record.proposed_finding)} · Request ${record.request_id}`;
          row.append(title, detail);
          return row;
        });
        if (data[category].length > rows.length) {
          const note = document.createElement("li");
          note.textContent = "Showing the first 100 findings. Download the review for the full list.";
          rows.push(note);
        }
        byId(`policy-lab-${category}`).replaceChildren(...rows);
      }
      results.hidden = false;
    } catch (error) {
      if (submitted === revision) status.textContent = `Comparison failed: ${error.message}`;
    } finally {
      run.disabled = false;
    }
  });
}

setupPolicyLab().catch(() => {});

async function refreshConnectedIncident() {
  const panel = byId("connected-incident");
  const button = byId("refresh-connected-incident");
  const status = byId("connected-incident-status");
  button.disabled = true;
  status.textContent = "Refreshing incident…";
  try {
    const response = await fetch("/api/connected-incident", { cache: "no-store" });
    const data = await response.json();
    panel.hidden = !data.enabled;
    if (!data.enabled) return;
    if (!response.ok) throw new Error(data.error);
    const report = data.report;
    const events = byId("connected-incident-events");
    const rows = (report?.timeline ?? []).map((entry) => {
      const item = document.createElement("li");
      const detail = document.createElement("span");
      if (entry.kind === "dependency_advisory") {
        const advisory = document.createElement("a");
        advisory.href = entry.advisory_url;
        advisory.textContent = entry.advisory_id;
        item.append(advisory);
        detail.textContent = `${entry.observed_at} · ${entry.pull_request} · ${entry.package}`;
      } else {
        const title = document.createElement("strong");
        title.textContent = entry.target;
        item.append(title);
        detail.textContent = `${entry.observed_at} · Collector alert #${entry.collector_incident_id} · ${entry.finding}`;
      }
      item.append(detail);
      return item;
    });
    events.replaceChildren(...rows);
    status.textContent = report
      ? `${report.service} · Needs review · Relationship: Unconfirmed`
      : "Waiting for a collector alert in the PR review window.";
  } catch (error) {
    status.textContent = `Refresh failed: ${error.message}`;
  } finally {
    button.disabled = false;
  }
}

byId("refresh-connected-incident").addEventListener("click", refreshConnectedIncident);
void refreshConnectedIncident();
