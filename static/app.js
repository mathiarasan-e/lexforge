/* LexForge front-end — no framework, no build step. */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const state = {
  provisions: [],
  byId: {},
  amendments: [],
  jurisdictions: [],
  selected: new Set(),
  evidenceFilter: "ALL",
  result: null,
  simulation: null,
};

const esc = (s) =>
  String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

const SEV_LABEL = { high: "High", medium: "Medium", low: "Low", resolved: "Resolved" };
const SHORT_NAME = { IN: "India", EU: "European Union", SG: "Singapore", US: "United States" };
const shortName = (code) =>
  SHORT_NAME[code] || (state.jurisdictions.find((j) => j.code === code) || {}).name || code;
const CHECK_SVG =
  '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true" focusable="false"><path d="M20 6 9 17l-5-5"/></svg>';
const REDUCE_MOTION = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const scrollBehavior = () => (REDUCE_MOTION ? "auto" : "smooth");

function toast(message) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 3200);
}

const KEY_STORAGE = "lexforge_gemini_key";
const MODEL_STORAGE = "lexforge_gemini_model";

function aiHeaders() {
  const headers = {};
  const key = sessionStorage.getItem(KEY_STORAGE);
  if (key) {
    headers["X-Gemini-Key"] = key;
    headers["X-Gemini-Model"] = sessionStorage.getItem(MODEL_STORAGE) || "gemini-2.5-flash";
  }
  return headers;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...aiHeaders(),
      ...(options.headers || {}),
    },
  });
  if (!res.ok) {
    let detail = "Request failed";
    try {
      const body = await res.json();
      detail = body.error || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  return res.json();
}

/* ---------------- init ---------------- */
document.addEventListener("DOMContentLoaded", async () => {
  bindInputs();
  bindDrawer();
  observeReveals();
  updateCharCount();
  $('#featureInput').addEventListener("input", updateCharCount);

  try {
    const [health, corpus, amendments] = await Promise.all([
      api("/api/health"),
      api("/api/provisions"),
      api("/api/amendments"),
    ]);
    state.provisions = corpus.provisions;
    state.byId = Object.fromEntries(corpus.provisions.map((p) => [p.id, p]));
    state.jurisdictions = corpus.jurisdictions;
    state.amendments = amendments.amendments;
    $("#corpusVersion").textContent = corpus.corpus_version;
    setHealth(
      true,
      health.ai === "groq"
        ? "Groq connected"
        : health.ai === "gemini"
        ? "Gemini connected"
        : "Rules engine live"
    );
    refreshKeyState();
    $("#footerEngine").textContent = `Engine: ${
      health.ai === "groq"
        ? "Groq + corpus"
        : health.ai === "gemini"
        ? "Gemini + corpus"
        : "deterministic corpus"
    }`;
    renderJurisdictionChips();
    renderEvidenceFilters();
    renderEvidence();
    renderAmendmentSelect();
    const params = new URLSearchParams(location.search);
    if (params.get("demo") === "1" || params.get("run")) {
      setTimeout(async () => {
        await analyze();
        const sim = params.get("sim") || params.get("run");
        if (sim) {
          const select = $("#amendmentSelect");
          if ([...select.options].some((o) => o.value === sim)) {
            select.value = sim;
            renderAmendmentMeta();
            setTimeout(() => simulate(), 900);
          }
        }
      }, 500);
    }
  } catch (err) {
    setHealth(false, "API offline");
    console.error(err);
    toast("Backend unavailable — start app.py, then reload.");
  }
});

function setHealth(ok, label) {
  const dot = $("#healthDot");
  dot.classList.toggle("live", ok);
  dot.classList.toggle("offline", !ok);
  $("#healthLabel").textContent = label;
}

function bindInputs() {
  $("#analyzeForm").addEventListener("submit", (e) => {
    e.preventDefault();
    analyze();
  });
  $("#heroAnalyze").addEventListener("click", () => {
    $("#console").scrollIntoView({ behavior: scrollBehavior() });
    setTimeout(() => $("#featureInput").focus({ preventScroll: true }), 500);
  });
  $$(".example").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("#featureInput").value = btn.dataset.example;
      updateCharCount();
      $("#featureInput").focus();
    });
  });
  $("#simulateBtn").addEventListener("click", simulate);
  $("#geminiKeyBtn").addEventListener("click", openKeyDrawer);
}

function updateCharCount() {
  $("#charCount").textContent = $("#featureInput").value.length;
}

