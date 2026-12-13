/* Elder Companion web app: login, elder screen, family dashboard.
   Plain JavaScript, talks to the FastAPI backend on the same server. */
"use strict";

const $app = document.getElementById("app");
const MOODS = { good: ["😊", "Good"], okay: ["😐", "Okay"], low: ["😟", "Not great"] };
const ALERT_TITLES = { missed_checkin: "Missed check-in", sos: "SOS pressed", fall: "Possible fall", wellbeing: "Wellbeing" };
const RULE_TITLES = { low_mood: "Low mood for 3 days", missed_medicine: "Missed medicines", poor_sleep: "Poor sleep this week", repeated_pain: "Pain 3 days in a row", low_stock: "Medicine running low", out_of_stock: "Medicine finished", voice_unanswered: "Spoken reminder not answered" };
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
  stopEmergencyWatch();
  location.hash = "#/login";
}

// ---------- Router ----------
let timers = [];
function stopTimers() { timers.forEach(clearInterval); timers = []; }

function route() {
  stopTimers();
  const user = store.get("user");
  const page = location.hash.replace("#/", "") || "";
  if (page === "privacy" || page === "terms") return renderPolicy(page);  // readable without logging in
  if (page.startsWith("setup/")) return renderQrSetup(page.slice(6));  // the elder's phone scanned a QR code
  if (!user || page === "login") return renderLogin();
  if (user.consent_needed !== false) return renderConsent();  // agree to the privacy policy first
  if (user.role === "elder") return renderElder();
  startEmergencyWatch();  // family: ring an alarm on any page while an SOS or fall alert is unanswered
  if (page === "medicines") return renderMedicinesPage();
  if (page === "voice") return renderVoicePage();
  if (page === "people") return renderPeoplePage();
  if (page === "notifications") return renderNotificationsPage();
  return renderFamily();
}
window.addEventListener("hashchange", route);

// ---------- Privacy policy, terms, consent and account deletion ----------
// Plain-language documents. Have a lawyer review them before launch. If you change them, also
// change PRIVACY_POLICY_VERSION in app/models.py so everyone is asked to agree again.
const SUPPORT_EMAIL = "kishl.9964@gmail.com";  // change to the startup's support address
const POLICY_DATE = "13 December 2026";

const PRIVACY_HTML = `
  <h1>Privacy policy</h1>
  <p class="muted">Last updated ${POLICY_DATE}</p>
  <p>Elder Companion helps older people tell their family they're okay each day, and alerts the family when something may be wrong.
    This page explains what we collect, why, who can see it, and what you can do about it.</p>

  <h2>What we collect</h2>
  <ul>
    <li><b>Account details:</b> mobile number or email address, and the name you give us.</li>
    <li><b>About the elder:</b> name, phone, language, check-in time, and anything the family adds, such as address, date of birth, doctor and notes.</li>
    <li><b>Daily wellbeing:</b> check-ins, and answers about mood, sleep and pain.</li>
    <li><b>Medicines:</b> names, doses, times, stock, and whether each dose was taken.</li>
    <li><b>Alerts:</b> missed check-ins, SOS, fall alerts, and the location sent with an SOS or fall alert.</li>
    <li><b>Family contacts:</b> names, phone numbers and email addresses of the people to alert.</li>
    <li><b>Reminders:</b> the messages set up for spoken reminders, and whether Done was tapped.</li>
  </ul>
  <p>Health information is sensitive. We collect only what the app needs to work.</p>

  <h2>Why we use it</h2>
  <ul>
    <li>To log you in, using one-time codes sent by email or SMS.</li>
    <li>To show the family the elder's check-ins, medicines and alerts.</li>
    <li>To alert family contacts when a check-in is missed or an SOS is sent.</li>
    <li>To speak reminders and send notifications to the elder's phone.</li>
  </ul>
  <p>We don't sell your data, show ads, or use it for anything unrelated to keeping the elder safe.</p>

  <h2>Who can see it</h2>
  <ul>
    <li>The elder, and the family members linked to them in the app.</li>
    <li>Family contacts receive only the alert messages sent to them.</li>
    <li>Services we use to run the app process data only to provide that service: hosting and database,
      email (Google Gmail or Amazon SES), SMS (Fast2SMS) and phone notifications (the browser's push service).</li>
    <li>Reminder messages are translated by Bhashini (Government of India) or MyMemory, which receive only
      the reminder text.</li>
    <li>The pictures on the login page are made by Pollinations.ai. Our server usually fetches them; now and then
      your browser loads one directly, and then that service sees your internet address, but none of your
      account details.</li>
    <li>We share information with authorities only when the law requires it.</li>
  </ul>

  <h2>How long we keep it</h2>
  <p>As long as the account is open. When you delete your account, the data is deleted from the app straight away,
    and from backups within 30 days.</p>

  <h2>Your choices</h2>
  <ul>
    <li><b>See and correct</b> your information in the app at any time.</li>
    <li><b>Withdraw consent and delete your account</b> from the People page (family) or the bottom of the elder's screen.
      Deleting a family account also deletes any elder that no other family member looks after.</li>
    <li><b>Ask us anything</b> or raise a complaint by writing to <a href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.
      We reply within 7 days.</li>
  </ul>

  <h2>Security</h2>
  <p>Data travels over encrypted connections (https). Logins use one-time codes, so there are no passwords to steal.
    No system is perfectly safe; if a breach affects you, we will tell you and the authorities as the law requires.</p>

  <h2>Children</h2>
  <p>Elder Companion is for adults. Please don't create accounts for anyone under 18.</p>`;

const TERMS_HTML = `
  <h1>Terms of use</h1>
  <p class="muted">Last updated ${POLICY_DATE}</p>
  <h2>What Elder Companion is</h2>
  <p>A daily check-in, reminder and alert app for older people and their families. It helps people notice problems sooner.</p>

  <h2>What it is not</h2>
  <ul>
    <li><b>It is not an emergency service.</b> In an emergency call <a href="tel:112">112</a> (or 108 for an ambulance) first.</li>
    <li><b>It is not medical advice.</b> Medicine reminders follow what the family enters; always follow the doctor's instructions.</li>
    <li><b>Alerts can be delayed or missed</b>: phones run out of battery, lose signal, or block notifications;
      email and SMS can be slow. Don't rely on the app as the only way to look after someone.</li>
  </ul>

  <h2>Your responsibilities</h2>
  <ul>
    <li>Add an elder only with their knowledge and agreement, and add family contacts only with theirs.</li>
    <li>Keep the information you enter correct, especially medicines and phone numbers.</li>
    <li>Keep your phone and email safe, since anyone with them can receive your login code.</li>
  </ul>

  <h2>Changes and ending</h2>
  <p>We may update the app and these terms; if the terms change, we'll ask you to agree again. You can delete your account at any time.</p>

  <h2>Contact</h2>
  <p>Questions: <a href="mailto:${SUPPORT_EMAIL}">${SUPPORT_EMAIL}</a>.</p>`;

function renderPolicy(page) {
  const user = store.get("user");
  $app.innerHTML = `
    <div class="policy">
      <a class="link back" href="${user ? (user.consent_needed ? "#/consent" : "#/") : "#/login"}">← Back</a>
      <article>${page === "terms" ? TERMS_HTML : PRIVACY_HTML}</article>
    </div>`;
  window.scrollTo(0, 0);
}

function renderConsent() {
  const user = store.get("user");
  const elder = user.role === "elder";
  $app.innerHTML = `
    <div class="consent">
      <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
      <h1>${elder ? "Before we start" : "Your family's information, kept with care"}</h1>
      ${elder ? `
        <ul class="consent-points big">
          <li>✓ Your family will see when you tap <b>“I'm okay”</b>.</li>
          <li>✓ They will see your medicines and reminders.</li>
          <li>✓ If you press <b>SOS</b>, they get your location.</li>
          <li>✓ Nobody else sees it. We never sell it.</li>
        </ul>` : `
        <ul class="consent-points">
          <li><b>What we keep:</b> check-ins, mood, sleep and pain answers, medicines, reminders, alerts and the location sent with an SOS.</li>
          <li><b>Who sees it:</b> the elder and the family members you link. Contacts get only the alerts sent to them.</li>
          <li><b>What we never do:</b> sell it, show ads, or use it for anything else.</li>
          <li><b>Your control:</b> correct it anytime, and delete your account and data from the People page.</li>
        </ul>
        <p class="muted">Please add an elder only with their knowledge and agreement. Elder Companion is not an emergency service: in an emergency, call 112.</p>`}
      <p class="consent-links">Read the full <a href="#/privacy">Privacy policy</a> and <a href="#/terms">Terms of use</a>.</p>
      <label class="consent-check"><input type="checkbox" id="agreeBox">
        <span>I agree to the Privacy policy and Terms of use${elder ? "" : ", and I have the elder's agreement to add them"}.</span></label>
      <p class="field-error hidden" id="consentError" role="alert"></p>
      <button class="btn" id="agreeBtn">Agree and continue</button>
      <button class="link" id="notNow">Not now, log out</button>
    </div>`;
  document.getElementById("notNow").addEventListener("click", logout);
  document.getElementById("agreeBtn").addEventListener("click", async e => {
    const err = document.getElementById("consentError");
    if (!document.getElementById("agreeBox").checked) {
      err.textContent = "Please tick the box to agree.";
      err.classList.remove("hidden");
      return;
    }
    e.currentTarget.disabled = true;
    try {
      const updated = await api("/auth/consent", { method: "POST", body: { agree: true } });
      store.set("user", { ...user, ...updated });
      location.hash = elder ? "#/elder" : "#/family";
      route();
    } catch (ex) { err.textContent = ex.message; err.classList.remove("hidden"); e.currentTarget.disabled = false; }
  });
}

// "Delete my account": a panel where the person types DELETE to confirm
function deleteAccountPanel(boxId, elderName) {
  const box = document.getElementById(boxId);
  if (!box) return;
  const user = store.get("user");
  const elder = user.role === "elder";
  box.innerHTML = `
    <p class="policy-links"><a href="#/privacy">Privacy policy</a> · <a href="#/terms">Terms of use</a></p>
    <button class="link danger" id="delStart">Delete my account</button>
    <div class="del-confirm hidden" id="delConfirm">
      <p><b>This can't be undone.</b> ${elder
        ? "Your check-ins, medicines, reminders and alerts will be deleted, and your family will no longer see them."
        : `Your login will be deleted. ${elderName ? esc(elderName) + "'s records will also be deleted if nobody else in the family looks after them." : ""}`}</p>
      <div class="field"><label for="delWord">Type DELETE to confirm</label><input id="delWord" autocomplete="off"></div>
      <div class="row">
        <button class="btn danger" id="delGo">Delete everything</button>
        <button class="btn ghost" id="delCancel">Cancel</button>
      </div>
    </div>`;
  const panel = document.getElementById("delConfirm");
  document.getElementById("delStart").addEventListener("click", () => { panel.classList.remove("hidden"); document.getElementById("delWord").focus(); });
  document.getElementById("delCancel").addEventListener("click", () => panel.classList.add("hidden"));
  document.getElementById("delGo").addEventListener("click", async e => {
    const word = document.getElementById("delWord").value;
    if (word.trim().toUpperCase() !== "DELETE") return toast("Type DELETE to confirm.", true);
    e.currentTarget.disabled = true;
    try {
      await api("/auth/me", { method: "DELETE", body: { confirm: word } });
      logout();
      toast("Your account and data have been deleted.");
    } catch (ex) { toast(ex.message, true); e.currentTarget.disabled = false; }
  });
}

