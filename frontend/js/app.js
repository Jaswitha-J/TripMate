// Main client controller for TripMate AI

import { api } from "./api.js";
import {
  escapeHtml,
  formatMoney,
  renderBudget,
  renderFlightCard,
  renderFlightsTab,
  renderHotelsAndTips,
  renderItinerary,
  renderMessage,
  renderPackingList,
  renderTripCard,
} from "./renderers.js";

const state = {
  health: null,
  threads: [],
  activeThreadId: null,
  activeTrip: null,
  messages: [],
  trips: [],
  lastFlightNote: "",
  activeCanvasTab: "itinerary",
  sending: false,
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

function toast(msg, isError = false) {
  const box = document.createElement("div");
  box.className = `toast${isError ? " error" : ""}`;
  box.textContent = msg;
  $("#toast-container").appendChild(box);
  setTimeout(() => box.remove(), 3600);
}

// ---- Navigation ------------------------------------------------------------

function switchView(name) {
  $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
  if (name === "trips") loadTrips();
}

function switchCanvasTab(tabName) {
  state.activeCanvasTab = tabName;
  $$(".canvas-tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tabName));
  $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
}

// ---- Health & Status -------------------------------------------------------

async function loadHealth() {
  try {
    const h = await api.health();
    state.health = h;
    const pill = $("#status-pill");
    const label = $("#status-label");
    const db = h.database || {};
    const integ = h.integrations || {};

    if (db.fallback_active) {
      pill.className = "status-pill warn";
      label.textContent = `Ready · ${db.backend.toUpperCase()} fallback`;
      $("#db-notice-text").textContent = db.warning;
      $("#db-notice").classList.remove("hidden");
    } else if (!integ.groq_configured) {
      pill.className = "status-pill err";
      label.textContent = "Groq key missing";
    } else {
      pill.className = "status-pill";
      label.textContent = `Online · ${db.backend.toUpperCase()}`;
    }
  } catch (err) {
    $("#status-pill").className = "status-pill err";
    $("#status-label").textContent = "Offline";
  }
}

function openStatusModal() {
  const h = state.health;
  const body = $("#status-modal-body");
  if (!h) {
    body.innerHTML = `<div class="status-row"><span>Backend</span><span class="badge-err">Unreachable</span></div>`;
  } else {
    const i = h.integrations || {};
    const d = h.database || {};
    const groqStatus = i.groq_status || {};
    const groqModelLabel = groqStatus.active_model || i.groq_model || "";
    body.innerHTML = `
      <div class="status-row"><span>Groq LLM (${escapeHtml(groqModelLabel)})</span><span class="${i.groq_configured ? "badge-ok" : "badge-err"}">${i.groq_configured ? "Configured" : "Missing"}</span></div>
      ${groqStatus.warning ? `<div class="note-box" style="margin:0;">${escapeHtml(groqStatus.warning)}</div>` : ""}
      <div class="status-row"><span>Tavily Web Search</span><span class="${i.tavily_configured ? "badge-ok" : "badge-warn"}">${i.tavily_configured ? "Configured" : "Missing"}</span></div>
      <div class="status-row"><span>AviationStack Flights</span><span class="${i.aviationstack_configured ? "badge-ok" : "badge-warn"}">${i.aviationstack_configured ? "Configured" : "Missing"}</span></div>
      <div class="status-row"><span>Database Backend</span><span class="${d.fallback_active ? "badge-warn" : "badge-ok"}">${escapeHtml(d.backend)} / ${escapeHtml(d.checkpointer)}</span></div>
      ${d.warning ? `<div class="note-box" style="margin:0;">${escapeHtml(d.warning)}</div>` : ""}
    `;
  }
  $("#status-modal").classList.remove("hidden");
}

// ---- Airport Autocomplete --------------------------------------------------

async function loadAirports() {
  try {
    const data = await api.listAirports("", 25);
    const list = $("#airport-datalist");
    list.innerHTML = (data.airports || [])
      .map(
        (a) =>
          `<option value="${escapeHtml(a.iata)}">${escapeHtml(a.city)}, ${escapeHtml(a.country)} — ${escapeHtml(a.name)}</option>`
      )
      .join("");
  } catch (_) {
    // non-fatal
  }
}

// ---- Threads & Chat --------------------------------------------------------

async function loadThreads(selectId = null) {
  try {
    const data = await api.listThreads();
    state.threads = data.threads || [];
    const sel = $("#thread-select");
    if (state.threads.length === 0) {
      sel.innerHTML = `<option value="">New Trip Chat</option>`;
      state.activeThreadId = null;
      state.messages = [];
      renderChat();
      return;
    }
    sel.innerHTML = state.threads
      .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.title)}</option>`)
      .join("");
    const target = selectId || state.activeThreadId || state.threads[0].id;
    const found = state.threads.find((t) => t.id === target) || state.threads[0];
    sel.value = found.id;
    await openThread(found.id);
  } catch (err) {
    toast(`Could not load chats: ${err.message}`, true);
  }
}

async function openThread(threadId) {
  if (!threadId) return;
  try {
    const data = await api.getThread(threadId);
    state.activeThreadId = data.id;
    state.messages = data.messages || [];
    state.activeTrip = data.trip || null;
    $("#thread-select").value = data.id;
    renderChat();
    renderCanvas();
  } catch (err) {
    toast(`Failed to open chat: ${err.message}`, true);
  }
}

async function startNewChat() {
  state.activeThreadId = null;
  state.activeTrip = null;
  state.messages = [];
  state.lastFlightNote = "";
  renderChat();
  renderCanvas();
  $("#chat-input").focus();
}

function renderChat() {
  const container = $("#chat-messages");
  if (!state.messages.length) {
    container.innerHTML = `
      <div class="chat-welcome">
        <h3>Where to next?</h3>
        <p>Describe your dream trip, ask for live flights, or tweak an itinerary in plain English.</p>
        <div class="chip-row">
          <button type="button" class="suggestion-chip" data-prompt="Plan a 4-day trip from Hyderabad to Goa for 2 travelers on a moderate budget">4 days HYD → Goa</button>
          <button type="button" class="suggestion-chip" data-prompt="Plan a 5-day Kyoto & Tokyo food and culture itinerary under $2800">Japan · $2800</button>
          <button type="button" class="suggestion-chip" data-prompt="Check live flights from DEL to BOM">Flights DEL → BOM</button>
          <button type="button" class="suggestion-chip" data-prompt="Give me local travel tips and best weather months for Bali">Bali Tips</button>
        </div>
      </div>
    `;
    return;
  }
  container.innerHTML = state.messages.map(renderMessage).join("");
  container.scrollTop = container.scrollHeight;
}

// ---- Trip Canvas -----------------------------------------------------------

function renderCanvas() {
  const trip = state.activeTrip;
  if (!trip) {
    $("#canvas-empty").classList.remove("hidden");
    $("#canvas-content").classList.add("hidden");
    return;
  }

  $("#canvas-empty").classList.add("hidden");
  $("#canvas-content").classList.remove("hidden");

  const route = trip.origin ? `${trip.origin} → ${trip.destination}` : trip.destination;
  $("#trip-route-pill").textContent = route;
  const badge = $("#trip-status-badge");
  badge.textContent = trip.status || "planning";
  badge.className = `status-badge ${trip.status === "ready" ? "ready" : ""}`;
  $("#trip-title").textContent = trip.title || `Trip to ${trip.destination}`;

  const parts = [];
  if (trip.start_date && trip.end_date) parts.push(`${trip.start_date} – ${trip.end_date}`);
  parts.push(`${trip.duration_days || 3} days`);
  parts.push(`${trip.travelers || 1} traveler(s)`);
  parts.push(`${trip.budget_level || "moderate"}`);
  if (trip.total_budget) parts.push(`target ${formatMoney(trip.total_budget, trip.currency)}`);
  $("#trip-subline").textContent = parts.join(" · ");

  $("#tab-itinerary").innerHTML = renderItinerary(trip.itinerary);
  $("#tab-flights").innerHTML = renderFlightsTab(trip.flights, state.lastFlightNote);
  $("#tab-hotels").innerHTML = renderHotelsAndTips(trip.hotels, trip.tips, trip.sources);
  $("#tab-budget").innerHTML = renderBudget(trip.budget);
  $("#tab-packing").innerHTML = renderPackingList(trip.packing_items);

  // Bind packing interactions
  const smartBtn = $("#btn-smart-packing");
  if (smartBtn) {
    smartBtn.onclick = async () => {
      try {
        const res = await api.generatePacking(trip.id);
        state.activeTrip.packing_items = res.items || [];
        renderCanvas();
        toast("Smart packing list updated!");
      } catch (err) {
        toast(err.message, true);
      }
    };
  }
  const addForm = $("#packing-add-form");
  if (addForm) {
    addForm.onsubmit = async (e) => {
      e.preventDefault();
      const input = $("#pack-item-input");
      const cat = $("#pack-category").value;
      const val = input.value.trim();
      if (!val) return;
      try {
        const created = await api.addPackingItem(trip.id, cat, val);
        state.activeTrip.packing_items = [...(state.activeTrip.packing_items || []), created];
        renderCanvas();
      } catch (err) {
        toast(err.message, true);
      }
    };
  }
  $$("[data-pack-toggle]").forEach((cb) => {
    cb.onchange = async () => {
      const id = cb.dataset.packToggle;
      try {
        const updated = await api.updatePackingItem(trip.id, id, { packed: cb.checked });
        state.activeTrip.packing_items = (state.activeTrip.packing_items || []).map((i) =>
          i.id === id ? updated : i
        );
        renderCanvas();
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
  $$("[data-pack-del]").forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.dataset.packDel;
      try {
        await api.deletePackingItem(trip.id, id);
        state.activeTrip.packing_items = (state.activeTrip.packing_items || []).filter(
          (i) => i.id !== id
        );
        renderCanvas();
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
}

// ---- Send Chat (SSE Streaming) ---------------------------------------------

async function sendMessage(text) {
  const prompt = text.trim();
  if (!prompt || state.sending) return;
  state.sending = true;
  $("#btn-send").disabled = true;
  $("#chat-input").value = "";

  // Optimistic user bubble
  state.messages.push({ role: "user", content: prompt });
  renderChat();

  const liveTrace = $("#live-trace");
  const liveTitle = $("#live-trace-title");
  const liveSteps = $("#live-trace-steps");
  liveSteps.innerHTML = "";
  liveTitle.textContent = "Supervisor routing your request…";
  liveTrace.classList.remove("hidden");

  try {
    await api.streamChat(
      {
        message: prompt,
        thread_id: state.activeThreadId,
        trip_id: state.activeTrip?.id || null,
      },
      (event, data) => {
        if (event === "meta" && data.thread_id) {
          state.activeThreadId = data.thread_id;
        } else if (event === "agent_start") {
          liveTitle.textContent = data.message || `${data.agent} working…`;
        } else if (event === "agent_step") {
          liveTitle.textContent = `${data.agent} finished`;
          const row = document.createElement("div");
          row.textContent = `✓ ${data.agent}: ${data.summary || data.status} (${data.duration_ms ?? 0}ms)`;
          liveSteps.appendChild(row);
        } else if (event === "final") {
          state.activeThreadId = data.thread_id;
          state.lastFlightNote = data.flight_note || "";
          state.messages.push(data.message);
          if (data.trip) {
            state.activeTrip = data.trip;
            renderCanvas();
            if (data.intent === "flights") switchCanvasTab("flights");
            else if (data.intent === "hotels") switchCanvasTab("hotels");
            else if (data.intent === "budget") switchCanvasTab("budget");
            else if (data.itinerary) switchCanvasTab("itinerary");
          } else if (data.flights?.length) {
            // Transient flight query without saved trip
            state.activeTrip = {
              id: null,
              title: "Live Flight Lookup",
              destination: data.trip_context?.destination || "Route",
              origin: data.trip_context?.origin || "",
              duration_days: 1,
              travelers: 1,
              budget_level: "moderate",
              currency: "USD",
              status: "planning",
              flights: data.flights,
              hotels: [],
              tips: [],
              packing_items: [],
            };
            renderCanvas();
            switchCanvasTab("flights");
          }
          renderChat();
        } else if (event === "error") {
          toast(data.error || "Agent error occurred", true);
        }
      }
    );
    await refreshTripCount();
    // Refresh thread dropdown silently
    const tData = await api.listThreads();
    state.threads = tData.threads || [];
    const sel = $("#thread-select");
    sel.innerHTML = state.threads
      .map((t) => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.title)}</option>`)
      .join("");
    if (state.activeThreadId) sel.value = state.activeThreadId;
  } catch (err) {
    toast(`Chat failed: ${err.message}`, true);
  } finally {
    state.sending = false;
    $("#btn-send").disabled = false;
    liveTrace.classList.add("hidden");
  }
}