function renderJurisdictionChips() {
  const box = $("#jurisdictionChips");
  box.innerHTML = state.jurisdictions
    .map(
      (j) =>
        `<button type="button" class="chip active" data-code="${j.code}" aria-pressed="true">${esc(
          j.name
        )}</button>`
    )
    .join("");
  state.selected = new Set(state.jurisdictions.map((j) => j.code));
  $$(".chip", box).forEach((chip) => {
    chip.addEventListener("click", () => {
      const code = chip.dataset.code;
      if (state.selected.has(code)) {
        if (state.selected.size === 1) return toast("Keep at least one jurisdiction selected.");
        state.selected.delete(code);
        chip.classList.remove("active");
      } else {
        state.selected.add(code);
        chip.classList.add("active");
      }
      chip.setAttribute("aria-pressed", state.selected.has(code) ? "true" : "false");
    });
  });
}

/* ---------------- pipeline ---------------- */
let pipelineTimer = null;
function startPipeline() {
  clearInterval(pipelineTimer);
  const steps = $$("#pipeline li");
  steps.forEach((s) => s.classList.remove("active", "done"));
  let i = 0;
  const tick = () => {
    if (i > 0) steps[i - 1].classList.add("done");
    if (i < steps.length) {
      steps[i].classList.add("active");
      i += 1;
    } else {
      clearInterval(pipelineTimer);
    }
  };
  tick();
  pipelineTimer = setInterval(tick, 460);
}
function finishPipeline() {
  clearInterval(pipelineTimer);
  $$("#pipeline li").forEach((s) => {
    s.classList.remove("active");
    s.classList.add("done");
  });
}

/* ---------------- analysis ---------------- */
async function analyze() {
  const feature = $("#featureInput").value.trim();
  if (!feature) return toast("Describe a product feature first.");
  const btn = $("#analyzeBtn");
  btn.classList.add("loading");
  btn.disabled = true;
  $("#engineBadge").textContent = "Analysing…";
  $("#engineBadge").classList.remove("live");
  startPipeline();

  try {
    const result = await api("/api/analyze", {
      method: "POST",
      body: JSON.stringify({ feature, jurisdictions: [...state.selected] }),
    });
    state.result = result;
    state.byId = { ...state.byId, ...Object.fromEntries(result.provisions.map((p) => [p.id, p])) };
    renderResult(result);
    finishPipeline();
    const provider =
      result.meta.engine === "groq"
        ? "Groq"
        : result.meta.engine === "gemini"
        ? "Gemini"
        : null;
    const engine = provider ? `${provider} · ${result.meta.model}` : "Deterministic";
    $("#engineBadge").textContent = engine;
    $("#engineBadge").classList.add("live");
    $("#traceVerified").textContent = String(result.meta.verified_citations);
    $("#traceLatency").textContent = `${result.meta.latency_ms} ms`;
    $("#traceEngine").textContent = provider || "Rules";
    $("#footerEngine").textContent = `Engine: ${engine}`;
    $("#results").hidden = false;
    $("#results").scrollIntoView({ behavior: scrollBehavior(), block: "start" });
    if (sessionStorage.getItem(KEY_STORAGE) && result.meta.engine === "deterministic") {
      toast("The AI layer was unavailable — deterministic analysis shown.");
    }
  } catch (err) {
    finishPipeline();
    $("#engineBadge").textContent = "Error";
    toast(err.message || "Analysis failed.");
  } finally {
    btn.classList.remove("loading");
    btn.disabled = false;
  }
}

function renderResult(r) {
  const sig = r.signals;
  $("#reportTitle").textContent = `Exposure: ${shortName(sig.origin)} → ${shortName(sig.storage)}`;
  $("#summaryText").textContent = r.summary;

  const stats = r.stats;
  $("#summaryCards").innerHTML = `
    <div class="summary-card risk">
      <span class="sc-label">Risk score</span>
      <span class="sc-value" data-count="${stats.risk_score}">0<small>/100</small></span>
      <span class="sc-note">Composite cross-border exposure</span>
    </div>
    <div class="summary-card">
      <span class="sc-label">Conflicts</span>
      <span class="sc-value" data-count="${stats.conflicts}">0</span>
      <span class="sc-note">${stats.high} high · ${stats.medium} medium · ${stats.low} low</span>
    </div>
    <div class="summary-card gold">
      <span class="sc-label">Verified citations</span>
      <span class="sc-value" data-count="${r.meta.verified_citations}">0</span>
      <span class="sc-note">${r.meta.rejected_citations > 0 ? r.meta.rejected_citations + " model citation(s) discarded" : "Every claim resolved to the corpus"}</span>
    </div>
    <div class="summary-card">
      <span class="sc-label">Controls proposed</span>
      <span class="sc-value" data-count="${stats.solutions}">0</span>
      <span class="sc-note">Each linked to the findings it closes</span>
    </div>`;
  $$("[data-count]", $("#summaryCards")).forEach((el) => animateNumber(el));

  renderMatrix(r);
  renderConflicts($("#conflictList"), r.findings);
  renderSolutions($("#solutionList"), r.solutions);
  $("#conflictCount").textContent = `${r.findings.filter((f) => f.status !== "resolved").length} open`;
  $("#solutionCount").textContent = `${r.solutions.length} controls`;
}

