const state = {
  offset: 0,
  limit: 50,
  total: 0,
  facetsLoaded: false,
};

const $ = (id) => document.getElementById(id);

function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showBanner(msg) {
  const b = $("status-banner");
  b.textContent = msg;
  b.hidden = false;
  clearTimeout(showBanner._t);
  showBanner._t = setTimeout(() => { b.hidden = true; }, 6000);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  return res.json();
}

const PALETTE = [
  "var(--viz-indigo)",
  "var(--viz-emerald)",
  "var(--viz-amber)",
  "var(--viz-sky)",
  "var(--viz-violet)",
  "var(--viz-teal)",
  "var(--viz-rose)",
  "var(--viz-slate)",
];

function renderBars(containerId, items, colorVar = "var(--viz-indigo)", labelKey = "label", multiColor = false) {
  const el = $(containerId);
  if (!items || !items.length) {
    el.innerHTML = `<span class="muted">No data yet</span>`;
    return;
  }
  const max = Math.max(...items.map((x) => x.count), 1);
  el.innerHTML = items
    .map((x, idx) => {
      const pct = Math.max(2, Math.round((x.count / max) * 100));
      const fill = multiColor ? PALETTE[idx % PALETTE.length] : colorVar;
      return `
        <div class="bar-row">
          <span class="bar-label" title="${esc(x[labelKey])}">${esc(x[labelKey])}</span>
          <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:${fill}"></div></div>
          <span class="bar-num">${x.count}</span>
        </div>`;
    })
    .join("");
}

function renderDonut(containerId, items, colors = PALETTE) {
  const el = $(containerId);
  const filtered = (items || []).filter((x) => x.count > 0);
  const total = filtered.reduce((s, x) => s + x.count, 0);
  if (!total) {
    el.innerHTML = `<span class="muted">No data yet</span>`;
    return;
  }
  const r = 42, c = 2 * Math.PI * r;
  let offset = 0;
  const segs = filtered
    .map((x, i) => {
      const len = (x.count / total) * c;
      const seg = `<circle cx="56" cy="56" r="${r}" fill="none" stroke="${colors[i % colors.length]}" stroke-width="14" stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-offset}" transform="rotate(-90 56 56)"><title>${esc(x.label)}: ${x.count}</title></circle>`;
      offset += len;
      return seg;
    })
    .join("");
  const legend = filtered
    .slice(0, 6)
    .map(
      (x, i) => `
      <div class="legend-row">
        <span class="legend-left"><span class="legend-dot" style="background:${colors[i % colors.length]}"></span>${esc(x.label)}</span>
        <span class="mono">${x.count}</span>
      </div>`
    )
    .join("");
  el.innerHTML = `
    <div class="donut-wrap">
      <svg width="112" height="112" viewBox="0 0 112 112" role="img" aria-label="Distribution donut">
        ${segs}
        <text x="56" y="60" text-anchor="middle" font-size="14" font-weight="600" fill="#111">${total}</text>
      </svg>
      <div class="donut-legend">${legend}</div>
    </div>`;
}

