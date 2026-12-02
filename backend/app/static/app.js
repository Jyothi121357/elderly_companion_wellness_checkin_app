/* Elder Companion web app: login, elder screen, family dashboard.
   Plain JavaScript, talks to the FastAPI backend on the same server. */
"use strict";

const $app = document.getElementById("app");
const MOODS = { good: ["😊", "Good"], okay: ["😐", "Okay"], low: ["😟", "Not great"] };
const ALERT_TITLES = { missed_checkin: "Missed check-in", sos: "SOS pressed", fall: "Possible fall", wellbeing: "Wellbeing" };
const RULE_TITLES = { low_mood: "Low mood for 3 days", missed_medicine: "Missed medicines", poor_sleep: "Poor sleep this week", repeated_pain: "Pain 3 days in a row", low_stock: "Medicine running low", out_of_stock: "Medicine finished" };
const DOSE_LABELS = { taken: "Taken", missed: "Missed", due: "Due now", upcoming: "Later today" }; const CHANNEL_NAMES = { whatsapp: "WhatsApp", sms: "SMS", voice: "Voice call", push: "App reminder", email: "Email" };

// ---------- Small helpers ----------
const store = {
  get(k) { try { return JSON.parse(localStorage.getItem("ec_" + k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem("ec_" + k, JSON.stringify(v)); } catch { /* storage unavailable */ } },
  clear() { try { Object.keys(localStorage).filter(k => k.startsWith("ec_")).forEach(k => localStorage.removeItem(k)); } catch { /* ignore */ } },
};

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

let toastTimer;
function toast(msg, isError = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "show" + (isError ? " error" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = ""), 3500);
}

async function api(path, { method = "GET", body } = {}) {
  const headers = { "Content-Type": "application/json" };
  const token = store.get("token");
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (res.status === 401 && token) { logout(); throw new Error("Your session ended. Please log in again."); }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    let msg = data.detail;
    if (Array.isArray(msg)) msg = msg.map(d => d.msg.replace(/^Value error, /, "")).join(". ");
    throw new Error(msg || "Something went wrong (" + res.status + ")");
  }
  return data;
}

const val = id => document.getElementById(id).value;
const asDate = iso => new Date(iso.endsWith("Z") ? iso : iso + "Z");     // API times are UTC
const timeOf = iso => asDate(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }).replace(/\s/g, " ");
const dayOf = iso => asDate(iso).toLocaleDateString([], { day: "numeric", month: "short" });
function fmtDeadline(t) {                                                 // "10:00:00" -> "10:00 AM"
  const [h, m] = t.split(":").map(Number);
  return new Date(2000, 0, 1, h, m).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}
function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
function getLocation() {
  return new Promise(resolve => {
    if (!navigator.geolocation) return resolve({});
    navigator.geolocation.getCurrentPosition(
      p => resolve({ latitude: p.coords.latitude, longitude: p.coords.longitude }),
      () => resolve({}),
      { timeout: 5000, maximumAge: 60000 }
    );
  });
}

function logout() {
  store.clear();
  stopTimers();
  location.hash = "#/login";
}

// ---------- Router ----------
let timers = [];
function stopTimers() { timers.forEach(clearInterval); timers = []; }

function route() {
  stopTimers();
  const user = store.get("user");
  const page = location.hash.replace("#/", "") || "";
  if (!user || page === "login") return renderLogin();
  if (user.role === "elder") return renderElder();
  if (page === "medicines") return renderMedicinesPage();
  return renderFamily();
}
window.addEventListener("hashchange", route);

// ---------- Login ----------
const LOGIN_ART = `
  <svg class="login-art" viewBox="0 0 240 150" role="img" aria-label="A home with a heart, under the morning sun">
    <circle cx="178" cy="46" r="22" fill="#F4C76B"/>
    <g stroke="#F4C76B" stroke-width="4" stroke-linecap="round">
      <line x1="178" y1="10" x2="178" y2="16"/><line x1="214" y1="46" x2="208" y2="46"/>
      <line x1="203" y1="21" x2="199" y2="25"/><line x1="153" y1="21" x2="157" y2="25"/>
      <line x1="203" y1="71" x2="199" y2="67"/>
    </g>
    <path d="M10 138 Q120 112 230 138" fill="none" stroke="#B7D3EE" stroke-width="5" stroke-linecap="round"/>
    <path d="M58 136 V88 L102 56 L146 88 V136 Z" fill="#FFFFFF" stroke="#1F6FB5" stroke-width="5" stroke-linejoin="round"/>
    <path d="M102 120 c-14 -10 -22 -17 -22 -26 a10 10 0 0 1 22 -3 a10 10 0 0 1 22 3 c0 9 -8 16 -22 26 z" fill="#1F6FB5"/>
  </svg>`;

function prettyTarget(t) {
  return t.startsWith("+91") ? `+91 ${t.slice(3, 8)} ${t.slice(8)}` : t;
}