// ---------- Setting up the elder's phone from a QR code ----------
function renderQrSetup(token) {
  const current = store.get("user");
  const go = async () => {
    $app.innerHTML = `<div class="setup-page"><div class="brand"><span class="brand-dot"></span>Elder Companion</div>
      <h1>Setting up this phone…</h1><p class="muted">One moment.</p></div>`;
    try {
      const res = await fetch("/auth/setup-login", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "This setup code didn't work.");
      store.clear();
      store.set("token", data.access_token);
      store.set("user", data.user);
      store.set("elderId", data.elder_id);
      history.replaceState(null, "", "#/elder");  // don't keep the used code in the address
      route();
    } catch (err) {
      $app.innerHTML = `<div class="setup-page"><div class="brand"><span class="brand-dot"></span>Elder Companion</div>
        <h1>This code didn't work</h1><p class="big-note">${esc(err.message)}</p>
        <a class="btn" href="#/login">Go to the login page</a></div>`;
    }
  };
  if (current && current.role !== "elder") {  // a family member's own device: check before switching
    $app.innerHTML = `<div class="setup-page"><div class="brand"><span class="brand-dot"></span>Elder Companion</div>
      <h1>Set up this device for the elder?</h1>
      <p class="big-note">You're logged in as ${esc(current.name || "a family member")}. This code sets this device up
        as the elder's phone and logs you out here.</p>
      <button class="btn" id="setupYes">Yes, set it up for them</button>
      <a class="link" href="#/family">No, keep me logged in</a></div>`;
    document.getElementById("setupYes").addEventListener("click", go);
    return;
  }
  go();
}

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

// Login page pictures: AI pictures of elders and family, made by the server (Pollinations.ai) at most
// once a minute for everyone and saved, so every visitor gets the newest one quickly. The old picture
// stays until the new one has loaded; if nothing works, the drawing stays, so the page never looks broken.
const PHOTO_GAP_MS = 60 * 1000;
const photos = { timer: null, run: 0, shownId: null };

function showLoginPhoto(id, run) {
  return new Promise(resolve => {
    const box = document.getElementById("loginPhotos");
    if (!box || run !== photos.run || id === photos.shownId) return resolve(false);
    const img = new Image();
    img.className = "photo";
    img.alt = "A picture of an elder at home with family";
    img.onload = () => {
      if (run !== photos.run || !document.getElementById("loginPhotos")) return resolve(false);
      photos.shownId = id;
      box.querySelectorAll(".photo-wait").forEach(w => w.remove());
      const old = box.querySelectorAll("img.photo");
      box.appendChild(img);
      requestAnimationFrame(() => requestAnimationFrame(() => img.classList.add("shown")));
      setTimeout(() => old.forEach(o => o.remove()), 1500);  // after the fade
      resolve(true);
    };
    img.onerror = () => resolve(false);
    img.src = String(id).startsWith("https://") ? id : `/login-photo/${id}`;
  });
}

// Used only until the server has saved its first picture (e.g. right after setting the app up)
function directPhotoUrl() {
  const scene = "an Indian grandmother in her 70s smiling while looking at her phone at home, "
    + "warm realistic photo, soft natural light, no text";
  return `https://image.pollinations.ai/prompt/${encodeURIComponent(scene)}?width=768&height=576`
    + `&seed=${Math.floor(Math.random() * 1e9)}&model=flux&safe=true`;
}

async function nextLoginPhoto(run = photos.run) {
  if (run !== photos.run || !document.getElementById("loginPhotos")) return;  // left the login page
  const later = ms => { clearTimeout(photos.timer); photos.timer = setTimeout(() => nextLoginPhoto(run), ms); };
  if (document.hidden) return later(10000);  // nobody is looking: check again soon
  try {
    // Show the newest saved picture straight away, then ask for a fresh one (takes up to ~30 seconds)
    if (photos.shownId === null) {
      const now = await api("/login-photo/latest");
      if (now.id) await showLoginPhoto(now.id, run);
    }
    const fresh = await api("/login-photo/refresh", { method: "POST" });
    if (fresh.id) await showLoginPhoto(fresh.id, run);
    else await showLoginPhoto(directPhotoUrl(), run);  // the server has none yet: ask Pollinations directly
  } catch { /* keep whatever is showing */ }
  later(PHOTO_GAP_MS);
}

function startLoginPhotos() {
  clearTimeout(photos.timer);
  photos.run += 1;
  photos.shownId = null;
  if (window.matchMedia("(max-width: 860px)").matches) return;  // phones: keep the page light and fast
  nextLoginPhoto(photos.run);
}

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
          <h1>One tap a day tells your family you're okay.</h1>
          <p>If the tap doesn't come, the people who love you hear about it, in time.</p>
          <figure class="login-photos" id="loginPhotos" aria-live="off">
            <div class="photo-wait">${LOGIN_ART}</div>
          </figure>
        </div>
        <p class="muted">Works on any phone. Reminders can be spoken aloud in Kannada, Hindi, Tamil, Telugu or English.</p>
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
        <p class="policy-links muted">By logging in you agree to our <a href="#/terms">Terms</a> and <a href="#/privacy">Privacy policy</a>.</p>

        <div class="demo-numbers muted hidden" id="demoNumbers">
          Demo numbers:
          <button class="link" data-demo="9876500001">Priya (family)</button>
          <button class="link" data-demo="9876500002">Amma (elder)</button>
        </div>
      </div>
    </div>`;
  startLoginPhotos();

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
      const how = target.email ? "email" : "text (SMS)";
      const failed = res.delivered === false
        ? `We couldn't ${how} the code (${res.delivery_error || "see the server terminal"}). ` : "";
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
    if (h.demo_numbers) document.getElementById("demoNumbers")?.classList.remove("hidden");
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
      <div id="voiceSwitch"></div>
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
      <div class="elder-account" id="elderAccount"></div>
    </div>`;
  deleteAccountPanel("elderAccount");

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

  // SOS: press and hold for 3 seconds. The finger is "captured" so a small slide doesn't cancel it.
  const sos = document.getElementById("sos");
  let holdTimer = null;
  const startHold = e => {
    if (holdTimer) return;
    if (e?.pointerId !== undefined) { try { sos.setPointerCapture(e.pointerId); } catch { /* fine */ } }
    navigator.vibrate?.(60);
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
    navigator.vibrate?.([300, 100, 300, 100, 300]);
    sos.querySelector(".label").textContent = "Sending SOS...";
    sirenStart(60000);  // straight away, while the finger is still on the screen
    try {
      const alert = await api(`/elders/${elderId}/sos`, { method: "POST", body: await getLocation() });
      showEmergencySent(elderId, alert);
    } catch (err) { sirenStop(); toast(err.message, true); }
    setTimeout(endHold, 1500);
  }
  sos.addEventListener("pointerdown", e => { e.preventDefault(); startHold(e); });
  sos.addEventListener("pointerup", () => { if (holdTimer) endHold(); });
  sos.addEventListener("pointercancel", () => { if (holdTimer) endHold(); });
  sos.addEventListener("pointerleave", e => { if (e.pointerType === "mouse" && holdTimer) endHold(); });
  sos.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); startHold(); } });
  sos.addEventListener("keyup", e => { if ((e.key === " " || e.key === "Enter") && holdTimer) endHold(); });
  sos.addEventListener("contextmenu", e => e.preventDefault());

  document.getElementById("fallTest").addEventListener("click", () => startFallCountdown(elderId));
  renderElderMeds(elderId);
  document.getElementById("logout").addEventListener("click", logout);
  watchForFalls(elderId);
  voice.refresh = async () => {  // after Done on a spoken reminder
    renderElderMeds(elderId);
    try {
      const st = await api(`/elders/${elderId}/status`);
      if (st.checked_in_today && st.last_checkin) showDone(st.last_checkin);
    } catch { /* not essential */ }
  };
  startSpokenReminders(elderId);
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
  beep();
  const tick = setInterval(async () => {
    left -= 1;
    ov.querySelector("#count").textContent = left;
    if (left > 0) { beep(left <= 10); return; }
    close();
    sirenStart(60000);
    try {
      const alert = await api(`/elders/${elderId}/fall`, { method: "POST", body: await getLocation() });
      showEmergencySent(elderId, alert);
    } catch (err) { sirenStop(); toast(err.message, true); }
  }, 1000);
}

// After an SOS or fall alert on the elder's phone: a siren (so people nearby hear it too) and a red
// screen saying the family is being told, with "I'm safe" in case it was a mistake.
function showEmergencySent(elderId, alert) {
  document.querySelector(".overlay.sos-sent")?.remove();
  const what = alert.type === "fall" ? "Fall alert sent" : "SOS sent";
  const ov = document.createElement("div");
  ov.className = "overlay sos-sent";
  ov.setAttribute("role", "alertdialog");
  ov.innerHTML = `<h1>${what}</h1><p class="big-note">Your family is being alerted now.</p>
    <button class="btn light" id="imSafe">I'm safe, cancel the alert</button>
    <button class="link light" id="stopSound">Stop the sound</button>`;
  document.body.appendChild(ov);
  const close = () => { sirenStop(); ov.remove(); };
  ov.querySelector("#stopSound").addEventListener("click", e => {
    if (e.currentTarget.dataset.closes) return close();
    sirenStop();
    e.currentTarget.textContent = "Close";
    e.currentTarget.dataset.closes = "1";
  });
  ov.querySelector("#imSafe").addEventListener("click", async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      await api(`/alerts/${alert.id}/cancel`, { method: "POST" });
      close();
      toast("Okay. Your family has been told you're safe.");
    } catch (err) { btn.disabled = false; toast(err.message, true); }
  });
}

// ---------- Alarm sounds (made in the browser, no sound files) ----------
const siren = { ctx: null, osc: null, gain: null, flip: null, stopAt: null };

function audio() {
  try {
    siren.ctx = siren.ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (siren.ctx.state === "suspended") siren.ctx.resume();
    return siren.ctx;
  } catch { return null; }
}

// A two-tone siren. Returns false if the browser blocked sound (it needs a tap on the page first).
function sirenStart(maxMs = 5 * 60 * 1000) {
  const ctx = audio();
  if (!ctx) return false;
  if (!siren.osc) {
    siren.osc = ctx.createOscillator();
    siren.gain = ctx.createGain();
    siren.osc.type = "triangle";
    siren.gain.gain.value = 0.6;
    siren.osc.connect(siren.gain).connect(ctx.destination);
    siren.osc.start();
    let high = false;
    siren.flip = setInterval(() => {
      high = !high;
      siren.osc?.frequency.setValueAtTime(high ? 960 : 650, ctx.currentTime);
    }, 450);
  }
  clearTimeout(siren.stopAt);
  siren.stopAt = setTimeout(sirenStop, maxMs);
  return ctx.state === "running";
}

function sirenStop() {
  clearInterval(siren.flip);
  clearTimeout(siren.stopAt);
  try { siren.osc?.stop(); } catch { /* already stopped */ }
  siren.osc?.disconnect();
  siren.osc = null;
}

function beep(urgent = false) {
  const ctx = audio();
  if (!ctx) return;
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.frequency.value = urgent ? 1100 : 880;
  g.gain.setValueAtTime(0.4, ctx.currentTime);
  g.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.25);
  o.connect(g).connect(ctx.destination);
  o.start();
  o.stop(ctx.currentTime + 0.25);
}

// ---------- Family: alarm while an SOS or fall alert is unanswered ----------
// Every 10 seconds (on any family page) the app asks for unanswered SOS / fall alerts. While there is one,
// a red screen covers the page and a siren rings until someone taps "I'm handling it" or the elder says
// they're safe. Browsers only play sound after the page has been tapped once; if it hasn't, the screen
// asks for a tap.
const emergencyWatch = { timer: null, shownId: null };

function startEmergencyWatch() {
  if (emergencyWatch.timer) return;
  checkEmergencies();
  emergencyWatch.timer = setInterval(checkEmergencies, 10000);
}

function stopEmergencyWatch() {
  clearInterval(emergencyWatch.timer);
  emergencyWatch.timer = null;
  closeFamilyAlarm();
}

async function checkEmergencies() {
  const user = store.get("user");
  if (!user || user.role === "elder") return stopEmergencyWatch();
  let open;
  try { open = await api("/emergencies"); } catch { return; }
  if (!open.length) {
    if (emergencyWatch.shownId) { closeFamilyAlarm(); toast("The alert has been answered."); }
    return;
  }
  if (emergencyWatch.shownId !== open[0].id) showFamilyAlarm(open[0], open.length);
}

function showFamilyAlarm(e, count) {
  closeFamilyAlarm();
  emergencyWatch.shownId = e.id;
  const name = esc(e.elder_name);
  const what = e.type === "fall" ? `${name} may have fallen and didn't answer` : `${name} pressed SOS`;
  const map = e.latitude != null ? `<a class="btn light" href="https://maps.google.com/?q=${e.latitude},${e.longitude}"
      target="_blank" rel="noopener">See where they are</a>` : "";
  const ov = document.createElement("div");
  ov.className = "overlay family-alarm";
  ov.setAttribute("role", "alertdialog");
  ov.innerHTML = `<h1>🚨 ${what}</h1>
    <p class="big-note">at ${timeOf(e.created_at)}${count > 1 ? ` (${count} alerts waiting)` : ""}</p>
    <div class="alarm-actions">
      <a class="btn light" href="tel:${esc(e.elder_phone)}">📞 Call ${name}</a>
      ${map}
      <button class="btn" id="handling">I'm handling it</button>
    </div>
    <p class="sound-hint hidden" id="soundHint">Tap anywhere to sound the alarm.</p>`;
  document.body.appendChild(ov);
  if (!sirenStart()) {
    ov.querySelector("#soundHint").classList.remove("hidden");
    ov.addEventListener("pointerdown", () => { if (sirenStart()) ov.querySelector("#soundHint").classList.add("hidden"); },
                        { once: true });
  }
  navigator.vibrate?.([500, 200, 500, 200, 500]);
  ov.querySelector("#handling").addEventListener("click", async ev => {
    const btn = ev.currentTarget;
    btn.disabled = true;
    try {
      await api(`/alerts/${e.id}/acknowledge`, { method: "POST" });
      closeFamilyAlarm();
      toast("Thank you. Others will see that you're handling it.");
      checkEmergencies();
    } catch (err) { btn.disabled = false; toast(err.message, true); }
  });
}