function animateNumber(el) {
  const target = Number(el.dataset.count || 0);
  const suffix = el.querySelector("small") ? `<small>/100</small>` : "";
  if (REDUCE_MOTION) {
    el.innerHTML = `${target}${suffix}`;
    return;
  }
  const start = performance.now();
  const dur = 900;
  const step = (now) => {
    const p = Math.min(1, (now - start) / dur);
    const eased = 1 - Math.pow(1 - p, 3);
    el.innerHTML = `${Math.round(target * eased)}${suffix}`;
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function renderMatrix(r) {
  const dims = ["Cross-border", "Localisation", "Gov. access", "Security", "Breach", "Audit / notice"];
  $("#matrixHead").innerHTML =
    `<th>Jurisdiction</th>` + dims.map((d) => `<th>${esc(d)}</th>`).join("");
  $("#matrixBody").innerHTML = r.matrix
    .map(
      (row) => `<tr>
        <td><span><i class="flag">${esc(row.code)}</i>${esc(row.name)}</span></td>
        ${dims
          .map((d) => {
            const v = row.cells[d] || "none";
            const label = v === "medium" ? "Med" : v === "none" ? "—" : v.charAt(0).toUpperCase() + v.slice(1);
            return `<td><span class="cell ${v}">${label}</span></td>`;
          })
          .join("")}
      </tr>`
    )
    .join("");
}

function severityRank(f) {
  if (f.status === "resolved") return 9;
  return { high: 0, medium: 1, low: 2 }[f.severity] ?? 3;
}

function renderConflicts(container, findings) {
  const sorted = [...findings].sort((a, b) => severityRank(a) - severityRank(b));
  if (!sorted.length) {
    container.innerHTML = `<div class="empty-state"><h3>No conflicts detected</h3><p>The current corpus does not produce a material conflict for this feature.</p></div>`;
    return;
  }
  container.innerHTML = sorted.map(conflictCard).join("");
  $$(".evidence-chip", container).forEach((chip) => {
    chip.addEventListener("click", () => openEvidence(chip.dataset.id));
  });
}

function conflictCard(f) {
  const resolved = f.status === "resolved";
  const citations = (f.evidence || [])
    .map(
      (e) =>
        `<button class="evidence-chip" data-id="${esc(e.id)}" title="Open verbatim provision">${esc(e.citation)}</button>`
    )
    .join("");
  const aiTag =
    f.basis === "gemini" || f.basis === "groq"
      ? " · AI-narrated"
      : f.basis === "amendment"
      ? " · post-amendment"
      : "";
  return `<article class="conflict sev-${resolved ? "resolved" : f.severity}">
    <div class="conflict-top">
      <span class="sev ${resolved ? "resolved" : f.severity}">${SEV_LABEL[resolved ? "resolved" : f.severity]}</span>
      <span class="juris-tag">${esc(f.jurisdictions.join(" · "))}${aiTag}</span>
      <span class="verified">${CHECK_SVG} Citation verified</span>
    </div>
    <h3>${esc(f.title)}</h3>
    <p>${esc(f.summary)}</p>
    <div class="evidence-strip">${citations}</div>
    <details>
      <summary>Legal reasoning · ${Math.round((f.confidence || 0) * 100)}% confidence</summary>
      <p>${esc(f.why)}</p>
      ${f.amendment_note ? `<p style="color:var(--medium)">${esc(f.amendment_note)}</p>` : ""}
    </details>
  </article>`;
}

function renderSolutions(container, solutions) {
  if (!solutions.length) {
    container.innerHTML = `<div class="empty-state"><h3>No controls needed</h3><p>No material conflict was found.</p></div>`;
    return;
  }
  container.innerHTML = solutions
    .map((s, i) => {
      const status = s.status && s.status !== "proposed" ? s.status.replace(/_/g, " ") : "";
      const comps = (s.components || []).map((c) => `<span class="comp">${esc(c)}</span>`).join("");
      return `<article class="solution">
        <span class="sol-index">${String(i + 1).padStart(2, "0")}</span>
        <div>
          ${status ? `<span class="sol-status ${esc(s.status)}">${esc(status)}</span>` : ""}
          <h3>${esc(s.title)}</h3>
          <p>${esc(s.description)}</p>
          <div class="components">${comps}</div>
          <div class="sol-meta">
            <span>Effort <b>${esc(s.effort)}</b></span>
            <span>Residual <b>${esc(s.residual_risk)}</b></span>
            <span>Closes <b>${(s.addresses || []).length}</b> finding(s)</span>
          </div>
          ${s.amendment_note ? `<p class="sol-note">↳ ${esc(s.amendment_note)}</p>` : ""}
        </div>
      </article>`;
    })
    .join("");
}

/* ---------------- amendment simulation ---------------- */
function renderAmendmentSelect() {
  const select = $("#amendmentSelect");
  select.innerHTML = state.amendments
    .map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`)
    .join("");
  select.addEventListener("change", () => renderAmendmentMeta());
  renderAmendmentMeta();
}

function renderAmendmentMeta() {
  const id = $("#amendmentSelect").value;
  const a = state.amendments.find((x) => x.id === id);
  if (!a) return;
  $("#amendmentMeta").innerHTML = `
    <div class="am-meta">
      <span class="am-tag">${esc(a.jurisdiction)}</span>
      <span class="am-tag">Effective ${esc(a.effective)}</span>
      <span class="am-tag">${esc(a.kind)}</span>
    </div>
    <h4>${esc(a.name)}</h4>
    <p>${esc(a.summary)}</p>`;
}

async function simulate() {
  const feature = $("#featureInput").value.trim();
  if (!feature) return toast("Run an analysis first — the feature box is empty.");
  const amendment_id = $("#amendmentSelect").value;
  const btn = $("#simulateBtn");
  btn.disabled = true;
  $("#amendmentStatus").textContent = "Re-evaluating…";
  try {
    const data = await api("/api/simulate", {
      method: "POST",
      body: JSON.stringify({ feature, amendment_id }),
    });
    state.simulation = data;
    renderDiff(data);
    $("#amendmentStatus").textContent = "Applied";
    $("#amendmentStatus").classList.add("live");
    $("#diffPanel").scrollIntoView({ behavior: scrollBehavior(), block: "center" });
  } catch (err) {
    toast(err.message || "Simulation failed.");
    $("#amendmentStatus").textContent = "Error";
  } finally {
    btn.disabled = false;
  }
}

function renderDiff({ base, amended, amendment }) {
  const diff = amended.diff;
  const group = (title, items, cls, mark) => {
    if (!items || !items.length) return "";
    return `<div class="diff-group">
      <h4>${esc(title)}</h4>
      ${items
        .map(
          (i) => `<div class="diff-item ${cls}">
            <span class="mark">${mark}</span>
            <div><strong>${esc(i.title)}</strong><span>${esc(i.note || "")}</span></div>
          </div>`
        )
        .join("")}
    </div>`;
  };

  const reval = (diff.revalidate || []).length
    ? `<div class="diff-group"><h4>Controls to re-evaluate</h4>${diff.revalidate
        .map(
          (r) => `<div class="diff-item reval">
            <span class="mark">↻</span>
            <div><strong>${esc(r.title)}</strong><span>${esc(r.note || "")} — status: ${esc(
            (r.status || "").replace(/_/g, " ")
          )}</span></div>
          </div>`
        )
        .join("")}</div>`
    : "";

  const amendedSolutions = amended.solutions.filter((s) => s.status && s.status !== "proposed");
  const solutionNotes = amendedSolutions.length
    ? `<div class="diff-group"><h4>Amended recommendation set</h4>${amendedSolutions
        .map(
          (s) => `<div class="diff-item reval">
            <span class="mark">§</span>
            <div><strong>${esc(s.title)}</strong><span>${esc(
            s.amendment_note || "No change"
          )} — status: ${esc(s.status.replace(/_/g, " "))}</span></div>
          </div>`
        )
        .join("")}</div>`
    : "";

  $("#diffPanel").innerHTML = `
    <div class="diff-head">
      <h3>${esc(amendment.name)}</h3>
      <span class="score-shift">Risk <b>${base.stats.risk_score}</b> → <b>${amended.stats.risk_score}</b></span>
    </div>
    <div class="verdict">${esc(diff.verdict)} <span style="color:var(--muted-2)">Applied ${esc(
    amendment.effective
  )} · ${esc(amendment.authority)}</span></div>
    ${group("New or escalated findings", diff.new, "new", "+")}
    ${group("Resolved findings", diff.resolved, "resolved", "✓")}
    ${group("Persisting exposure", diff.persisting, "persist", "!")}
    ${reval}
    ${solutionNotes}
    <div class="amended-block">
      <div class="panel-top"><span class="panel-label">Amended conflict set</span><span class="panel-count">${
        amended.findings.filter((f) => f.status !== "resolved").length
      } open · risk ${amended.stats.risk_score}/100</span></div>
      <div class="conflict-list" id="amendedConflicts"></div>
    </div>`;
  renderConflicts($("#amendedConflicts"), amended.findings);
}

/* ---------------- evidence ---------------- */
function renderEvidenceFilters() {
  const box = $("#evidenceFilters");
  const items = [{ code: "ALL", name: "All jurisdictions" }, ...state.jurisdictions];
  box.innerHTML = items
    .map(
      (j) =>
        `<button class="chip ${j.code === "ALL" ? "active" : ""}" data-filter="${esc(
          j.code
        )}" aria-pressed="${j.code === state.evidenceFilter}">${esc(j.name)}</button>`
    )
    .join("");
  $$(".chip", box).forEach((chip) => {
    chip.addEventListener("click", () => {
      state.evidenceFilter = chip.dataset.filter;
      $$(".chip", box).forEach((c) => {
        const active = c === chip;
        c.classList.toggle("active", active);
        c.setAttribute("aria-pressed", active ? "true" : "false");
      });
      renderEvidence();
    });
  });
}