function renderLogin() {
  if (store.get("user") && location.hash !== "#/login") { location.hash = ""; return; }
  $app.innerHTML = `
    <div class="login">
      <div class="login-story">
        <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
        <div>
          ${LOGIN_ART}
          <h1>One tap a day tells your family you're okay.</h1>
          <p>If the tap doesn't come, the people who love you hear about it, in time.</p>
          <ol class="login-ladder">
            <li><b>10:00</b><span>Check-in time passes with no tap</span></li>
            <li><b>10:00</b><span>Amma gets a gentle reminder</span></li>
            <li><b>10:30</b><span>First family contact is alerted</span></li>
            <li><b>11:00</b><span>Next contact is alerted, until someone responds</span></li>
          </ol>
        </div>
        <p class="muted">Works on any phone, including a press-1 call.</p>
      </div>
      <div class="login-form">
        <h2>Namaste <span aria-hidden="true">🙏</span></h2>
        <p class="muted">Log in to stay connected with your family.</p>

        <form id="startForm" novalidate>
          <div class="tabs" role="tablist" aria-label="How do you want to log in?">
            <button type="button" role="tab" class="tab" data-mode="phone" aria-selected="true">Mobile number</button>
            <button type="button" role="tab" class="tab" data-mode="email" aria-selected="false">Email</button>
          </div>
          <div class="field" id="phoneField">
            <label for="phone">Your mobile number</label>
            <div class="phone-input">
              <span class="prefix">+91</span>
              <input id="phone" inputmode="numeric" autocomplete="tel-national" maxlength="10" placeholder="98765 43210">
            </div>
          </div>
          <div class="field hidden" id="emailField">
            <label for="email">Your email</label>
            <input id="email" type="email" autocomplete="email" placeholder="name@example.com">
          </div>
          <p class="field-error hidden" id="startError" role="alert"></p>
          <button class="btn big" type="submit">Send code</button>
        </form>

        <form id="codeForm" class="hidden" novalidate>
          <p class="sent-to">We sent a 6-digit code to <b id="sentTo"></b>.
            <button class="link" type="button" id="changeTarget">Change</button></p>
          <div id="devNote" class="dev-note hidden"></div>
          <div class="field">
            <label for="code">Enter the code</label>
            <input id="code" class="code-input" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="••••••">
          </div>
          <div class="field">
            <label for="name">Your name <span class="muted">(first time only)</span></label>
            <input id="name" autocomplete="name" placeholder="Your name">
          </div>
          <p class="field-error hidden" id="codeError" role="alert"></p>
          <button class="btn big" type="submit">Log in</button>
          <p class="resend">Didn't get it? <button class="link" type="button" id="resend">Send it again</button></p>
        </form>

        <div class="demo-numbers muted hidden" id="demoNumbers">
          Demo numbers:
          <button class="link" data-demo="9876500001">Priya (family)</button>
          <button class="link" data-demo="9876500002">Amma (elder)</button>
        </div>
      </div>
    </div>`;

  const startForm = document.getElementById("startForm");
  const codeForm = document.getElementById("codeForm");
  const phoneInput = document.getElementById("phone");
  const emailInput = document.getElementById("email");
  const codeInput = document.getElementById("code");
  let mode = "phone";
  let target = {};

  const showError = (id, msg) => {
    const el = document.getElementById(id);
    el.textContent = msg || "";
    el.classList.toggle("hidden", !msg);
  };

  function setMode(m) {
    mode = m;
    document.querySelectorAll(".tab").forEach(t => t.setAttribute("aria-selected", t.dataset.mode === m));
    document.getElementById("phoneField").classList.toggle("hidden", m !== "phone");
    document.getElementById("emailField").classList.toggle("hidden", m !== "email");
    showError("startError");
    (m === "phone" ? phoneInput : emailInput).focus();
  }
  document.querySelectorAll(".tab").forEach(t => t.addEventListener("click", () => setMode(t.dataset.mode)));

  // Only digits, at most 10
  phoneInput.addEventListener("input", () => { phoneInput.value = phoneInput.value.replace(/\D/g, "").slice(0, 10); });
  codeInput.addEventListener("input", () => { codeInput.value = codeInput.value.replace(/\D/g, "").slice(0, 6); });

  async function sendCode() {
    const res = await api("/auth/request-otp", { method: "POST", body: target });
    document.getElementById("sentTo").textContent = prettyTarget(res.sent_to);
    const note = document.getElementById("devNote");
    if (res.dev_otp) {
      const failed = res.email_sent === false
        ? `We couldn't email the code (${res.email_error || "see the server terminal"}). ` : "";
      note.textContent = `${failed}Demo mode: your code is ${res.dev_otp}, and we've filled it in.`;
      note.classList.remove("hidden");
      codeInput.value = res.dev_otp;
    } else {
      note.classList.add("hidden");
      codeInput.value = "";
    }
  }

  startForm.addEventListener("submit", async e => {
    e.preventDefault();
    showError("startError");
    if (mode === "phone") {
      if (!/^[6-9]\d{9}$/.test(phoneInput.value)) return showError("startError", "Please enter your 10-digit mobile number.");
      target = { phone: phoneInput.value };
    } else {
      const email = emailInput.value.trim();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) return showError("startError", "Please enter a valid email address, like name@example.com.");
      target = { email };
    }
    const btn = startForm.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      await sendCode();
      startForm.classList.add("hidden");
      codeForm.classList.remove("hidden");
      codeInput.focus();
    } catch (err) { showError("startError", err.message); }
    btn.disabled = false;
  });

  codeForm.addEventListener("submit", async e => {
    e.preventDefault();
    showError("codeError");
    if (!/^\d{6}$/.test(codeInput.value)) return showError("codeError", "The code has 6 digits.");
    const btn = codeForm.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const name = document.getElementById("name").value.trim() || null;
      const res = await api("/auth/verify-otp", { method: "POST", body: { ...target, code: codeInput.value, name } });
      store.set("token", res.access_token);
      store.set("user", res.user);
      store.set("elderId", res.elder_id);
      location.hash = res.user.role === "elder" ? "#/elder" : "#/family";
      route();
    } catch (err) { showError("codeError", err.message); btn.disabled = false; }
  });

  document.getElementById("resend").addEventListener("click", async () => {
    try { await sendCode(); toast("We sent a new code."); } catch (err) { showError("codeError", err.message); }
  });
  document.getElementById("changeTarget").addEventListener("click", () => {
    codeForm.classList.add("hidden");
    startForm.classList.remove("hidden");
    showError("codeError");
  });
  document.querySelectorAll("[data-demo]").forEach(b => b.addEventListener("click", () => {
    setMode("phone");
    phoneInput.value = b.dataset.demo;
    startForm.requestSubmit();
  }));
  // Demo number shortcuts only make sense in demo mode
  api("/health").then(h => {
    if (h.demo_mode) document.getElementById("demoNumbers")?.classList.remove("hidden");
  }).catch(() => {});
}