// ---- Saved Trips -----------------------------------------------------------

async function refreshTripCount() {
  try {
    const data = await api.listTrips();
    state.trips = data.trips || [];
    $("#trips-count-badge").textContent = String(state.trips.length);
  } catch (_) {
    // ignore
  }
}

async function loadTrips() {
  try {
    const search = $("#trips-search").value.trim();
    const status = $("#trips-filter").value;
    const data = await api.listTrips(search, status);
    state.trips = data.trips || [];
    $("#trips-count-badge").textContent = String(state.trips.length);
    const grid = $("#trips-grid");
    if (!state.trips.length) {
      grid.innerHTML = `<div class="card empty-inline" style="grid-column:1/-1;">No trips yet. Click <strong>+ New Trip</strong> or chat with the AI Planner to create your first itinerary!</div>`;
      return;
    }
    grid.innerHTML = state.trips.map(renderTripCard).join("");

    $$("[data-open-trip]").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const trip = await api.getTrip(btn.dataset.openTrip);
          state.activeTrip = trip;
          if (trip.thread_ids?.length) {
            await openThread(trip.thread_ids[0]);
          } else {
            state.messages = [];
            renderChat();
            renderCanvas();
          }
          switchView("planner");
        } catch (err) {
          toast(err.message, true);
        }
      };
    });

    $$("[data-del-trip]").forEach((btn) => {
      btn.onclick = async () => {
        const id = btn.dataset.delTrip;
        if (!confirm("Delete this trip and its conversation history?")) return;
        try {
          await api.deleteTrip(id);
          if (state.activeTrip?.id === id) {
            state.activeTrip = null;
            state.messages = [];
            renderChat();
            renderCanvas();
          }
          await loadTrips();
          toast("Trip deleted");
        } catch (err) {
          toast(err.message, true);
        }
      };
    });
  } catch (err) {
    toast(err.message, true);
  }
}

