// XSS-safe rendering helpers for TripMate AI

const CURRENCY_SYMBOLS = {
  USD: "$",
  INR: "₹",
  EUR: "€",
  GBP: "£",
  JPY: "¥",
  AED: "AED ",
  SGD: "S$",
  THB: "฿",
  AUD: "A$",
  CAD: "C$",
};

const BUDGET_COLORS = {
  flights: "#0F4C5C",
  accommodation: "#E36414",
  food: "#2A9D8F",
  activities: "#E9C46A",
  transport: "#457B9D",
  buffer: "#94A3B8",
};

export function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeUrl(url) {
  const s = String(url || "").trim();
  if (/^https?:\/\//i.test(s)) return s;
  return "";
}

export function formatMoney(amount, currency = "USD") {
  const cur = String(currency || "USD").toUpperCase();
  const sym = CURRENCY_SYMBOLS[cur] || `${cur} `;
  const n = Number(amount || 0);
  if (["JPY", "INR", "THB"].includes(cur)) {
    return `${sym}${Math.round(n).toLocaleString()}`;
  }
  return `${sym}${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function renderInlineMarkdown(text) {
  let out = escapeHtml(text);
  // Links [label](https://...)
  out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => {
    const clean = safeUrl(url);
    return clean ? `<a href="${escapeHtml(clean)}" target="_blank" rel="noopener noreferrer">${label}</a>` : label;
  });
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return out;
}

export function renderMarkdown(md) {
  const lines = String(md || "").replace(/\r\n/g, "\n").split("\n");
  const html = [];
  let inList = false;
  let tableRows = [];

  const closeList = () => {
    if (inList) {
      html.push("</ul>");
      inList = false;
    }
  };

  const closeTable = () => {
    if (!tableRows.length) return;
    const rows = tableRows.filter((r) => !/^\|?[\s:|-]+\|?$/.test(r.trim()));
    if (rows.length) {
      const parseCells = (row) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());
      const header = parseCells(rows[0])
        .map((c) => `<th>${renderInlineMarkdown(c)}</th>`)
        .join("");
      const body = rows
        .slice(1)
        .map((r) => `<tr>${parseCells(r).map((c) => `<td>${renderInlineMarkdown(c)}</td>`).join("")}</tr>`)
        .join("");
      html.push(`<div class="md-table-wrap"><table class="md-table"><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>`);
    }
    tableRows = [];
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      closeList();
      closeTable();
      continue;
    }
    if (line.includes("|") && (line.startsWith("|") || (line.match(/\|/g) || []).length >= 2)) {
      closeList();
      tableRows.push(line);
      continue;
    }
    closeTable();
    if (/^---+$/.test(line)) {
      closeList();
      html.push(`<hr class="md-hr"/>`);
    } else if (line.startsWith("### ")) {
      closeList();
      html.push(`<h3>${renderInlineMarkdown(line.slice(4))}</h3>`);
    } else if (line.startsWith("## ")) {
      closeList();
      html.push(`<h3>${renderInlineMarkdown(line.slice(3))}</h3>`);
    } else if (line.startsWith("# ")) {
      closeList();
      html.push(`<h3>${renderInlineMarkdown(line.slice(2))}</h3>`);
    } else if (/^[-*•]\s+/.test(line)) {
      if (!inList) {
        html.push("<ul>");
        inList = true;
      }
      html.push(`<li>${renderInlineMarkdown(line.replace(/^[-*•]\s+/, ""))}</li>`);
    } else if (/^\d+\.\s+/.test(line)) {
      if (!inList) {
        html.push("<ul>");
        inList = true;
      }
      html.push(`<li>${renderInlineMarkdown(line.replace(/^\d+\.\s+/, ""))}</li>`);
    } else {
      closeList();
      html.push(`<p>${renderInlineMarkdown(line)}</p>`);
    }
  }
  closeList();
  closeTable();
  return html.join("");
}

export function renderMessage(msg) {
  const role = msg.role === "user" ? "user" : "assistant";
  const label = role === "user" ? "You" : (msg.agent_name || "TripMate AI");
  const body = role === "user" ? `<p>${escapeHtml(msg.content).replace(/\n/g, "<br>")}</p>` : renderMarkdown(msg.content);

  const meta = msg.metadata || {};
  const trace = Array.isArray(meta.agent_trace) ? meta.agent_trace : [];
  const sources = Array.isArray(meta.sources) ? meta.sources : [];

  let traceHtml = "";
  if (trace.length > 0) {
    const rows = trace
      .map(
        (step) =>
          `<div class="trace-row"><span><span class="trace-agent">${escapeHtml(step.agent)}:</span> ${escapeHtml(step.summary || step.status)}</span><span class="trace-ms">${step.duration_ms ?? 0}ms</span></div>`
      )
      .join("");
    traceHtml = `
      <details class="trace-details">
        <summary>Agent trace (${trace.length} steps)</summary>
        <div class="trace-list">${rows}</div>
      </details>
    `;
  }

  let sourcesHtml = "";
  if (sources.length > 0) {
    const chips = sources
      .filter((s) => safeUrl(s.url))
      .slice(0, 5)
      .map(
        (s) =>
          `<a class="source-chip" href="${escapeHtml(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(s.title)}">↗ ${escapeHtml(s.title)}</a>`
      )
      .join("");
    if (chips) sourcesHtml = `<div class="source-chips">${chips}</div>`;
  }

  return `
    <div class="msg ${role}">
      <div class="msg-role">${escapeHtml(label)}</div>
      <div class="msg-bubble">${body}</div>
      ${sourcesHtml}
      ${traceHtml}
    </div>
  `;
}

export function renderItinerary(itinerary) {
  if (!itinerary || !Array.isArray(itinerary.days) || itinerary.days.length === 0) {
    return `<div class="empty-inline">No day-by-day itinerary yet. Ask the AI Planner to generate one or click <strong>Refresh Plan</strong> above.</div>`;
  }

  const overview = itinerary.overview
    ? `<div class="overview-box">${escapeHtml(itinerary.overview)}</div>`
    : "";

  const daysHtml = itinerary.days
    .map((day, idx) => {
      const activities = Array.isArray(day.activities) ? day.activities : [];
      const actHtml = activities
        .map((a) => {
          const costBadge = a.estimated_cost
            ? `<span class="activity-cost">${escapeHtml(a.estimated_cost)}</span>`
            : "";
          return `
            <div class="activity-row">
              <div class="activity-time">${escapeHtml(a.time || "Slot")}</div>
              <div>
                <div class="activity-title">${escapeHtml(a.title || "Activity")}${costBadge}</div>
                <div class="activity-desc">${escapeHtml(a.description || "")}</div>
              </div>
            </div>
          `;
        })
        .join("");

      const tipHtml = day.tips ? `<div class="day-tip">💡 ${escapeHtml(day.tips)}</div>` : "";
      return `
        <details class="day-card" ${idx < 2 ? "open" : ""}>
          <summary>
            <span><span class="day-badge">Day ${escapeHtml(day.day ?? idx + 1)}</span>${escapeHtml(day.theme || "Explore")}</span>
            <span class="day-area">${escapeHtml(day.neighborhood || "")}</span>
          </summary>
          <div class="day-activities">${actHtml}</div>
          ${tipHtml}
        </details>
      `;
    })
    .join("");

  return overview + daysHtml;
}

export function renderFlightCard(f) {
  const dep = f.departure || {};
  const arr = f.arrival || {};
  const statusRaw = String(f.status || "scheduled").toLowerCase();
  const statusClass = ["active", "landed", "delayed", "cancelled"].includes(statusRaw)
    ? statusRaw
    : "";
  const depMeta = [dep.terminal ? `T${dep.terminal}` : "", dep.gate ? `Gate ${dep.gate}` : ""]
    .filter(Boolean)
    .join(" · ");
  const arrMeta = [arr.terminal ? `T${arr.terminal}` : "", arr.gate ? `Gate ${arr.gate}` : ""]
    .filter(Boolean)
    .join(" · ");
  const delayBadge = dep.delay ? ` · +${dep.delay}m delay` : "";

  return `
    <div class="flight-card">
      <div class="flight-top">
        <div>
          <span class="flight-airline">${escapeHtml(f.airline || "Airline")}</span>
          <span class="flight-code">${escapeHtml(f.flight_iata || f.flight_number || "")}</span>
        </div>
        <span class="flight-status ${statusClass}">${escapeHtml(statusRaw)}</span>
      </div>
      <div class="flight-route-grid">
        <div class="flight-point">
          <div class="flight-iata">${escapeHtml(dep.iata || "---")}</div>
          <div class="flight-time">${escapeHtml(dep.scheduled_display || "TBD")}</div>
          <div class="flight-meta">${escapeHtml(depMeta || dep.airport || "")}${escapeHtml(delayBadge)}</div>
        </div>
        <div class="flight-line">
          <span>${escapeHtml(f.duration || "Direct")}</span>
          <div class="flight-track-bar"></div>
          <span>${escapeHtml(f.flight_date || "")}</span>
        </div>
        <div class="flight-point arr">
          <div class="flight-iata">${escapeHtml(arr.iata || "---")}</div>
          <div class="flight-time">${escapeHtml(arr.scheduled_display || "TBD")}</div>
          <div class="flight-meta">${escapeHtml(arrMeta || arr.airport || "")}</div>
        </div>
      </div>
    </div>
  `;
}

export function renderFlightsTab(flights, note = "") {
  const noteHtml = note ? `<div class="note-box">${escapeHtml(note)}</div>` : "";
  if (!Array.isArray(flights) || flights.length === 0) {
    return `${noteHtml}<div class="empty-inline">No live flight records saved for this trip yet. Specify an origin city in your prompt or open the <strong>Flight Tracker</strong> tab to search AviationStack directly.</div>`;
  }
  return noteHtml + flights.map(renderFlightCard).join("");
}

export function renderHotelsAndTips(hotels, tips, sources) {
  let html = `<div class="section-label">Recommended Stays</div>`;
  if (Array.isArray(hotels) && hotels.length > 0) {
    html += hotels
      .map(
        (h) => `
        <div class="hotel-card">
          <div class="hotel-head">
            <span class="hotel-name">${escapeHtml(h.name || "Hotel")}</span>
            <span class="hotel-price">${escapeHtml(h.price_range || h.tier || "")}</span>
          </div>
          <div class="hotel-meta">${escapeHtml(h.area || "Central")}${h.tier ? ` · ${escapeHtml(h.tier)}` : ""}</div>
          <div class="small">${escapeHtml(h.why || "")}</div>
        </div>
      `
      )
      .join("");
  } else {
    html += `<div class="empty-inline">Ask TripMate AI for hotel picks matching your budget and neighborhood preferences.</div>`;
  }

  html += `<div class="section-label">Local Tips</div>`;
  if (Array.isArray(tips) && tips.length > 0) {
    html += `<ul class="tips-list">${tips.map((t) => `<li>${escapeHtml(t)}</li>`).join("")}</ul>`;
  } else {
    html += `<p class="muted small">No tips yet.</p>`;
  }

  if (Array.isArray(sources) && sources.length > 0) {
    const valid = sources.filter((s) => safeUrl(s.url));
    if (valid.length > 0) {
      html += `<div class="section-label">Tavily Web Sources</div>`;
      html += `<div class="source-chips">${valid
        .map(
          (s) =>
            `<a class="source-chip" href="${escapeHtml(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer">↗ ${escapeHtml(s.title)}</a>`
        )
        .join("")}</div>`;
    }
  }
  return html;
}

export function renderBudget(budget) {
  if (!budget || !Array.isArray(budget.categories) || budget.categories.length === 0) {
    return `<div class="empty-inline">No budget breakdown yet. Ask TripMate AI to estimate costs for your trip.</div>`;
  }
  const cur = budget.currency || "USD";
  const total = Number(budget.total_estimated || 0) || 1;
  const r = 70;
  const circ = 2 * Math.PI * r;
  let offset = 0;

  const circles = budget.categories
    .map((c) => {
      const val = Math.max(0, Number(c.amount || 0));
      const frac = val / total;
      const dash = frac * circ;
      const color = BUDGET_COLORS[c.key] || "#0F4C5C";
      const seg = `<circle cx="95" cy="95" r="${r}" fill="none" stroke="${color}" stroke-width="22" stroke-dasharray="${dash.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 95 95)"/>`;
      offset += dash;
      return seg;
    })
    .join("");

  const bars = budget.categories
    .map((c) => {
      const val = Number(c.amount || 0);
      const pct = Math.min(100, Math.round((val / total) * 100));
      const color = BUDGET_COLORS[c.key] || "#0F4C5C";
      return `
        <div>
          <div class="budget-row-head">
            <span>${escapeHtml(c.label)} (${pct}%)</span>
            <span>${escapeHtml(formatMoney(val, cur))}</span>
          </div>
          <div class="budget-bar-bg">
            <div class="budget-bar-fill" style="width:${pct}%; background:${color};"></div>
          </div>
        </div>
      `;
    })
    .join("");

  const notes = Array.isArray(budget.notes)
    ? `<ul class="tips-list" style="margin-top:14px;">${budget.notes.map((n) => `<li class="muted small">${escapeHtml(n)}</li>`).join("")}</ul>`
    : "";

  return `
    <div class="budget-grid">
      <div class="donut-wrap">
        <svg width="190" height="190" viewBox="0 0 190 190">
          <circle cx="95" cy="95" r="${r}" fill="none" stroke="#EFECE5" stroke-width="22"/>
          ${circles}
        </svg>
        <div class="donut-center">
          <div class="donut-total">${escapeHtml(formatMoney(total, cur))}</div>
          <div class="donut-label">Est. Total</div>
        </div>
      </div>
      <div class="budget-bars">${bars}</div>
    </div>
    <div class="budget-stats">
      <div class="stat-box">
        <div class="stat-val">${escapeHtml(formatMoney(budget.per_person || 0, cur))}</div>
        <div class="stat-lbl">Per Traveler</div>
      </div>
      <div class="stat-box">
        <div class="stat-val">${escapeHtml(formatMoney(budget.per_day || 0, cur))}</div>
        <div class="stat-lbl">Per Day</div>
      </div>
      <div class="stat-box">
        <div class="stat-val">${budget.target_budget ? escapeHtml(formatMoney(budget.target_budget, cur)) : "Flexible"}</div>
        <div class="stat-lbl">Target Budget</div>
      </div>
    </div>
    ${notes}
  `;
}

export function renderPackingList(items) {
  const list = Array.isArray(items) ? items : [];
  const packedCount = list.filter((i) => i.packed).length;
  const pct = list.length ? Math.round((packedCount / list.length) * 100) : 0;

  const groups = {};
  for (const item of list) {
    const cat = item.category || "Essentials";
    if (!groups[cat]) groups[cat] = [];
    groups[cat].push(item);
  }

  const groupHtml = Object.keys(groups).length
    ? Object.entries(groups)
        .map(
          ([cat, rows]) => `
          <div class="packing-group">
            <div class="section-label">${escapeHtml(cat)}</div>
            ${rows
              .map(
                (r) => `
              <div class="packing-item ${r.packed ? "packed" : ""}">
                <label>
                  <input type="checkbox" data-pack-toggle="${escapeHtml(r.id)}" ${r.packed ? "checked" : ""}/>
                  <span>${escapeHtml(r.item)}</span>
                </label>
                <button class="btn btn-danger-ghost btn-sm" data-pack-del="${escapeHtml(r.id)}" title="Remove">×</button>
              </div>
            `
              )
              .join("")}
          </div>
        `
        )
        .join("")
    : `<div class="empty-inline">Your packing checklist is empty. Click <strong>Smart Fill</strong> to generate a tailored list.</div>`;

  return `
    <div class="packing-top">
      <div><strong>${packedCount} / ${list.length}</strong> packed (${pct}%)</div>
      <button class="btn btn-outline btn-sm" id="btn-smart-packing">✦ Smart Fill</button>
    </div>
    <div class="progress-bg"><div class="progress-fill" style="width:${pct}%"></div></div>
    <form class="packing-add-form" id="packing-add-form">
      <select class="input input-narrow" id="pack-category">
        <option value="Essentials">Essentials</option>
        <option value="Documents">Documents</option>
        <option value="Clothing">Clothing</option>
        <option value="Electronics">Electronics</option>
        <option value="Toiletries">Toiletries</option>
        <option value="Destination Gear">Destination Gear</option>
      </select>
      <input type="text" class="input" id="pack-item-input" placeholder="Add item to pack…" required />
      <button type="submit" class="btn btn-primary btn-sm">Add</button>
    </form>
    ${groupHtml}
  `;
}

export function renderTripCard(trip) {
  const route = trip.origin ? `${trip.origin} → ${trip.destination}` : trip.destination;
  const dates =
    trip.start_date && trip.end_date
      ? `${trip.start_date} to ${trip.end_date}`
      : `${trip.duration_days} day(s)`;
  const budgetTxt = trip.total_budget
    ? formatMoney(trip.total_budget, trip.currency)
    : `${trip.budget_level} · ${trip.currency}`;
  return `
    <article class="card trip-card">
      <div class="trip-meta-top">
        <span class="route-pill" style="background:var(--primary-soft); color:var(--primary);">${escapeHtml(route)}</span>
        <span class="status-badge ${trip.status === "ready" ? "ready" : ""}">${escapeHtml(trip.status)}</span>
      </div>
      <h3>${escapeHtml(trip.title)}</h3>
      <div class="trip-card-meta">${escapeHtml(dates)} · ${escapeHtml(trip.travelers)} traveler(s) · ${escapeHtml(budgetTxt)}</div>
      <div class="trip-card-stats">
        <span class="stat-chip">${trip.days_count || 0} day plan</span>
        <span class="stat-chip">${trip.flights_count || 0} flights</span>
        <span class="stat-chip">${trip.packing_packed || 0}/${trip.packing_total || 0} packed</span>
      </div>
      <div class="trip-card-actions">
        <button class="btn btn-primary btn-sm" data-open-trip="${escapeHtml(trip.id)}">Open Studio</button>
        <div>
          <a class="btn btn-ghost btn-sm" href="/api/trips/${encodeURIComponent(trip.id)}/export" title="Export Markdown">Export</a>
          <button class="btn btn-danger-ghost btn-sm" data-del-trip="${escapeHtml(trip.id)}" title="Delete trip">Delete</button>
        </div>
      </div>
    </article>
  `;
}
