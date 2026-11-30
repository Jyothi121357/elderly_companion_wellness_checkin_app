/* Elder Companion web app: login, elder screen, family dashboard.
   Plain JavaScript, talks to the FastAPI backend on the same server. */
"use strict";

const $app = document.getElementById("app");
const MOODS = { good: ["😊", "Good"], okay: ["😐", "Okay"], low: ["😟", "Not great"] };
const ALERT_TITLES = { missed_checkin: "Missed check-in", sos: "SOS pressed", fall: "Possible fall", wellbeing: "Wellbeing" };
const RULE_TITLES = { low_mood: "Low mood for 3 days", missed_medicine: "Missed medicines", poor_sleep: "Poor sleep this week", repeated_pain: "Pain 3 days in a row" };
const DOSE_LABELS = { taken: "Taken", missed: "Missed", due: "Due now", upcoming: "Later today" }; const CHANNEL_NAMES = { whatsapp: "WhatsApp", sms: "SMS", voice: "Voice call", push: "App reminder" };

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
  return renderFamily();
}
window.addEventListener("hashchange", route);

// ---------- Login ----------
function renderLogin() {
  if (store.get("user") && location.hash !== "#/login") { location.hash = ""; return; }
  $app.innerHTML = `
    <div class="login">
      <div class="login-story">
        <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
        <div>
          <h1>One tap a day tells your family you're okay.</h1>
          <p>If the tap doesn't come, the people who love them hear about it, in time.</p>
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
        <h2>Log in</h2>
        <p class="muted">Family members and elders use the same login.</p>
        <form id="phoneForm">
          <div class="field">
            <label for="phone">Phone number</label>
            <input id="phone" inputmode="tel" autocomplete="tel" placeholder="98765 43210" required>
          </div>
          <button class="btn" type="submit">Send code</button>
        </form>
        <form id="codeForm" class="hidden">
          <div id="devNote" class="dev-note hidden"></div>
          <div class="field">
            <label for="code">6-digit code</label>
            <input id="code" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required>
          </div>
          <div class="field">
            <label for="name">Your name <span class="muted">(first time only)</span></label>
            <input id="name" autocomplete="name" placeholder="Priya">
          </div>
          <div class="row">
            <button class="btn" type="submit">Log in</button>
            <button class="link" type="button" id="changePhone">Use a different number</button>
          </div>
        </form>
        <div class="demo-numbers muted">
          Demo numbers:
          <button class="link" data-demo="9876500001">Priya (family)</button>
          <button class="link" data-demo="9876500002">Amma (elder)</button>
        </div>
      </div>
    </div>`;

  const phoneForm = document.getElementById("phoneForm");
  const codeForm = document.getElementById("codeForm");
  const phoneInput = document.getElementById("phone");
  let phone = "";

  document.querySelectorAll("[data-demo]").forEach(b => b.addEventListener("click", () => {
    phoneInput.value = b.dataset.demo;
    phoneForm.requestSubmit();
  }));

  phoneForm.addEventListener("submit", async e => {
    e.preventDefault();
    const btn = phoneForm.querySelector("button");
    btn.disabled = true;
    try {
      phone = phoneInput.value;
      const res = await api("/auth/request-otp", { method: "POST", body: { phone } });
      phoneForm.classList.add("hidden");
      codeForm.classList.remove("hidden");
      if (res.dev_otp) {
        const note = document.getElementById("devNote");
        note.textContent = `Demo mode: no SMS is sent. Your code is ${res.dev_otp}, and we've filled it in.`;
        note.classList.remove("hidden");
        document.getElementById("code").value = res.dev_otp;
      }
      document.getElementById("code").focus();
    } catch (err) { toast(err.message, true); }
    btn.disabled = false;
  });

  codeForm.addEventListener("submit", async e => {
    e.preventDefault();
    const btn = codeForm.querySelector("button[type=submit]");
    btn.disabled = true;
    try {
      const name = document.getElementById("name").value.trim() || null;
      const res = await api("/auth/verify-otp", { method: "POST", body: { phone, code: document.getElementById("code").value, name } });
      store.set("token", res.access_token);
      store.set("user", res.user);
      store.set("elderId", res.elder_id);
      location.hash = res.user.role === "elder" ? "#/elder" : "#/family";
      route();
    } catch (err) { toast(err.message, true); btn.disabled = false; }
  });

  document.getElementById("changePhone").addEventListener("click", () => {
    codeForm.classList.add("hidden");
    phoneForm.classList.remove("hidden");
  });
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
async function renderFamily() {
  let elders;
  try { elders = await api("/elders"); } catch (err) { toast(err.message, true); return; }
  if (!elders.length) return renderSetup();

  let selected = store.get("selectedElder");
  if (!elders.some(e => e.id === selected)) selected = elders[0].id;
  store.set("selectedElder", selected);
  const user = store.get("user");

  $app.innerHTML = `
    <header class="fam-head">
      <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
      ${elders.length > 1 ? `<select id="pick" aria-label="Choose elder">${elders.map(e => `<option value="${e.id}" ${e.id === selected ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select>` : ""}
      <button class="btn ghost small" id="addElder">Add another elder</button>
      <span class="muted">${esc(user.name || user.phone)}</span>
      <button class="link" id="logout">Log out</button>
    </header>
    <div class="fam">
      <div class="fam-main">
        <div id="status"></div>
        <section><h2>Last 7 days</h2><div class="panel"><div class="week" id="week"></div></div></section>
        <section><h2>Medicines today</h2><div class="panel" id="doses"></div></section>
        <section><h2>Alerts</h2><div id="alerts"></div></section>
      </div>
      <div class="fam-side">
        <section><h2>Medicines</h2><div class="panel" id="medicines"></div></section>
        <section><h2>Who gets alerted</h2><div class="panel" id="contacts"></div></section>
        <section><h2>Daily check-in time</h2><div class="panel" id="settings"></div></section>
      </div>
    </div>`;

  document.getElementById("logout").addEventListener("click", logout);
  document.getElementById("addElder").addEventListener("click", renderSetup);
  const pick = document.getElementById("pick");
  if (pick) pick.addEventListener("change", () => { store.set("selectedElder", Number(pick.value)); renderFamily(); });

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
  if (full) { renderContacts(elder); renderSettings(elder); renderMedicines(elder); }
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
    ${s.checked_in_today ? "" : `<div class="actions"><button class="btn" id="spoke">I spoke to ${name}, they're okay</button></div>`}`;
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
  const contactName = phone => (elder.contacts.find(c => c.phone === phone) || {}).name || (phone === elder.phone ? elder.name : phone);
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
  box.innerHTML = `<h2>Today's medicines</h2><ul class="dose-list">${doses.map(d => doseRow(d, true)).join("")}</ul>`;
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
    : `<p class="empty">No medicines added yet. Add them under Medicines.</p>`;
}

async function renderMedicines(elder) {
  const box = document.getElementById("medicines");
  let meds;
  try { meds = await api(`/elders/${elder.id}/medicines`); } catch (err) { toast(err.message, true); return; }
  box.innerHTML = `
    ${meds.length ? meds.map(m => `
      <div class="contact">
        <div><b>${esc(m.name)}</b>${m.dose ? ` <span class="muted">${esc(m.dose)}</span>` : ""}
          <small>${m.times.map(t => fmtDeadline(t)).join(", ")}${m.instructions ? ", " + esc(m.instructions) : ""}</small></div>
        <button class="link" data-delmed="${m.id}" aria-label="Remove ${esc(m.name)}">Remove</button>
      </div>`).join("") : `<p class="empty">No medicines yet.</p>`}
    <details class="add"><summary>Add a medicine</summary>
      <form id="addMed">
        <div class="field"><label for="mName">Medicine name</label><input id="mName" placeholder="BP tablet" required></div>
        <div class="row">
          <div class="field"><label for="mDose">Dose</label><input id="mDose" placeholder="1 tablet"></div>
          <div class="field"><label for="mTimes">Times</label><input id="mTimes" placeholder="08:00, 20:00" required></div>
        </div>
        <div class="field"><label for="mNote">Instructions</label><input id="mNote" placeholder="After food"></div>
        <button class="btn small" type="submit">Add medicine</button>
      </form>
    </details>`;
  box.querySelectorAll("[data-delmed]").forEach(b => b.addEventListener("click", async () => {
    if (!confirm("Remove this medicine? Reminders for it will stop.")) return;
    try { await api(`/elders/${elder.id}/medicines/${b.dataset.delmed}`, { method: "DELETE" }); toast("Medicine removed."); refreshFamily(elder.id, true); }
    catch (err) { toast(err.message, true); }
  }));
  document.getElementById("addMed").addEventListener("submit", async e => {
    e.preventDefault();
    const times = val("mTimes").split(/[,\s]+/).filter(Boolean).map(t => t.padStart(5, "0"));
    try {
      await api(`/elders/${elder.id}/medicines`, {
        method: "POST", body: {
          name: val("mName").trim(), dose: val("mDose").trim() || null, times, instructions: val("mNote").trim() || null
        }
      });
      toast("Medicine added.");
      refreshFamily(elder.id, true);
    } catch (err) { toast(err.message, true); }
  });
}

function renderContacts(elder) {
  const box = document.getElementById("contacts");
  box.innerHTML = `
    ${elder.contacts.length ? elder.contacts.map(c => `
      <div class="contact">
        <div class="who"><span class="prio" title="Alerted ${c.priority === 1 ? "first" : "in order " + c.priority}">${c.priority}</span>
          <div><b>${esc(c.name)}</b><small>${esc(c.phone)}${c.relation ? ", " + esc(c.relation) : ""}</small></div></div>
        <button class="link" data-del="${c.id}" aria-label="Remove ${esc(c.name)}">Remove</button>
      </div>`).join("") : `<p class="empty">No one will be alerted yet. Add at least one contact.</p>`}
    <p class="muted" style="font-size:.9rem;margin-top:.6rem">Number 1 is alerted first, 30 minutes after a missed check-in. SOS and falls alert everyone at once.</p>
    <details class="add"><summary>Add a contact</summary>
      <form id="addContact">
        <div class="field"><label for="cName">Name</label><input id="cName" required></div>
        <div class="field"><label for="cPhone">Phone</label><input id="cPhone" inputmode="tel" required></div>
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
          name: val("cName").trim(), phone: val("cPhone"), relation: val("cRel").trim() || null, priority: Number(val("cPrio")) || 1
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
        <p class="muted" style="margin-bottom:1rem">You (${esc(user.phone)}) will be the first person alerted. You can add more people after this.</p>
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
          contacts: [{ name: user.name || "Me", phone: user.phone, priority: 1, relation: val("eRel").trim() || null }],
        }
      });
      store.set("selectedElder", elder.id);
      toast(`${elder.name} added.`);
      renderFamily();
    } catch (err) { toast(err.message, true); }
  });
}

route();