// ---- New Trip Modal --------------------------------------------------------

function openTripModal() {
  $("#trip-modal").classList.remove("hidden");
  $("#nt-destination").focus();
}

function closeTripModal() {
  $("#trip-modal").classList.add("hidden");
}

async function handleCreateTrip(e) {
  e.preventDefault();
  const submitBtn = $("#modal-submit");
  const interests = $$("#nt-interests .chip-opt.selected").map((c) => c.dataset.val);
  const runAgents = $("#nt-run-agents").checked;
  const payload = {
    origin: $("#nt-origin").value.trim() || null,
    destination: $("#nt-destination").value.trim(),
    start_date: $("#nt-start").value || null,
    end_date: $("#nt-end").value || null,
    duration_days: Number($("#nt-days").value || 4),
    travelers: Number($("#nt-travelers").value || 1),
    budget_level: $("#nt-budget-level").value,
    currency: $("#nt-currency").value,
    total_budget: $("#nt-total-budget").value ? Number($("#nt-total-budget").value) : null,
    title: $("#nt-title").value.trim() || null,
    interests,
    auto_generate_packing: true,
  };
  if (!payload.destination) {
    toast("Please enter a destination.", true);
    return;
  }

  submitBtn.disabled = true;
  submitBtn.textContent = runAgents ? "Planning with AI…" : "Saving…";
  try {
    const trip = await api.createTrip(payload);
    closeTripModal();
    $("#new-trip-form").reset();
    $$("#nt-interests .chip-opt.selected").forEach((c) => c.classList.remove("selected"));
    switchView("planner");
    await refreshTripCount();

    if (trip.active_thread_id) {
      await loadThreads(trip.active_thread_id);
    } else {
      state.activeTrip = trip;
      renderCanvas();
    }

    if (runAgents) {
      const originClause = trip.origin ? ` from ${trip.origin}` : "";
      const budgetClause = trip.total_budget
        ? ` with a target budget of ${trip.total_budget} ${trip.currency}`
        : ` on a ${trip.budget_level} budget (${trip.currency})`;
      const intClause = trip.interests?.length ? ` focused on ${trip.interests.join(", ")}` : "";
      const prompt = `Plan a complete ${trip.duration_days}-day trip${originClause} to ${trip.destination} for ${trip.travelers} traveler(s)${budgetClause}${intClause}.`;
      await sendMessage(prompt);
    } else {
      toast("Trip saved! Ready whenever you want to plan.");
    }
  } catch (err) {
    toast(err.message, true);
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "Create & Plan Trip";
  }
}

