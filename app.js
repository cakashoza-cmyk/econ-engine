const FAMILIES = {
  ENE: "Energy", COM: "Commodities", LAB: "Labour", CAP: "Capital and credit",
  DEM: "Demand", IND: "Industry", LOG: "Logistics", TRA: "Trade and currency",
  TEC: "Technology", GOV: "Government", FIN: "Financial conditions", ENV: "Environment"
};
const AVAIL = {
  available_verified: "Available-verified",
  available_unverified: "Available-unverified",
  proxy_only: "Proxy only",
  unknown: "Unknown"
};

const state = { catalog: null, details: {}, q: "", family: "all", avail: "all", selected: null };

const $ = (id) => document.getElementById(id);

function setTheme(next) {
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("ee-theme", next); } catch (e) {}
}

$("themeBtn").addEventListener("click", () => {
  setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  if (state.selected) renderDetail(state.selected);
});

async function boot() {
  try {
    const res = await fetch("api/v1/catalog.json", { cache: "no-store" });
    if (!res.ok) throw new Error("catalog HTTP " + res.status);
    state.catalog = await res.json();
    fillFamily();
    const hash = (location.hash || "").replace(/^#/, "");
    state.selected = hash || firstVisibleId();
    renderList();
    if (state.selected) openVar(state.selected);
    const c = state.catalog.counts || {};
    const when = state.catalog.generated_ist ? state.catalog.generated_ist + " IST" : "Unknown";
    $("buildMeta").textContent =
      `Catalog built ${when}. ${c.variables || 0} variables: ${c.with_live_data || 0} with live official data, ` +
      `${c.available_verified || 0} available-verified, ${c.available_unverified || 0} unverified, ` +
      `${c.proxy_only || 0} proxy only, ${c.unknown || 0} Unknown.`;
  } catch (err) {
    $("buildMeta").textContent = "The catalog could not be loaded. " + err.message;
    $("detail").innerHTML = "<p>Unknown — the catalog file is missing or failed to load. No values have been invented.</p>";
  }
}

function fillFamily() {
  const sel = $("family");
  Object.entries(FAMILIES).forEach(([id, name]) => {
    const o = document.createElement("option");
    o.value = id; o.textContent = name;
    sel.appendChild(o);
  });
}

function visible() {
  const q = state.q.trim().toLowerCase();
  return (state.catalog.variables || []).filter((v) => {
    if (state.family !== "all" && v.family !== state.family) return false;
    if (state.avail === "live" && !v.has_live_data) return false;
    if (state.avail === "nolive" && v.has_live_data) return false;
    if (["available_verified", "available_unverified", "proxy_only", "unknown"].includes(state.avail) && v.data_availability !== state.avail) return false;
    if (!q) return true;
    const aliases = (v.aliases || []).join(" ");
    return (v.id + " " + v.name + " " + aliases + " " + (v.family_name || "")).toLowerCase().includes(q);
  });
}

function firstVisibleId() {
  const rows = visible();
  return rows[0] ? rows[0].id : null;
}

function fmtNum(v, unit) {
  if (v == null || Number.isNaN(Number(v))) return "Unknown";
  const n = Number(v);
  const abs = Math.abs(n);
  const d = abs >= 1000 ? 1 : abs >= 100 ? 2 : abs >= 10 ? 2 : 3;
  return n.toLocaleString("en-IN", { maximumFractionDigits: d }) + (unit ? " " + unit : "");
}

function badgeClass(avail, live, flags) {
  if (avail === "unknown" || (flags && flags.includes("missing"))) return "bad";
  if (avail === "proxy_only" || avail === "available_unverified" || (flags && (flags.includes("stale") || flags.includes("outlier")))) return "warn";
  if (live) return "ok";
  return "";
}

function renderList() {
  const rows = visible();
  $("listCount").textContent = rows.length + " variable" + (rows.length === 1 ? "" : "s");
  const ul = $("varList");
  ul.innerHTML = "";
  if (!rows.length) {
    ul.innerHTML = "<li style='padding:12px;color:var(--muted)'>No variables match these filters.</li>";
    return;
  }
  rows.forEach((v) => {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.type = "button";
    b.dataset.id = v.id;
    if (v.id === state.selected) b.setAttribute("aria-current", "true");
    const latest = v.latest && v.latest.value != null ? fmtNum(v.latest.value, v.latest.unit) : "Unknown";
    b.innerHTML = `<span class="id">${escapeHtml(v.id)}</span><span class="name">${escapeHtml(v.name)}</span>
      <span class="row-meta"><span class="badge ${badgeClass(v.data_availability, v.has_live_data)}">${escapeHtml(AVAIL[v.data_availability] || v.data_availability)}</span>
      <span class="badge">${escapeHtml(latest)}</span></span>`;
    b.addEventListener("click", () => openVar(v.id));
    li.appendChild(b);
    ul.appendChild(li);
  });
}

async function openVar(id) {
  state.selected = id;
  history.replaceState(null, "", "#" + id);
  renderList();
  $("detail").innerHTML = "<p>Loading official observations…</p>";
  try {
    if (!state.details[id]) {
      const res = await fetch("api/v1/variables/" + encodeURIComponent(id) + ".json", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      state.details[id] = await res.json();
    }
    renderDetail(id);
  } catch (err) {
    $("detail").innerHTML = `<p class="value unknown">Unknown</p><p>The detail file for ${escapeHtml(id)} could not be loaded. ${escapeHtml(err.message)}</p>`;
  }
}

function renderDetail(id) {
  const d = state.details[id];
  if (!d) return;
  const v = d.variable;
  const latest = d.latest;
  const live = latest && latest.value != null && !latest.is_missing;
  const flags = ((latest && latest.quality_flag) || "").split(",").filter(Boolean);
  const valueHtml = live
    ? `<p class="value">${escapeHtml(fmtNum(latest.value, latest.unit))}</p>`
    : `<p class="value unknown">Unknown</p>`;
  const dateHtml = latest
    ? `<p class="dates">Observation date ${escapeHtml(latest.observation_date)} · Publication date ${escapeHtml(latest.publication_date)}${latest.revision_no > 1 ? " · revision " + latest.revision_no : ""}</p>`
    : `<p class="dates">No official observation is stored for this variable.</p>`;
  const badges = [
    badge(AVAIL[v.data_availability] || v.data_availability, badgeClass(v.data_availability, live, flags)),
    v.is_proxy ? badge("Proxy", "warn") : "",
    live ? badge("Live official data", "ok") : badge("No live data", "bad"),
    ...flags.filter((f) => f !== "ok").map((f) => badge(f.replaceAll("_", " "), f === "stale" || f === "outlier" || f === "publication_date_unknown" ? "warn" : "bad"))
  ].join("");
  const hist = (d.history || []).filter((p) => p.value != null);
  const chart = hist.length >= 2 ? lineChart(hist) : (live ? "<p class='dates'>Not enough official points to draw a history chart.</p>" : "");
  const series = (d.series || []).map((s) => {
    const last = s.latest && s.latest.value != null ? fmtNum(s.latest.value, s.latest.unit) : "Unknown";
    return `<div class="src"><dt>${escapeHtml(s.series_name)}</dt><dd>${escapeHtml(last)} · ${escapeHtml(s.source_id)}${s.is_primary ? " · primary" : ""}${s.is_proxy ? " · proxy series" : ""}</dd></div>`;
  }).join("") || "<p>No source series is mapped yet.</p>";
  const gaps = (d.gaps || []).map((g) => `<li>${escapeHtml(g)}</li>`).join("");
  const up = linkList(d.upstream, "No recorded upstream drivers.");
  const down = linkList(d.downstream, "No recorded downstream consequences.");
  $("detail").innerHTML = `
    <p class="id" style="font-family:var(--mono);color:var(--muted);margin:0 0 4px">${escapeHtml(v.variable_id)}</p>
    <h2>${escapeHtml(v.name)}</h2>
    <p class="sub">${escapeHtml(FAMILIES[v.family] || v.family)} · ${escapeHtml(v.unit)}</p>
    <div class="badges">${badges}</div>
    ${valueHtml}
    ${dateHtml}
    ${chart}
    <dl class="def"><dt>Definition</dt><dd>${escapeHtml(v.definition)}</dd></dl>
    <dl class="def"><dt>Economic meaning</dt><dd>${escapeHtml(v.economic_meaning || "")}</dd></dl>
    <h3 style="font-size:0.85rem;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted)">Sources</h3>
    ${series}
    ${gaps ? `<div class="gap"><strong>Gaps</strong><ul>${gaps}</ul></div>` : ""}
    <div class="links"><div><h3>Upstream</h3>${up}</div><div><h3>Downstream</h3>${down}</div></div>
  `;
  $("detail").querySelectorAll("a[data-id]").forEach((a) => {
    a.addEventListener("click", (ev) => { ev.preventDefault(); openVar(a.dataset.id); });
  });
}

function linkList(edges, empty) {
  if (!edges || !edges.length) return `<p class="edge">${empty}</p>`;
  return edges.map((e) => {
    const otherId = e.source_variable_id && e.dest_variable_id
      ? (e.dest_name ? /* prefer the 'other' end shown in each column by caller */ null : null)
      : null;
    const id = e._peer || e.source_variable_id || e.dest_variable_id;
    return peerLink(e);
  }).join("");
}

function peerLink(e) {
  // In upstream lists the peer is the source; in downstream lists the peer is the dest.
  // Both fields are present; the visible name/id is chosen from context in the HTML grouping.
  const isUpContext = arguments.length; // unused; render both ends clearly
  const src = e.source_variable_id, dst = e.dest_variable_id;
  const labelSrc = e.source_name || src, labelDst = e.dest_name || dst;
  const peerId = document.getElementById("detail") && false;
  // Always show source → dest, and link the end that is not the open variable.
  const open = state.selected;
  const peer = open === src ? dst : src;
  const peerName = open === src ? labelDst : labelSrc;
  return `<a href="#${encodeURIComponent(peer)}" data-id="${escapeAttr(peer)}">${escapeHtml(peer)} · ${escapeHtml(peerName)}</a>
    <p class="edge">${escapeHtml(e.direction)} · ${escapeHtml(e.lag_label || "lag not stated")} · ${escapeHtml(e.evidence_class)} · ${escapeHtml(e.validation_status)} · ${escapeHtml(e.strength)} strength${e.sensitivity_coefficient == null ? " · no coefficient" : ""}</p>
    <p class="edge">${escapeHtml(e.mechanism)}</p>`;
}

function lineChart(hist) {
  const w = 640, h = 200, p = { l: 48, r: 12, t: 12, b: 28 };
  const vals = hist.map((x) => Number(x.value));
  const min = Math.min(...vals), max = Math.max(...vals);
  const span = max - min || Math.abs(max) || 1;
  const x = (i) => p.l + (i / (hist.length - 1)) * (w - p.l - p.r);
  const y = (v) => p.t + (1 - (v - min) / span) * (h - p.t - p.b);
  const d = hist.map((pt, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(Number(pt.value)).toFixed(1)}`).join(" ");
  const ticks = [0, Math.floor((hist.length - 1) / 2), hist.length - 1].filter((v, i, a) => a.indexOf(v) === i);
  const yt = [min, (min + max) / 2, max];
  const ink = getComputedStyle(document.documentElement).getPropertyValue("--muted").trim() || "#5c6670";
  return `<svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="Official history chart">
    <line class="grid" x1="${p.l}" y1="${p.t}" x2="${p.l}" y2="${h - p.b}"/>
    <line class="grid" x1="${p.l}" y1="${h - p.b}" x2="${w - p.r}" y2="${h - p.b}"/>
    <path class="line" d="${d}"/>
    ${yt.map((v) => `<text class="axis" x="${p.l - 6}" y="${y(v) + 3}" text-anchor="end">${escapeHtml(fmtNum(v, ""))}</text>`).join("")}
    ${ticks.map((i) => `<text class="axis" x="${x(i)}" y="${h - 8}" text-anchor="middle">${escapeHtml(hist[i].observation_date.slice(0, 7))}</text>`).join("")}
  </svg>`;
}

function badge(text, cls) {
  return `<span class="badge ${cls || ""}">${escapeHtml(text)}</span>`;
}
function escapeHtml(s) {
  return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}
function escapeAttr(s) { return escapeHtml(s).replace(/'/g, "&#39;"); }

$("q").addEventListener("input", (e) => { state.q = e.target.value; renderList(); });
$("family").addEventListener("change", (e) => { state.family = e.target.value; renderList(); });
$("avail").addEventListener("change", (e) => { state.avail = e.target.value; renderList(); });
window.addEventListener("hashchange", () => {
  const id = (location.hash || "").replace(/^#/, "");
  if (id && id !== state.selected) openVar(id);
});

boot();