function renderEvidence() {
  const list =
    state.evidenceFilter === "ALL"
      ? state.provisions
      : state.provisions.filter((p) => p.jurisdiction === state.evidenceFilter);
  $("#evidenceCount").textContent = `${list.length} provisions · corpus v2026.12`;
  $("#evidenceGrid").innerHTML = list
    .map(
      (p) => `<article class="evidence-card">
        <div class="ev-top">
          <span class="ev-cite">${esc(p.short_instrument)} · ${esc(p.section)}</span>
          <span class="ev-juris">${esc(p.jurisdiction_name)}</span>
        </div>
        <h3>${esc(p.title)}</h3>
        <p class="ev-quote">${esc(p.text)}</p>
        <div class="ev-foot">
          <span>${esc(p.source_label)} · retrieved ${esc(p.source || "") ? "04 Dec 2026" : ""}</span>
          <button class="ev-open" data-id="${esc(p.id)}">Read full text →</button>
        </div>
      </article>`
    )
    .join("");
  $$(".ev-open", $("#evidenceGrid")).forEach((btn) =>
    btn.addEventListener("click", () => openEvidence(btn.dataset.id))
  );
  $$(".evidence-card", $("#evidenceGrid")).forEach((card, i) => {
    card.classList.add("reveal");
    setTimeout(() => card.classList.add("in-view"), 40 * i + 40);
  });
}