// ---- Flight Tracker View ---------------------------------------------------

async function handleRouteSearch(e) {
  e.preventDefault();
  const origin = $("#ft-origin").value.trim();
  const destination = $("#ft-destination").value.trim();
  const date = $("#ft-date").value;
  const out = $("#ft-results");
  out.innerHTML = `<div class="card empty-inline">Querying AviationStack for ${escapeHtml(origin)} → ${escapeHtml(destination)}…</div>`;
  try {
    const res = await api.searchFlights(origin, destination, date);
    const note = res.note ? `<div class="note-box">${escapeHtml(res.note)}</div>` : "";
    const cards = (res.flights || []).map(renderFlightCard).join("");
    out.innerHTML = note + (cards || `<div class="card empty-inline">No flights found.</div>`);
  } catch (err) {
    out.innerHTML = `<div class="card empty-inline">${escapeHtml(err.message)}</div>`;
  }
}

async function handleFlightCodeSearch(e) {
  e.preventDefault();
  const code = $("#ft-code").value.trim().toUpperCase();
  const out = $("#ft-results");
  out.innerHTML = `<div class="card empty-inline">Tracking flight ${escapeHtml(code)}…</div>`;
  try {
    const res = await api.flightStatus(code);
    const note = res.note ? `<div class="note-box">${escapeHtml(res.note)}</div>` : "";
    const cards = (res.flights || []).map(renderFlightCard).join("");
    out.innerHTML = note + (cards || `<div class="card empty-inline">No live status returned for ${escapeHtml(code)}.</div>`);
  } catch (err) {
    out.innerHTML = `<div class="card empty-inline">${escapeHtml(err.message)}</div>`;
  }
}