function closeFamilyAlarm() {
  emergencyWatch.shownId = null;
  sirenStop();
  document.querySelector(".overlay.family-alarm")?.remove();
}

// On phones: a fall looks like a hard jolt (over ~3g) followed by the phone lying still. Picking the phone
// up, waving it or putting it down hard has the jolt but not the stillness, so it doesn't open the check.
function watchForFalls(elderId) {
  if (!("DeviceMotionEvent" in window)) return;
  let joltAt = 0;
  let still = [];
  const onMotion = e => {
    const a = e.accelerationIncludingGravity;
    if (!a || a.x == null) return;
    const g = Math.sqrt(a.x * a.x + a.y * a.y + a.z * a.z) / 9.81;
    const now = Date.now();
    if (g > 3) { joltAt = now; still = []; return; }
    if (!joltAt) return;
    if (now - joltAt > 6000) { joltAt = 0; return; }  // no stillness after the jolt: not a fall
    if (now - joltAt < 1000) return;  // let the bounce settle
    still.push(Math.abs(g - 1) < 0.25);
    if (still.length >= 40) {  // about two seconds of readings
      const lyingStill = still.filter(Boolean).length / still.length > 0.85;
      joltAt = 0;
      still = [];
      if (lyingStill) startFallCountdown(elderId);
    }
  };
  window.addEventListener("devicemotion", onMotion);
  window.addEventListener("hashchange", () => window.removeEventListener("devicemotion", onMotion), { once: true });
}

// ---------- Spoken reminders on the elder's screen ----------
// At reminder times the server queues a message; this screen asks every 30 seconds, says it aloud
// in the elder's language, and shows a big Done button. Browsers only allow speaking after one tap
// on the page, so the elder (or family, when setting up the phone) taps "Turn on spoken reminders" once.
const THANKS = { en: "Thank you", hi: "धन्यवाद", kn: "ಧನ್ಯವಾದಗಳು", ta: "நன்றி", te: "ధన్యవాదాలు" };
const voice = { on: false, wakeLock: null, shownId: null, overlay: null, audio: null };

function speechLang(lang) { return INDIAN_LANGS.has(lang) ? `${lang}-IN` : lang; }

function voiceFor(lang) {
  const voices = window.speechSynthesis ? speechSynthesis.getVoices() : [];
  const want = speechLang(lang).toLowerCase(), base = lang.split("-")[0].toLowerCase();
  return voices.find(v => v.lang.toLowerCase() === want) || voices.find(v => v.lang.toLowerCase().startsWith(base));
}

// Says the text, `times` times with a short pause between. Resolves when finished (or if speech isn't available).
function say(text, lang, times = 1) {
  return new Promise(resolve => {
    if (!window.speechSynthesis) return resolve(false);
    speechSynthesis.cancel();
    let left = times;
    // Some phones never report the end of speech; don't wait forever
    setTimeout(() => resolve(false), (text.length * 150 + 3000) * times);
    const once = () => {
      const u = new SpeechSynthesisUtterance(text);
      u.lang = speechLang(lang);
      const v = voiceFor(lang);
      if (v) u.voice = v;
      u.rate = 0.9;  // a little slower, easier to follow
      u.onend = u.onerror = () => { left -= 1; left > 0 ? setTimeout(once, 1500) : resolve(true); };
      speechSynthesis.speak(u);
    };
    once();
  });
}

// A short two-note chime before speaking, so the elder looks at the screen
function chime() {
  try {
    voice.audio = voice.audio || new (window.AudioContext || window.webkitAudioContext)();
    const ctx = voice.audio;
    [660, 880].forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = f;
      o.connect(g); g.connect(ctx.destination);
      const t = ctx.currentTime + i * 0.35;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.4, t + 0.05);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.3);
      o.start(t); o.stop(t + 0.32);
    });
  } catch { /* no sound available */ }
  return new Promise(r => setTimeout(r, 800));
}

async function keepScreenOn() {
  try { if ("wakeLock" in navigator && !voice.wakeLock) voice.wakeLock = await navigator.wakeLock.request("screen"); }
  catch { /* not allowed on this device */ }
  if (voice.wakeLock) voice.wakeLock.addEventListener("release", () => { voice.wakeLock = null; }, { once: true });
}
document.addEventListener("visibilitychange", () => { if (voice.on && document.visibilityState === "visible") keepScreenOn(); });

function b64ToBytes(s) {
  const pad = "=".repeat((4 - s.length % 4) % 4);
  const raw = atob((s + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, c => c.charCodeAt(0));
}

// Phone notifications: wake the phone when a reminder is due, even with the app closed (needs https)
async function turnOnNotifications() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) return "unsupported";
  if (await Notification.requestPermission() !== "granted") return "denied";
  try {
    const reg = await navigator.serviceWorker.register("sw.js");
    await navigator.serviceWorker.ready;
    const { public_key } = await api("/push/key");
    const sub = await reg.pushManager.getSubscription() ||
      await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(public_key) });
    await api("/push/subscribe", { method: "POST", body: sub.toJSON() });
    return "on";
  } catch (err) { console.warn("Notifications not set up:", err); return "failed"; }
}

function renderVoiceSwitch() {
  const box = document.getElementById("voiceSwitch");
  if (!box) return;
  if (voice.on) {
    const lang = store.get("user")?.language || "en";
    const missing = missingVoiceNote(lang);
    box.innerHTML = `<p class="voice-on">🔊 Spoken reminders are on${voice.wakeLock ? " · screen stays awake" : ""}</p>${missing}`;
    return;
  }
  if (store.get("voiceWanted")) {
    // Turned on before, but the page was reloaded: browsers need one tap before they allow sound again
    box.innerHTML = `<button class="btn voice-start again" id="voiceStart">🔊 Tap here to turn the sound back on</button>`;
    document.addEventListener("pointerdown", enableVoice, { once: true });  // any tap on the screen does it
  } else {
    box.innerHTML = `<button class="btn voice-start" id="voiceStart">🔊 Turn on spoken reminders</button>`;
  }
  document.getElementById("voiceStart").addEventListener("click", async () => {
    await enableVoice();
    const n = await turnOnNotifications();
    if (n === "denied") toast("Notifications are blocked. Reminders will still be spoken while this screen is open.", true);
  });
}

// Unlocks sound and speech on this page (needs a tap), keeps the screen awake, and remembers the choice
async function enableVoice() {
  document.removeEventListener("pointerdown", enableVoice);
  if (voice.on) return;
  voice.on = true;
  store.set("voiceWanted", true);
  say(" ", "en");  // the first tap unlocks speaking on this page
  audio();         // ...and sounds
  beep();
  await keepScreenOn();
  renderVoiceSwitch();
  const elderId = store.get("elderId");
  if (voice.overlay && voice.pending) { const p = voice.pending; voice.pending = null; voice.deliver?.(2, p); }
  else if (elderId) pollSpoken(elderId);
}

// The phone reads messages with its own voices. If it has none for the elder's language, say how to add one.
function missingVoiceNote(lang) {
  if (!window.speechSynthesis || lang === "en" || voiceFor(lang)) return "";
  const voices = speechSynthesis.getVoices();
  if (!voices.length) return "";  // the list isn't loaded yet; checked again on the next reminder
  const name = REMINDER_LANGS[lang] || lang;
  return `<div class="voice-missing"><b>This phone can't speak ${esc(name)} yet.</b> Reminders will ring, but the
    message may not be read aloud. To fix it: open <b>Settings</b>, search <b>Text-to-speech</b>, choose
    <b>Google</b> as the engine, tap ⚙ → <b>Install voice data</b> → <b>${esc(name)}</b>.</div>`;
}