function openEvidence(id) {
  const p = state.byId[id] || state.provisions.find((x) => x.id === id);
  if (!p) return toast("Provision not found.");
  $("#drawerContent").innerHTML = `
    <span class="dv-juris">${esc(p.jurisdiction_name)} · ${esc(p.instrument)}</span>
    <h2>${esc(p.title)}</h2>
    <p class="dv-instrument">${esc(p.short_instrument)} · ${esc(p.section)} · retrieved 04 Dec 2026</p>
    <blockquote class="dv-quote">“${esc(p.text)}”</blockquote>
    <div class="dv-section">Plain-language reading</div>
    <p>${esc(p.plain)}</p>
    <div class="dv-section">Topics</div>
    <div class="dv-badges">${(p.topics || [])
      .map((t) => `<span class="comp">${esc(t.replace(/_/g, " "))}</span>`)
      .join("")}</div>
    <div class="dv-section">Official source</div>
    <p><a href="${esc(p.source)}" target="_blank" rel="noopener noreferrer">${esc(
    p.source_label
  )} ↗</a></p>
    <p style="font-size:0.68rem;color:var(--muted-2)">Extract reproduced for the prototype. The official instrument prevails. This is not legal advice.</p>`;
  openDrawer();
}

let lastDrawerFocus = null;