function renderTimeline(items) {
  const el = $("chart-timeline");
  if (!items || !items.length) {
    el.innerHTML = `<span class="muted">No application dates logged yet</span>`;
    return;
  }
  const recent = items.slice(-14);
  const max = Math.max(...recent.map((x) => x.count), 1);
  const w = 360, h = 120, pad = 20;
  const barW = Math.max(8, Math.floor((w - pad * 2) / recent.length) - 4);
  const rects = recent
    .map((x, i) => {
      const bh = Math.max(3, Math.round((x.count / max) * (h - pad * 2)));
      const rx = pad + i * (barW + 4);
      const ry = h - pad - bh;
      return `<g>
        <rect x="${rx}" y="${ry}" width="${barW}" height="${bh}" rx="2" fill="var(--viz-emerald)">
          <title>${esc(x.date)}: ${x.count} applied</title>
        </rect>
        <text x="${rx + barW / 2}" y="${h - 5}" text-anchor="middle" font-size="9" fill="#666">${esc(x.date.slice(5))}</text>
      </g>`;
    })
    .join("");
  el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="130" role="img" aria-label="Applications over time">${rects}</svg>`;
}

function daysUntil(dateStr) {
  if (!dateStr) return "";
  const diff = Math.ceil((new Date(dateStr + "T23:59:59") - new Date()) / 86400000);
  if (Number.isNaN(diff)) return "";
  if (diff < 0) return `${Math.abs(diff)}d overdue`;
  if (diff === 0) return "Due today";
  return `${diff}d left`;
}

async function loadHealth() {
  const h = await api("/api/health");
  const llm = h.llm || {};
  $("llm-pill").textContent = llm.online
    ? `LLM: fast=${llm.fast_model} | deep=${llm.deep_model}`
    : "LLM: Ollama offline";
}

async function loadAnalytics() {
  const a = await api("/api/analytics");
  const k = a.kpis;
  $("kpi-total").textContent = k.total;
  $("kpi-today").textContent = `${k.original_count} original + ${k.discovered_count} discovered`;
  $("kpi-applied").textContent = k.applied;
  $("kpi-response").textContent = `${k.applied}/${k.total} · ${k.response_rate_pct}% response`;
  $("kpi-further").textContent = k.further_rounds;
  $("kpi-rejected").textContent = k.rejected;
  $("kpi-offers").textContent = k.offers;
  $("kpi-closed").textContent = `${k.closed} closed · ${k.remaining} remaining`;
  $("kpi-deadlines").textContent = k.pending_deadlines;
  $("kpi-referrals").textContent = `${k.referral_jobs} referral-tagged jobs`;

  renderBars("chart-funnel", a.funnel, "var(--viz-indigo)", "stage", true);
  renderDonut("chart-status-donut", a.by_status);
  renderTimeline(a.applied_timeline);
  renderBars("chart-roles", a.by_role, "var(--viz-sky)", "label", true);
  renderDonut("chart-remote-donut", a.by_remote, ["var(--viz-teal)", "var(--viz-indigo)"]);
  renderBars("chart-fit", a.fit_buckets, "var(--viz-violet)", "label", true);
  renderBars("chart-salary", a.salary_buckets, "var(--viz-amber)", "label", true);
  renderBars("chart-priority", a.by_priority, "var(--viz-emerald)", "label", true);
  renderBars("chart-companies", a.by_company_top.slice(0, 8), "var(--viz-indigo)");
  renderBars("chart-ats", a.by_ats.slice(0, 8), "var(--viz-teal)");

  // Deadlines
  const dlBox = $("deadlines-list");
  if (!a.deadlines.length) {
    dlBox.innerHTML = `<span class="muted">No active deadlines.</span>`;
  } else {
    dlBox.innerHTML = a.deadlines
      .map((d) => {
        const countdown = d.due_date ? ` · ${daysUntil(d.due_date)}` : "";
        return `
          <div class="item-card">
            <div class="item-card-head">
              <span class="item-title">${esc(d.company)} — ${esc(d.title)}</span>
              <span class="tag ${d.status === "Pending" ? "tag-solid" : ""}">${esc(d.status)}</span>
            </div>
            <div class="item-meta">${esc(d.stage)}${d.due_date ? ` · Due ${esc(d.due_date)}${countdown}` : ""}</div>
            ${d.next_steps ? `<div style="font-size:12.5px">${esc(d.next_steps)}</div>` : ""}
            <div class="item-actions">
              ${d.action_url ? `<a class="link" href="${esc(d.action_url)}" target="_blank" rel="noopener">Open Action Link ↗</a>` : ""}
              ${d.status === "Pending" ? `<button class="btn btn-sm" data-complete-dl="${d.id}">Mark Completed</button>` : ""}
            </div>
          </div>`;
      })
      .join("");
    dlBox.querySelectorAll("[data-complete-dl]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await api(`/api/deadlines/${btn.dataset.completeDl}/status`, {
          method: "POST",
          body: JSON.stringify({ status: "Completed" }),
        });
        showBanner("Deadline marked completed.");
        loadAnalytics();
      });
    });
  }

  // Referrals
  const refBox = $("referrals-list");
  refBox.innerHTML = a.referrals
    .map(
      (r) => `
      <div class="item-card">
        <div class="item-card-head">
          <span class="item-title">${esc(r.company)}${r.referrer_name ? ` (${esc(r.referrer_name)})` : ""}</span>
          <span class="tag">${esc(r.status)}</span>
        </div>
        <div class="item-meta">${esc(r.notes || "Active referral")}</div>
      </div>`
    )
    .join("");

  // Recent Emails
  const emBox = $("emails-list");
  if (!a.recent_emails.length) {
    emBox.innerHTML = `<span class="muted">No synced Gmail events yet — click "Sync Gmail" to scan recent recruiter replies.</span>`;
  } else {
    emBox.innerHTML = a.recent_emails
      .map(
        (e) => `
        <div class="item-card">
          <div class="item-card-head">
            <span class="item-title">${esc(e.company || e.sender)} — ${esc(e.subject)}</span>
            <span class="tag">${esc(e.classification)}</span>
          </div>
          <div class="item-meta">${esc(e.received_at)}${e.deadline_date ? ` · Deadline: ${esc(e.deadline_date)}` : ""}</div>
          ${e.action_url ? `<a class="link" href="${esc(e.action_url)}" target="_blank" rel="noopener">Open Link ↗</a>` : ""}
        </div>`
      )
      .join("");
  }
}

function getFilterParams() {
  const p = new URLSearchParams();
  if ($("f-q").value.trim()) p.set("q", $("f-q").value.trim());
  if ($("f-role").value) p.set("role", $("f-role").value);
  if ($("f-status").value) p.set("status", $("f-status").value);
  if ($("f-location").value.trim()) p.set("location", $("f-location").value.trim());
  if ($("f-company").value.trim()) p.set("company", $("f-company").value.trim());
  if ($("f-salary").value) p.set("min_salary", $("f-salary").value);
  if ($("f-type").value) p.set("company_type", $("f-type").value);
  if ($("f-ats").value) p.set("ats", $("f-ats").value);
  if ($("f-referral").checked) p.set("referral_only", "1");
  if ($("f-watchlist").checked) p.set("watchlist_only", "1");
  if ($("f-remote").checked) p.set("remote_only", "1");
  p.set("sort", $("f-sort").value);
  p.set("limit", String(state.limit));
  p.set("offset", String(state.offset));
  return p;
}

function populateSelect(id, values, defaultLabel) {
  const sel = $(id);
  const cur = sel.value;
  sel.innerHTML = `<option value="">${defaultLabel}</option>` + values.map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  sel.value = cur;
}

async function loadJobs() {
  const data = await api(`/api/jobs?${getFilterParams().toString()}`);
  state.total = data.total;
  $("jobs-count").textContent = `(${data.total} matching)`;

  if (!state.facetsLoaded && data.facets) {
    populateSelect("f-role", data.facets.roles || [], "All Roles");
    populateSelect("f-status", data.facets.statuses || [], "All Statuses");
    populateSelect("f-ats", data.facets.ats_platforms || [], "All ATS / Sources");
    state.facetsLoaded = true;
  }

  const tbody = $("jobs-tbody");
  tbody.innerHTML = data.items
    .map((j) => {
      const tags = [];
      if (j.has_referral) tags.push(`<span class="tag tag-solid">REFERRAL</span>`);
      if (j.is_watchlist) tags.push(`<span class="tag">WATCHLIST</span>`);
      const sal = j.salary_text || (j.salary_max_lpa ? `₹${j.salary_max_lpa} LPA` : "—");
      return `
        <tr data-uid="${esc(j.job_uid)}">
          <td class="mono">${esc(j.job_uid)}</td>
          <td><strong>${esc(j.company)}</strong><div>${tags.join("")}</div></td>
          <td>${esc(j.job_title)}</td>
          <td><span class="tag">${esc(j.role_track)}</span></td>
          <td>${esc(j.location || (j.is_remote ? "Remote" : "—"))}</td>
          <td class="mono">${esc(sal)}</td>
          <td class="mono">${j.fit_score ?? "—"}</td>
          <td><span class="tag ${["Assessment", "Interview", "Offer"].includes(j.application_status) ? "tag-solid" : ""}">${esc(j.application_status)}</span></td>
          <td><a class="link" href="${esc(j.apply_url)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">Apply ↗</a></td>
        </tr>`;
    })
    .join("");

  tbody.querySelectorAll("tr[data-uid]").forEach((tr) => {
    tr.addEventListener("click", () => openJobDialog(tr.dataset.uid));
  });

  const start = data.total ? state.offset + 1 : 0;
  const end = Math.min(state.offset + state.limit, data.total);
  $("page-info").textContent = `${start}–${end} of ${data.total}`;
  $("btn-prev").disabled = state.offset === 0;
  $("btn-next").disabled = state.offset + state.limit >= data.total;
}

async function openJobDialog(uid) {
  const data = await api(`/api/jobs/${encodeURIComponent(uid)}`);
  const j = data.job;
  $("dlg-title").textContent = `${j.job_uid} · ${j.company} — ${j.job_title}`;
  $("dlg-meta").textContent = `${j.role_track} · ${j.location} · ${j.ats_platform} · Fit ${j.fit_score}`;

  const statuses = ["Not Started", "Queued", "Incomplete", "Applied", "Assessment", "Interview", "Offer", "Rejected", "Closed"];
  const subsHtml = (data.submissions || []).length
    ? data.submissions
        .map(
          (s) => `
          <div class="item-card">
            <div class="item-title">Submission (${esc(s.submitted_at)} · ${esc(s.mode)} · ${esc(s.resume_pdf)})</div>
            <ul class="receipt-list">
              ${(s.filled_fields || []).map((f) => `<li><strong>${esc(f.label)}:</strong> ${esc(f.value)} <span class="muted">[${esc(f.source)}]</span></li>`).join("") || "<li class='muted'>No individual fields recorded</li>"}
            </ul>
          </div>`
        )
        .join("")
    : `<p class="muted">No per-field submission receipt saved yet for this job.</p>`;

  $("dlg-body").innerHTML = `
    <div class="item-actions">
      <a class="btn btn-primary" href="${esc(j.apply_url)}" target="_blank" rel="noopener">Open Job Posting ↗</a>
      <span class="mono-pill">Resume: ${esc(j.resume_pdf || j.resume_variant || "—")}</span>
      ${j.salary_text ? `<span class="mono-pill">${esc(j.salary_text)}</span>` : ""}
    </div>
    ${j.match_rationale ? `<p style="margin:0">${esc(j.match_rationale)}</p>` : ""}
    <div class="item-card">
      <div class="item-title">Update Status / Notes</div>
      <div style="display:grid;grid-template-columns:160px 1fr auto;gap:8px;margin-top:6px">
        <select id="dlg-status">${statuses.map((s) => `<option value="${s}" ${s === j.application_status ? "selected" : ""}>${s}</option>`).join("")}</select>
        <input id="dlg-notes" value="${esc(j.automation_notes || "")}" placeholder="Notes…" />
        <button id="dlg-save" class="btn btn-primary">Save</button>
      </div>
    </div>
    <div>
      <h3 class="subhead">Filled Form Details &amp; Receipts</h3>
      ${subsHtml}
    </div>
  `;

  $("dlg-save").addEventListener("click", async () => {
    await api(`/api/jobs/${encodeURIComponent(uid)}/status`, {
      method: "POST",
      body: JSON.stringify({ status: $("dlg-status").value, notes: $("dlg-notes").value }),
    });
    showBanner(`Updated ${uid} status.`);
    $("job-dialog").close();
    loadAnalytics();
    loadJobs();
  });

  $("job-dialog").showModal();
}

// Wire filter events
let debounceTimer;
["f-q", "f-location", "f-company"].forEach((id) => {
  $(id).addEventListener("input", () => {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => { state.offset = 0; loadJobs(); }, 220);
  });
});
["f-role", "f-status", "f-salary", "f-type", "f-ats", "f-sort", "f-referral", "f-watchlist", "f-remote"].forEach((id) => {
  $(id).addEventListener("change", () => { state.offset = 0; loadJobs(); });
});

$("btn-reset-filters").addEventListener("click", () => {
  ["f-q", "f-role", "f-status", "f-location", "f-company", "f-salary", "f-type", "f-ats"].forEach((id) => { $(id).value = ""; });
  ["f-referral", "f-watchlist", "f-remote"].forEach((id) => { $(id).checked = false; });
  $("f-sort").value = "fit_desc";
  state.offset = 0;
  loadJobs();
});

$("btn-prev").addEventListener("click", () => { state.offset = Math.max(0, state.offset - state.limit); loadJobs(); });
$("btn-next").addEventListener("click", () => { state.offset += state.limit; loadJobs(); });

// Topbar actions
$("btn-sync-feed").addEventListener("click", async () => {
  showBanner("Syncing from JSON feed & submission receipts…");
  const r = await api("/api/sync/feed", { method: "POST" });
  showBanner(`Feed synced: ${r.imported} new, ${r.updated} updated, ${r.receipts_imported} receipts.`);
  loadAnalytics();
  loadJobs();
});
$("btn-sync-gmail").addEventListener("click", async () => {
  showBanner("Scanning Gmail IMAP for rejections, assessments & interviews…");
  const r = await api("/api/sync/gmail", { method: "POST", body: JSON.stringify({ use_llm: true }) });
  showBanner(r.ok ? `Gmail synced: ${r.synced} events, ${r.status_updates} status updates, ${r.deadlines_added} deadlines.` : `Gmail sync error: ${r.error}`);
  loadAnalytics();
  loadJobs();
});
$("btn-discover").addEventListener("click", async () => {
  showBanner("Running multi-source job discovery (Greenhouse, Ashby, Lever, LinkedIn, Remotive, Himalayas)…");
  const r = await api("/api/discover", { method: "POST", body: JSON.stringify({ target_new: 150, use_llm: false }) });
  showBanner(`Discovery complete: fetched ${r.raw_fetched}, added ${r.added} brand-new jobs (${r.skipped_duplicates} duplicates skipped).`);
  loadAnalytics();
  loadJobs();
});
$("btn-export-excel").addEventListener("click", async () => {
  showBanner("Syncing new jobs & status updates to Excel and JSON…");
  const r = await api("/api/sync/excel", { method: "POST" });
  showBanner(`Excel synced: +${r.added_to_excel} new rows, ${r.updated_in_feed} status updates.`);
});

// Modals
$("dlg-close").addEventListener("click", () => $("job-dialog").close());
$("btn-add-deadline").addEventListener("click", () => $("deadline-dialog").showModal());
$("dl-close").addEventListener("click", () => $("deadline-dialog").close());
$("deadline-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = Object.fromEntries(new FormData(e.target).entries());
  await api("/api/deadlines", { method: "POST", body: JSON.stringify(fd) });
  e.target.reset();
  $("deadline-dialog").close();
  showBanner("Deadline added.");
  loadAnalytics();
});

$("btn-add-referral").addEventListener("click", () => $("referral-dialog").showModal());
$("ref-close").addEventListener("click", () => $("referral-dialog").close());
$("referral-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const fd = Object.fromEntries(new FormData(e.target).entries());
  await api("/api/referrals", { method: "POST", body: JSON.stringify(fd) });
  e.target.reset();
  $("referral-dialog").close();
  showBanner(`Referral saved for ${fd.company}.`);
  loadAnalytics();
  loadJobs();
});

// Initial load
loadHealth();
loadAnalytics();
loadJobs();