async function pollSpoken(elderId) {
  let due;
  try { due = await api(`/elders/${elderId}/voice/due`); } catch { return; }
  // The one on screen was repeated, finished or answered elsewhere: close it
  if (voice.overlay && !due.some(p => p.id === voice.shownId)) closeSpoken();
  if (!voice.overlay && due.length) showSpoken(elderId, due[0]);
}

function closeSpoken() {
  clearInterval(voice.repeat);
  voice.pending = null;
  if (window.speechSynthesis) speechSynthesis.cancel();
  if (voice.player) { voice.player.pause(); voice.player = null; }
  voice.overlay?.remove();
  voice.overlay = null;
  voice.shownId = null;
}

// Plays a recorded message `times` times with a short pause between. Resolves when finished.
function playRecording(url, times = 1) {
  return new Promise(resolve => {
    const audio = new Audio(url);
    voice.player = audio;
    let left = times;
    audio.onended = () => { left -= 1; left > 0 ? setTimeout(() => audio.play().catch(resolve), 1500) : resolve(true); };
    audio.onerror = () => resolve(false);
    audio.play().catch(() => resolve(false));  // blocked until the screen has been tapped once
  });
}

async function showSpoken(elderId, p) {
  voice.shownId = p.id;
  // Text: shown with a ring. Voice: the family's recording if there is one, otherwise the whole message read aloud.
  const delivery = p.delivery === "text" ? "text" : p.has_recording ? "recording" : "speak";
  const showText = true;
  const ov = document.createElement("div");
  ov.className = "overlay spoken";
  ov.setAttribute("role", "alertdialog");
  ov.setAttribute("aria-labelledby", "spokenTitle");
  ov.lang = p.language;
  const again = delivery === "recording" ? "🎙️ Play again" : delivery === "text" ? "" : "🔊 Say it again";
  // The family's own messages: no title (it's made from what they typed, often in another language)
  const title = p.kind === "custom" ? "" : p.label;
  ov.innerHTML = `
    <p class="spoken-label">${p.attempt === 2 ? "🔁" : "🔔"} ${esc(title)}${p.attempt === 0 ? " (test)" : ""}</p>
    ${delivery === "recording" ? `<p class="spoken-icon" aria-hidden="true">🎙️</p>` : ""}
    ${delivery === "speak" ? `<p class="spoken-icon small" aria-hidden="true">🔊</p>` : ""}
    <h1 id="spokenTitle" class="spoken-msg ${showText ? "" : "sr-only"}">${esc(p.message)}</h1>
    <button class="spoken-done" id="spokenDone">✓ ${esc(p.done_word)}${p.language === "en" ? "" : `<small>Done</small>`}</button>
    ${again ? `<button class="btn ghost" id="spokenAgain">${again}</button>` : ""}`;
  document.body.appendChild(ov);
  voice.overlay = ov;
  ov.querySelector("#spokenDone").focus();

  const deliver = async (times) => {
    await ring();
    if (delivery === "text") return;
    if (delivery === "recording") {
      try { return playRecording(await recordingUrl(elderId, p.reminder_id), times); }
      catch { return sayBest(p, times); }  // recording missing: read the text instead
    }
    return sayBest(p, times);
  };
  voice.deliver = (times) => deliver(times);
  ov.querySelector("#spokenAgain")?.addEventListener("click", () => { voice.on = true; deliver(1); });
  // Like an alarm: ring and say it again every minute until Done (for up to 10 minutes)
  let rounds = 0;
  clearInterval(voice.repeat);
  voice.repeat = setInterval(() => {
    if (!voice.overlay || voice.shownId !== p.id || ++rounds > 10) return clearInterval(voice.repeat);
    if (voice.on) deliver(1);
  }, 60000);
  ov.querySelector("#spokenDone").addEventListener("click", async e => {
    e.currentTarget.disabled = true;
    try {
      await api(`/elders/${elderId}/voice/prompts/${p.id}/done`, { method: "POST" });
      closeSpoken();
      if (voice.on && delivery !== "text") say(THANKS[p.language] || THANKS.en, p.language);
      if (p.kind !== "custom" && p.attempt !== 0) voice.refresh?.();  // show the check-in / dose as done
      toast("Done ✓");
    } catch (err) { toast(err.message, true); e.currentTarget.disabled = false; }
  });

  if (p.status === "pending") api(`/elders/${elderId}/voice/prompts/${p.id}/spoken`, { method: "POST" }).catch(() => {});
  if (voice.on) { deliver(2); return; }
  // Sound isn't unlocked on this page yet (e.g. the phone reloaded it): try anyway, and ask for one tap
  ring();
  voice.pending = p;
  const tap = document.createElement("button");
  tap.className = "btn light tap-to-hear";
  tap.textContent = delivery === "text" ? "🔔 Tap to turn on the sound" : "🔊 Tap to hear the message";
  ov.querySelector("#spokenDone").before(tap);
  tap.addEventListener("click", async () => { tap.remove(); await enableVoice(); });
}

// Reads the message in the elder's language; if this phone has no voice for it, reads what the family
// typed (often English) instead, so the elder hears something rather than silence.
function sayBest(p, times) {
  if (!window.speechSynthesis || voiceFor(p.language) || !speechSynthesis.getVoices().length) {
    return say(p.message, p.language, times);
  }
  if (p.original && p.original_language && voiceFor(p.original_language)) {
    return say(p.original, p.original_language, times);
  }
  return say(p.message, p.language, times);
}

// An alarm-clock ring: three bursts of quick beeps (about 3 seconds), louder than the old chime
function ring() {
  const ctx = audio();
  if (!ctx) return Promise.resolve();
  const start = ctx.currentTime + 0.05;
  for (let burst = 0; burst < 3; burst++) {
    for (let i = 0; i < 4; i++) {
      const t = start + burst * 1.0 + i * 0.13;
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "square";
      o.frequency.value = 1050;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.5, t + 0.01);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.09);
      o.connect(g).connect(ctx.destination);
      o.start(t);
      o.stop(t + 0.1);
    }
  }
  return new Promise(r => setTimeout(r, 3200));
}

function startSpokenReminders(elderId) {
  renderVoiceSwitch();
  pollSpoken(elderId);
  clearInterval(voice.timer);
  voice.timer = setInterval(() => pollSpoken(elderId), 30000);
  timers.push(voice.timer);
  if (window.speechSynthesis) speechSynthesis.getVoices();  // start loading voices early
}

// ---------- Family pages: shared top bar ----------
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

const BELL_ICON = `<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path fill="currentColor"
  d="M12 22a2.5 2.5 0 0 0 2.45-2h-4.9A2.5 2.5 0 0 0 12 22Zm7-6V11a7 7 0 0 0-5.5-6.84V3.5a1.5 1.5 0 0 0-3 0v.66A7 7 0 0 0 5 11v5l-1.7 1.7A1 1 0 0 0 4 19.4h16a1 1 0 0 0 .7-1.7L19 16Z"/></svg>`;

// Top bar shared by the family pages. `active` is the current page name.
function famHeader(elders, selected, active) {
  const user = store.get("user");
  const tab = (page, label) =>
    `<a href="#/${page}" class="nav-tab" ${active === page ? 'aria-current="page"' : ""}>${label}</a>`;
  return `
    <header class="fam-head">
      <div class="brand"><span class="brand-dot"></span>Elder Companion</div>
      <nav class="top-nav" aria-label="Main">
        ${tab("family", "Dashboard")}${tab("medicines", "💊 Medicines")}${tab("voice", "🔊 Voice reminders")}${tab("people", "👥 People")}
      </nav>
      <div class="head-right">
        <a href="#/notifications" class="bell" ${active === "notifications" ? 'aria-current="page"' : ""} aria-label="Notifications">
          ${BELL_ICON}<span class="badge hidden" id="bellCount"></span></a>
        ${elders.length > 1 ? `<select id="pick" aria-label="Choose elder">${elders.map(e => `<option value="${e.id}" ${e.id === selected ? "selected" : ""}>${esc(e.name)}</option>`).join("")}</select>` : ""}
        <button class="btn ghost small" id="addElder">Add another elder</button>
        <span class="muted">${esc(user.name || user.phone || user.email)}</span>
        <button class="link" id="logout">Log out</button>
      </div>
    </header>`;
}

function setBell(count) {
  const badge = document.getElementById("bellCount");
  if (!badge) return;
  badge.textContent = count > 99 ? "99+" : String(count);
  badge.classList.toggle("hidden", !count);
  document.querySelector(".bell")?.setAttribute("aria-label", count ? `Notifications, ${count} new` : "Notifications");
}

async function refreshBell() {
  try { setBell((await api("/notifications/count")).unread); } catch { /* not essential */ }
}

function wireFamHeader() {
  document.getElementById("logout").addEventListener("click", logout);
  document.getElementById("addElder").addEventListener("click", renderSetup);
  const pick = document.getElementById("pick");
  if (pick) pick.addEventListener("change", () => { store.set("selectedElder", Number(pick.value)); route(); });
  refreshBell();
  timers.push(setInterval(refreshBell, 30000));
}

// Builds a family page: top bar + the page's own content. Returns the selected elder (or null).
async function famPage(active, bodyHtml) {
  const data = await loadElders();
  if (!data) return null;
  let elder;
  try { elder = await api(`/elders/${data.selected}`); } catch (err) { toast(err.message, true); return null; }
  $app.innerHTML = famHeader(data.elders, data.selected, active) + bodyHtml(elder);
  wireFamHeader();
  return elder;
}

async function renderMedicinesPage() {
  const elder = await famPage("medicines", e => `
    <div class="page">
      <h1>${esc(e.name)}'s medicines</h1>
      <p class="muted">Add every medicine ${esc(e.name)} takes. Fill in the tablets in hand to get a warning before it runs out.</p>
      <div class="panel" id="medicines"></div>
    </div>`);
  if (elder) renderMedicines(elder, true);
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
        <section><h2>People</h2><div class="panel" id="peopleSummary"></div></section>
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
  if (full) renderPeopleSummary(elder);
  refreshBell();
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
    const how = { app: "", voice: " from a spoken reminder", ivr: " by phone call", missed_call: " with a missed call", caregiver: " (a family member confirmed)" }[c.method];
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
  if (!el) return;  // they moved to another page before this loaded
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
  const weekEl = document.getElementById("week");
  if (!weekEl) return;  // they moved to another page before this loaded
  weekEl.innerHTML = cells.join("");
}

// ---------- Alert cards (dashboard + notifications page) ----------
const STATUS_TAGS = { open: "Needs attention", acknowledged: "Someone is on it", resolved: "Handled" };

function alertTitle(a) { return (a.rule && RULE_TITLES[a.rule]) || ALERT_TITLES[a.type] || "Alert"; }

