// API & SSE streaming client for TripMate AI

async function request(url, options = {}) {
  const opts = {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  };
  const res = await fetch(url, opts);
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data?.detail) msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch (_) {
      // ignore json parse failure
    }
    throw new Error(msg);
  }
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) {
    return res.json();
  }
  return res.text();
}

export const api = {
  health: () => request("/api/health"),

  // Trips
  listTrips: (search = "", status = "all") => {
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (status && status !== "all") params.set("status", status);
    const qs = params.toString();
    return request(`/api/trips${qs ? `?${qs}` : ""}`);
  },
  getTrip: (tripId) => request(`/api/trips/${encodeURIComponent(tripId)}`),
  createTrip: (payload) =>
    request("/api/trips", { method: "POST", body: JSON.stringify(payload) }),
  updateTrip: (tripId, payload) =>
    request(`/api/trips/${encodeURIComponent(tripId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteTrip: (tripId) =>
    request(`/api/trips/${encodeURIComponent(tripId)}`, { method: "DELETE" }),
  planTrip: (tripId, notes = "") =>
    request(`/api/trips/${encodeURIComponent(tripId)}/plan`, {
      method: "POST",
      body: JSON.stringify({ notes: notes || null }),
    }),

  // Packing
  addPackingItem: (tripId, category, item) =>
    request(`/api/trips/${encodeURIComponent(tripId)}/packing`, {
      method: "POST",
      body: JSON.stringify({ category, item }),
    }),
  updatePackingItem: (tripId, itemId, updates) =>
    request(
      `/api/trips/${encodeURIComponent(tripId)}/packing/${encodeURIComponent(itemId)}`,
      { method: "PATCH", body: JSON.stringify(updates) }
    ),
  deletePackingItem: (tripId, itemId) =>
    request(
      `/api/trips/${encodeURIComponent(tripId)}/packing/${encodeURIComponent(itemId)}`,
      { method: "DELETE" }
    ),
  generatePacking: (tripId) =>
    request(`/api/trips/${encodeURIComponent(tripId)}/packing/generate`, {
      method: "POST",
    }),

  // Threads
  listThreads: () => request("/api/threads"),
  createThread: (title = "New Trip Chat", tripId = null) =>
    request("/api/threads", {
      method: "POST",
      body: JSON.stringify({ title, trip_id: tripId }),
    }),
  getThread: (threadId) => request(`/api/threads/${encodeURIComponent(threadId)}`),
  deleteThread: (threadId) =>
    request(`/api/threads/${encodeURIComponent(threadId)}`, { method: "DELETE" }),

  // Flights
  listAirports: (q = "", limit = 25) =>
    request(`/api/flights/airports?q=${encodeURIComponent(q)}&limit=${limit}`),
  searchFlights: (origin, destination, date = "") => {
    const params = new URLSearchParams({ origin, destination });
    if (date) params.set("date", date);
    return request(`/api/flights/search?${params.toString()}`);
  },
  flightStatus: (code) =>
    request(`/api/flights/status/${encodeURIComponent(code)}`),

  // Streaming chat over SSE
  async streamChat(payload, onEvent) {
    const res = await fetch("/api/chat/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok || !res.body) {
      throw new Error(`Chat stream failed (${res.status})`);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";

      for (const block of blocks) {
        if (!block.trim()) continue;
        let eventName = "message";
        let dataStr = "";
        for (const line of block.split("\n")) {
          if (line.startsWith("event:")) {
            eventName = line.slice(6).trim();
          } else if (line.startsWith("data:")) {
            dataStr += line.slice(5).trim();
          }
        }
        if (dataStr) {
          try {
            onEvent(eventName, JSON.parse(dataStr));
          } catch (_) {
            // ignore malformed chunk
          }
        }
      }
    }
  },
};
