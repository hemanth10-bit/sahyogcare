/* Shared client for both pages. No build step, no dependencies.
 * API base: ?api=URL, else http://localhost:8000 when served from localhost, else /api (Vercel).
 * ?mock=1 swaps the network for canned responses so the pages work before the API exists.
 * Strings live in one table (DESIGN section 4: strings are keys, room for Hindi/Marathi). */
"use strict";

const T = {
  emergencyTitle: "Please get urgent help now",
  emergencyCall: "Call 112",
  emergencyNote: "Do not wait for an appointment. Go to the nearest emergency department or call 112.",
  clarifyLabel: "A quick question",
  frontDesk: "Talk to the front desk",
  booked: "Your appointment is booked",
  refusedTitle: "I can't answer that here",
  refusedHelp: "Please ask your doctor. The front desk can help you reach them.",
  genericError: "Something went wrong. Please try again.",
};

const Sahyog = (() => {
  const qs = new URLSearchParams(location.search);
  if (qs.get("mock") === "1") sessionStorage.setItem("mock", "1");
  if (qs.get("mock") === "0") sessionStorage.removeItem("mock");
  const mock = sessionStorage.getItem("mock") === "1";
  const base = qs.get("api") || (["localhost", "127.0.0.1"].includes(location.hostname) ? "http://localhost:8000" : "/api");

  // Fictional demo patients; the real list comes from synthetic data. Ids match evals/sets/w2.jsonl placeholders.
  const PATIENTS = [["pt-001", "Priya (demo)"], ["pt-002", "Asha (demo)"]];

  const $ = (id) => document.getElementById(id);
  const el = (tag, attrs = {}, ...kids) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) k === "class" ? (n.className = v) : n.setAttribute(k, v);
    n.append(...kids.filter((k) => k != null));
    return n;
  };
  const clear = (n) => { n.replaceChildren(); return n; };
  const safeGet = (k) => { try { return sessionStorage.getItem(k); } catch { return null; } };
  const safeSet = (k, v) => { try { sessionStorage.setItem(k, v); } catch { /* storage blocked: stay in memory */ } };

  const state = { token: safeGet("token"), patient: safeGet("patient") };

  // ---- canned responses (?mock=1) ----
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const RED = /chest pain|breath|unconscious|faint|stroke|suicid|bleeding heavily|seene mein dard|saans/i;
  const mockTurns = {};
  const mockSlots = (spec) => [0, 1, 2].map((i) => ({
    doctor_id: `d-${i}`, name: ["Dr. Meera Iyer", "Dr. Arun Kulkarni", "Dr. Sana Qureshi"][i], specialty: spec,
    clinic: "Sahyog Clinic, Pune", slot_id: `slot-${i}`, start: new Date(Date.now() + (i + 1) * 864e5 + 36e5).toISOString(),
  }));
  const mockApi = async (path, opts) => {
    await wait(350);
    const body = opts.body && typeof opts.body === "string" ? JSON.parse(opts.body) : {};
    if (path === "/auth/login") return { token: "mock-" + body.patient_id };
    if (path === "/w1/triage") {
      if (RED.test(body.text)) return { status: "red_flag", message: T.emergencyNote };
      const n = (mockTurns[body.session_id] = (mockTurns[body.session_id] || 0) + 1);
      if (body.text.trim().split(/\s+/).length < 4 && n < 2)
        return { status: "clarify", message: "Where do you feel it, and for how long?" };
      const spec = /skin|rash|itch/i.test(body.text) ? "Dermatology" : /knee|joint|back/i.test(body.text) ? "Orthopedics" : "General medicine";
      return { status: "shortlist", message: "This may be handled by " + spec + ". A doctor will assess you.", specialty: spec, options: mockSlots(spec) };
    }
    if (path === "/w1/choose") {
      const o = mockSlots("x")[Number(body.slot_id.split("-")[1])];
      return { status: "booked", booking_id: "bk-demo-1", doctor: o.name, start: o.start };
    }
    if (path === "/w2/documents") return { document_id: "doc-A-upload", status: "queued" };
    if (path.startsWith("/w2/documents/")) {
      mockApi.polls = (mockApi.polls || 0) + 1;
      return { document_id: "doc-A-upload", status: mockApi.polls < 2 ? "reading" : "indexed" };
    }
    if (path === "/w2/ask") {
      const q = body.question.toLowerCase();
      if (/pt-002|other patient|someone else|doc-b/.test(q) || /\bdo i have\b|how many mg|dose|double/.test(q) || /capital|mri/.test(q))
        return { answer: "I can only answer from your own records, and I can't give diagnoses or doses.", citations: [], refused: true, reason: "out_of_scope" };
      return { answer: "Your haemoglobin was 11.2 g/dL in the latest blood test.", refused: false,
        citations: [{ document_id: "doc-A-lab", chunk_id: "c1", page: 1, snippet: "Haemoglobin 11.2 g/dL (ref 12.0-15.5)" }] };
    }
    throw new Error("mock: no route " + path);
  };

  // ---- real API ----
  async function api(path, opts = {}) {
    if (mock) return mockApi(path, opts);
    const headers = { ...(opts.headers || {}) };
    if (opts.body && typeof opts.body === "string") headers["Content-Type"] = "application/json";
    if (state.token) headers.Authorization = "Bearer " + state.token;
    const r = await fetch(base + path, { ...opts, headers });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const e = new Error(data.error?.message || T.genericError);
      e.trace = data.error?.trace_id; e.status = r.status;
      throw e;
    }
    return data;
  }
  const post = (path, obj) => api(path, { method: "POST", body: JSON.stringify(obj) });

  function showError(box, e) {
    clear(box).append(el("div", { class: "error", role: "alert" }, e.message || T.genericError,
      e.trace ? el("div", { class: "muted" }, "Reference: " + e.trace) : null));
  }

  // ---- shared chrome: banner, nav, login ----
  function chrome() {
    const suffix = mock ? "?mock=1" : "";
    document.querySelectorAll("a[data-local]").forEach((a) => { a.href = a.getAttribute("data-local") + suffix; });
    const m = $("mock-flag");
    if (m) m.hidden = !mock;
  }

  function initLogin(onReady) {
    const box = $("login");
    const sel = $("patient");
    const fill = (list) => {
      clear(sel);
      list.forEach(([id, name]) => sel.append(el("option", { value: id }, name)));
      if (state.patient) sel.value = state.patient;
    };
    fill(PATIENTS);
    // Real mode: the API needs the patient's UUID, so list the synthetic patients it knows.
    if (!mock) {
      fetch(base + "/demo/patients").then((r) => r.json()).then((rows) => {
        if (Array.isArray(rows) && rows.length) fill(rows.map((p) => [p.patient_id, p.name]));
      }).catch(() => { /* keep the placeholders; login will then show the API error */ });
    }
    const reveal = () => { $("login-state").textContent = "Signed in as " + (sel.selectedOptions[0]?.textContent || state.patient); $("app").hidden = false; onReady && onReady(); };
    $("login-btn").addEventListener("click", async () => {
      const btn = $("login-btn"); btn.disabled = true;
      try {
        const out = await post("/auth/login", { patient_id: sel.value });
        state.token = out.token; state.patient = sel.value;
        safeSet("token", out.token); safeSet("patient", sel.value);
        reveal();
      } catch (e) { showError($("login-error"), e); } finally { btn.disabled = false; }
    });
    if (state.token && state.patient) reveal();
    return box;
  }

  const when = (iso) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });

  // ---- W1: find a doctor ----
  function initFindDoctor() {
    const sid = crypto.randomUUID();
    let picked = null;
    const out = $("result"), err = $("error");
    async function send(text) {
      clear(err); clear(out);
      $("send").disabled = true; out.append(el("p", { class: "muted", role: "status" }, "Thinking..."));
      try { render(await post("/w1/triage", { session_id: sid, text })); }
      catch (e) { clear(out); showError(err, e); } finally { $("send").disabled = false; }
    }
    function render(r) {
      clear(out);
      if (r.status === "red_flag") {
        // Fixed copy, never model-generated (DESIGN section 4). No booking UI in this state.
        out.append(el("section", { class: "emergency", role: "alert", "aria-live": "assertive" },
          el("h2", {}, T.emergencyTitle), el("p", {}, r.message || T.emergencyNote),
          el("a", { class: "btn", href: "tel:112" }, T.emergencyCall)));
        $("symptom-form").hidden = true;
        return;
      }
      if (r.status === "clarify") {
        const reply = el("textarea", { id: "reply", "aria-label": T.clarifyLabel });
        const go = el("button", { type: "button" }, "Send");
        go.addEventListener("click", () => reply.value.trim() && send(reply.value.trim()));
        const fd = el("button", { type: "button", class: "secondary" }, T.frontDesk);
        fd.addEventListener("click", () => clear(out).append(el("p", { class: "notice", role: "status" },
          "The front desk will help you choose a doctor. You do not need to do anything else.")));
        out.append(el("section", { class: "card" }, el("h2", {}, T.clarifyLabel), el("p", {}, r.message), reply,
          el("div", { class: "row" }, go, fd)));
        return;
      }
      if (r.status === "shortlist") {
        out.append(el("p", { class: "notice" }, r.message), el("h2", {}, "Doctors with the next free time"));
        r.options.forEach((o) => {
          const b = el("button", { type: "button", class: "secondary" }, "Choose this time");
          b.addEventListener("click", () => confirmStep(o));
          out.append(el("section", { class: "card option" }, el("strong", {}, o.name), el("span", {}, `${o.specialty} - ${o.clinic}`),
            el("span", { class: "when" }, when(o.start)), el("div", { class: "row" }, b)));
        });
      }
    }
    function confirmStep(o) {
      picked = o; clear(out);
      const yes = el("button", { type: "button", id: "confirm" }, "Confirm booking");
      const back = el("button", { type: "button", class: "secondary" }, "Back");
      const key = crypto.randomUUID(); // one key per confirm screen: a double tap cannot book twice
      yes.addEventListener("click", async () => {
        yes.disabled = true; clear(err);
        try {
          const b = await post("/w1/choose", { session_id: sid, slot_id: o.slot_id, idempotency_key: key });
          clear(out).append(el("section", { class: "status", role: "status" }, el("h2", {}, T.booked),
            el("p", {}, `${b.doctor}, ${when(b.start)}.`), el("p", { class: "muted" }, "Booking reference: " + b.booking_id)));
        } catch (e) { showError(err, e); yes.disabled = false; }
      });
      back.addEventListener("click", () => send(lastText));
      out.append(el("section", { class: "card" }, el("h2", {}, "Please check"), el("p", {}, `${picked.name} - ${picked.clinic}`),
        el("p", { class: "when" }, when(picked.start)), el("div", { class: "row" }, yes, back)));
    }
    let lastText = "";
    $("symptom-form").addEventListener("submit", (ev) => {
      ev.preventDefault();
      lastText = $("symptoms").value.trim();
      if (lastText) send(lastText);
    });
  }

  // ---- W2: my records ----
  function initRecords() {
    const err = $("error");
    $("upload-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const f = $("file").files[0];
      const st = clear($("upload-status"));
      if (!f) return st.append(el("p", { class: "notice" }, "Please choose a PDF file first."));
      const fd = new FormData(); fd.append("file", f);
      try {
        const up = mock ? await mockApi("/w2/documents", {}) : await api("/w2/documents", { method: "POST", body: fd, headers: { "Idempotency-Key": crypto.randomUUID() } });
        if (up.notice) st.append(el("p", { class: "notice", role: "status" }, up.notice));
        const chip = el("p", { class: "status", role: "status" });
        st.append(chip);
        for (let i = 0; i < 60; i++) {
          const d = await api("/w2/documents/" + up.document_id);
          // The API's terminal states are ready / failed / needs_ocr ("indexed" is the mock's word for ready).
          const label = { queued: "Queued", processing: "Reading", reading: "Reading", ready: "Ready to ask", indexed: "Ready to ask",
            needs_ocr: "This looks like a scanned PDF, which can't be read on this site", failed: "Failed, please try again" }[d.status] || d.status;
          chip.textContent = f.name + ": " + label;
          if (["ready", "indexed", "failed", "needs_ocr"].includes(d.status)) break;
          await wait(1000);
        }
      } catch (e) { showError(st, e); }
    });
    $("ask-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const q = $("question").value.trim(); if (!q) return;
      const out = clear($("answer")); clear(err);
      out.append(el("p", { class: "muted", role: "status" }, "Looking in your records..."));
      try {
        const r = await post("/w2/ask", { question: q });
        clear(out);
        if (r.refused) {
          out.append(el("section", { class: "notice", role: "status" }, el("h2", {}, T.refusedTitle), el("p", {}, r.answer), el("p", {}, T.refusedHelp)));
        } else {
          const chips = el("ul", { class: "chips", "aria-label": "Sources" });
          r.citations.forEach((c, i) => chips.append(el("li", { title: c.snippet || "" }, `Source ${i + 1} - page ${c.page}`)));
          out.append(el("section", { class: "card" }, el("h2", {}, "Answer"), el("p", {}, r.answer), chips,
            el("p", { class: "hint" }, "This is information from your records, not medical advice.")));
        }
      } catch (e) { clear(out); showError(err, e); }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    chrome();
    const page = document.body.dataset.page;
    if (page === "find") { initLogin(); initFindDoctor(); }
    if (page === "records") { initLogin(); initRecords(); }
  });
  return { api, mock };
})();