// One alert as a card. `nameFor(address)` turns a phone/email into a person's name.
function alertCard(a, nameFor, { elderName = null, unread = false } = {}) {
  const showMessage = a.type === "wellbeing" || elderName;  // the notifications page shows every message
  return `
    <article class="alert-item ${a.status} ${unread ? "unread" : ""}">
      <div class="alert-top">
        <h3>${unread ? '<span class="new-dot" title="New"></span>' : ""}${alertTitle(a)}
          <span class="muted" style="font-weight:400;font-size:.95rem">${elderName ? esc(elderName) + ", " : ""}${dayOf(a.created_at)}, ${timeOf(a.created_at)}</span></h3>
        <span class="tag ${a.status}">${STATUS_TAGS[a.status]}</span>
      </div>
      ${showMessage ? `<p class="alert-msg">${esc((a.message || "").split("\n")[0])}</p>` : ""}
      ${a.resolution_note ? `<p class="muted">${esc(a.resolution_note)}</p>` : ""}
      ${a.events.length ? `<details class="told"><summary>Who was told (${a.events.filter(e => e.success).length})</summary>
        <ol class="ladder">${a.events.map(ev => `
        <li><span class="muted">${timeOf(ev.created_at)}</span>
          <span>${CHANNEL_NAMES[ev.channel] || esc(ev.channel)} to ${esc(nameFor(ev.recipient))}</span>
          <span class="${ev.success ? "ok" : "fail"}">${ev.success ? "sent" : "failed"}</span></li>`).join("")}</ol></details>` : ""}
      ${a.status !== "resolved" ? `<div class="alert-actions">
        ${a.status === "open" ? `<button class="btn small" data-ack="${a.id}">I'm handling this</button>` : ""}
        <button class="btn ghost small" data-resolve="${a.id}">Mark as handled</button></div>` : ""}
    </article>`;
}

function wireAlertActions(box, onChange) {
  box.querySelectorAll("[data-ack]").forEach(b => b.addEventListener("click", async () => {
    b.disabled = true;
    try { await api(`/alerts/${b.dataset.ack}/acknowledge`, { method: "POST" }); toast("Got it. Other contacts won't be alerted."); onChange(); }
    catch (err) { toast(err.message, true); b.disabled = false; }
  }));
  box.querySelectorAll("[data-resolve]").forEach(b => b.addEventListener("click", async () => {
    const note = prompt("What happened? (optional)", "Called them, all fine") ?? null;
    b.disabled = true;
    try { await api(`/alerts/${b.dataset.resolve}/resolve`, { method: "POST", body: { note } }); toast("Marked as handled."); onChange(); }
    catch (err) { toast(err.message, true); b.disabled = false; }
  }));
}

function renderAlerts(elder, alerts) {
  const box = document.getElementById("alerts");
  if (!box) return;  // they moved to another page
  const active = alerts.filter(a => a.status !== "resolved");
  const past = alerts.filter(a => a.status === "resolved").slice(0, 3);
  if (!alerts.length) { box.innerHTML = `<div class="panel empty">No alerts yet. When something needs your attention, it shows up here.</div>`; return; }
  const nameFor = to => (elder.contacts.find(c => c.phone === to || c.email === to) || {}).name || (to === elder.phone ? elder.name : to);
  box.innerHTML = [...active, ...past].map(a => alertCard(a, nameFor)).join("") +
    `<p class="see-all"><a href="#/notifications" class="link">See all notifications</a></p>`;
  wireAlertActions(box, () => refreshFamily(elder.id, false));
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
  const dosesEl = document.getElementById("doses");
  if (!dosesEl) return;
  dosesEl.innerHTML = doses.length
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
  if (!box) return;  // they moved to another page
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

// ---------- Dashboard side: short people summary ----------
function renderPeopleSummary(elder) {
  const box = document.getElementById("peopleSummary");
  if (!box) return;  // they moved to another page
  box.innerHTML = `
    <p><b>Check-in by:</b> ${fmtDeadline(elder.checkin_deadline)}</p>
    ${elder.contacts.length ? `<ol class="mini-contacts">${elder.contacts.map(c => `
      <li><span class="prio">${c.priority}</span><span><b>${esc(c.name)}</b>${c.relation ? `, ${esc(c.relation)}` : ""}</span></li>`).join("")}</ol>`
      : `<p class="empty">No caregivers yet. Nobody will be alerted.</p>`}
    <a href="#/people" class="link">Edit details and caregivers</a>
    ${elder.has_app ? "" : `<div class="nudge"><p><b>${esc(elder.name)}'s phone isn't set up yet.</b>
      Reminders and check-ins need the app open on their phone.</p>
      <a href="#/people" class="btn small" id="nudgeSetup">Set it up with a QR code</a></div>`}`;
  document.getElementById("nudgeSetup")?.addEventListener("click", () => sessionStorage.setItem("scrollTo", "phoneSetup"));
  familyAlertsSwitch(box);
}

// Family: phone or laptop notifications for SOS and falls, even when the app is closed
function familyAlertsSwitch(box) {
  if (!("Notification" in window) || !("serviceWorker" in navigator) || !("PushManager" in window)) return;
  if (Notification.permission === "granted") { turnOnNotifications(); return; }  // keep this device signed up
  if (Notification.permission === "denied") {
    box.insertAdjacentHTML("beforeend", `<p class="muted alerts-off">Notifications are blocked for this site, so SOS
      alerts can't pop up here. Allow them in the browser's site settings.</p>`);
    return;
  }
  box.insertAdjacentHTML("beforeend", `<div class="nudge alerts-nudge"><p><b>Get SOS and fall alerts on this device</b>,
    even when the app is closed.</p><button class="btn small" id="familyAlertsOn">Turn on alerts</button></div>`);
  document.getElementById("familyAlertsOn").addEventListener("click", async e => {
    audio();  // this tap also lets the alarm sound play later
    const res = await turnOnNotifications();
    if (res === "on") { e.target.closest(".alerts-nudge").remove(); toast("Alerts are on for this device."); }
    else toast(res === "denied" ? "Notifications were blocked. You can allow them in the browser's site settings."
                                : "This browser can't show alerts.", true);
  });
}

// ---------- People page: elder details + caregivers ----------
const LANGS = { en: "English", kn: "Kannada", hi: "Hindi", ta: "Tamil", te: "Telugu", ml: "Malayalam", mr: "Marathi", bn: "Bengali" };

function ageFrom(dob) {
  if (!dob) return "";
  const [y, m, d] = dob.split("-").map(Number), now = new Date();
  let age = now.getFullYear() - y;
  if (now.getMonth() + 1 < m || (now.getMonth() + 1 === m && now.getDate() < d)) age -= 1;
  return age >= 0 ? `${age} years old` : "";
}

async function renderPeoplePage() {
  const elder = await famPage("people", e => `
    <div class="page">
      <h1>People</h1>
      <p class="muted">Details about ${esc(e.name)} and everyone who looks after them.</p>
      <section><h2>About ${esc(e.name)}</h2><div class="panel" id="elderDetails"></div></section>
      <section id="phoneSetup"><h2>${esc(e.name)}'s phone</h2><div class="panel" id="phoneBox"></div></section>
      <section><h2>Who takes care</h2><div class="panel" id="caregivers"></div></section>
      <section id="weekly"><h2>Weekly summary email</h2><div class="panel" id="weeklyBox"></div></section>
      <section><h2>Your account and privacy</h2><div class="panel" id="accountBox"></div></section>
    </div>`);
  if (!elder) return;
  renderElderDetails(elder);
  renderPhoneSetup(elder);
  renderCaregivers(elder);
  renderWeeklySummary(elder);
  deleteAccountPanel("accountBox", elder.name);
  if (location.hash === "#/people" && sessionStorage.getItem("scrollTo")) {
    document.getElementById(sessionStorage.getItem("scrollTo"))?.scrollIntoView({ behavior: "smooth" });
    sessionStorage.removeItem("scrollTo");
  }
}

// ---------- People page: set up the elder's phone with a QR code ----------
async function renderPhoneSetup(elder) {
  const box = document.getElementById("phoneBox");
  if (!box) return;
  let status = { active: false };
  try { status = await api(`/elders/${elder.id}/setup-link`); } catch { /* show the button anyway */ }
  if (!document.getElementById("phoneBox")) return;
  const name = esc(elder.name);
  box.innerHTML = `
    <p>${elder.has_app ? `✓ ${name}'s phone is set up.` : `${name}'s phone isn't set up yet.`}
      Show a QR code here and scan it with ${name}'s phone: the app opens on it already logged in,
      with no login code needed.</p>
    ${status.active ? `<p class="muted">A setup code is waiting to be scanned (it works until ${timeOf(status.expires_at)}
      on ${dayOf(status.expires_at)}). Making a new one cancels it.</p>` : ""}
    <div class="btn-row">
      <button class="btn" id="makeQr">${elder.has_app ? "Set up a new phone" : `Set up ${name}'s phone`}</button>
      ${status.active ? `<button class="btn ghost" id="cancelQr">Cancel the waiting code</button>` : ""}
    </div>
    <div id="qrArea"></div>`;
  document.getElementById("cancelQr")?.addEventListener("click", async () => {
    try { await api(`/elders/${elder.id}/setup-link`, { method: "DELETE" }); toast("Setup code cancelled."); renderPhoneSetup(elder); }
    catch (err) { toast(err.message, true); }
  });
  document.getElementById("makeQr").addEventListener("click", async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const link = await api(`/elders/${elder.id}/setup-link`, { method: "POST", body: { origin: location.origin } });
      showSetupQr(elder, link);
    } catch (err) { toast(err.message, true); }
    btn.disabled = false;
  });
}

function showSetupQr(elder, link) {
  const area = document.getElementById("qrArea");
  if (!area) return;
  const name = esc(elder.name);
  const digits = elder.phone.replace(/\D/g, "");
  const wa = `https://wa.me/${digits}?text=${encodeURIComponent(`Open this link on your phone to set up Elder Companion: ${link.url}`)}`;
  area.innerHTML = `
    <div class="qr-card">
      <div class="qr">${link.qr_svg}</div>
      <ol class="qr-steps">
        <li>On ${name}'s phone, open the <b>Camera</b> (or Google Lens) and point it at this code.</li>
        <li>Tap the link that appears. Elder Companion opens, already logged in as ${name}.</li>
        <li>Tap <b>Agree</b>, then <b>Turn on spoken reminders</b>, and allow notifications.</li>
      </ol>
    </div>
    <p class="muted">This code works <b>once</b>, until ${timeOf(link.expires_at)} on ${dayOf(link.expires_at)}.
      Keep it private: anyone who scans it is logged in as ${name}.</p>
    <p class="muted">Can't scan? Send the link to ${name}'s phone instead:</p>
    <div class="btn-row">
      <a class="btn ghost" href="${wa}" target="_blank" rel="noopener">Send on WhatsApp</a>
      <button class="btn ghost" id="copyQrLink">Copy link</button>
    </div>`;
  document.getElementById("copyQrLink").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(link.url); toast("Link copied."); }
    catch { prompt("Copy this link:", link.url); }
  });
  area.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// ---------- People page: weekly summary email ----------