// ---------- Elder screen ----------
async function renderElder() {
  const elderId = store.get("elderId");
  if (!elderId) return logout();
  let elder, status;
  try {
    [elder, status] = await Promise.all([api(`/elders/${elderId}`), api(`/elders/${elderId}/status`)]);
  } catch (err) { toast(err.message, true); return; }

  const draft = { mood: null, slept_well: null, pain: null };
  $app.innerHTML = `
    <div class="elder">
      <div class="elder-top">
        <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
        <button class="link" id="logout">Log out</button>
      </div>
      <div class="elder-greet">
        <h1>${greeting()}, ${esc(elder.name)}</h1>
        <p id="elderSub"></p>
      </div>
      <button class="okay" id="okay"></button>
      <div class="mood hidden" id="mood">
        <h2>How are you feeling?</h2>
        <div class="mood-faces">
          ${Object.entries(MOODS).map(([k, [e, l]]) => `<button class="face" data-mood="${k}" aria-pressed="false"><span>${e}</span>${l}</button>`).join("")}
        </div>
        <div class="yesno"><p>Did you sleep well?</p><div>
          <button class="pill" data-q="slept_well" data-v="true" aria-pressed="false">Yes</button>
          <button class="pill" data-q="slept_well" data-v="false" aria-pressed="false">No</button></div></div>
        <div class="yesno"><p>Any pain today?</p><div>
          <button class="pill" data-q="pain" data-v="true" aria-pressed="false">Yes</button>
          <button class="pill" data-q="pain" data-v="false" aria-pressed="false">No</button></div></div>
        <button class="btn" id="send">Tell my family I'm okay</button>
      </div>
      <button class="sos" id="sos" aria-label="Hold for 3 seconds to send SOS">
        <span class="fill"></span><span class="label">Hold for SOS</span>
      </button>
      <div class="meds" id="meds"></div>
      <div class="elder-foot"><button class="link" id="fallTest">Test the fall alert</button></div>
    </div>`;

  const okay = document.getElementById("okay");
  const sub = document.getElementById("elderSub");
  const moodBox = document.getElementById("mood");

  function showDone(checkin) {
    okay.className = "okay done";
    okay.disabled = true;
    okay.innerHTML = `<span class="tick">✓</span>Done<small>at ${timeOf(checkin.created_at)}</small>`;
    sub.textContent = "Your family can see you checked in today.";
    moodBox.classList.add("hidden");
  }
  if (status.checked_in_today && status.last_checkin) {
    showDone(status.last_checkin);
  } else {
    okay.innerHTML = `I'm okay<small>Tap to check in</small>`;
    sub.textContent = `Please check in before ${fmtDeadline(elder.checkin_deadline)}.`;
  }

  okay.addEventListener("click", () => {
    okay.classList.add("hidden");
    moodBox.classList.remove("hidden");
    moodBox.querySelector(".face").focus();
  });
  moodBox.querySelectorAll(".face").forEach(b => b.addEventListener("click", () => {
    draft.mood = b.dataset.mood;
    moodBox.querySelectorAll(".face").forEach(x => x.setAttribute("aria-pressed", x === b));
  }));
  moodBox.querySelectorAll(".pill").forEach(b => b.addEventListener("click", () => {
    draft[b.dataset.q] = b.dataset.v === "true";
    moodBox.querySelectorAll(`.pill[data-q=${b.dataset.q}]`).forEach(x => x.setAttribute("aria-pressed", x === b));
  }));
  document.getElementById("send").addEventListener("click", async e => {
    e.target.disabled = true;
    try {
      const checkin = await api(`/elders/${elderId}/checkins`, { method: "POST", body: { method: "app", ...draft } });
      okay.classList.remove("hidden");
      showDone(checkin);
      toast("Checked in. Your family can see it.");
    } catch (err) { toast(err.message, true); e.target.disabled = false; }
  });

  // SOS: press and hold for 3 seconds
  const sos = document.getElementById("sos");
  let holdTimer = null;
  const startHold = () => {
    if (holdTimer) return;
    sos.classList.add("holding");
    sos.querySelector(".label").textContent = "Keep holding...";
    holdTimer = setTimeout(fireSos, 3000);
  };
  const endHold = () => {
    clearTimeout(holdTimer);
    holdTimer = null;
    sos.classList.remove("holding");
    sos.querySelector(".label").textContent = "Hold for SOS";
  };
  async function fireSos() {
    holdTimer = null;
    sos.querySelector(".label").textContent = "Sending SOS...";
    try {
      await api(`/elders/${elderId}/sos`, { method: "POST", body: await getLocation() });
      toast("SOS sent. Your family has been alerted.");
    } catch (err) { toast(err.message, true); }
    setTimeout(endHold, 1500);
  }
  sos.addEventListener("pointerdown", startHold);
  ["pointerup", "pointerleave", "pointercancel"].forEach(ev => sos.addEventListener(ev, () => { if (holdTimer) endHold(); }));
  sos.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startHold(); } });
  sos.addEventListener("keyup", e => { if ((e.key === " " || e.key === "Enter") && holdTimer) endHold(); });
  sos.addEventListener("contextmenu", e => e.preventDefault());

  document.getElementById("fallTest").addEventListener("click", () => startFallCountdown(elderId));
  renderElderMeds(elderId);
  document.getElementById("logout").addEventListener("click", logout);
  watchForFalls(elderId);
}

