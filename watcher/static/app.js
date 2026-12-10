"use strict";

const $ = (id) => document.getElementById(id);
const state = { targets: [], status: null, report: null, view: "overview", selection: null, busy: false, customRange: false };
const colors = ["#51dfb1", "#79b5ff", "#ffcb7c", "#c5a0ff", "#ff879c", "#60d6ee", "#d9e586", "#f7b7ef"];
const metricNames = { latency_ms: "Latency", success_percent: "Success", loss_percent: "Failed attempts" };

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function showError(error) {
  $("error").textContent = error.message || String(error);
  $("error").classList.remove("hidden");
}
async function api(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...options.headers },
  });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = Array.isArray(body.detail)
        ? body.detail.map((item) => `${item.loc.join(".")}: ${item.msg}`).join("; ")
        : body.detail || body.scheduler_error || message;
    } catch (error) {
      if (!(error instanceof SyntaxError)) throw error;
    }
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}
function guarded(action) {
  return async (event) => {
    try { await action(event); } catch (error) { showError(error); }
  };
}
function number(value, suffix = "", digits = 1) {
  return value == null ? "--" : `${Number(value).toLocaleString(undefined, { maximumFractionDigits: digits })}${suffix}`;
}
function duration(seconds) {
  if (seconds == null) return "--";
  if (seconds < 60) return `${number(seconds)}s`;
  if (seconds < 3600) return `${number(seconds / 60)}m`;
  return `${number(seconds / 3600)}h`;
}
function coverage(percent) {
  return percent > 0 && percent < 0.1 ? "<0.1%" : number(percent, "%");
}
function date(timestamp) { return new Date(timestamp * 1000).toLocaleString(); }
function localInput(dateValue) {
  const local = new Date(dateValue.getTime() - dateValue.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 19);
}
function updateReportRange() {
  $("report-end").value = localInput(new Date());
  $("report-start").value = localInput(new Date(Date.now() - Number($("period").value) * 3600000));
}
function rangeParams(custom = false) {
  let end = Date.now() / 1000;
  let start = end - Number($("period").value) * 3600;
  if (custom) {
    start = new Date($("report-start").value).getTime() / 1000;
    end = new Date($("report-end").value).getTime() / 1000;
  }
  if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end) throw new Error("Choose a valid date range.");
  return new URLSearchParams({ start: String(start), end: String(end), points: "300" });
}
function selectedIds() {
  return [...$("report-targets").querySelectorAll("input:checked")].map((input) => Number(input.value));
}
function setView(view) {
  state.view = view;
  for (const name of ["overview", "reports", "admin"]) {
    $(`${name}-view`).classList.toggle("hidden", name !== view);
  }
  document.querySelectorAll("[data-view]").forEach((button) => button.classList.toggle("active", button.dataset.view === view));
  $("page-title").textContent = { overview: "Network overview", reports: "Explore your network", admin: "Make it your own" }[view];
  $("page-subtitle").textContent = {
    overview: "A clearer picture of what's between you and the internet.",
    reports: "Correlate targets, protocols, and quality metrics in one place.",
    admin: "Configure your checks. Keep your data. No extra services.",
  }[view];
  $("range-control").classList.toggle("hidden", view !== "overview");
}
function renderCards(report) {
  $("cards").replaceChildren();
  for (const item of report.targets) {
    const target = item.target;
    const card = node("article", null, "panel card");
    const top = node("div", null, "card-top");
    top.append(node("h3", target.name), node("span", `${target.kind.toUpperCase()} / ${target.scope}`, "tag"));
    const scoreClass = item.uptime_percent == null ? "" : item.uptime_percent < 95 ? "bad" : item.uptime_percent < 99.9 ? "warning" : "";
    card.append(top, node("div", number(item.uptime_percent, "%", 2), `score ${scoreClass}`), node("div", "Observed uptime", "score-label"));
    const stats = node("div", null, "card-stats");
    for (const [label, value] of [
      ["Downtime incidents", item.incident_count], ["Avg downtime", duration(item.average_downtime_seconds)],
      ["Avg latency", number(item.average_latency_ms, " ms")], ["Failed attempts", number(item.average_loss_percent, "%")],
    ]) {
      const stat = node("div", null, "stat");
      stat.append(node("strong", value), node("span", label));
      stats.append(stat);
    }
    card.append(stats, node("p", `${coverage(item.coverage_percent)} coverage / ${number(item.samples)} checks${target.enabled ? "" : " / disabled"}`, "coverage"));
    $("cards").append(card);
  }
  $("empty-state").classList.toggle("hidden", state.targets.length > 0);
}
function liveStatus(target, result) {
  if (!target.enabled) return ["Disabled", "unknown"];
  if (!result || state.status.now - result.timestamp > target.interval_seconds * 2) return ["No fresh data", "unknown"];
  if (!result.success) return ["Down", "down"];
  if (result.loss_percent > 0) return ["Degraded", "partial"];
  return ["Up", ""];
}
function renderStatus() {
  const hint = state.status.diagnosis;
  $("diagnosis").className = `diagnosis panel ${hint.code}`;
  $("diagnosis-title").textContent = {
    healthy: "Your monitored paths look healthy", local: "Start with the local network",
    upstream: "An upstream issue is possible", partial: "A closer look is needed",
    insufficient: "Let's build a useful baseline",
  }[hint.code];
  $("diagnosis-message").textContent = hint.message;
  $("diagnosis-caveat").textContent = hint.caveat;
  $("live-targets").replaceChildren();
  for (const target of state.targets) {
    const result = state.status.latest[target.id];
    const row = node("tr", null, "target-row");
    const [label, className] = liveStatus(target, result);
    row.tabIndex = 0;
    row.setAttribute("aria-label", `View check attempts for ${target.name}`);
    const statusCell = node("td");
    statusCell.append(node("span", label, `status-pill ${className}`));
    row.append(node("td", target.name), node("td", `${target.kind.toUpperCase()} / ${target.scope}`), statusCell,
      node("td", number(result?.latency_ms, " ms")), node("td", number(result?.loss_percent, "%")),
      node("td", result ? date(result.timestamp) : "Awaiting first check"));
    const open = guarded(() => details(target));
    row.addEventListener("click", open);
    row.addEventListener("keydown", (event) => { if (event.key === "Enter") open(event); });
    $("live-targets").append(row);
  }
}
async function details(target) {
  const rows = await api(`/api/targets/${target.id}/results?limit=20`);
  $("detail-title").textContent = `${target.name} - recent checks`;
  $("detail-content").replaceChildren();
  if (!rows.length) $("detail-content").append(node("p", "No observations yet."));
  for (const row of rows) {
    const disclosure = node("details", null, "detail-check");
    disclosure.append(node("summary", `${date(row.timestamp)} / ${row.success ? "UP" : "DOWN"} / ${number(row.latency_ms, " ms")} / ${number(row.loss_percent, "%")} failed`));
    disclosure.append(node("p", `Total check time: ${number(row.duration_ms, " ms")}`, "muted"));
    if (row.error) disclosure.append(node("p", row.error, "error-text"));
    disclosure.append(node("pre", JSON.stringify(row.attempts, null, 2)));
    $("detail-content").append(disclosure);
  }
  $("detail-dialog").showModal();
}
function renderTargetSelection() {
  const filter = $("type-filter").value;
  const selected = state.selection;
  $("report-targets").replaceChildren();
  for (const target of state.targets.filter((item) => !filter || item.kind === filter)) {
    const label = node("label");
    const checkbox = node("input");
    checkbox.type = "checkbox"; checkbox.value = String(target.id);
    checkbox.checked = selected === null || selected.has(target.id);
    checkbox.addEventListener("change", () => {
      state.selection = new Set(selectedIds());
      renderReport();
    });
    label.append(checkbox, document.createTextNode(`${target.name} (${target.kind.toUpperCase()})`));
    $("report-targets").append(label);
  }
  if (!$("report-targets").childElementCount) $("report-targets").append(node("span", "No matching targets.", "muted"));
}
const svgNS = "http://www.w3.org/2000/svg";
function svgNode(tag, attributes = {}, text) {
  const element = document.createElementNS(svgNS, tag);
  Object.entries(attributes).forEach(([key, value]) => element.setAttribute(key, String(value)));
  if (text !== undefined) element.textContent = text;
  return element;
}
function drawChart(items, report) {
  const metrics = [...$("report-metrics").querySelectorAll("input:checked")].map((input) => input.value);
  $("chart").replaceChildren(); $("chart-legend").replaceChildren();
  if (!items.length || !metrics.length) {
    $("chart").append(node("p", "Select at least one target and one metric.", "muted"));
    return;
  }
  const svg = svgNode("svg", { viewBox: "0 0 1100 330", "aria-hidden": "true" });
  const left = 60, right = 1040, top = 20, bottom = 280;
  let maxLatency = 10;
  if (metrics.includes("latency_ms")) {
    for (const item of items) for (const point of item.series) maxLatency = Math.max(maxLatency, point.latency_ms || 0);
  }
  maxLatency = Math.ceil(maxLatency * 1.15 / 10) * 10;
  for (let index = 0; index <= 4; index++) {
    const y = bottom - (bottom - top) * index / 4;
    svg.append(svgNode("line", { x1: left, y1: y, x2: right, y2: y, stroke: "#2a3950", "stroke-dasharray": "3 5" }));
    svg.append(svgNode("text", { x: left - 12, y: y + 4, "text-anchor": "end" }, number(maxLatency * index / 4)));
    svg.append(svgNode("text", { x: right + 12, y: y + 4 }, `${25 * index}%`));
    const time = report.start + (report.end - report.start) * index / 4;
    svg.append(svgNode("text", { x: left + (right - left) * index / 4, y: 310, "text-anchor": "middle" },
      new Date(time * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })));
  }
  let hasPoints = false;
  items.forEach((item, index) => {
    const color = colors[index % colors.length];
    metrics.forEach((metric) => {
      const dash = metric === "success_percent" ? "8 5" : metric === "loss_percent" ? "2 4" : "";
      let path = "", lastTime = null;
      for (const point of item.series) {
        const value = point[metric];
        if (value == null) { lastTime = null; continue; }
        hasPoints = true;
        const x = left + (point.timestamp - report.start) / (report.end - report.start) * (right - left);
        const y = bottom - value / (metric === "latency_ms" ? maxLatency : 100) * (bottom - top);
        const gap = lastTime === null || point.timestamp - lastTime > (report.end - report.start) / report.points * 1.5;
        path += `${gap ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)} `;
        lastTime = point.timestamp;
        const circle = svgNode("circle", { cx: x, cy: y, r: 2.5, fill: color });
        circle.append(svgNode("title", {}, `${item.target.name} / ${metricNames[metric]}: ${number(value, metric === "latency_ms" ? " ms" : "%")} / ${date(point.timestamp)} / ${point.samples} samples`));
        svg.append(circle);
      }
      svg.append(svgNode("path", { d: path, fill: "none", stroke: color, "stroke-width": 2, "stroke-dasharray": dash }));
      const legend = node("span", null, "legend-item");
      // SVG swatches keep all styling compatible with the no-inline-style CSP.
      const swatch = svgNode("svg", { width: 24, height: 12, "aria-hidden": "true" });
      swatch.append(svgNode("line", { x1: 0, y1: 6, x2: 24, y2: 6, stroke: color, "stroke-width": 3, "stroke-dasharray": dash }));
      legend.append(swatch, document.createTextNode(`${item.target.name} / ${metricNames[metric]}`));
      $("chart-legend").append(legend);
    });
  });
  if (!hasPoints) svg.append(svgNode("text", { x: 550, y: 150, "text-anchor": "middle" }, "No observations in this time range."));
  $("chart").append(svg);
}
function renderReport() {
  if (!state.report) return;
  const ids = new Set(selectedIds());
  const items = state.report.targets.filter((item) => ids.has(item.target.id));
  drawChart(items, state.report);
  $("report-summary").replaceChildren(); $("incidents").replaceChildren();
  for (const item of items) {
    const row = node("tr");
    [
      item.target.name, number(item.uptime_percent, "%", 2), coverage(item.coverage_percent),
      item.incident_count, duration(item.average_downtime_seconds), number(item.average_latency_ms, " ms"),
      number(item.p95_latency_ms, " ms"), number(item.jitter_ms, " ms"), number(item.average_loss_percent, "%"),
    ].forEach((value) => row.append(node("td", value)));
    $("report-summary").append(row);
    for (const incident of item.incidents) {
      const incidentRow = node("tr");
      [item.target.name, date(incident.start), date(incident.end), duration(incident.duration_seconds)]
        .forEach((value) => incidentRow.append(node("td", value)));
      $("incidents").append(incidentRow);
    }
    if (item.incidents_omitted) {
      const row = node("tr");
      const cell = node("td", `${item.target.name}: ${item.incidents_omitted} more incidents. Narrow the date range to inspect them.`, "muted");
      cell.colSpan = 4;
      row.append(cell); $("incidents").append(row);
    }
  }
  if (!$("incidents").childElementCount) {
    const cell = node("td", "No observed downtime in the selected data.", "muted");
    cell.colSpan = 4;
    const row = node("tr"); row.append(cell); $("incidents").append(row);
  }
  const params = new URLSearchParams({ start: state.report.start, end: state.report.end, points: state.report.points });
  if (ids.size) params.set("target_ids", [...ids].join(","));
  $("export").href = `/api/report.csv?${params}`;
  $("export").classList.toggle("hidden", ids.size === 0);
}
function renderAdmin() {
  $("admin-targets").replaceChildren();
  if (!state.targets.length) $("admin-targets").append(node("p", "No targets yet. Add one to start monitoring.", "muted"));
  for (const target of state.targets) {
    const item = node("div", null, "admin-target");
    const text = node("div");
    text.append(node("strong", target.name), node("p", `${target.kind.toUpperCase()} / ${target.address}${target.port ? `:${target.port}` : ""}`),
      node("p", `${target.enabled ? "Enabled" : "Disabled"} / every ${target.interval_seconds}s / ${target.attempts} attempt(s)`));
    const actions = node("div", null, "actions");
    const edit = node("button", "Edit", "secondary");
    edit.addEventListener("click", () => editTarget(target));
    const remove = node("button", "Delete", "secondary danger");
    remove.addEventListener("click", guarded(async () => {
      if (!confirm(`Delete "${target.name}" and ALL its historical results? This cannot be undone.`)) return;
      await api(`/api/targets/${target.id}`, { method: "DELETE" });
      if ($("target-id").value === String(target.id)) resetForm();
      await refresh();
    }));
    actions.append(edit, remove); item.append(text, actions); $("admin-targets").append(item);
  }
}
const fieldMap = {
  name: "name", kind: "kind", scope: "scope", address: "address", interval_seconds: "interval",
  timeout_seconds: "timeout", attempts: "attempts", port: "port", dns_name: "dns-name",
  dns_type: "dns-type", expected_status: "status",
};
const identityFields = ["kind", "scope", "address", "port", "dns-name", "dns-type", "status"];
function updateFields() {
  const kind = $("target-kind").value;
  $("http-fields").classList.toggle("hidden", kind !== "http");
  $("dns-fields").classList.toggle("hidden", kind !== "dns");
  $("port-field").classList.toggle("hidden", !["dns", "tcp"].includes(kind));
  $("target-port").required = kind === "tcp";
  $("address-label").textContent = kind === "http" ? "Full HTTP / HTTPS URL" : kind === "dns" ? "DNS server IP address" : "IP address or hostname";
  $("target-address").placeholder = kind === "http" ? "https://example.com" : kind === "dns" ? "1.1.1.1" : "192.168.1.1";
}
function resetForm() {
  $("target-form").reset(); $("target-id").value = "";
  $("form-title").textContent = "Add a target";
  $("identity-note").classList.add("hidden"); $("save-status").textContent = "";
  identityFields.forEach((field) => { $(`target-${field}`).disabled = false; });
  updateFields();
}
function editTarget(target) {
  $("target-id").value = target.id;
  Object.entries(fieldMap).forEach(([key, field]) => { $(`target-${field}`).value = target[key] ?? ""; });
  $("target-enabled").checked = target.enabled;
  $("form-title").textContent = `Edit ${target.name}`; $("save-status").textContent = "";
  $("identity-note").classList.remove("hidden");
  identityFields.forEach((field) => { $(`target-${field}`).disabled = true; });
  updateFields(); $("target-form").scrollIntoView({ behavior: "smooth", block: "start" });
}
async function loadReport(custom) {
  state.report = await api(`/api/report?${rangeParams(custom)}`);
  renderReport();
}
async function refresh() {
  if (state.busy) return;
  state.busy = true;
  try {
    const [targets, status, health] = await Promise.all([api("/api/targets"), api("/api/status"), api("/api/health")]);
    state.targets = targets; state.status = status;
    $("monitor-status").textContent = health.status === "ok" ? "Monitoring active / refreshes every 10s" : "Monitor error";
    renderStatus(); renderTargetSelection(); renderAdmin();
    if (state.view === "overview") {
      const report = await api(`/api/report?${rangeParams()}`);
      renderCards(report);
    }
    $("last-refresh").textContent = `Updated ${new Date().toLocaleTimeString()}`;
    $("error").classList.add("hidden");
  } catch (error) {
    $("monitor-status").textContent = "Monitor unavailable"; showError(error);
  } finally { state.busy = false; }
}
document.querySelectorAll("[data-view]").forEach((button) => button.addEventListener("click", guarded(async () => {
  setView(button.dataset.view);
  if (state.view === "reports") {
    if (!state.customRange) updateReportRange();
    await loadReport(true);
  }
  else await refresh();
})));
$("get-started").addEventListener("click", () => { setView("admin"); $("target-name").focus(); });
$("period").addEventListener("change", guarded(refresh));
$("report-form").addEventListener("submit", guarded(async (event) => { event.preventDefault(); await loadReport(true); }));
for (const id of ["report-start", "report-end"]) {
  $(id).addEventListener("input", () => { state.customRange = true; });
}
$("type-filter").addEventListener("change", () => { state.selection = null; renderTargetSelection(); renderReport(); });
$("report-metrics").addEventListener("change", renderReport);
$("target-kind").addEventListener("change", updateFields);
$("cancel-edit").addEventListener("click", resetForm);
$("close-details").addEventListener("click", () => $("detail-dialog").close());
$("target-form").addEventListener("submit", guarded(async (event) => {
  event.preventDefault();
  const target = {};
  Object.entries(fieldMap).forEach(([key, field]) => { target[key] = $(`target-${field}`).value; });
  for (const key of ["interval_seconds", "timeout_seconds", "attempts", "expected_status"]) target[key] = Number(target[key]);
  target.port = target.port ? Number(target.port) : null;
  target.enabled = $("target-enabled").checked;
  const id = $("target-id").value;
  const submit = $("target-form").querySelector('[type="submit"]');
  submit.disabled = true;
  $("save-status").textContent = "Saving target...";
  try {
    await api(`/api/targets${id ? `/${id}` : ""}`, { method: id ? "PUT" : "POST", body: JSON.stringify(target) });
    resetForm(); $("save-status").textContent = "Target saved. Enabled checks will run automatically.";
    await refresh();
  } catch (error) {
    $("save-status").textContent = "Target was not saved.";
    throw error;
  } finally { submit.disabled = false; }
}));
$("settings-form").addEventListener("submit", guarded(async (event) => {
  event.preventDefault();
  await api("/api/settings", { method: "PUT", body: JSON.stringify({ retention_days: Number($("retention").value) }) });
  $("settings-status").textContent = "Retention saved.";
}));
updateReportRange();
guarded(async () => { $("retention").value = (await api("/api/settings")).retention_days; })();
updateFields();
refresh();
setInterval(refresh, 10000);