// ---- Init ------------------------------------------------------------------

function bindEvents() {
  $("#brand-home").onclick = () => switchView("planner");
  $$(".nav-btn").forEach((btn) => {
    btn.onclick = () => switchView(btn.dataset.view);
  });
  $$(".canvas-tab").forEach((tab) => {
    tab.onclick = () => switchCanvasTab(tab.dataset.tab);
  });

  $("#status-pill").onclick = openStatusModal;
  $("#status-modal-close").onclick = () => $("#status-modal").classList.add("hidden");
  $("#db-notice-close").onclick = () => $("#db-notice").classList.add("hidden");

  $("#btn-new-trip").onclick = openTripModal;
  $("#modal-close").onclick = closeTripModal;
  $("#modal-cancel").onclick = closeTripModal;
  $("#new-trip-form").onsubmit = handleCreateTrip;
  $$("#nt-interests .chip-opt").forEach((chip) => {
    chip.onclick = () => chip.classList.toggle("selected");
  });

  // Sync duration days automatically when dates picked
  const syncDates = () => {
    const s = $("#nt-start").value;
    const e = $("#nt-end").value;
    if (s && e) {
      const diff = Math.round((new Date(e) - new Date(s)) / 86400000) + 1;
      if (diff >= 1 && diff <= 30) $("#nt-days").value = String(diff);
    }
  };
  $("#nt-start").onchange = syncDates;
  $("#nt-end").onchange = syncDates;

  $("#btn-new-chat").onclick = startNewChat;
  $("#thread-select").onchange = (e) => {
    if (e.target.value) openThread(e.target.value);
  };

  $("#chat-form").onsubmit = (e) => {
    e.preventDefault();
    sendMessage($("#chat-input").value);
  };
  $("#chat-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendMessage($("#chat-input").value);
    }
  });

  // Quick prompt buttons (delegated)
  document.addEventListener("click", (e) => {
    const promptBtn = e.target.closest("[data-prompt]");
    if (promptBtn) {
      sendMessage(promptBtn.dataset.prompt);
    }
  });

  $("#btn-export-md").onclick = () => {
    if (state.activeTrip?.id) {
      window.location.href = `/api/trips/${encodeURIComponent(state.activeTrip.id)}/export`;
    } else {
      toast("Save or generate a full trip before exporting.", true);
    }
  };

  $("#btn-replan-trip").onclick = async () => {
    if (!state.activeTrip?.id) return;
    await sendMessage(
      `Refresh and enhance the complete ${state.activeTrip.duration_days}-day itinerary for ${state.activeTrip.destination} including top dining, stays, and updated budget.`
    );
  };

  $("#trips-search").oninput = () => loadTrips();
  $("#trips-filter").onchange = () => loadTrips();
  $("#route-search-form").onsubmit = handleRouteSearch;
  $("#flight-code-form").onsubmit = handleFlightCodeSearch;

  // Close modals on backdrop click
  ["#trip-modal", "#status-modal"].forEach((id) => {
    $(id).addEventListener("click", (e) => {
      if (e.target === $(id)) $(id).classList.add("hidden");
    });
  });
}

async function init() {
  bindEvents();
  await Promise.all([loadHealth(), loadAirports(), refreshTripCount()]);
  await loadThreads();
}

init();