// Fall: "Are you okay?" with a 30-second countdown, then alert the family
let fallOpen = false;
function startFallCountdown(elderId) {
  if (fallOpen) return;
  fallOpen = true;
  let left = 30;
  const ov = document.createElement("div");
  ov.className = "overlay";
  ov.setAttribute("role", "alertdialog");
  ov.innerHTML = `<h1>Are you okay?</h1><p>It looks like you may have fallen.</p>
    <div class="count" id="count">${left}</div>
    <p>Your family will be alerted when this reaches zero.</p>
    <button class="btn" id="fine">I'm fine</button>`;
  document.body.appendChild(ov);
  ov.querySelector("#fine").focus();
  const close = () => { clearInterval(tick); ov.remove(); fallOpen = false; };
  ov.querySelector("#fine").addEventListener("click", () => { close(); toast("Okay, no alert sent."); });
  const tick = setInterval(async () => {
    left -= 1;
    ov.querySelector("#count").textContent = left;
    if (left <= 0) {
      close();
      try {
        await api(`/elders/${elderId}/fall`, { method: "POST", body: await getLocation() });
        toast("Fall alert sent to your family.");
      } catch (err) { toast(err.message, true); }
    }
  }, 1000);
}

// On phones: a sudden jolt above ~2.5g opens the fall check
function watchForFalls(elderId) {
  if (!("DeviceMotionEvent" in window)) return;
  const onMotion = e => {
    const a = e.accelerationIncludingGravity;
    if (!a || a.x == null) return;
    const g = Math.sqrt(a.x * a.x + a.y * a.y + a.z * a.z) / 9.81;
    if (g > 2.5) startFallCountdown(elderId);
  };
  window.addEventListener("devicemotion", onMotion);
  window.addEventListener("hashchange", () => window.removeEventListener("devicemotion", onMotion), { once: true });
}

// ---------- Family dashboard ----------
// Loads the family's elders and picks the selected one. Returns null if there are none yet.
async function loadElders() {
  let elders;
  try { elders = await api("/elders"); } catch (err) { toast(err.message, true); return null; }
  if (!elders.length) { renderSetup(); return null; }
  let selected = store.get("selectedElder");
  if (!elders.some(e => e.id === selected)) selected = elders[0].id;
  store.set("selectedElder", selected);
  return { elders, selected };
}

