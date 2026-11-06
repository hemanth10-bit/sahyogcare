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

  // Staff pages and the role each one needs (set by an admin in Supabase app_metadata, ADR-17 and ADR-20).
  const STAFF = { desk: ["front_desk", "front desk", "front-desk.html"], doctor: ["doctor", "doctor", "doctor.html"], pharmacy: ["pharmacist", "pharmacy", "pharmacy.html"] };
  const ROLE_PAGE = { front_desk: ["front desk", "front-desk.html"], doctor: ["doctor", "doctor.html"], pharmacist: ["pharmacy", "pharmacy.html"] };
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

  const state = { token: safeGet("token"), patient: safeGet("patient"), refresh: safeGet("refresh"), name: safeGet("name") };
  const clearSession = () => ["token", "patient", "refresh", "name"].forEach((k) => { try { sessionStorage.removeItem(k); } catch { /* storage blocked */ } });
  let cfg = { auth_mode: "stub" }; // from GET /config: "supabase" on a deployed site, "stub" locally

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
    if (path === "/profile") {
      const blank = { name: "Priya (demo)", phone: null, dob: null, address: null, emergency_contact_name: null, emergency_contact_phone: null };
      return opts.method === "PUT" ? { ...blank, ...body, complete: false } : { ...blank, complete: false };
    }
    if (path === "/visits") return { visits: [] };
    if (path === "/appointments") {
      const day = (n, h) => new Date(Date.now() + n * 864e5 + h * 36e5).toISOString();
      return { upcoming: [{ status: "booked", start: day(2, 1), doctor: "Dr. Meera Iyer", specialty: "General medicine", clinic: "Sahyog Clinic, Pune" }],
        past: [{ status: "cancelled", start: day(-3, 0), doctor: "Dr. Arun Kulkarni", specialty: "Orthopedics", clinic: "Sahyog Clinic, Pune" }] };
    }
    if (path === "/w1/triage") {
      if (RED.test(body.text)) return { status: "red_flag", message: T.emergencyNote };
      const n = (mockTurns[body.session_id] = (mockTurns[body.session_id] || 0) + 1);
      if (body.text.trim().split(/\s+/).length < 4 && n < 2)
        return { status: "clarify", message: "Where do you feel it, and for how long?" };
      const spec = /skin|rash|itch/i.test(body.text) ? "Dermatology" : /knee|joint|back/i.test(body.text) ? "Orthopedics" : "General medicine";
      return { status: "shortlist", message: "This may be handled by " + spec + ". A doctor will assess you.", specialty: spec, options: mockSlots(spec) };
    }
    if (path === "/w1/handoff") return { status: "queued" };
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
    if (r.status === 401 && !opts._retried && state.refresh && (await refreshSession())) return api(path, { ...opts, _retried: true });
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

  // ---- shared chrome: nav, login ----
  const linkSuffix = (() => { // carry the test switches across page links
    const keep = new URLSearchParams();
    if (mock) keep.set("mock", "1");
    if (qs.get("api")) keep.set("api", qs.get("api"));
    return keep.toString() ? "?" + keep : "";
  })();
  function chrome() {
    const suffix = linkSuffix;
    document.querySelectorAll("a[data-local]").forEach((a) => { a.href = a.getAttribute("data-local") + suffix; });
    const m = $("mock-flag");
    if (m) m.hidden = !mock;
  }

  function initStubLogin(box, onReady) {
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

  // ---- Supabase Auth (ADR-16): the browser talks to Supabase for sign-up and login; our API only ever
  // sees the resulting access token and verifies it with Supabase. Passwords never reach our API. ----
  const GOTRUE_MESSAGES = {
    invalid_credentials: "Email or password is wrong.",
    email_not_confirmed: "Please confirm your email first: open the link we sent you, then log in.",
    user_already_exists: "That email already has an account. Try logging in.",
    weak_password: "Please choose a stronger password (at least 8 characters).",
    over_email_send_rate_limit: "Too many emails were sent. Please wait a few minutes and try again.",
    over_request_rate_limit: "Too many attempts. Please wait a minute and try again.",
    signup_disabled: "Sign-ups are turned off right now.",
  };
  async function gotrue(path, body, token) {
    const r = await fetch(cfg.supabase_url + "/auth/v1" + path, {
      method: "POST",
      headers: { apikey: cfg.supabase_key, "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
      body: JSON.stringify(body || {}),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) {
      const e = new Error(GOTRUE_MESSAGES[d.error_code || d.code] || d.msg || d.error_description || d.message || T.genericError);
      e.status = r.status;
      throw e;
    }
    return d;
  }
  const saveSession = (d) => {
    state.token = d.access_token; state.refresh = d.refresh_token || "";
    safeSet("token", state.token); safeSet("refresh", state.refresh);
  };
  async function refreshSession() {
    if (!state.refresh || cfg.auth_mode !== "supabase") return false;
    try { saveSession(await gotrue("/token?grant_type=refresh_token", { refresh_token: state.refresh })); return true; } catch { return false; }
  }

  function initAccountLogin(box, onReady) {
    let mode = "login";
    const staffPage = document.body.dataset.page in STAFF; // staff accounts are made by an admin, not by sign-up
    const email = el("input", { id: "email", type: "email", autocomplete: "email" });
    const password = el("input", { id: "password", type: "password", autocomplete: "current-password" });
    const fullname = el("input", { id: "fullname", type: "text", autocomplete: "name" });
    const nameRow = el("div", { id: "name-row" }, el("label", { for: "fullname" }, "Your name"), fullname);
    const phone = el("input", { id: "phone", type: "tel", autocomplete: "tel", inputmode: "tel", placeholder: "98765 43210" });
    const phoneRow = el("div", { id: "phone-row" }, el("label", { for: "phone" }, "Mobile number"), phone,
      el("p", { class: "hint" }, "The hospital front desk uses it to call you if needed. You can change it later in your profile."));
    const submit = el("button", { type: "submit", id: "signin-btn" }, "Log in");
    const toggle = el("button", { type: "button", class: "secondary", id: "toggle-mode" }, "Create an account");
    const heading = el("h2", { id: "lh" }, staffPage ? "Staff log in" : "Log in");
    toggle.hidden = staffPage;
    const msg = el("div", { id: "login-error" });
    const setMode = (m) => {
      mode = m;
      heading.textContent = m === "login" ? (staffPage ? "Staff log in" : "Log in") : "Create your account";
      submit.textContent = m === "login" ? "Log in" : "Create account";
      toggle.textContent = m === "login" ? "Create an account" : "I already have an account";
      password.setAttribute("autocomplete", m === "login" ? "current-password" : "new-password");
      nameRow.hidden = m === "login";
      phoneRow.hidden = m === "login";
    };
    const form = el("form", { id: "auth-form", novalidate: "" },
      el("label", { for: "email" }, "Email"), email, el("label", { for: "password" }, "Password"), password, nameRow, phoneRow,
      el("div", { class: "row" }, submit, toggle));
    const showForm = () => { clear(box).append(heading, form, msg, el("p", { class: "hint" }, staffPage ? "Staff accounts are created by an administrator. Patients: use the patient portal." : "Demo hospital: please use synthetic reports only, never real medical records.")); box.hidden = false; };
    async function signedIn() {
      const me = await api("/me");
      state.name = me.name || ""; safeSet("name", state.name);
      const out = el("button", { type: "button", class: "secondary", id: "signout-btn" }, "Log out");
      out.addEventListener("click", async () => {
        try { await gotrue("/logout", {}, state.token); } catch { /* the local session is cleared either way */ }
        clearSession(); location.reload();
      });
      // Staff and patients use different pages; an account never gets the other side's screen.
      const need = STAFF[document.body.dataset.page];
      const wrong = need && me.role !== need[0] ? el("p", { class: "notice", role: "alert", id: "role-notice" }, `This account is not ${need[1]} staff.`)
        : !need && me.role !== "patient" ? el("p", { class: "notice", role: "alert", id: "role-notice" }, "This is a staff account. ", el("a", { href: ROLE_PAGE[me.role][1] }, `Open the ${ROLE_PAGE[me.role][0]} page.`)) : null;
      const page = document.body.dataset.page;
      const nudge = me.role === "patient" && me.profile_complete === false && page !== "profile"
        ? el("p", { class: "notice", id: "profile-nudge" }, "Your profile is incomplete. ", el("a", { href: "profile.html" + linkSuffix }, "Add your emergency contact, address and date of birth.")) : null;
      clear(box).append(el("h2", { id: "lh" }, "Signed in"), el("p", { id: "login-state", role: "status" }, "Signed in as " + (state.name || "you")), ...(wrong ? [wrong] : []), ...(nudge ? [nudge] : []), out);
      box.hidden = false;
      if (wrong) return;
      $("app").hidden = false; onReady && onReady();
    }
    toggle.addEventListener("click", () => { clear(msg); setMode(mode === "login" ? "signup" : "login"); });
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault(); clear(msg);
      const em = email.value.trim(), pw = password.value, nm = fullname.value.trim(), ph = phone.value.trim();
      if (!em || !pw || (mode === "signup" && (!nm || !ph))) return showError(msg, new Error(mode === "signup" ? "Please fill in your name, mobile number, email and password." : "Please enter your email and password."));
      // light check only; the server validates and normalises the number again
      if (mode === "signup" && !/^\+?[0-9]{8,15}$/.test(ph.replace(/[\s\-().]/g, ""))) return showError(msg, new Error("That mobile number does not look right. Use 10 digits, or + and the country code."));
      submit.disabled = true;
      try {
        if (mode === "signup") {
          const d = await gotrue("/signup?redirect_to=" + encodeURIComponent(location.origin), { email: em, password: pw, data: { full_name: nm, phone: ph } });
          if (!d.access_token) { // email confirmation is on: no session until the link is opened
            msg.append(el("p", { class: "notice", role: "status" }, `We sent a confirmation link to ${em}. Open it, then come back here and log in.`));
            setMode("login"); password.value = ""; return;
          }
          saveSession(d);
        } else {
          saveSession(await gotrue("/token?grant_type=password", { email: em, password: pw }));
        }
        await signedIn();
      } catch (e) { showError(msg, e); } finally { submit.disabled = false; }
    });
    setMode("login");
    if (state.token) signedIn().catch(() => { clearSession(); state.token = null; showForm(); });
    else showForm();
    return box;
  }

  async function loadConfig() {
    try { const r = await fetch(base + "/config"); if (r.ok) cfg = await r.json(); } catch { /* an API without /config is the stub */ }
  }

  function initLogin(onReady) {
    const box = $("login");
    const needAccounts = () => clear(box).append(el("h2", {}, "Staff sign-in"),
      el("p", { class: "notice", role: "alert" }, "Staff pages need real sign-in. Run the API with AUTH_MODE=supabase."));
    if (document.body.dataset.page in STAFF && mock) { needAccounts(); return box; }
    if (mock) return initStubLogin(box, onReady);
    box.hidden = true; // decide which form to show before showing any
    loadConfig().then(() => {
      if (cfg.auth_mode === "supabase" && !(cfg.supabase_url && cfg.supabase_key)) {
        clear(box).append(el("h2", {}, "Sign-in is not available yet"), el("p", { class: "notice", role: "alert" }, "This site has not been connected to its sign-in service. Please try again later."));
        box.hidden = false;
      } else if (cfg.auth_mode === "supabase") initAccountLogin(box, onReady);
      else if (document.body.dataset.page in STAFF) { box.hidden = false; needAccounts(); }
      else { box.hidden = false; initStubLogin(box, onReady); }
    });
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
        fd.addEventListener("click", async () => {
          // Say help is coming only once the request is really in the front desk's queue.
          fd.disabled = true; clear(err);
          try {
            await api("/w1/handoff", { method: "POST", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({ session_id: sid }) });
            clear(out).append(el("p", { class: "notice", role: "status" },
              "The front desk has your request and will contact you to help choose a doctor. You do not need to do anything else."));
          } catch (e) { fd.disabled = false; showError(err, e); }
        });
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
            el("p", {}, `${b.doctor}, ${when(b.start)}.`), el("p", { class: "muted" }, "Booking reference: " + b.booking_id),
            el("p", {}, el("a", { href: "my-appointments.html" + linkSuffix }, "See all my appointments"))));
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

  // ---- My appointments: read-only list for the signed-in patient ----
  function initAppointments() {
    const err = $("error");
    const LABEL = { booked: "Booked", cancelled: "Cancelled", attended: "Attended", no_show: "Missed" };
    const card = (a) => el("section", { class: "card booking status-" + a.status },
      el("strong", {}, `${when(a.start)} - ${a.doctor}`), el("span", {}, `${a.specialty} - ${a.clinic}`),
      el("span", { class: "muted" }, LABEL[a.status] || a.status));
    const fill = (id, items, none) => {
      const box = clear($(id));
      if (items.length) items.forEach((a) => box.append(card(a)));
      else box.append(el("p", { class: "muted" }, none));
    };
    async function start() {
      try {
        const r = await api("/appointments");
        fill("upcoming-list", r.upcoming, "You have no upcoming appointments. Use Find my doctor to book one.");
        fill("past-list", r.past, "Nothing here yet.");
        clear(err);
      } catch (e) { showError(err, e); }
    }
    return { start };
  }

  // ---- My profile: mobile number, date of birth, address, emergency contact ----
  function initProfile() {
    const f = { phone: $("pf-phone"), dob: $("pf-dob"), address: $("pf-address"), ecName: $("pf-ec-name"), ecPhone: $("pf-ec-phone") };
    const st = $("profile-status"), err = $("error");
    f.dob.max = new Date().toISOString().slice(0, 10); // not in the future
    const LABELS = { phone: "mobile number", dob: "date of birth", address: "address", emergency_contact_name: "emergency contact" };
    // The saved profile arrives after sign-in; never overwrite what the person has already started typing.
    const dirty = new Set();
    Object.entries(f).forEach(([k, input]) => input.addEventListener("input", () => dirty.add(k)));
    const show = (p, force = false) => {
      const set = (k, input, v) => { if (force || !dirty.has(k)) input.value = v || ""; };
      set("phone", f.phone, p.phone); set("dob", f.dob, p.dob); set("address", f.address, p.address);
      set("ecName", f.ecName, p.emergency_contact_name); set("ecPhone", f.ecPhone, p.emergency_contact_phone);
    };
    async function start() {
      try { show(await api("/profile")); clear(err); } catch (e) { showError(err, e); }
    }
    $("profile-form").addEventListener("submit", async (ev) => {
      ev.preventDefault(); clear(err); clear(st);
      const btn = ev.target.querySelector("button[type=submit]"); btn.disabled = true;
      try {
        const p = await api("/profile", { method: "PUT", headers: { "Idempotency-Key": crypto.randomUUID() }, body: JSON.stringify({
          phone: f.phone.value, dob: f.dob.value, address: f.address.value,
          emergency_contact_name: f.ecName.value, emergency_contact_phone: f.ecPhone.value }) });
        show(p, true); dirty.clear(); // after a save the server's normalised values win
        const missing = Object.keys(LABELS).filter((k) => !p[k]).map((k) => LABELS[k]);
        st.append(el("p", { class: "status", role: "status", id: "profile-saved" }, p.complete ? "Profile saved. It is complete." : "Profile saved. Still to add: " + missing.join(", ") + "."));
      } catch (e) { showError(err, e); } finally { btn.disabled = false; }
    });
    return { start };
  }

  // ---- Scribe (ADR-20): doctor note review, pharmacy lines, and the patient's own visit notes ----
  const withKey = () => ({ "Idempotency-Key": crypto.randomUUID() });
  const send = (path, obj) => api(path, { method: "POST", headers: withKey(), body: JSON.stringify(obj || {}) });
  const STOCK = { in_stock: "In stock", low: "Low stock", out_of_stock: "Out of stock", unknown: "Stock unknown (the stock list is out of date)", not_in_formulary: "Not on the formulary" };
  const stockText = (s) => !s ? "" : (STOCK[s.flag] || s.flag) + (s.qty != null ? ` (${s.qty}, as of ${when(s.as_of)})` : "");
  const lines = (box) => box.value.split("\n").map((x) => x.trim()).filter(Boolean);
  const medText = (m) => [m.molecule || m.said, m.dose, m.frequency, m.duration].filter(Boolean).join(", ");

  function initDoctor() {
    const err = $("error"), panel = $("encounter"), list = $("day-list"), drafts = $("drafts"), upd = $("updated");
    let timer;
    const failed = (e) => showError(err, e);
    async function open(encounterId) {
      try { render(await api("/scribe/encounters/" + encounterId)); clear(err); panel.scrollIntoView?.({ block: "start" }); } catch (e) { failed(e); }
    }
    async function openAppt(a) {
      try { open(a.encounter_id || (await send("/scribe/encounters", { appt_id: a.appt_id })).encounter_id); } catch (e) { failed(e); }
    }
    function dayCard(a) {
      const state = a.note_status === "signed" ? "Note signed" : a.note_status === "draft" ? "Draft in progress" : "No note yet";
      const b = el("button", { type: "button", class: "secondary" }, a.note_status ? "Open note" : "Start note");
      b.addEventListener("click", () => openAppt(a));
      return el("section", { class: "card booking" }, el("strong", {}, `${when(a.start)} - ${a.patient}`), el("span", {}, a.clinic),
        el("span", { class: "muted" }, state), el("div", { class: "row" }, b));
    }
    // Dictation: record in 30 s pieces (each piece is a complete file the speech service can read, and stays far
    // under the 4.5 MB request limit), turn each into text on the server, and append it to the transcript box.
    // The audio is not kept anywhere. The doctor corrects the text before drafting.
    function dictation(btn, status, box) {
      let stream = null, rec = null, active = false, queue = Promise.resolve(), pending = 0, timer = null;
      const MAX_MS = 30000;
      const setStatus = () => { status.textContent = active ? "Listening..." + (pending ? " (converting)" : "") : pending ? "Converting speech to text..." : ""; };
      const mimeType = () => ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((m) => window.MediaRecorder?.isTypeSupported?.(m)) || "";
      function piece() {
        const chunks = [], type = mimeType();
        rec = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
        rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
        rec.onstop = () => {
          const blob = new Blob(chunks, { type: rec.mimeType || type || "audio/webm" });
          if (active) piece();
          if (blob.size < 1000) return; // nothing was said in this piece
          pending++; setStatus();
          queue = queue.then(async () => {
            try {
              const { text } = await api("/scribe/transcribe", { method: "POST", body: blob, headers: { "Content-Type": blob.type } });
              if (text) box.value = (box.value.trim() + " " + text.trim()).trim();
            } catch (e) { failed(e); } finally { pending--; setStatus(); }
          });
        };
        rec.start();
        timer = setTimeout(() => { if (rec.state === "recording") rec.stop(); }, MAX_MS);
      }
      function stopAll() {
        active = false; clearTimeout(timer);
        if (rec && rec.state === "recording") rec.stop();
        stream?.getTracks().forEach((t) => t.stop()); stream = null;
        btn.textContent = "Start dictation"; setStatus();
      }
      btn.addEventListener("click", async () => {
        if (active) { stopAll(); return; }
        if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { failed(new Error("This browser cannot record audio. Type or paste the transcript.")); return; }
        try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
        catch { failed(new Error("The microphone is not available. Allow it in the browser, or type the transcript.")); return; }
        clear(err); active = true; btn.textContent = "Stop dictation"; setStatus(); piece();
      });
    }
    function render(v) {
      clear(panel);
      const n = v.note;
      const head = el("h2", {}, `${v.patient} - ${when(v.start)}`);
      if (!n || !n.soap) {
        const t = el("textarea", { id: "transcript", placeholder: "Dictate or paste what you said in the consultation, for example: Fever for three days. Assessment: viral fever. Plan: paracetamol 500 milligram three times a day for five days." });
        const go = el("button", { type: "submit", id: "make-draft" }, "Create draft");
        const mic = el("button", { type: "button", class: "secondary", id: "dictate" }, "Start dictation");
        const micState = el("span", { class: "muted", id: "dictate-state", role: "status" });
        dictation(mic, micState, t);
        const f = el("form", { class: "card" }, head, el("p", { class: "hint" }, "Dictate or type what you said in the consultation. Read and correct the text before you create the draft: the draft is made from these words only. Nothing is saved as final until you sign it."), el("label", { for: "transcript" }, "Transcript"), t, el("div", { class: "row" }, mic, micState), el("div", { class: "row" }, go));
        f.addEventListener("submit", async (ev) => { ev.preventDefault(); if (t.value.trim().length < 3) return; go.disabled = true; clear(err);
          try { render(await send(`/scribe/encounters/${v.encounter_id}/transcript`, { text: t.value })); } catch (e) { failed(e); go.disabled = false; } });
        panel.append(f); return;
      }
      const soap = n.soap, signed = n.status === "signed";
      const card = el("section", { class: "card", id: "note-card" }, head,
        el("p", { class: signed ? "status" : "hint", id: "note-state" }, signed ? `Signed, version ${n.version}, ${when(n.signed_at)}. The patient can read it; the pharmacy has the medicine lines.` : `Draft, version ${n.version}. Only you can see the note. The pharmacy sees only the medicine lines, and only after you send them.`));
      (soap.warnings || []).forEach((w) => card.append(el("p", { class: "notice", role: "status" }, w)));
      const areas = {};
      [["S", "Subjective"], ["O", "Objective"], ["A", "Assessment"], ["P", "Plan"], ["tests_ordered", "Tests ordered"]].forEach(([k, label]) => {
        const ta = el("textarea", { id: "soap-" + k, ...(signed ? { readonly: "" } : {}) }); ta.value = (soap[k] || []).join("\n"); areas[k] = ta;
        card.append(el("label", { for: "soap-" + k }, label), ta);
      });
      const medBox = el("div", { id: "med-lines" });
      const rows = [], badges = [];
      const PH = { not_sent: "Not sent to the pharmacy yet", waiting: "Waiting for the pharmacy", confirmed: "Pharmacy confirmed", declined: "Pharmacy declined" };
      const phText = (p) => !p ? "" : PH[p.state] + (p.state === "declined" && p.reason ? ": " + p.reason : "");
      const addMed = (m) => {
        const inp = (id, label, val) => { const i = el("input", { type: "text", "aria-label": label, placeholder: label, ...(signed ? { readonly: "" } : {}) }); i.value = val || ""; return i; };
        const f = { said: inp("s", "Doctor's words", m.said), molecule: inp("m", "Medicine (generic name)", m.molecule), dose: inp("d", "Dose", m.dose), frequency: inp("f", "How often", m.frequency), duration: inp("u", "For how long", m.duration) };
        const rm = el("button", { type: "button", class: "secondary" }, "Remove");
        const box = el("div", { class: "doctor med-line" },
          el("strong", {}, m.molecule ? m.molecule : "[doctor to specify]"),
          ...(m.molecule ? [] : [el("span", { class: "notice", role: "alert" }, "You said a class of medicine, not a medicine. Name it below or remove the line.")]),
          f.molecule, f.said, f.dose, f.frequency, f.duration, el("span", { class: "muted" }, stockText(m.stock)),
          el("span", { class: m.pharmacy && m.pharmacy.state === "declined" ? "notice" : "muted", "data-pharmacy": m.pharmacy ? m.pharmacy.state : "new" }, m.pharmacy ? phText(m.pharmacy) : "Not sent to the pharmacy yet"),
          ...(signed ? [] : [rm]));
        rm.addEventListener("click", () => { box.remove(); rows.splice(rows.indexOf(f), 1); });
        rows.push(f); medBox.append(box);
      };
      soap.medicines.forEach(addMed);
      card.append(el("h3", {}, "Medicines"), medBox);
      const collect = () => ({ S: lines(areas.S), O: lines(areas.O), A: lines(areas.A), P: lines(areas.P), tests_ordered: lines(areas.tests_ordered),
        medicines: rows.map((r) => ({ said: r.said.value, molecule: r.molecule.value, dose: r.dose.value, frequency: r.frequency.value, duration: r.duration.value })) });
      const act = async (fn) => { clear(err); try { render(await fn()); } catch (e) { failed(e); } };
      if (signed) {
        const amend = el("button", { type: "button", id: "amend-btn", class: "secondary" }, "Amend (creates a new version)");
        amend.addEventListener("click", () => act(() => send(`/scribe/encounters/${v.encounter_id}/amend`)));
        card.append(el("div", { class: "row" }, amend));
      } else {
        const add = el("button", { type: "button", class: "secondary", id: "add-med" }, "Add a medicine");
        add.addEventListener("click", () => addMed({ said: "", molecule: "", dose: "", frequency: "", duration: "", stock: null }));
        const save = el("button", { type: "button", class: "secondary", id: "save-btn" }, "Save edits");
        const signBtn = el("button", { type: "button", id: "sign-btn" }, "Sign note");
        const sendBtn = el("button", { type: "button", class: "secondary", id: "send-btn" }, "Send medicines to the pharmacy");
        if (!soap.medicines.length) sendBtn.hidden = true;
        const hint = el("p", { class: "hint", id: "sign-hint", role: "status" });
        const setGate = (ready, text) => { signBtn.disabled = !ready; hint.textContent = text; };
        setGate(n.ready_to_sign, n.ready_to_sign ? "" : "You can sign when the pharmacy has confirmed every medicine line.");
        save.addEventListener("click", () => act(() => send(`/scribe/notes/${n.note_id}/edit`, collect())));
        sendBtn.addEventListener("click", () => act(async () => { await send(`/scribe/notes/${n.note_id}/edit`, collect()); return send(`/scribe/notes/${n.note_id}/send-to-pharmacy`); }));
        signBtn.addEventListener("click", () => act(async () => { await send(`/scribe/notes/${n.note_id}/edit`, collect()); return send(`/scribe/notes/${n.note_id}/sign`); }));
        // while the pharmacy has lines waiting, check for their answer and update the badges in place (the doctor's typing is not touched)
        if (soap.medicines.some((m) => m.pharmacy && m.pharmacy.state === "waiting")) {
          const poll = setInterval(async () => {
            if (!document.body.contains(card)) { clearInterval(poll); return; }
            try {
              const fresh = (await api("/scribe/encounters/" + v.encounter_id)).note;
              if (!fresh || fresh.note_id !== n.note_id || fresh.status !== "draft") { clearInterval(poll); return; }
              const spans = [...medBox.querySelectorAll("[data-pharmacy]")];
              if (spans.length === fresh.soap.medicines.length) fresh.soap.medicines.forEach((m, i) => { spans[i].textContent = phText(m.pharmacy); spans[i].dataset.pharmacy = m.pharmacy.state; spans[i].className = m.pharmacy.state === "declined" ? "notice" : "muted"; });
              setGate(fresh.ready_to_sign, fresh.ready_to_sign ? "The pharmacy confirmed every line. You can sign." : "You can sign when the pharmacy has confirmed every medicine line.");
              if (!fresh.soap.medicines.some((m) => m.pharmacy.state === "waiting")) clearInterval(poll);
            } catch { /* a missed check is retried on the next tick */ }
          }, 6000);
        }
        const cm = el("textarea", { id: "reject-comment", placeholder: "What should change? For example: the dose is 200 milligram." });
        const rj = el("button", { type: "button", class: "secondary", id: "reject-btn" }, "Reject and redraft");
        rj.addEventListener("click", () => { if (cm.value.trim()) act(() => send(`/scribe/notes/${n.note_id}/reject`, { comment: cm.value.trim() })); });
        card.append(el("div", { class: "row" }, add, save, sendBtn, signBtn), hint, el("label", { for: "reject-comment" }, "Not right?"), cm, el("div", { class: "row" }, rj));
        (n.comments || []).forEach((c) => card.append(el("p", { class: "muted" }, "Your earlier comment: " + c)));
      }
      panel.append(card);
    }
    async function load() {
      try {
        const [d, dr] = await Promise.all([api("/scribe/day"), api("/scribe/drafts")]);
        clear(list);
        if (!d.appointments.length) list.append(el("p", { class: "muted" }, "No appointments booked with you yet."));
        d.appointments.forEach((a) => list.append(dayCard(a)));
        clear(drafts);
        const parked = dr.drafts.filter((x) => x.parked);
        if (parked.length) {
          drafts.append(el("h2", {}, "Unfinished drafts"), el("p", { class: "hint" }, "Drafts you have not signed. They stay private until you do."));
          parked.forEach((x) => { const b = el("button", { type: "button", class: "secondary" }, "Open"); b.addEventListener("click", () => open(x.encounter_id));
            drafts.append(el("section", { class: "card booking" }, el("strong", {}, x.patient), el("span", { class: "muted" }, "Last edited " + when(x.updated_at)), el("div", { class: "row" }, b))); });
        }
        clear(err); upd.textContent = "Updated " + new Date().toLocaleTimeString();
      } catch (e) { failed(e); }
    }
    $("refresh").addEventListener("click", load);
    const start = () => { load(); clearInterval(timer); timer = setInterval(() => { if (!document.hidden && !panel.querySelector("#note-card, form")) load(); }, 15000); };
    return { start };
  }

  function initPharmacy() {
    const err = $("error"), box = $("rx-lines"), upd = $("updated");
    let timer;
    const act = async (path, body) => { clear(err); try { await send(path, body); await load(); } catch (e) { showError(err, e); } };
    function lineCard(l) {
      const old = l.status === "superseded";
      const card = el("section", { class: "card booking" + (old ? " status-cancelled" : ""), "data-rx": l.rx_id },
        el("strong", {}, [l.molecule, l.dose].filter(Boolean).join(" ") || l.said),
        el("span", {}, [l.frequency, l.duration].filter(Boolean).join(", ") || "No directions given"),
        el("span", {}, `For ${l.patient}. Prescribed by ${l.doctor}, ${l.clinic}.`),
        el("span", { class: l.stock && l.stock.flag !== "in_stock" ? "notice" : "muted", "data-stock": l.stock ? l.stock.flag : "" }, stockText(l.stock)));
      if (old) { card.append(el("span", { class: "muted" }, "Replaced by a newer signed note. Do not dispense.")); return card; }
      if (l.stage === "review") {
        // before signing: the doctor is waiting to know whether this can be supplied
        const yes = el("button", { type: "button", class: "give confirm" }, "Confirm: we can supply this");
        const no = el("button", { type: "button", class: "secondary decline" }, "Decline");
        const box = el("div", { class: "row" }, yes, no);
        yes.addEventListener("click", () => act(`/pharmacy/lines/${l.rx_id}/confirm`));
        no.addEventListener("click", () => {
          const t = el("input", { type: "text", "aria-label": "Why you cannot supply it", placeholder: "Why not (the doctor will read this), for example: out of stock until Monday" });
          const ok = el("button", { type: "button" }, "Send decline");
          ok.addEventListener("click", () => { if (t.value.trim()) act(`/pharmacy/lines/${l.rx_id}/decline`, { detail: t.value.trim() }); });
          clear(box).append(t, ok);
        });
        card.append(el("span", { class: "muted" }, "The doctor has not signed yet. Answer so they can; do not dispense."), box);
        return card;
      }
      const give = el("button", { type: "button", class: "give" }, "Dispensed");
      const subst = el("button", { type: "button", class: "secondary subst" }, "Gave a different medicine");
      const none = el("button", { type: "button", class: "secondary none" }, "Not available");
      give.addEventListener("click", () => act(`/pharmacy/lines/${l.rx_id}/dispense`));
      none.addEventListener("click", () => act(`/pharmacy/lines/${l.rx_id}/unavailable`));
      subst.addEventListener("click", () => {
        const t = el("input", { type: "text", "aria-label": "What you gave instead", placeholder: "What you gave instead, with strength" });
        const ok = el("button", { type: "button" }, "Save");
        ok.addEventListener("click", () => { if (t.value.trim()) act(`/pharmacy/lines/${l.rx_id}/substitute`, { detail: t.value.trim() }); });
        clear(area).append(t, ok);
      });
      const area = el("div", { class: "row" }, give, subst, none);
      card.append(area);
      return card;
    }
    async function load() {
      try {
        const q = await api("/pharmacy/queue");
        clear(box);
        if (!q.lines.length) box.append(el("p", { class: "muted", id: "rx-empty" }, "Nothing waiting."));
        [["review", "To confirm or decline (doctor has not signed yet)"], ["dispense", "Ready to dispense (signed)"], ["superseded", "Replaced by a newer note"]].forEach(([stage, title]) => {
          const group = q.lines.filter((l) => l.stage === stage);
          if (!group.length) return;
          box.append(el("h2", { "data-stage": stage }, title));
          group.forEach((l) => box.append(lineCard(l)));
        });
        clear(err); upd.textContent = "Updated " + new Date().toLocaleTimeString();
      } catch (e) { showError(err, e); }
    }
    $("refresh").addEventListener("click", load);
    const start = () => { load(); clearInterval(timer); timer = setInterval(() => { if (!document.hidden) load(); }, 10000); };
    return { start };
  }

  // The patient's own signed notes, shown under their appointments. Drafts never reach this list.
  async function loadVisits() {
    const box = $("visits-list"); if (!box) return;
    try {
      const { visits } = await api("/visits");
      clear(box);
      if (!visits.length) { box.append(el("p", { class: "muted" }, "No notes from your doctor yet.")); return; }
      visits.forEach((v) => {
        const sec = (label, items) => items.length ? [el("strong", {}, label), ...items.map((x) => el("span", {}, x))] : [];
        box.append(el("section", { class: "card booking visit" }, el("strong", {}, `${when(v.signed_at)} - ${v.doctor}`), el("span", { class: "muted" }, v.specialty),
          ...sec("What you told the doctor", v.note.S), ...sec("What the doctor found", v.note.O), ...sec("The doctor's assessment", v.note.A), ...sec("The plan", v.note.P),
          ...sec("Tests ordered", v.tests_ordered),
          ...(v.medicines.length ? [el("strong", {}, "Medicines"), ...v.medicines.map((m) => el("span", { class: "rx" }, `${medText(m)} - ${m.status}`))] : [])));
      });
    } catch (e) { clear(box).append(el("p", { class: "muted" }, "Your visit notes could not be loaded.")); }
  }

  // ---- Front desk (PRD E2-3): escalations and bookings, with cancel / move / resolve ----
  function initDesk() {
    const tix = $("tickets"), bks = $("bookings"), err = $("error"), upd = $("updated");
    const act = (path, body) => api(path, { method: "POST", body: JSON.stringify(body || {}), headers: { "Idempotency-Key": crypto.randomUUID() } });
    const call = (phone) => (phone ? el("a", { href: "tel:" + phone }, phone) : el("span", { class: "muted" }, "No phone number on file"));
    // ---- patient details: only what the patient entered, fetched on demand and logged server-side ----
    const dlg = $("patient-dialog"), dlgBody = $("pd-body"), dlgTitle = $("pd-title");
    let opener = null;
    dlg.addEventListener("close", () => opener && opener.focus());
    const day = (iso) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
    const missing = (text) => el("span", { class: "muted" }, text);
    const field = (label, ...kids) => [el("dt", {}, label), el("dd", {}, ...kids.flat())];
    async function openPatient(p, from) {
      opener = from; dlgTitle.textContent = p.name;
      clear(dlgBody).append(el("p", { class: "muted", role: "status" }, "Loading..."));
      dlg.showModal();
      try {
        const d = await api(`/desk/patients/${p.patient_id}`);
        const copy = el("button", { type: "button", class: "secondary" }, "Copy address");
        copy.addEventListener("click", () => navigator.clipboard.writeText(d.address)
          .then(() => { copy.textContent = "Copied"; }).catch(() => { copy.textContent = "Could not copy"; }));
        clear(dlgBody).append(
          el("dl", { class: "details" },
            ...field("Mobile number", call(d.phone)),
            ...field("Address", d.address ? d.address : missing("Not provided: ask the caller where they are")),
            ...(d.address ? [el("dt", {}), el("dd", { class: "row" }, copy)] : []),
            ...field("Date of birth", d.dob ? `${day(d.dob)} (age ${d.age})` : missing("Not provided")),
            ...field("Emergency contact", d.emergency_contact ? [d.emergency_contact.name, " - ", call(d.emergency_contact.phone)] : missing("Not provided"))),
          el("p", { class: "hint" }, "Only what the patient entered. Nothing from their reports or from what they told the assistant is shown here. Opening this is logged."));
      } catch (e) { clear(dlgBody); showError(dlgBody, e); }
    }
    const person = (p, suffix = "") => {
      const name = el("button", { type: "button", class: "patient-link", "aria-haspopup": "dialog" }, p.name);
      name.addEventListener("click", () => openPatient(p, name));
      return el("p", {}, name, " - ", call(p.phone), suffix);
    };
    // the whole card opens the details too, except where a button or link inside it was the target
    const clickable = (card, p) => {
      card.classList.add("clickable");
      card.addEventListener("click", (ev) => { if (!ev.target.closest("a, button")) openPatient(p, card.querySelector(".patient-link")); });
      return card;
    };
    const KIND = { emergency: "Emergency: call this patient now", front_desk: "The assistant could not choose a doctor" };
    const REASON_TITLE = { patient_requested: "The patient asked to talk to the front desk", no_doctors: "No doctor was free for what the patient described" };
    const ticketTitle = (t) => REASON_TITLE[t.reason] || KIND[t.kind] || t.kind;

    // ---- book on the patient's behalf: choose a specialty, then a doctor and a time ----
    const bkDlg = $("book-dialog"), bkBody = $("bk-body"), bkTitle = $("bk-title");
    let bkOpener = null, specialties = null;
    bkDlg.addEventListener("close", () => bkOpener && bkOpener.focus());
    const nice = (name) => name.replace(/_/g, " ");
    async function openBooking(t, from) {
      bkOpener = from; bkTitle.textContent = "Book an appointment for " + t.patient.name;
      clear(bkBody).append(el("p", { class: "muted", role: "status" }, "Loading..."));
      bkDlg.showModal();
      try {
        if (!specialties) specialties = (await api("/desk/specialties")).specialties;
      } catch (e) { clear(bkBody); showError(bkBody, e); return; }
      const results = el("div", { id: "bk-results", "aria-live": "polite" });
      const select = el("select", { id: "bk-spec" }, el("option", { value: "" }, "Choose a specialty"),
        ...specialties.map((n) => el("option", { value: n }, nice(n))));
      clear(bkBody).append(
        el("p", { class: "hint" }, "Contact: ", call(t.patient.phone), ". Agree a time with the patient, then book it here."),
        el("label", { for: "bk-spec" }, "Specialty"), select, results);
      select.addEventListener("change", () => select.value ? showDoctors(t, select.value, results) : clear(results));
    }
    async function showDoctors(t, specialty, results) {
      clear(results).append(el("p", { class: "muted", role: "status" }, "Looking for free times..."));
      try {
        const { doctors } = await api(`/desk/tickets/${t.ticket_id}/availability?specialty=${encodeURIComponent(specialty)}`);
        clear(results);
        if (!doctors.length) return results.append(el("p", { class: "muted" }, "No free times for this specialty."));
        doctors.forEach((d) => {
          const slots = el("div", { class: "row" });
          d.slots.forEach((sl) => {
            const b = el("button", { type: "button", class: "secondary" }, when(sl.starts_at));
            b.addEventListener("click", () => confirmBooking(t, specialty, d, sl, results));
            slots.append(b);
          });
          results.append(el("section", { class: "doctor" }, el("strong", {}, d.name),
            el("span", { class: "muted" }, d.clinic + (d.languages.length ? " - speaks " + d.languages.join(", ") : "")), slots));
        });
      } catch (e) { clear(results); showError(results, e); }
    }
    function confirmBooking(t, specialty, d, sl, results) {
      const key = crypto.randomUUID(); // one key per confirm screen: a double click cannot book twice
      const yes = el("button", { type: "button" }, "Yes, book it"), back = el("button", { type: "button", class: "secondary" }, "Back");
      back.addEventListener("click", () => showDoctors(t, specialty, results));
      yes.addEventListener("click", async () => {
        yes.disabled = true;
        try {
          await api(`/desk/tickets/${t.ticket_id}/book`, { method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify({ slot_id: sl.slot_id }) });
          bkDlg.close(); await load();
        } catch (e) {
          // e.g. someone else just took the time: show why, and offer the refreshed list so they can pick again
          const why = el("div"); showError(why, e);
          await showDoctors(t, specialty, results);
          results.prepend(why);
        }
      });
      clear(results).append(el("section", { class: "card" }, el("p", {}, "Book ", el("strong", {}, d.name), ` at ${when(sl.starts_at)} for ${t.patient.name}?`),
        el("div", { class: "row" }, yes, back)));
    }
    let timer = null;
    async function change(fn) {
      clear(err);
      try { await fn(); await load(); } catch (e) { showError(err, e); }
    }
    function ticketCard(t) {
      const done = el("button", { type: "button", class: "secondary" }, "Mark handled");
      done.addEventListener("click", () => change(() => act(`/desk/tickets/${t.ticket_id}/resolve`)));
      const book = t.kind === "front_desk" ? el("button", { type: "button" }, "Book an appointment") : null; // emergencies need a call, not a booking
      if (book) book.addEventListener("click", () => openBooking(t, book));
      return clickable(el("section", { class: "card ticket ticket-" + t.kind },
        el("strong", {}, ticketTitle(t)), person(t.patient),
        t.kind === "emergency" ? (t.emergency_contact
          ? el("p", {}, "Emergency contact: ", t.emergency_contact.name, " - ", call(t.emergency_contact.phone))
          : el("p", { class: "muted" }, "No emergency contact on file")) : null,
        el("p", { class: "muted" }, `Reason: ${t.reason} - raised ${when(t.created_at)}`), el("div", { class: "row" }, ...(book ? [book] : []), done)), t.patient);
    }
    function bookingCard(b) {
      const card = clickable(el("section", { class: "card booking status-" + b.status },
        el("strong", {}, `${when(b.starts_at)} - ${b.doctor} (${b.specialty})`), el("span", {}, b.clinic),
        person(b.patient, " - " + b.status)), b.patient);
      if (b.status !== "booked") return card;
      const area = el("div", { class: "row" });
      const cancel = el("button", { type: "button", class: "secondary" }, "Cancel booking");
      const move = el("button", { type: "button", class: "secondary" }, "Move to another time");
      cancel.addEventListener("click", () => {
        const yes = el("button", { type: "button" }, "Yes, cancel it"), no = el("button", { type: "button", class: "secondary" }, "Keep it");
        yes.addEventListener("click", () => change(() => act(`/desk/appointments/${b.appt_id}/cancel`)));
        no.addEventListener("click", () => clear(area).append(cancel, move));
        clear(area).append(el("span", {}, "Cancel this booking? "), yes, no);
      });
      move.addEventListener("click", async () => {
        clear(err);
        try {
          const { slots } = await api(`/desk/appointments/${b.appt_id}/alternatives`);
          clear(area);
          if (!slots.length) area.append(el("span", { class: "muted" }, "No other free times for this specialty."));
          slots.forEach((s) => {
            const pick = el("button", { type: "button", class: "secondary" }, `${s.doctor}, ${when(s.starts_at)}`);
            pick.addEventListener("click", () => change(() => act(`/desk/appointments/${b.appt_id}/reassign`, { slot_id: s.slot_id })));
            area.append(pick);
          });
        } catch (e) { showError(err, e); }
      });
      area.append(cancel, move);
      card.append(area);
      return card;
    }
    function render(q) {
      clear(tix).append(el("h2", {}, `Needs a person (${q.tickets.length})`));
      if (!q.tickets.length) tix.append(el("p", { class: "muted" }, "Nothing waiting."));
      q.tickets.forEach((t) => tix.append(ticketCard(t)));
      clear(bks).append(el("h2", {}, `Bookings (${q.bookings.length})`));
      if (!q.bookings.length) bks.append(el("p", { class: "muted" }, "No bookings yet."));
      q.bookings.forEach((b) => bks.append(bookingCard(b)));
    }
    async function load() {
      try { render(await api("/desk/queue")); clear(err); upd.textContent = "Updated " + new Date().toLocaleTimeString(); }
      catch (e) { showError(err, e); }
    }
    $("refresh").addEventListener("click", load);
    // live queue: poll while the tab is visible
    const start = () => { load(); clearInterval(timer); timer = setInterval(() => { if (!document.hidden) load(); }, 10000); };
    return { start };
  }

  document.addEventListener("DOMContentLoaded", () => {
    chrome();
    const page = document.body.dataset.page;
    if (page === "find") { initLogin(); initFindDoctor(); }
    if (page === "records") { initLogin(); initRecords(); }
    if (page === "appointments") initLogin(() => { initAppointments().start(); loadVisits(); });
    if (page === "doctor") initLogin(initDoctor().start);
    if (page === "pharmacy") initLogin(initPharmacy().start);
    if (page === "profile") initLogin(initProfile().start);
    if (page === "desk") initLogin(initDesk().start);
  });
  return { api, mock };
})();