function renderWeeklySummary(elder) {
  const box = document.getElementById("weeklyBox");
  if (!box) return;
  const user = store.get("user");
  const name = esc(elder.name);
  if (!user.email) {
    box.innerHTML = `<p>Every Sunday evening, family members get an email about ${name}'s week. You logged in with
      a mobile number, so there's no email address to send it to. Log in with your email to get it.</p>`;
    return;
  }
  box.innerHTML = `
    <label class="toggle-row"><input type="checkbox" id="weeklyOn" ${user.weekly_summary !== false ? "checked" : ""}>
      <span>Email me a summary of ${name}'s week every Sunday evening: check-ins, medicines, reminders and alerts.
        It goes to <b>${esc(user.email)}</b>.</span></label>
    <div class="btn-row"><button class="btn ghost" id="weeklyNow">Email me this week's summary now</button></div>
    <pre class="summary-preview hidden" id="weeklyPreview"></pre>`;
  document.getElementById("weeklyOn").addEventListener("change", async e => {
    try {
      const updated = await api("/auth/me", { method: "PATCH", body: { weekly_summary: e.target.checked } });
      store.set("user", { ...store.get("user"), ...updated });
      toast(updated.weekly_summary ? "Weekly summary turned on." : "Weekly summary turned off.");
    } catch (err) { e.target.checked = !e.target.checked; toast(err.message, true); }
  });
  document.getElementById("weeklyNow").addEventListener("click", async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    try {
      const res = await api(`/elders/${elder.id}/weekly-summary/send`, { method: "POST" });
      toast(res.delivered ? `Sent to ${res.sent_to}.` : "We couldn't send the email. Here's what it says.", !res.delivered);
      const pre = document.getElementById("weeklyPreview");
      pre.textContent = res.subject + "\n\n" + res.body;
      pre.classList.remove("hidden");
    } catch (err) { toast(err.message, true); }
    btn.disabled = false;
  });
}

function renderElderDetails(elder) {
  const box = document.getElementById("elderDetails");
  if (!box) return;  // they moved to another page
  const opt = (v, label, cur) => `<option value="${v}" ${v === cur ? "selected" : ""}>${label}</option>`;
  box.innerHTML = `
    <form id="detailsForm">
      <div class="row">
        <div class="field"><label for="dName">Name</label><input id="dName" value="${esc(elder.name)}" required></div>
        <div class="field"><label>Mobile</label><input value="${esc(elder.phone)}" disabled>
          <small class="muted">${elder.has_app ? "Uses the app with this number." : "Hasn't logged in yet. They log in with this number."}</small></div>
      </div>
      <div class="row">
        <div class="field"><label for="dLang">Language</label>
          <select id="dLang">${Object.entries(LANGS).map(([k, v]) => opt(k, v, elder.language)).join("")}</select></div>
        <div class="field"><label for="dTime">Daily check-in by</label><input id="dTime" type="time" value="${elder.checkin_deadline.slice(0, 5)}" required></div>
      </div>
      <div class="row">
        <div class="field"><label for="dDob">Date of birth</label><input id="dDob" type="date" value="${elder.date_of_birth || ""}">
          <small class="muted" id="dAge">${ageFrom(elder.date_of_birth)}</small></div>
        <div class="field"><label for="dDoc">Doctor's name</label><input id="dDoc" value="${esc(elder.doctor_name || "")}" placeholder="Dr. Rao"></div>
      </div>
      <div class="row">
        <div class="field"><label for="dDocPhone">Doctor's phone</label><input id="dDocPhone" inputmode="tel" value="${esc(elder.doctor_phone || "")}"></div>
        <div class="field"></div>
      </div>
      <div class="field"><label for="dAddr">Address</label><textarea id="dAddr" rows="2">${esc(elder.address || "")}</textarea></div>
      <div class="field"><label for="dNotes">Notes for the family</label>
        <textarea id="dNotes" rows="3" placeholder="For example: hard of hearing, keeps spare key with neighbour">${esc(elder.notes || "")}</textarea></div>
      <button class="btn" type="submit">Save details</button>
    </form>`;
  document.getElementById("dDob").addEventListener("change", e => { document.getElementById("dAge").textContent = ageFrom(e.target.value); });
  document.getElementById("detailsForm").addEventListener("submit", async e => {
    e.preventDefault();
    try {
      const updated = await api(`/elders/${elder.id}`, { method: "PATCH", body: {
        name: val("dName").trim(), language: val("dLang"), checkin_deadline: val("dTime"),
        date_of_birth: val("dDob") || null, doctor_name: val("dDoc"), doctor_phone: val("dDocPhone"),
        address: val("dAddr"), notes: val("dNotes"),
      } });
      toast("Details saved.");
      renderElderDetails(updated);
    } catch (err) { toast(err.message, true); }
  });
}

function caregiverForm(prefix, c = {}, order = 1) {
  return `
    <div class="row">
      <div class="field"><label for="${prefix}Name">Name</label><input id="${prefix}Name" value="${esc(c.name || "")}" required></div>
      <div class="field"><label for="${prefix}Rel">Relation</label><input id="${prefix}Rel" value="${esc(c.relation || "")}" placeholder="Son, neighbour..."></div>
    </div>
    <div class="row">
      <div class="field"><label for="${prefix}Phone">Mobile</label><input id="${prefix}Phone" inputmode="tel" value="${esc(c.phone ? c.phone.replace(/^\+91/, "") : "")}" required></div>
      <div class="field"><label for="${prefix}Email">Email for alerts</label><input id="${prefix}Email" type="email" value="${esc(c.email || "")}" placeholder="name@example.com"></div>
    </div>
    <div class="field" style="max-width:10rem"><label for="${prefix}Prio">Alert order</label>
      <input id="${prefix}Prio" type="number" min="1" max="10" value="${c.priority || order}"></div>`;
}

function readCaregiver(prefix) {
  return { name: val(`${prefix}Name`).trim(), relation: val(`${prefix}Rel`).trim(), phone: val(`${prefix}Phone`),
           email: val(`${prefix}Email`).trim(), priority: Number(val(`${prefix}Prio`)) || 1 };
}

async function renderCaregivers(elder) {
  const box = document.getElementById("caregivers");
  if (!box) return;  // they moved to another page
  box.innerHTML = `
    ${elder.contacts.length ? elder.contacts.map(c => `
      <div class="med">
        <div class="med-top">
          <div class="who"><span class="prio" title="Alerted ${c.priority === 1 ? "first" : "in order " + c.priority}">${c.priority}</span>
            <div><b>${esc(c.name)}</b>${c.relation ? ` <span class="muted">${esc(c.relation)}</span>` : ""}
              <small>${esc(c.phone)}</small><small>${c.email ? esc(c.email) : `<span class="warn-text">⚠ No email. Add one, or ${esc(c.name)} won't hear about SOS, falls or missed check-ins (SMS isn't set up yet).</span>`}</small></div></div>
          <button class="link" data-del="${c.id}" aria-label="Remove ${esc(c.name)}">Remove</button>
        </div>
        <details class="add stock-add"><summary>Edit</summary>
          <form data-edit="${c.id}">${caregiverForm(`e${c.id}`, c)}<button class="btn small" type="submit">Save</button></form>
        </details>
      </div>`).join("") : `<p class="empty">No caregivers yet. Add at least one person, or nobody will be alerted.</p>`}
    <p class="muted" style="font-size:.9rem;margin:.6rem 0 0">Number 1 is told first when a check-in is missed, then number 2, and so on. SOS and falls alert everyone at once.</p>
    <details class="add"><summary>Add a caregiver</summary>
      <form id="addCaregiver">${caregiverForm("n", {}, elder.contacts.length + 1)}<button class="btn small" type="submit">Add caregiver</button></form>
    </details>`;
  const reload = async () => { renderCaregivers(await api(`/elders/${elder.id}`)); };
  box.querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => {
    if (!confirm("Remove this caregiver? They will stop getting alerts.")) return;
    try { await api(`/elders/${elder.id}/contacts/${b.dataset.del}`, { method: "DELETE" }); toast("Caregiver removed."); reload(); }
    catch (err) { toast(err.message, true); }
  }));
  box.querySelectorAll("[data-edit]").forEach(f => f.addEventListener("submit", async e => {
    e.preventDefault();
    try { await api(`/elders/${elder.id}/contacts/${f.dataset.edit}`, { method: "PATCH", body: readCaregiver(`e${f.dataset.edit}`) }); toast("Saved."); reload(); }
    catch (err) { toast(err.message, true); }
  }));
  document.getElementById("addCaregiver").addEventListener("submit", async e => {
    e.preventDefault();
    const c = readCaregiver("n");
    try {
      await api(`/elders/${elder.id}/contacts`, { method: "POST", body: { ...c, relation: c.relation || null, email: c.email || null } });
      toast("Caregiver added."); reload();
    } catch (err) { toast(err.message, true); }
  });
}

// ---------- Voice reminders page ----------
// Languages a reminder can be given in (same list as app/languages.py)
const INDIAN_LANGS = new Set(["en", "hi", "kn", "ta", "te", "ml", "mr", "bn", "gu", "pa", "or", "as", "ur", "ne", "kok"]);
const REMINDER_LANGS = { en: "English", hi: "Hindi", kn: "Kannada", ta: "Tamil", te: "Telugu", ml: "Malayalam", mr: "Marathi",
  bn: "Bengali", gu: "Gujarati", pa: "Punjabi", or: "Odia", as: "Assamese", ur: "Urdu", ne: "Nepali", kok: "Konkani",
  ar: "Arabic", fr: "French", de: "German", es: "Spanish", pt: "Portuguese", it: "Italian", ru: "Russian",
  ja: "Japanese", "zh-CN": "Chinese (Simplified)", ms: "Malay" };
const VOICE_LANGS = REMINDER_LANGS;
const VOICE_KINDS = { custom: "My own message", checkin: "Daily check-in", medicine: "Medicine reminder" };
const DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const CALL_STATUS = { pending: "Waiting for their screen", spoken: "Said aloud, waiting for Done", done: "✓ Done tapped",
  repeated: "No reply, said again", ignored: "No reply, family told",
  // older phone-call entries
  logged: "Test (shown in the terminal)", calling: "Ringing", answered: "Answered", pressed_1: "Answered and pressed 1",
  no_answer: "No answer", failed: "Couldn't call", not_configured: "Calling service not set up" };
const CALL_GOOD = ["done", "answered", "pressed_1", "logged"], CALL_BAD = ["ignored", "repeated", "no_answer", "failed"];

function daysText(days) {
  if (days.length === 7) return "Every day";
  if (days.join() === "0,1,2,3,4") return "Weekdays";
  return days.map(d => DAY_NAMES[d]).join(", ");
}

const DELIVERY = {
  voice: { icon: "🔊", name: "Voice", hint: "The whole message is read aloud" },
  text: { icon: "📝", name: "Text", hint: "The whole message is shown in big letters, with a ring" },
};
const MAX_RECORD_SECONDS = 60;
const recordingCache = new Map();  // reminder id -> blob URL