// Top bar shared by the family pages. `active` is "family" or "medicines".
function famHeader(elders, selected, active) {
  const user = store.get("user");
  const tab = (page, label) =>
    `<a href="#/${page}" class="nav-tab" ${active === page ? 'aria-current="page"' : ""}>${label}</a>`;
  return `
    <header class="fam-head">
      <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
      <nav class="top-nav" aria-label="Main">${tab("family", "Dashboard")}${tab("medicines", "💊 Medicines")}</nav>
      <div class="head-right">
        ${elders.length > 1 ? `<select id="pick" aria-label="Choose elder">${elders.map(e => `<option value="${e.id}" ${e.id === selected ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select>` : ""}
        <button class="btn ghost small" id="addElder">Add another elder</button>
        <span class="muted">${esc(user.name || user.phone || user.email)}</span>
        <button class="link" id="logout">Log out</button>
      </div>
    </header>`;
}

function wireFamHeader() {
  document.getElementById("logout").addEventListener("click", logout);
  document.getElementById("addElder").addEventListener("click", renderSetup);
  const pick = document.getElementById("pick");
  if (pick) pick.addEventListener("change", () => { store.set("selectedElder", Number(pick.value)); route(); });
}

async function renderMedicinesPage() {
  const data = await loadElders();
  if (!data) return;
  const { elders, selected } = data;
  let elder;
  try { elder = await api(`/elders/${selected}`); } catch (err) { toast(err.message, true); return; }
  $app.innerHTML = `
    ${famHeader(elders, selected, "medicines")}
    <div class="meds-page">
      <h1>${esc(elder.name)}'s medicines</h1>
      <p class="muted">Add every medicine ${esc(elder.name)} takes. Fill in the tablets in hand to get a warning before it runs out.</p>
      <div class="panel" id="medicines"></div>
    </div>`;
  wireFamHeader();
  renderMedicines(elder, true);
}

async function renderFamily() {
  const data = await loadElders();
  if (!data) return;
  const { elders, selected } = data;

  $app.innerHTML = `
    ${famHeader(elders, selected, "family")}
    <div class="fam">
      <div class="fam-main">
        <div id="status"></div>
        <section><h2>Last 7 days</h2><div class="panel"><div class="week" id="week"></div></div></section>
        <section><div class="section-head"><h2>Medicines today</h2><a href="#/medicines" class="link">Manage medicines</a></div>
          <div class="panel" id="doses"></div></section>
        <section><h2>Alerts</h2><div id="alerts"></div></section>
      </div>
      <div class="fam-side">
        <section><h2>Who gets alerted</h2><div class="panel" id="contacts"></div></section>
        <section><h2>Daily check-in time</h2><div class="panel" id="settings"></div></section>
      </div>
    </div>`;

  wireFamHeader();
  await refreshFamily(selected, true);
  timers.push(setInterval(() => refreshFamily(selected, false), 15000));
}

async function refreshFamily(id, full) {
  let elder, status, checkins, alerts, doses;
  try {
    [elder, status, checkins, alerts, doses] = await Promise.all([
      api(`/elders/${id}`), api(`/elders/${id}/status`),
      api(`/elders/${id}/checkins?days=7`), api(`/elders/${id}/alerts?limit=20`),
      api(`/elders/${id}/medicines/today`),
    ]);
  } catch (err) { toast(err.message, true); return; }
  renderStatus(elder, status);
  renderWeek(status, checkins);
  renderAlerts(elder, alerts);
  renderDoses(doses);
  if (full) { renderContacts(elder); renderSettings(elder); }
}

function renderStatus(elder, s) {
  const name = esc(elder.name);
  const open = s.open_alerts.filter(a => a.status === "open");
  const emergency = open.find(a => a.type === "sos" || a.type === "fall");
  let cls = "status", title, detail;
  if (emergency) {
    cls += " alert";
    title = emergency.type === "sos" ? `${name} pressed SOS at ${timeOf(emergency.created_at)}.` : `A possible fall was detected for ${name} at ${timeOf(emergency.created_at)}.`;
    detail = "Call them now. Mark the alert as handled below once you've reached them.";
  } else if (s.checked_in_today && s.last_checkin) {
    const c = s.last_checkin;
    const how = { app: "", voice: " by voice", ivr: " by phone call", missed_call: " with a missed call", caregiver: " (a family member confirmed)" }[c.method];
    title = `${name} checked in at ${timeOf(c.created_at)}${how}.`;
    const bits = [];
    if (c.mood) bits.push(`Feeling ${MOODS[c.mood][1].toLowerCase()} ${MOODS[c.mood][0]}`);
    if (c.slept_well !== null) bits.push(c.slept_well ? "slept well" : "didn't sleep well");
    if (c.pain) bits.push("reported some pain");
    detail = bits.length ? bits.join(", ") + "." : "No other details shared today.";
  } else if (!s.deadline_passed) {
    cls += " waiting";
    title = `Waiting for ${name}'s check-in.`;
    detail = `It's due by ${fmtDeadline(s.checkin_deadline)}. You'll be alerted if it doesn't come.`;
  } else {
    cls += " alert";
    title = `${name} hasn't checked in today.`;
    detail = `The check-in was due at ${fmtDeadline(s.checkin_deadline)}. Contacts are being alerted one by one.`;
  }
  const el = document.getElementById("status");
  el.className = cls;
  el.innerHTML = `<h1>${title}</h1><p>${detail}</p>
    <div class="actions">
      ${s.checked_in_today ? "" : `<button class="btn" id="spoke">I spoke to ${name}, they're okay</button>`}
      <a class="btn ghost" href="tel:${esc(elder.phone)}">📞 Call ${name}</a>
      <a class="btn ghost" href="https://wa.me/${esc(elder.phone.replace("+", ""))}" target="_blank" rel="noopener">💬 WhatsApp</a>
    </div>`;
  const spoke = document.getElementById("spoke");
  if (spoke) spoke.addEventListener("click", async () => {
    spoke.disabled = true;
    try {
      await api(`/elders/${elder.id}/checkins`, { method: "POST", body: { method: "caregiver" } });
      toast("Saved. Check-in alerts for today are stopped.");
      refreshFamily(elder.id, false);
    } catch (err) { toast(err.message, true); spoke.disabled = false; }
  });
}

function renderWeek(s, checkins) {
  const byDay = {};
  checkins.forEach(c => { if (!byDay[c.local_date]) byDay[c.local_date] = c; });   // newest first from API
  const [y, m, d] = s.local_date.split("-").map(Number);
  const cells = [];
  for (let i = 6; i >= 0; i--) {
    const day = new Date(Date.UTC(y, m - 1, d - i));
    const key = day.toISOString().slice(0, 10);
    const c = byDay[key];
    const label = i === 0 ? "Today" : day.toLocaleDateString([], { weekday: "short", timeZone: "UTC" });
    const icon = c ? (c.mood ? MOODS[c.mood][0] : "✓") : "○";
    const desc = c ? `checked in at ${timeOf(c.created_at)}${c.mood ? ", feeling " + MOODS[c.mood][1].toLowerCase() : ""}` : "no check-in";
    cells.push(`<div class="day ${c ? "" : "miss"} ${i === 0 ? "today" : ""}" title="${label}: ${desc}" aria-label="${label}: ${desc}">
      <div class="d">${label}</div><div class="m">${icon}</div><div class="t">${c ? timeOf(c.created_at) : "-"}</div></div>`);
  }
  document.getElementById("week").innerHTML = cells.join("");
}

function renderAlerts(elder, alerts) {
  const box = document.getElementById("alerts");
  const active = alerts.filter(a => a.status !== "resolved");
  const past = alerts.filter(a => a.status === "resolved").slice(0, 5);
  if (!alerts.length) { box.innerHTML = `<div class="panel empty">No alerts yet. When something needs your attention, it shows up here.</div>`; return; }
  const contactName = to => (elder.contacts.find(c => c.phone === to || c.email === to) || {}).name || (to === elder.phone ? elder.name : to);
  box.innerHTML = [...active, ...past].map(a => `
    <article class="alert-item ${a.status}">
      <div class="alert-top">
        <h3>${(a.rule && RULE_TITLES[a.rule]) || ALERT_TITLES[a.type]} <span class="muted" style="font-weight:400;font-size:.95rem">${dayOf(a.created_at)}, ${timeOf(a.created_at)}</span></h3>
        <span class="tag ${a.status}">${{ open: "Needs attention", acknowledged: "Someone is on it", resolved: "Handled" }[a.status]}</span>
      </div>
      ${a.type === "wellbeing" ? `<p>${esc(a.message)}</p>` : ""}
      ${a.resolution_note ? `<p class="muted">${esc(a.resolution_note)}</p>` : ""}
      ${a.events.length ? `<ol class="ladder">${a.events.map(ev => `
        <li><span class="muted">${timeOf(ev.created_at)}</span>
          <span>${CHANNEL_NAMES[ev.channel] || esc(ev.channel)} to ${esc(contactName(ev.recipient))}</span>
          <span class="${ev.success ? "ok" : "fail"}">${ev.success ? "sent" : "failed"}</span></li>`).join("")}</ol>` : ""}
      ${a.status !== "resolved" ? `<div class="alert-actions">
        ${a.status === "open" ? `<button class="btn small" data-ack="${a.id}">I'm handling this</button>` : ""}
        <button class="btn ghost small" data-resolve="${a.id}">Mark as handled</button></div>` : ""}
    </article>`).join("");

  box.querySelectorAll("[data-ack]").forEach(b => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api(`/alerts/${b.dataset.ack}/acknowledge`, { method: "POST" }); toast("Got it. Other contacts won't be alerted."); refreshFamily(elder.id, false); }
    catch (err) { toast(err.message, true); b.disabled = false; }
  }));
  box.querySelectorAll("[data-resolve]").forEach(b => b.addEventListener("click", async () => {
    const note = prompt("What happened? (optional)", "Called them, all fine") ?? null;
    b.disabled = true;
    try { await api(`/alerts/${b.dataset.resolve}/resolve`, { method: "POST", body: { note } }); toast("Marked as handled."); refreshFamily(elder.id, false); }
    catch (err) { toast(err.message, true); b.disabled = false; }
  }));
}