function openDrawer() {
  lastDrawerFocus = document.activeElement;
  $("#evidenceDrawer").classList.add("open");
  $("#evidenceDrawer").setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  const closeButton = $(".drawer-close");
  if (closeButton) closeButton.focus();
}

function closeDrawer() {
  const drawer = $("#evidenceDrawer");
  if (!drawer.classList.contains("open")) return;
  drawer.classList.remove("open");
  drawer.setAttribute("aria-hidden", "true");
  document.body.style.overflow = "";
  if (lastDrawerFocus && typeof lastDrawerFocus.focus === "function") {
    lastDrawerFocus.focus();
  }
  lastDrawerFocus = null;
}

function refreshKeyState() {
  const btn = $("#geminiKeyBtn");
  const key = sessionStorage.getItem(KEY_STORAGE);
  if (key) {
    btn.classList.add("active");
    btn.innerHTML = `Gemini active · ${esc(
      sessionStorage.getItem(MODEL_STORAGE) || "gemini-2.5-flash"
    )} <span>→</span>`;
    setHealth(true, "Gemini key loaded");
  } else {
    btn.classList.remove("active");
    btn.innerHTML = "Connect Gemini <span>→</span>";
  }
}

function openKeyDrawer() {
  const key = sessionStorage.getItem(KEY_STORAGE) || "";
  const model = sessionStorage.getItem(MODEL_STORAGE) || "gemini-2.5-flash";
  $("#drawerContent").innerHTML = `
    <span class="dv-juris">Optional AI layer</span>
    <h2>Connect Gemini</h2>
    <p class="dv-instrument">Narrative and remediation only. Every citation stays pinned to the corpus.</p>
    <div class="key-form">
      <label for="geminiKeyInput">Google AI Studio API key</label>
      <input id="geminiKeyInput" class="key-input" type="password" autocomplete="off" spellcheck="false" placeholder="AIza…" value="${esc(
        key
      )}" />
      <label for="geminiModelInput">Model</label>
      <select id="geminiModelInput" class="key-select">
        <option value="gemini-2.5-flash">gemini-2.5-flash · fast</option>
        <option value="gemini-2.5-pro">gemini-2.5-pro · deeper</option>
        <option value="gemini-2.0-flash">gemini-2.0-flash</option>
      </select>
    </div>
    <div class="key-actions">
      <button class="btn btn-gold btn-small" id="saveGemini" type="button">Activate for this session</button>
      <button class="btn btn-ghost btn-small" id="clearGemini" type="button">Remove key</button>
    </div>
    <p class="key-note">The key is kept in this tab's sessionStorage and sent only to this LexForge API. It is not written to the corpus, logs or repository. The deterministic engine remains the source of every conflict verdict, and model-invented citations are discarded.</p>`;
  $("#geminiModelInput").value = model;
  openDrawer();
  $("#saveGemini").addEventListener("click", () => {
    const value = $("#geminiKeyInput").value.trim();
    if (!value) return toast("Paste a Gemini API key, or remove the key.");
    sessionStorage.setItem(KEY_STORAGE, value);
    sessionStorage.setItem(MODEL_STORAGE, $("#geminiModelInput").value);
    refreshKeyState();
    closeDrawer();
    toast("Gemini activated for this session.");
  });
  $("#clearGemini").addEventListener("click", () => {
    sessionStorage.removeItem(KEY_STORAGE);
    sessionStorage.removeItem(MODEL_STORAGE);
    refreshKeyState();
    closeDrawer();
    toast("Gemini key removed. Deterministic mode.");
  });
}

function bindDrawer() {
  $$("[data-close-drawer]").forEach((el) => el.addEventListener("click", closeDrawer));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDrawer();
      return;
    }
    const drawer = $("#evidenceDrawer");
    if (e.key !== "Tab" || !drawer.classList.contains("open")) return;

    const focusable = $$(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      drawer
    ).filter((el) => el.offsetParent !== null);
    if (!focusable.length) return;

    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  });
}

/* ---------------- reveal ---------------- */
function observeReveals() {
  const targets = $$(".section-head, .console-grid .panel, .principle-grid article, .footer-brand");
  targets.forEach((el) => el.classList.add("reveal"));
  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("in-view");
          io.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.12 }
  );
  targets.forEach((el) => io.observe(el));
}