// Recordings need the login token, so fetch them and play from a local blob URL
async function recordingUrl(elderId, reminderId, fresh = false) {
  if (!fresh && recordingCache.has(reminderId)) return recordingCache.get(reminderId);
  const res = await fetch(`/elders/${elderId}/voice/reminders/${reminderId}/recording`,
    { headers: { Authorization: "Bearer " + store.get("token") } });
  if (!res.ok) throw new Error("Couldn't load the recording.");
  const url = URL.createObjectURL(await res.blob());
  recordingCache.set(reminderId, url);
  return url;
}

function whenText(r) {
  const times = r.times.map(t => fmtDeadline(t)).join(", ");
  if (r.once_date) {
    const d = new Date(r.once_date + "T00:00:00").toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
    return `Once on ${d} at ${times}`;
  }
  return `${times}, ${daysText(r.days)}`;
}

const langOptions = (selected) => `
  <optgroup label="Indian languages">${Object.entries(REMINDER_LANGS).filter(([k]) => INDIAN_LANGS.has(k))
    .map(([k, v]) => `<option value="${k}" ${k === selected ? "selected" : ""}>${v}</option>`).join("")}</optgroup>
  <optgroup label="Other languages">${Object.entries(REMINDER_LANGS).filter(([k]) => !INDIAN_LANGS.has(k))
    .map(([k, v]) => `<option value="${k}" ${k === selected ? "selected" : ""}>${v}</option>`).join("")}</optgroup>`;

// Reads times written any common way: "18:34", "6:34pm", "6:34 PM", "18:34pm", "8 am", "8.30".
// Returns ["18:34", ...] (24-hour), or null after telling the person which entry it couldn't read.
function parseTimes(raw) {
  const parts = raw.split(",").map(p => p.trim()).filter(Boolean);
  if (!parts.length) { toast("Add at least one time, like 8:00 am.", true); return null; }
  const out = [];
  for (const p of parts) {
    const m = p.toLowerCase().replace(/\s+/g, "").match(/^(\d{1,2})(?:[:.](\d{2}))?(am|pm|a\.m\.|p\.m\.)?$/);
    let h = m ? Number(m[1]) : NaN;
    const min = m && m[2] ? Number(m[2]) : 0, ap = m && m[3] ? m[3][0] : null;
    if (m && ap === "p" && h < 12) h += 12;  // 6:34pm -> 18:34 (18:34pm stays 18:34)
    if (m && ap === "a" && h === 12) h = 0;  // 12:15am -> 00:15
    if (!m || h > 23 || min > 59 || (ap && Number(m[1]) === 0)) {
      toast(`“${p}” isn't a time I can read. Try 8:00 am, 6:30 pm or 18:30.`, true);
      document.getElementById("vTimes")?.focus();
      return null;
    }
    out.push(`${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}`);
  }
  return [...new Set(out)];
}

async function renderVoicePage() {
  const elder = await famPage("voice", e => `
    <div class="page">
      <h1>Reminders for ${esc(e.name)}</h1>
      <p class="muted">Type or record what ${esc(e.name)} should be reminded about. At the time you choose, their phone reads the whole message aloud
        or shows it in big letters, in ${esc(e.name)}'s language, with a big green Done button. If they don't tap it, it's repeated after 10 minutes, then the first caregiver is told.</p>
      <div class="tip">📱 <b>On ${esc(e.name)}'s phone:</b> log in as ${esc(e.name)}, tap <b>“Turn on spoken reminders”</b> once and allow notifications.
        Reminders come up while that screen is open; when the phone is locked, a notification wakes it and opens the app when tapped.</div>
      <div class="panel" id="voiceList"></div>
      <section><h2>Recent reminders</h2><div class="panel" id="voiceCalls"></div></section>
    </div>`);
  if (elder) { renderVoiceReminders(elder); renderVoiceCalls(elder); }
}