// ---------- Medicines ----------
function doseRow(d, withButton) {
  const canTake = withButton && (d.status === "due" || d.status === "missed");
  return `<li class="dose ${d.status}">
    <span class="dose-time">${fmtDeadline(d.scheduled_time)}</span>
    <span class="dose-what"><b>${esc(d.name)}</b>${d.dose ? ` <span class="muted">${esc(d.dose)}</span>` : ""}${d.instructions ? `<small>${esc(d.instructions)}</small>` : ""}</span>
    ${canTake
      ? `<button class="btn small" data-take="${d.medicine_id}" data-time="${d.scheduled_time}">Taken</button>`
      : `<span class="dose-status">${DOSE_LABELS[d.status]}${d.taken_at ? " at " + timeOf(d.taken_at) : ""}</span>`}
  </li>`;
}

async function renderElderMeds(elderId) {
  const box = document.getElementById("meds");
  if (!box) return;
  let doses;
  try { doses = await api(`/elders/${elderId}/medicines/today`); } catch (err) { toast(err.message, true); return; }
  if (!doses.length) { box.innerHTML = ""; return; }
  let low = [];
  try { low = (await api(`/elders/${elderId}/medicines`)).filter(m => m.low_stock); } catch { /* not essential */ }
  const lowNotes = low.map(m => `<p class="stock-note">${m.stock <= 0
    ? `⛔ <b>${esc(m.name)}</b> has run out. Please ask your family to buy more.`
    : `💊 <b>${esc(m.name)}</b> will run out soon (${m.days_left === 0 ? "less than a day" : `about ${m.days_left} day${m.days_left === 1 ? "" : "s"}`} left).`}</p>`).join("");
  box.innerHTML = `<h2>Today's medicines</h2>${lowNotes}<ul class="dose-list">${doses.map(d => doseRow(d, true)).join("")}</ul>`;
  box.querySelectorAll("[data-take]").forEach(b => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      await api(`/elders/${elderId}/medicines/${b.dataset.take}/take`, { method: "POST", body: { scheduled_time: b.dataset.time } });
      toast("Marked as taken.");
      renderElderMeds(elderId);
    } catch (err) { toast(err.message, true); b.disabled = false; }
  }));
}

function renderDoses(doses) {
  document.getElementById("doses").innerHTML = doses.length
    ? `<ul class="dose-list">${doses.map(d => doseRow(d, false)).join("")}</ul>`
    : `<p class="empty">No medicines added yet. <a href="#/medicines" class="link">Add medicines</a></p>`;
}

const MED_CATEGORIES = { bp: "BP", diabetes: "Diabetes", thyroid: "Thyroid", heart: "Heart", cholesterol: "Cholesterol", other: "Other" };
// Only name suggestions to save typing - any name can be entered. The app never suggests what to take.
const MED_SUGGESTIONS = ["Amlodipine", "Telmisartan", "Losartan", "Metoprolol", "Atenolol", "Ramipril", "Metformin",
  "Glimepiride", "Gliclazide", "Sitagliptin", "Vildagliptin", "Insulin", "Levothyroxine (Thyroxine)", "Atorvastatin",
  "Rosuvastatin", "Aspirin", "Clopidogrel"];