async function renderVoiceReminders(elder) {
  const box = document.getElementById("voiceList");
  if (!box) return;  // they moved to another page
  let reminders;
  try { reminders = await api(`/elders/${elder.id}/voice/reminders`); } catch (err) { toast(err.message, true); return; }
  const defLang = REMINDER_LANGS[elder.language] ? elder.language : "en";
  const today = new Date().toISOString().slice(0, 10);
  const name = esc(elder.name);
  const deliveryOf = r => (r.delivery === "text" ? "text" : "voice");
  box.innerHTML = `
    ${reminders.length ? reminders.map(r => `
      <div class="med reminder ${r.is_active ? "" : "paused"}">
        <div class="med-top">
          <div><b>${esc(r.label)}</b>
            <span class="tag">${DELIVERY[deliveryOf(r)].icon} ${DELIVERY[deliveryOf(r)].name}</span>
            <span class="tag">${esc(REMINDER_LANGS[r.language] || r.language)}</span>
            <small>${whenText(r)}${r.is_active ? "" : r.once_date ? ", finished" : ", paused"}</small>
            ${r.has_recording && deliveryOf(r) === "voice"
              ? `<p class="preview">🎙️ Your recorded voice is played${r.preview !== r.label ? ` (text: “${esc(r.preview)}”)` : ""}</p>`
              : `<p class="preview">“${esc(r.preview)}”</p>`}
            ${r.kind === "custom" && r.message && r.message !== r.preview ? `<small class="muted">You typed: “${esc(r.message)}”</small>` : ""}
            ${r.kind !== "custom" ? `<small class="muted">${VOICE_KINDS[r.kind]} (ready-made message)</small>` : ""}</div>
          <button class="link" data-delvoice="${r.id}" aria-label="Remove ${esc(r.label)}">Remove</button>
        </div>
        <div class="voice-actions">
          <label class="inline-select"><span class="sr-only">How ${name} gets it</span>
            <select data-delivery="${r.id}">${Object.entries(DELIVERY).map(([k, d]) =>
              `<option value="${k}" ${k === deliveryOf(r) ? "selected" : ""}>${d.icon} ${d.name}</option>`).join("")}</select></label>
          <button class="btn ghost small" data-play="${r.id}">▶ Preview</button>
          <button class="btn ghost small" data-testcall="${r.id}">📱 Send to ${name}'s phone now</button>
          ${r.once_date && !r.is_active ? "" : `<button class="btn ghost small" data-toggle="${r.id}" data-on="${r.is_active}">${r.is_active ? "Pause" : "Turn on"}</button>`}
        </div>
      </div>`).join("") : `<p class="empty">No reminders yet. Add one below.</p>`}
    <details class="add" ${reminders.length ? "" : "open"}><summary>Add a reminder</summary>
      <form id="addVoice" novalidate>
        <div class="field"><label for="vMsg">What should we remind ${name}?</label>
          <textarea id="vMsg" rows="3" maxlength="500" placeholder="Please take your BP tablet after breakfast."></textarea></div>
        <div class="recorder" id="recorder">
          <button class="btn ghost small" type="button" id="recBtn">🎤 Or record your voice</button>
          <span class="rec-time hidden" id="recTime" aria-live="polite"></span>
          <audio id="recPlayer" controls class="hidden"></audio>
          <button class="link hidden" type="button" id="recDelete">Remove recording</button>
        </div>

        <div class="row">
          <div class="field"><label for="vSrc">I'm typing in</label><select id="vSrc">${langOptions("en")}</select></div>
          <div class="field"><label for="vLang">${name}'s language</label><select id="vLang">${langOptions(defLang)}</select></div>
        </div>
        <div class="translate-box hidden" id="vTransBox">
          <div class="voice-actions"><button class="btn ghost small" type="button" id="vTranslate">🌐 Translate</button>
            <span class="muted" id="vTransNote"></span></div>
          <div class="field hidden" id="vTransField"><label for="vTrans">What ${name} will get. Check it, and correct it if needed.</label>
            <textarea id="vTrans" rows="3" maxlength="1500"></textarea></div>
        </div>

        <fieldset class="delivery two"><legend>How should ${name} get it?</legend>
          ${Object.entries(DELIVERY).map(([k, d]) => `
            <label class="delivery-pick">
              <input type="radio" name="vDelivery" value="${k}" ${k === "voice" ? "checked" : ""}>
              <span class="d-icon" aria-hidden="true">${d.icon}</span>
              <span><b>${d.name}</b><small id="hint-${k}">${d.hint}</small></span>
            </label>`).join("")}
        </fieldset>

        <fieldset class="when"><legend>When?</legend>
          <label class="day-pick"><input type="radio" name="vWhen" value="repeat" checked> Repeat</label>
          <label class="day-pick"><input type="radio" name="vWhen" value="once"> Just once</label>
        </fieldset>
        <div class="row">
          <div class="field"><label for="vTimes">Time(s)</label><input id="vTimes" placeholder="8:00 am, 9:30 pm" required>
            <small class="muted" id="vTimesHint">Like 8:00 am, 6:30 pm or 18:30. Separate more than one with commas.</small></div>
          <div class="field hidden" id="vDateField"><label for="vDate">Date</label><input type="date" id="vDate" min="${today}" value="${today}"></div>
        </div>
        <fieldset class="days" id="vDays"><legend>Days</legend>
          ${DAY_NAMES.map((d, i) => `<label class="day-pick"><input type="checkbox" value="${i}" checked> ${d}</label>`).join("")}</fieldset>

        <div class="voice-actions">
          <button class="btn ghost small" type="button" id="vPreview">▶ Preview</button>
          <button class="btn small" type="submit" id="vSave">Save reminder</button>
        </div>
      </form>
    </details>`;

  const reload = () => { renderVoiceReminders(elder); renderVoiceCalls(elder); };
  const form = document.getElementById("addVoice");
  const chosen = () => form.querySelector("input[name=vDelivery]:checked").value;
  const msgBox = document.getElementById("vMsg"), transBox = document.getElementById("vTransBox");
  const transField = document.getElementById("vTransField"), trans = document.getElementById("vTrans");
  const transNote = document.getElementById("vTransNote"), transBtn = document.getElementById("vTranslate");
  let translatedFor = null;  // the message + languages the current translation belongs to

  const needsTranslation = () => val("vSrc") !== val("vLang");
  const updateTranslateUi = () => {
    transBox.classList.toggle("hidden", !needsTranslation());
    transBtn.textContent = `🌐 Translate to ${REMINDER_LANGS[val("vLang")]}`;
    const key = `${msgBox.value.trim()}|${val("vSrc")}|${val("vLang")}`;
    if (translatedFor && translatedFor !== key) {  // the message or languages changed: translation is out of date
      translatedFor = null; trans.value = ""; transField.classList.add("hidden");
      transNote.textContent = "Translate again after changing the message.";
    }
  };
  ["vSrc", "vLang"].forEach(id => document.getElementById(id).addEventListener("change", updateTranslateUi));
  msgBox.addEventListener("input", updateTranslateUi);
  updateTranslateUi();

  async function doTranslate() {
    const text = msgBox.value.trim();
    if (!text) { toast("Type the message first.", true); return false; }
    transBtn.disabled = true; transNote.textContent = "Translating…";
    try {
      const t = await api(`/elders/${elder.id}/voice/translate`, { method: "POST",
        body: { text, source: val("vSrc"), target: val("vLang") } });
      trans.value = t.text; transField.classList.remove("hidden");
      translatedFor = `${text}|${val("vSrc")}|${val("vLang")}`;
      transNote.textContent = t.provider === "bhashini" ? "Translated by Bhashini" : "Translated by MyMemory";
      return true;
    } catch (err) {
      transNote.textContent = "";
      transField.classList.remove("hidden");
      toast(err.message, true);
      return false;
    } finally { transBtn.disabled = false; }
  }
  transBtn.addEventListener("click", doTranslate);

  // Repeat or just once
  form.querySelectorAll("input[name=vWhen]").forEach(r => r.addEventListener("change", () => {
    const once = form.querySelector("input[name=vWhen]:checked").value === "once";
    document.getElementById("vDateField").classList.toggle("hidden", !once);
    document.getElementById("vDays").classList.toggle("hidden", once);
  }));

  // ---- Recording your voice ----
  let recorder = null, chunks = [], recBlob = null, timer = null;
  const recBtn = document.getElementById("recBtn"), recTime = document.getElementById("recTime");
  const player = document.getElementById("recPlayer"), recDelete = document.getElementById("recDelete");
  const textRadio = form.querySelector("input[name=vDelivery][value=text]");
  const setRecordingUi = has => {
    player.classList.toggle("hidden", !has); recDelete.classList.toggle("hidden", !has);
    recBtn.textContent = has ? "🎤 Record again" : "🎤 Or record your voice";
    document.getElementById("hint-voice").textContent = has ? "Your recording is played" : DELIVERY.voice.hint;
    textRadio.disabled = has;  // a recording is heard, not read
    if (has) form.querySelector("input[name=vDelivery][value=voice]").checked = true;
  };
  recDelete.addEventListener("click", () => { recBlob = null; player.removeAttribute("src"); setRecordingUi(false); });
  recBtn.addEventListener("click", async () => {
    if (recorder && recorder.state === "recording") { recorder.stop(); return; }
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast("This browser can't record. Try Chrome.", true);
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
    catch { return toast("Please allow the microphone to record.", true); }
    const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg"].find(t => MediaRecorder.isTypeSupported(t)) || "";
    recorder = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
    chunks = [];
    recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = () => {
      clearInterval(timer);
      stream.getTracks().forEach(t => t.stop());
      recBtn.classList.remove("recording"); recTime.classList.add("hidden");
      if (chunks.length) {
        recBlob = new Blob(chunks, { type: (recorder.mimeType || "audio/webm").split(";")[0] });
        player.src = URL.createObjectURL(recBlob);
        setRecordingUi(true);
      }
    };
    recorder.start();
    let secs = 0;
    recBtn.textContent = "⏹ Stop recording"; recBtn.classList.add("recording");
    recTime.textContent = "Recording… 0:00"; recTime.classList.remove("hidden");
    timer = setInterval(() => {
      secs += 1;
      recTime.textContent = `Recording… 0:${String(secs).padStart(2, "0")} (up to 1:00)`;
      if (secs >= MAX_RECORD_SECONDS) recorder.stop();
    }, 1000);
  });

  // ---- Preview: as the parent will get it ----
  const finalText = () => (needsTranslation() && trans.value.trim()) || msgBox.value.trim();
  document.getElementById("vPreview").addEventListener("click", async () => {
    if (chosen() === "voice" && recBlob) { chime().then(() => player.play()); return; }
    if (!msgBox.value.trim()) return toast("Type the message first.", true);
    if (needsTranslation() && !trans.value.trim() && !(await doTranslate())) return;
    if (chosen() === "text") { chime(); return toast(`${elder.name} will see: “${finalText()}”`); }
    chime().then(() => say(finalText(), val("vLang")));
  });

  // ---- Save ----
  form.addEventListener("submit", async e => {
    e.preventDefault();
    const once = form.querySelector("input[name=vWhen]:checked").value === "once";
    const days = [...form.querySelectorAll("#vDays input:checked")].map(i => Number(i.value));
    const times = parseTimes(val("vTimes"));
    if (times === null) return;  // parseTimes already explained what's wrong
    const message = msgBox.value.trim();
    if (!message && !recBlob) return toast("Type the message, or record your voice.", true);
    if (!once && !days.length) return toast("Choose at least one day.", true);
    if (once && !val("vDate")) return toast("Choose the date.", true);
    if (message && needsTranslation() && !trans.value.trim()) {
      await doTranslate();  // translate now; if it fails, the original words are used
    }
    const label = message ? message.slice(0, 40) + (message.length > 40 ? "…" : "") : "Voice message";
    const btn = document.getElementById("vSave");
    btn.disabled = true;
    try {
      const r = await api(`/elders/${elder.id}/voice/reminders`, { method: "POST", body: {
        label, kind: "custom", message: message || null, source_language: val("vSrc"), language: val("vLang"),
        translated: needsTranslation() ? (trans.value.trim() || null) : null,
        times, days: once ? [0, 1, 2, 3, 4, 5, 6] : days, once_date: once ? val("vDate") : null,
        delivery: chosen(), with_recording: !!recBlob } });
      if (recBlob) {
        const res = await fetch(`/elders/${elder.id}/voice/reminders/${r.id}/recording`, {
          method: "PUT", headers: { Authorization: "Bearer " + store.get("token"), "Content-Type": recBlob.type || "audio/webm" }, body: recBlob });
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Couldn't save the recording.");
      }
      toast("Reminder saved."); reload();
    } catch (err) { toast(err.message, true); btn.disabled = false; }
  });

  // ---- The list ----
  box.querySelectorAll("[data-delvoice]").forEach(b => b.addEventListener("click", async () => {
    if (!confirm("Remove this reminder?")) return;
    try { await api(`/elders/${elder.id}/voice/reminders/${b.dataset.delvoice}`, { method: "DELETE" }); toast("Removed."); reload(); }
    catch (err) { toast(err.message, true); }
  }));
  box.querySelectorAll("[data-toggle]").forEach(b => b.addEventListener("click", async () => {
    try {
      await api(`/elders/${elder.id}/voice/reminders/${b.dataset.toggle}`, { method: "PATCH", body: { is_active: b.dataset.on !== "true" } });
      reload();
    } catch (err) { toast(err.message, true); }
  }));
  box.querySelectorAll("[data-delivery]").forEach(s => s.addEventListener("change", async () => {
    try {
      await api(`/elders/${elder.id}/voice/reminders/${s.dataset.delivery}`, { method: "PATCH", body: { delivery: s.value } });
      toast(`Now: ${DELIVERY[s.value].name}.`); reload();
    } catch (err) { toast(err.message, true); }
  }));
  box.querySelectorAll("[data-play]").forEach(b => b.addEventListener("click", async () => {
    const r = reminders.find(x => x.id === Number(b.dataset.play));
    if (deliveryOf(r) === "voice" && r.has_recording) {
      try { const a = new Audio(await recordingUrl(elder.id, r.id, true)); await chime(); a.play(); }
      catch (err) { toast(err.message, true); }
      return;
    }
    if (deliveryOf(r) === "text") { chime(); return toast(`${elder.name} will see: “${r.preview}”`); }
    if (!window.speechSynthesis) return toast("This browser can't speak. Try Chrome.", true);
    if (r.language !== "en" && !voiceFor(r.language)) toast(`This computer may not have a ${REMINDER_LANGS[r.language]} voice; phones usually do.`);
    chime().then(() => say(r.preview, r.language));
  }));
  box.querySelectorAll("[data-testcall]").forEach(b => b.addEventListener("click", async () => {
    b.disabled = true;
    try {
      await api(`/elders/${elder.id}/voice/reminders/${b.dataset.testcall}/test`, { method: "POST" });
      toast(`Sent. ${elder.name}'s screen will show it within 30 seconds.`);
      renderVoiceCalls(elder);
    } catch (err) { toast(err.message, true); }
    b.disabled = false;
  }));
}

async function renderVoiceCalls(elder) {
  const box = document.getElementById("voiceCalls");
  if (!box) return;  // they moved to another page
  let calls;
  try { calls = await api(`/elders/${elder.id}/voice/calls?days=7`); } catch { return; }
  box.innerHTML = calls.length ? `<ul class="dose-list">${calls.slice(0, 20).map(c => `
    <li class="dose ${CALL_BAD.includes(c.status) ? "missed" : (CALL_GOOD.includes(c.status) ? "taken" : "")}">
      <span class="dose-time">${dayOf(c.created_at)}<br><small class="muted">${timeOf(c.created_at)}</small></span>
      <span class="dose-what">${c.attempt === 0 ? "Test" : c.attempt === 2 ? "Said again" : "Reminder"}${c.scheduled_time ? ` (${fmtDeadline(c.scheduled_time.slice(0, 5))})` : ""}
        <small>${VOICE_LANGS[c.language] || c.language}: "${esc(c.message.slice(0, 90))}${c.message.length > 90 ? "..." : ""}"</small></span>
      <span class="dose-status">${CALL_STATUS[c.status] || esc(c.status)}</span>
    </li>`).join("")}</ul>` : `<p class="empty">No reminders in the last 7 days.</p>`;
}

// ---------- Notifications page (the bell) ----------
const NOTIF_FILTERS = {
  all: ["All", () => true],
  open: ["Needs attention", a => a.status !== "resolved"],
  emergency: ["Emergencies", a => ["sos", "fall", "missed_checkin"].includes(a.type)],
  medicine: ["Medicines", a => ["missed_medicine", "low_stock", "out_of_stock"].includes(a.rule)],
  wellbeing: ["Wellbeing", a => ["low_mood", "poor_sleep", "repeated_pain"].includes(a.rule)],
  calls: ["Voice reminders", a => a.rule === "voice_unanswered"],
};

async function renderNotificationsPage() {
  const elder = await famPage("notifications", () => `
    <div class="page">
      <h1>Notifications</h1>
      <p class="muted">Every alert in one place: emergencies, missed check-ins, medicines, wellbeing and calls.</p>
      <div class="chips" role="tablist">${Object.entries(NOTIF_FILTERS).map(([k, [label]], i) =>
        `<button class="chip" role="tab" data-filter="${k}" aria-selected="${i === 0}">${label}</button>`).join("")}</div>
      <div id="notifList"></div>
    </div>`);
  if (!elder) return;
  let filter = "all", data;
  const list = document.getElementById("notifList");
  const nameFor = to => (elder.contacts.find(c => c.phone === to || c.email === to) || {}).name || (to === elder.phone ? elder.name : to);
  function draw() {
    const items = data.items.filter(NOTIF_FILTERS[filter][1]);
    list.innerHTML = items.length
      ? items.map(a => alertCard(a, nameFor, { elderName: a.elder_name, unread: a.unread })).join("")
      : `<div class="panel empty">Nothing here. You're all caught up.</div>`;
    wireAlertActions(list, load);
  }
  async function load() {
    try { data = await api("/notifications?limit=200"); } catch (err) { toast(err.message, true); return; }
    draw();
    if (data.unread) { api("/notifications/seen", { method: "POST" }).then(() => setBell(0)).catch(() => {}); }
  }
  document.querySelectorAll(".chip").forEach(c => c.addEventListener("click", () => {
    filter = c.dataset.filter;
    document.querySelectorAll(".chip").forEach(x => x.setAttribute("aria-selected", x === c));
    draw();
  }));
  await load();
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