function stockText(m) {
  if (m.days_left === null) return `<span class="muted">Stock not tracked</span>`;
  const tabs = `${m.stock % 1 ? m.stock.toFixed(1) : m.stock} tablets`;
  if (m.stock <= 0) return `<span class="stock out">Finished. Buy more today</span>`;
  const days = m.days_left === 0 ? "less than a day" : `about ${m.days_left} day${m.days_left === 1 ? "" : "s"}`;
  return `<span class="stock ${m.low_stock ? "low" : ""}">${tabs}, ${days} left</span>`;
}

async function renderMedicines(elder, formOpen = false) {
  const box = document.getElementById("medicines");
  let meds;
  try { meds = await api(`/elders/${elder.id}/medicines`); } catch (err) { toast(err.message, true); return; }
  box.innerHTML = `
    ${meds.length ? meds.map(m => `
      <div class="med">
        <div class="med-top">
          <div><b>${esc(m.name)}</b>${m.dose ? ` <span class="muted">${esc(m.dose)}</span>` : ""}
            <span class="tag">${MED_CATEGORIES[m.category] || "Other"}</span>
            <small>${m.times.map(t => fmtDeadline(t)).join(", ")}${m.instructions ? ", " + esc(m.instructions) : ""}</small>
            <small>${stockText(m)}</small></div>
          <button class="link" data-delmed="${m.id}" aria-label="Remove ${esc(m.name)}">Remove</button>
        </div>
        <details class="add stock-add"><summary>+ Add stock (bought more)</summary>
          <form class="row" data-stock="${m.id}">
            <div class="field"><label for="sAmt${m.id}">How many</label><input id="sAmt${m.id}" type="number" min="1" step="1" placeholder="30" required></div>
            <div class="field"><label for="sUnit${m.id}">Of</label>
              <select id="sUnit${m.id}"><option value="tablets">Tablets</option><option value="days">Days' supply</option></select></div>
            <button class="btn small" type="submit">Add</button>
          </form>
        </details>
      </div>`).join("") : `<p class="empty">No medicines yet.</p>`}
    <details class="add" ${formOpen ? "open" : ""}><summary>Add a medicine</summary>
      <form id="addMed">
        <div class="field"><label for="mName">Medicine name</label>
          <input id="mName" list="medNames" placeholder="Type any name" autocomplete="off" required>
          <datalist id="medNames">${MED_SUGGESTIONS.map(n => `<option value="${n}">`).join("")}</datalist></div>
        <div class="row">
          <div class="field"><label for="mCat">Type</label>
            <select id="mCat">${Object.entries(MED_CATEGORIES).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
          <div class="field"><label for="mDose">Strength</label><input id="mDose" placeholder="500 mg"></div>
        </div>
        <div class="row">
          <div class="field"><label for="mTimes">Times</label><input id="mTimes" placeholder="08:00, 20:00" required></div>
          <div class="field"><label for="mPer">Tablets each time</label>
            <select id="mPer"><option value="1">1</option><option value="0.5">½</option><option value="1.5">1½</option><option value="2">2</option></select></div>
        </div>
        <div class="row">
          <div class="field"><label for="mStock">Tablets in hand</label><input id="mStock" type="number" min="0" step="1" placeholder="30"></div>
          <div class="field"><label for="mNote">Instructions</label><input id="mNote" placeholder="After food"></div>
        </div>
        <p class="muted" style="font-size:.9rem;margin:-.3rem 0 1rem">Fill in "Tablets in hand" to get a warning before it runs out.</p>
        <button class="btn small" type="submit">Add medicine</button>
      </form>
    </details>`;
  box.querySelectorAll("[data-delmed]").forEach(b => b.addEventListener("click", async () => {
    if (!confirm("Remove this medicine? Reminders for it will stop.")) return;
    try { await api(`/elders/${elder.id}/medicines/${b.dataset.delmed}`, { method: "DELETE" }); toast("Medicine removed."); renderMedicines(elder, formOpen); }
    catch (err) { toast(err.message, true); }
  }));
  box.querySelectorAll("[data-stock]").forEach(f => f.addEventListener("submit", async e => {
    e.preventDefault();
    const id = f.dataset.stock, amount = Number(val(`sAmt${id}`)), unit = val(`sUnit${id}`);
    try {
      const m = await api(`/elders/${elder.id}/medicines/${id}/stock`, { method: "POST", body: { [unit]: amount } });
      toast(`Added. ${m.name}: about ${m.days_left} days left.`);
      renderMedicines(elder, formOpen);
    } catch (err) { toast(err.message, true); }
  }));
  document.getElementById("addMed").addEventListener("submit", async e => {
    e.preventDefault();
    const times = val("mTimes").split(/[,\s]+/).filter(Boolean).map(t => t.padStart(5, "0"));
    const stock = val("mStock").trim();
    try {
      await api(`/elders/${elder.id}/medicines`, {
        method: "POST", body: {
          name: val("mName").trim(), dose: val("mDose").trim() || null, times, instructions: val("mNote").trim() || null,
          category: val("mCat"), tablets_per_dose: Number(val("mPer")), stock: stock === "" ? null : Number(stock),
        }
      });
      toast("Medicine added.");
      renderMedicines(elder, formOpen);
    } catch (err) { toast(err.message, true); }
  });
}

function renderContacts(elder) {
  const box = document.getElementById("contacts");
  box.innerHTML = `
    ${elder.contacts.length ? elder.contacts.map(c => `
      <div class="contact">
        <div class="who"><span class="prio" title="Alerted ${c.priority === 1 ? "first" : "in order " + c.priority}">${c.priority}</span>
          <div><b>${esc(c.name)}</b><small>${esc(c.phone)}${c.relation ? ", " + esc(c.relation) : ""}</small><small>${c.email ? esc(c.email) : "No email: add one to get alerts"}</small></div></div>
        <button class="link" data-del="${c.id}" aria-label="Remove ${esc(c.name)}">Remove</button>
      </div>`).join("") : `<p class="empty">No one will be alerted yet. Add at least one contact.</p>`}
    <p class="muted" style="font-size:.9rem;margin-top:.6rem">Number 1 is alerted first, 30 minutes after a missed check-in. SOS and falls alert everyone at once.</p>
    <details class="add"><summary>Add a contact</summary>
      <form id="addContact">
        <div class="field"><label for="cName">Name</label><input id="cName" required></div>
        <div class="field"><label for="cPhone">Phone</label><input id="cPhone" inputmode="tel" required></div>
        <div class="field"><label for="cEmail">Email for alerts</label><input id="cEmail" type="email" placeholder="name@example.com"></div>
        <div class="row">
          <div class="field"><label for="cRel">Relation</label><input id="cRel" placeholder="Neighbour"></div>
          <div class="field"><label for="cPrio">Order</label><input id="cPrio" type="number" min="1" max="10" value="${elder.contacts.length + 1}"></div>
        </div>
        <button class="btn small" type="submit">Add contact</button>
      </form>
    </details>`;
  box.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => {
    if (!confirm("Remove this contact? They will stop getting alerts.")) return;
    try { await api(`/elders/${elder.id}/contacts/${b.dataset.del}`, { method: "DELETE" }); toast("Contact removed."); refreshFamily(elder.id, true); }
    catch (err) { toast(err.message, true); }
  }));
  document.getElementById("addContact").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      await api(`/elders/${elder.id}/contacts`, {
        method: "POST", body: {
          name: val("cName").trim(), phone: val("cPhone"), email: val("cEmail").trim() || null, relation: val("cRel").trim() || null, priority: Number(val("cPrio")) || 1
        }
      });
      toast("Contact added.");
      refreshFamily(elder.id, true);
    } catch (err) { toast(err.message, true); }
  });
}

function renderSettings(elder) {
  const box = document.getElementById("settings");
  box.innerHTML = `
    <form id="settingsForm">
      <div class="field">
        <label for="deadline">${esc(elder.name)} should check in by</label>
        <input id="deadline" type="time" value="${elder.checkin_deadline.slice(0, 5)}" required>
      </div>
      <button class="btn small" type="submit">Save time</button>
    </form>
    <p class="muted" style="font-size:.9rem;margin-top:.8rem">${elder.has_app ? `${esc(elder.name)} uses the app.` : `${esc(elder.name)} hasn't logged in yet. They can log in with ${esc(elder.phone)}, or check in with a press-1 call.`}</p>`;
  document.getElementById("settingsForm").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      await api(`/elders/${elder.id}`, { method: "PATCH", body: { checkin_deadline: val("deadline") } });
      toast(`Saved. Check-in time is now ${fmtDeadline(val("deadline"))}.`);
      refreshFamily(elder.id, true);
    } catch (err) { toast(err.message, true); }
  });
}

function renderSetup() {
  stopTimers();
  const user = store.get("user");
  $app.innerHTML = `
    <div class="setup">
      <div class="brand" style="margin-bottom:2rem"><span class="brand-dot"></span>Elder Companion</div>
      <h1>Add the person you look after</h1>
      <p class="muted">They'll check in once a day. If they don't, you'll be alerted.</p>
      <form id="setupForm" class="panel">
        <div class="row">
          <div class="field"><label for="eName">Their name</label><input id="eName" placeholder="Amma" required></div>
          <div class="field"><label for="eRel">You are their</label><input id="eRel" placeholder="Daughter"></div>
        </div>
        <div class="row">
          <div class="field"><label for="ePhone">Their phone number</label><input id="ePhone" inputmode="tel" placeholder="98765 00002" required></div>
          <div class="field"><label for="eTime">Check in by</label><input id="eTime" type="time" value="10:00" required></div>
        </div>
        <div class="field"><label for="eLang">Language</label>
          <select id="eLang"><option value="en">English</option><option value="kn">Kannada</option><option value="hi">Hindi</option></select></div>
        ${user.phone ? "" : `<div class="field"><label for="myPhone">Your mobile number</label><input id="myPhone" inputmode="numeric" maxlength="10" placeholder="98765 43210" required></div>`}
        <div class="field"><label for="eEmail">Your email for alerts</label><input id="eEmail" type="email" autocomplete="email" placeholder="you@example.com" value="${esc(user.email || "")}"></div>
        <p class="muted" style="margin-bottom:1rem">You (${esc(user.phone || user.email)}) will be the first person alerted. You can add more people after this.</p>
        <div class="row">
          <button class="btn" type="submit">Add and start</button>
          <button class="link" type="button" id="cancelSetup">Cancel</button>
        </div>
      </form>
    </div>`;
  document.getElementById("cancelSetup").addEventListener("click", () => route());
  document.getElementById("setupForm").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      const elder = await api("/elders", {
        method: "POST", body: {
          name: val("eName").trim(), phone: val("ePhone"), relation: val("eRel").trim() || null,
          checkin_deadline: val("eTime"), language: val("eLang"),
          contacts: [{ name: user.name || "Me", phone: user.phone || val("myPhone"), email: val("eEmail").trim() || null, priority: 1, relation: val("eRel").trim() || null }],
        }
      });
      store.set("selectedElder", elder.id);
      toast(`${elder.name} added.`);
      renderFamily();
    } catch (err) { toast(err.message, true); }
  });
}

route();
