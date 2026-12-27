/* Twiggy web client: browse and order by hand, or chat with Genie (SSE stream + tool trace).
   Both use the same cart, the same server-side checks and the same live tracking.
   Text from the server is always inserted with textContent, never as HTML. */
"use strict";
const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = { veg: "Vegetarian", jain: "Jain", eggetarian: "Eggetarian", nonveg: "Non-vegetarian", everything: "Everything" };
const dietWord = () => (me.diet === "everything" ? "all" : DIETS[me.diet].toLowerCase()); // "Showing all food in Delhi"
const ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];
const STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const STATUS = { PLACED: "Order placed", ACCEPTED: "Accepted by the restaurant", PREPARING: "Being prepared", OUT_FOR_DELIVERY: "Out for delivery", DELIVERED: "Delivered", CANCELLED: "Cancelled" };
const FOOD = { veg: "Vegetarian", egg: "Contains egg", nonveg: "Non-vegetarian" };
/* ideas for the time of day (bonus) */
const MOMENTS = [
  [5, "Late-night cravings?", ["Something spicy under ₹300", "Egg fried rice", "My usual"]],
  [11, "What's for breakfast?", ["Idli sambar", "A masala dosa under ₹300", "My usual"]],
  [16, "What's for lunch?", ["A light lunch under ₹300", "Veg biryani", "My usual"]],
  [19, "Time for a snack?", ["Pani puri", "Vada pav within 40 minutes", "Kuch meetha chahiye"]],
  [23, "What's for dinner?", ["Something spicy under ₹300", "A paneer dish and a gulab jamun", "My usual"]],
  [24, "Late-night cravings?", ["Something spicy under ₹300", "Egg fried rice", "My usual"]],
];
const moment = () => MOMENTS.find(([until]) => new Date().getHours() < until);

const $ = (s) => document.querySelector(s);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const add = (parent, ...kids) => { parent.append(...kids.filter(Boolean)); return parent; };
const rupees = (n) => "₹" + Math.round(n);
const pic = (svg, cls = "pic") => { const s = el("span", cls); s.innerHTML = svg; return s; }; // svg comes from art.js only
/* A real photo from web/photos/<dish-name>.jpg covers the drawing when the file exists. */
const PHOTO_TYPES = ["jpg", "jpeg", "png", "webp"], photoUrls = {}; // dish -> url, or "" when there is no photo
const photoName = (dish) => dish.toLowerCase().replace(/\s*\(.*\)$/, "").replace(/[^a-z0-9]+/g, "-");
function withPhoto(box, dish) {
  const key = photoName(dish), img = el("img", "photo"); let n = 0;
  if (photoUrls[key] === "") return box;
  const next = () => { if (n < PHOTO_TYPES.length) img.src = `/photos/${key}.${PHOTO_TYPES[n++]}`; else photoUrls[key] = ""; };
  img.alt = ""; img.onerror = next;
  img.onload = () => { photoUrls[key] = img.src; box.classList.add("has-photo"); box.prepend(img); };
  if (photoUrls[key]) img.src = photoUrls[key]; else next();
  return box;
}
const button = (cls, text, onclick) => { const b = el("button", cls, text); b.type = "button"; b.onclick = onclick; return b; };

const ICONS = {
  mic: "M12 15a3 3 0 0 0 3-3V6a3 3 0 0 0-6 0v6a3 3 0 0 0 3 3ZM6 11v1a6 6 0 0 0 12 0v-1M12 18v3",
  close: "M6 6l12 12M18 6L6 18", expand: "M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7",
  bike: "M6 19a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5ZM18 19a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5ZM8.500 16.500h7L14 7h3M3 12h6l1.500 4.500M3 8h5v4H3Z",
  link: "M10 14a4 4 0 0 0 6 .4l3-3a4 4 0 0 0-5.700-5.700l-1 1M14 10a4 4 0 0 0-6-.4l-3 3a4 4 0 0 0 5.700 5.700l1-1",
  leaf: "M4 20C3 9 9 4 20 4c0 11-6 17-14 15M4 21c1-7 5-10 9-12", pin: "M12 21s7-6.2 7-11.5A7 7 0 0 0 5 9.500C5 14.800 12 21 12 21ZM12 12a2.500 2.500 0 1 0 0-5 2.500 2.500 0 0 0 0 5Z",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM20 20l-4-4", home: "M4 11l8-7 8 7v9h-5v-6H9v6H4Z", chat: "M4 5h16v11H10l-5 4v-4H4Z", bag: "M6 8h12l1 12H5ZM9 8a3 3 0 0 1 6 0",
  cart: "M3 4h3l2 11h10l2-8H7M10 20h.01M17 20h.01", user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21c0-5 4-7 8-7s8 2 8 7", star: "M12 2l3 7 7 .600-5.300 4.700 1.600 7.200L12 17.500 5.700 21.500l1.600-7.200L2 9.600 9 9Z", back: "M15 5l-7 7 7 7",
};
const icon = (name) => { const s = el("span"); s.innerHTML = `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${ICONS[name]}"/></svg>`; return s.firstChild; };
const foodMark = (type) => { const m = el("span", "food " + type); m.title = FOOD[type]; m.setAttribute("role", "img"); m.setAttribute("aria-label", FOOD[type]); return m; };
const rating = (value) => add(el("span", "rate"), icon("star"), value.toFixed(1));

let token = localStorage.getItem("twiggy_token");
let sessionId = localStorage.getItem("twiggy_session");
let busy = false;
let me = null;
let cart = { items: [], restaurants: [], item_count: 0, total: 0 };
const orders = {}; // order_id -> latest state

let toastTimer = 0;
function toast(text) { const t = $("#toast"); t.textContent = text; t.hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4500); }

async function api(path, body, auth = true, method = "POST") {
  const r = await fetch(path, {
    method, headers: { "Content-Type": "application/json", ...(auth ? { Authorization: "Bearer " + token } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && auth) logout();
    throw new Error((data.error && data.error.message) || "Request failed (" + r.status + ")");
  }
  return data;
}
const get = (path) => api(path, null, true, "GET");

/* ---------- sign in and profile ---------- */
function profileFields(box) {
  const field = (label, control) => add(el("label", null, label), control);
  const select = (name, options) => { const s = el("select"); s.name = name; options.forEach(([v, t]) => { const o = el("option", null, t); o.value = v; s.append(o); }); return s; };
  const input = (name, type, extra) => Object.assign(el("input"), { name, type, ...extra });
  const checks = el("div", "checks");
  ALLERGENS.forEach((a) => add(checks, add(el("label"), input("allergen", "checkbox", { value: a }), el("span", null, a.replace("_", " ")))));
  add(box,
    add(el("div", "row"), field("City", select("city", CITIES.map((c) => [c, c]))), field("Diet", select("diet", Object.entries(DIETS))), field("Budget ₹", input("budget", "number", { min: 0, max: 100000, value: 500 }))),
    field("Delivery address", input("address_text", "text", { placeholder: "Flat, street, area", maxLength: 255 })),
    add(el("fieldset"), el("legend", null, "Allergic to"), checks));
}
function readProfile(form) {
  const f = new FormData(form);
  return { name: (f.get("name") || "").trim(), diet: f.get("diet"), city: f.get("city"), budget: Number(f.get("budget") || 0) || null, address_text: (f.get("address_text") || "").trim(), allergens: f.getAll("allergen") };
}

const invited = () => location.hash.startsWith("#/g/");
let tab = "signup";
function setupAuth() {
  document.querySelectorAll(".profile-fields").forEach(profileFields);
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
    tab = b.dataset.tab;
    document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $("#f-email").hidden = tab === "demo";
    document.querySelectorAll("#f-email input").forEach((i) => { i.disabled = tab === "demo"; });
    $("#f-profile").hidden = tab === "login"; $("#f-name").hidden = tab === "login";
    const nameBox = $("#f-name input"); nameBox.disabled = tab === "login"; nameBox.required = tab === "signup" || (tab === "demo" && invited());
    $("#authBtn").textContent = { signup: "Create account", login: "Log in", demo: invited() ? "Join as guest" : "Start demo" }[tab];
    $("#authErr").textContent = "";
  }));
  if (invited()) { $("#invite").hidden = false; const guest = $("[data-tab=demo]"); guest.textContent = "Join as guest"; guest.click(); }
  $("#authForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = new FormData(e.target), profile = readProfile(e.target), login = { email: f.get("email"), password: f.get("password") };
    try {
      let r;
      if (tab === "signup") r = await api("/api/auth/signup", { ...login, profile }, false);
      else if (tab === "login") r = await api("/api/auth/login", login, false);
      else {
        // the token endpoint accepts only these four fields; the name and address are saved on the profile afterwards
        const { name, address_text, ...demo } = profile, extra = { ...(name && { name }), ...(address_text && { address_text }) };
        r = await api("/api/eval/token", demo, false);
        token = r.token;
        if (Object.keys(extra).length) await api("/api/me", extra, true, "PUT");
      }
      token = r.token; localStorage.setItem("twiggy_token", token);
      localStorage.removeItem("twiggy_session"); sessionId = null;
      start();
    } catch (err) { $("#authErr").textContent = err.message; }
  });

  const openProfile = () => {
    const f = $("#profileForm");
    f.elements.name.value = me.first_name ? me.name : ""; f.city.value = me.city; f.diet.value = me.diet; f.budget.value = me.budget ?? ""; f.address_text.value = me.address_text;
    f.querySelectorAll("[name=allergen]").forEach((c) => { c.checked = me.allergens.includes(c.value); });
    $("#profileErr").textContent = ""; $("#profile").showModal();
  };
  $("#placeBtn").onclick = openProfile; $("#meBtn").onclick = openProfile;
  $("#profileClose").onclick = () => $("#profile").close();
  $("#logout").onclick = logout;
  $("#profileForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const p = readProfile(e.target);
    if (!p.address_text) delete p.address_text;
    try { me = await api("/api/me", p, true, "PUT"); $("#profile").close(); showProfile(); refreshCart(); route(); toast("Saved. Restaurants and dishes now match your preferences."); }
    catch (err) { $("#profileErr").textContent = err.message; }
  });
}
function logout() { localStorage.removeItem("twiggy_token"); localStorage.removeItem("twiggy_session"); token = null; location.hash = ""; location.reload(); }

const comma = () => (me && me.first_name ? ", " + me.first_name : ""); // "Hello, Harshitha" or just "Hello"
function showProfile() {
  $("#hello").textContent = `Hello${comma()}! 👋`; $("#hello").hidden = !me.first_name;
  $("#placeCity").textContent = me.city; $("#placeText").textContent = me.address_text;
  $("#heroNote").textContent = `Showing ${dietWord()} food in ${me.city}` + (me.allergens.length ? `, without ${me.allergens.map((a) => a.replace("_", " ")).join(", ")}.` : ".");
}

async function start() {
  try { me = await get("/api/me"); } catch (e) { if (token) toast("Can't reach Twiggy. Check that the server is running, then refresh."); return; }
  $("#auth").hidden = true; $("#app").hidden = false;
  showProfile(); route();
  await Promise.all([refreshCart(), loadOrders(), loadHistory(), loadMyGroup()]);
  listenOrderEvents();
}

/* ---------- pages ---------- */
function showTrackCard() { $("#trackCard").hidden = document.body.dataset.page === "orders" || !Object.values(orders).some(isActive); }
function route() {
  if (!me) return;
  const [, page = "", id = ""] = location.hash.split("/");
  const name = page === "r" ? "restaurant" : ["genie", "orders", "cart", "connect"].includes(page) ? page : page === "g" ? "group" : "home";
  ["home", "restaurant", "genie", "orders", "connect", "group"].forEach((v) => { $("#view-" + v).hidden = v !== name; });
  $("#hero").hidden = name !== "home" || !!filters.query;
  document.body.dataset.page = name; showTrackCard();
  if (name === "genie") chatOpen = false; // the full page takes over the same conversation
  drawChatWindow();
  $("#layout").classList.toggle("show-rail", name === "cart");
  if (name === "cart") $("#view-home").hidden = false; // on wide screens the cart is always beside the page
  document.querySelectorAll("[data-nav]").forEach((a) => { if (a.dataset.nav === (name === "restaurant" ? "home" : name)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  if (name === "home" || name === "cart") loadRestaurants();
  if (name === "connect") drawConnect();
  if (name === "group") openGroup(id); else groupCode = "";
  if (name === "restaurant") openRestaurant(id);
  if (name === "genie") { scroll(); if (matchMedia("(min-width:901px)").matches) $("#input").focus({ preventScroll: true }); }
  scrollTo(0, 0);
}

/* ---------- connect an AI app over MCP ---------- */
const mcpUrl = () => location.origin + "/mcp";
const MCP_APPS = {
  Cursor: {
    how: () => "Click the button and approve it in Cursor. Or paste this into the mcp.json file in the .cursor folder of your user folder.",
    config: (t) => JSON.stringify({ mcpServers: { twiggy: { url: mcpUrl(), headers: { Authorization: "Bearer " + t } } } }, null, 2),
  },
  "Claude Desktop": {
    how: () => "Needs Node.js. In Claude Desktop open Settings, Developer, Edit Config. Paste this, save, then restart Claude.",
    // the header goes through env: arguments with spaces break on Windows
    config: (t) => JSON.stringify({ mcpServers: { twiggy: { command: "npx", args: ["-y", "mcp-remote", mcpUrl(), "--header", "Authorization:${AUTH_HEADER}"], env: { AUTH_HEADER: "Bearer " + t } } } }, null, 2),
  },
  "Claude Code": {
    how: () => "Run this in a terminal, then start Claude Code in the same folder.",
    config: (t) => `claude mcp add --transport http twiggy ${mcpUrl()} --header "Authorization: Bearer ${t}"`,
  },
  "Other app": {
    how: () => "Choose the Streamable HTTP transport and enter this address and header.",
    config: (t) => `URL: ${mcpUrl()}\nAuthorization: Bearer ${t}`,
  },
};
let mcpApp = "Cursor";
function drawConnect() {
  const chips = $("#mcpApps"), app = MCP_APPS[mcpApp]; chips.textContent = "";
  Object.keys(MCP_APPS).forEach((name) => { const b = button("chip", name, () => { mcpApp = name; drawConnect(); }); b.setAttribute("aria-pressed", name === mcpApp); add(chips, b); });
  $("#mcpHow").textContent = app.how();
  $("#mcpConfig").textContent = app.config("tw_••••••••");
  const install = $("#mcpInstall"); install.hidden = mcpApp !== "Cursor";
  const server = { url: mcpUrl(), headers: { Authorization: "Bearer " + token } };
  install.href = "cursor://anysphere.cursor-deeplink/mcp/install?name=twiggy&config=" + encodeURIComponent(btoa(JSON.stringify(server)));
  $("#mcpCopy").onclick = async () => {
    try { await navigator.clipboard.writeText(app.config(token)); toast("Copied, with your token included."); }
    catch (_) { $("#mcpConfig").textContent = app.config(token); getSelection().selectAllChildren($("#mcpConfig")); toast("Press Ctrl+C to copy the selected text."); }
  };
  $("#mcpTest").onclick = testMcp;
}
async function mcpCall(method, params) {
  const r = await fetch("/mcp", {
    method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream", Authorization: "Bearer " + token },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
  });
  const body = r.ok ? await r.json() : null;
  if (!body || body.error) throw new Error(body ? body.error.message : "HTTP " + r.status);
  return body.result;
}
async function testMcp() {
  const out = $("#mcpResult"), b = $("#mcpTest"); b.disabled = true; out.textContent = "Connecting…";
  try {
    await mcpCall("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "twiggy-web", version: "1" } });
    const { tools } = await mcpCall("tools/list", {});
    out.textContent = ""; add(out, el("p", "ok", `Connected. ${tools.length} tools are ready:`), el("p", "muted", tools.map((t) => t.name).join(", ")));
  } catch (e) { out.textContent = ""; add(out, el("p", "err", `Couldn't connect (${e.message}). Check that the server is running, or log out and in again.`)); }
  b.disabled = false;
}

/* ---------- browse ---------- */
const filters = { query: "", cuisine: "", veg: false, rating: false, fast: false, cheap: false, sort: "best" };
const CHIPS = [["veg", "Pure veg dishes"], ["rating", "Rated 4.5+"], ["fast", "Within 30 min"], ["cheap", "Under ₹200"]];
function drawFilters() {
  const c = $("#cuisines"); c.textContent = "";
  Object.entries(Art.cuisines).forEach(([name, dish]) => {
    const b = button("", null, () => { filters.cuisine = filters.cuisine === name ? "" : name; drawFilters(); loadRestaurants(); });
    b.setAttribute("aria-pressed", filters.cuisine === name); add(c, add(b, withPhoto(pic(Art.dish(dish), "round"), dish), name));
  });
  const f = $("#filters"); f.textContent = "";
  CHIPS.forEach(([key, label]) => { const b = button("chip", label, () => { filters[key] = !filters[key]; drawFilters(); loadRestaurants(); }); b.setAttribute("aria-pressed", filters[key]); add(f, b); });
  const s = el("select"); s.id = "sort";
  [["best", "Best rated"], ["fast", "Fastest"], ["near", "Nearest"]].forEach(([v, t]) => { const o = el("option", null, t); o.value = v; s.append(o); });
  s.value = filters.sort; s.onchange = () => { filters.sort = s.value; loadRestaurants(); };
  add(f, add(el("label", "chip", "Sort:"), s)); f.lastChild.style.margin = "0";
}
function clearFilters() { Object.assign(filters, { query: "", cuisine: "", veg: false, rating: false, fast: false, cheap: false }); $("#search").value = ""; drawFilters(); route(); }

let searchRun = 0;
async function loadRestaurants() {
  const run = ++searchRun, q = new URLSearchParams({ limit: 20, include_closed: true });
  if (filters.query) q.set("query", filters.query);
  if (filters.cuisine) q.set("cuisine", filters.cuisine);
  if (filters.veg) q.set("veg_only", true);
  if (filters.rating) q.set("min_rating", 4.5);
  if (filters.fast) q.set("max_eta_minutes", 30);
  if (filters.cheap) q.set("max_price", 200);
  let data;
  try { data = await get("/api/restaurants?" + q); } catch (e) { toast(e.message); return; }
  if (run !== searchRun) return; // a newer search is on its way
  const by = { best: (a, b) => b.rating - a.rating, fast: (a, b) => a.eta_minutes - b.eta_minutes, near: (a, b) => a.distance_km - b.distance_km }[filters.sort];
  const list = data.restaurants.slice().sort((a, b) => b.is_open - a.is_open || by(a, b));

  const found = $("#dishResults"); found.textContent = "";
  if (filters.query) {
    const dishes = list.filter((r) => r.is_open).flatMap((r) => r.matching_dishes.map((d) => [d, r])).slice(0, 6);
    if (dishes.length) { add(found, el("h2", null, `Dishes for “${filters.query}”`)); dishes.forEach(([d, r]) => add(found, dishRow(d, r, true))); found.append(el("div", "section-title")); }
  }
  const what = filters.cuisine ? filters.cuisine + " restaurants" : "restaurants";
  $("#listTitle").textContent = list.length ? `${list.length} ${list.length === 1 ? what.replace(/s$/, "") : what} for you in ${me.city}` : "";
  const grid = $("#restaurants"); grid.textContent = "";
  list.forEach((r) => add(grid, restaurantCard(r)));
  if (!list.length) {
    const b = add(el("div", "blank"), el("b", null, "Nothing matches that yet"), data.notes[0] || "Try fewer filters, or ask Genie to find something close.");
    b.style.gridColumn = "1/-1"; add(grid, add(b, el("br"), button("ghost", "Clear search and filters", clearFilters)));
  }
}
function restaurantCard(r) {
  const names = r.matching_dishes.map((d) => d.name.replace(/ \(.*\)$/, ""));
  const a = el("a", "rest-card" + (r.is_open ? "" : " closed")); a.href = "#/r/" + r.id;
  const cover = withPhoto(pic(Art.cover(r.cuisine, names[0] || r.cuisine, names[1]), "cover"), names[0] || "");
  add(cover, el("span", "eta", r.is_open ? `${r.eta_minutes} min` : "Closed now"));
  return add(a, cover, el("h3", null, r.name), add(el("div", "meta"), rating(r.rating), el("span", null, `· ${r.distance_km.toFixed(1)} km · ${"₹".repeat(r.price_band)}`)), el("div", "muted", r.cuisine), el("div", "muted", names.slice(0, 3).join(", ")));
}

/* ---------- menu ---------- */
async function openRestaurant(id) {
  const box = $("#view-restaurant"); box.textContent = "";
  let data;
  try { data = await get(`/api/restaurants/${encodeURIComponent(id)}/menu`); } catch (e) { add(box, add(el("div", "blank"), el("b", null, "We couldn't open this restaurant"), e.message)); return; }
  if (!location.hash.endsWith("/" + id)) return;
  const r = data.restaurant, safe = data.dishes.filter((d) => d.safe_for_you), unsafe = data.dishes.filter((d) => !d.safe_for_you);
  const back = el("a", "back"); back.href = "#/"; add(back, icon("back"), "All restaurants");
  const head = el("div", "menu-head"); head.style.background = r.cuisine === "Street Food" || r.cuisine === "Healthy" ? "#5b2a6e" : Art.ground(r.cuisine);
  const facts = el("div", "facts");
  [`★ ${r.rating.toFixed(1)}`, `${r.travel_minutes} min away`, `${r.distance_km.toFixed(1)} km`, `Open ${r.open_hours}`].forEach((t) => add(facts, el("span", null, t)));
  add(head, add(el("div"), el("h1", null, r.name), el("p", null, r.description || r.cuisine), facts), withPhoto(pic(Art.dish((safe[0] || data.dishes[0]).name), "pic round"), (safe[0] || data.dishes[0]).name));
  const list = el("div"), state = { text: "", veg: false };
  const draw = () => {
    list.textContent = "";
    const show = (d) => (!state.veg || d.veg_type === "veg") && d.name.toLowerCase().includes(state.text);
    const ok = safe.filter(show).sort((a, b) => b.rating - a.rating), no = unsafe.filter(show);
    add(list, el("h2", "section-title", ok.length ? `${ok.length} dishes you can order` : "No dishes to show"));
    ok.forEach((d) => add(list, dishRow(d, r)));
    if (no.length) { add(list, el("h2", "section-title", "Not suitable for you")); no.forEach((d) => add(list, dishRow(d, r))); }
  };
  const find = el("div", "search"), input = Object.assign(el("input"), { type: "search", placeholder: "Search this menu" });
  input.setAttribute("aria-label", "Search this menu"); input.oninput = () => { state.text = input.value.trim().toLowerCase(); draw(); };
  const veg = button("chip", "Veg only", () => { state.veg = !state.veg; veg.setAttribute("aria-pressed", state.veg); draw(); }); veg.setAttribute("aria-pressed", false);
  add(box, back, head, r.is_open ? null : el("div", "notice", "This restaurant is closed right now and can't take orders."), add(el("div", "menu-tools"), add(find, icon("search"), input), veg), list);
  draw();
}
function dishRow(d, r, showRestaurant = false, makeSlot = null) {
  const row = el("div", "dish" + (d.safe_for_you ? "" : " no")), info = el("div");
  add(info, foodMark(d.veg_type), el("h3", null, d.name), el("div", "price", rupees(d.price)));
  if (showRestaurant) { const a = el("a", "muted", `${r.name} · ${d.eta_minutes} min`); a.href = "#/r/" + r.id; a.style.display = "block"; add(info, a); }
  add(info, add(el("div", "muted"), `★ ${d.rating.toFixed(1)} · `, d.spice_level ? `Spice ${d.spice_level}/5` : "Not spicy", d.jain_friendly ? " · Jain-friendly" : "", showRestaurant ? "" : ` · ${d.eta_minutes} min`));
  if (d.allergens.length) add(info, el("div", "muted", "Contains " + d.allergens.map((a) => a.replace("_", " ")).join(", ")));
  if (!d.safe_for_you) add(info, el("div", "why", d.safety_notes.join(". ")));
  const thumb = el("div", "thumb"), p = withPhoto(pic(Art.dish(d.name)), d.name); p.style.background = Art.ground(r.cuisine);
  add(thumb, p);
  if (makeSlot) add(thumb, makeSlot(d));
  else if (d.safe_for_you) { const slot = el("span"); slot.dataset.dish = d.id; slot.dataset.name = d.name; slot.dataset.closed = r.is_open ? "" : "1"; fillSlot(slot); add(thumb, slot); }
  return add(row, info, thumb);
}
/* ADD button or quantity stepper; every slot for the same dish stays in step with the cart */
function fillSlot(slot) {
  const line = cart.items.find((i) => !i.added_by && i.dish_id === slot.dataset.dish), id = slot.dataset.dish, name = slot.dataset.name;
  slot.textContent = "";
  if (line) { add(slot, stepper(id, name, line.quantity)); return; }
  const b = button("add", slot.dataset.closed ? "Closed" : "ADD", () => setQty(id, 1)); b.disabled = !!slot.dataset.closed; b.setAttribute("aria-label", "Add " + name + " to cart"); add(slot, b);
}
function stepper(id, name, qty, small = false, change = setQty) {
  const less = button("", "−", () => change(id, qty - 1)), more = button("", "+", () => change(id, qty + 1));
  less.setAttribute("aria-label", "One less " + name); more.setAttribute("aria-label", "One more " + name);
  return add(el("span", "step" + (small ? " small" : "")), less, el("span", null, qty), more);
}
let cartQueue = Promise.resolve();
function setQty(dish_id, quantity) { // one change at a time, so quick clicks cannot overtake each other
  cartQueue = cartQueue.then(() => api("/api/cart/items", { dish_id, quantity, mode: "set" })).then(drawCart).catch((e) => toast(e.message));
}

/* ---------- cart and checkout ---------- */
async function refreshCart() { try { drawCart(await get("/api/cart")); } catch (_) { /* shown by the next action */ } }
function bill(c) {
  const d = el("dl", "bill"), row = (a, b, cls) => add(d, el("dt", cls, a), el("dd", cls, b));
  row("Items", rupees(c.subtotal)); row(c.restaurants.length > 1 ? `Delivery (${c.restaurants.length} restaurants)` : "Delivery", c.delivery_fee ? rupees(c.delivery_fee) : "Free"); row("To pay", rupees(c.total), "sum");
  return d;
}
const whose = (i) => (i.added_by ? add(el("span", null, i.name), el("small", "for", `for ${i.added_by} · × ${i.quantity}`)) : el("span", null, i.name));
function cartLines(box, c, editable) {
  c.restaurants.forEach((g) => {
    add(box, add(el("div", "from"), g.restaurant_name, el("small", null, `${g.eta_minutes} min`)));
    c.items.filter((i) => i.restaurant_id === g.restaurant_id).forEach((i) => add(box, add(el("div", "line"), whose(i), editable && i.added_by ? removeFriendDish(i) : editable ? stepper(i.dish_id, i.name, i.quantity, true) : el("span", null, "× " + i.quantity), el("span", null, rupees(i.line_total)))));
  });
}
function drawCart(c) {
  cart = c;
  document.querySelectorAll("[data-cart-count]").forEach((b) => { b.textContent = c.item_count; if (b.classList.contains("badge")) b.hidden = !c.item_count; });
  document.querySelectorAll("[data-dish]").forEach(fillSlot);
  const box = $("#cart"); box.textContent = "";
  if (!c.items.length) { add(box, add(el("div", "empty centre"), pic(Art.dish("jeera rice")), "Your cart is empty. Add a dish, or ask Genie to pick one.")); return; }
  cartLines(box, c, true); add(box, bill(c));
  (c.warnings || []).forEach((w) => add(box, el("div", "warn", w)));
  add(box, button("primary", "Review order · " + rupees(c.total), checkout));
}
async function checkout() {
  const d = $("#checkout"); let p;
  try { p = await api("/api/orders/preview"); } catch (e) { toast(e.message); refreshCart(); return; }
  d.textContent = "";
  const title = el("h2", null, "Review your order"); title.id = "checkoutTitle";
  const lines = el("div"); lines.style.marginTop = "16px"; cartLines(lines, p, false);
  const again = el("div", "ask-again", `This order is above ₹2,000. Are you sure you want to pay ${rupees(p.total)}?`); again.hidden = true;
  const err = el("div", "err"); err.setAttribute("role", "alert");
  const go = button("primary", "Place order · " + rupees(p.total), async () => {
    if (p.requires_high_value_confirmation && again.hidden) { again.hidden = false; go.textContent = "Yes, place this order"; return; }
    go.disabled = true;
    try {
      const o = await api("/api/orders", { confirmation_id: p.confirmation_id, confirm_high_value: !again.hidden });
      d.close(); await Promise.all([refreshCart(), loadOrders(), loadMyGroup()]); location.hash = "#/orders";
      toast(o.related_orders.length ? `${o.related_orders.length + 1} orders placed. Each has its own tracking.` : `Thank you${comma()}! Your order is placed. You can follow it here.`);
    } catch (e) { err.textContent = e.message + " Close this and review the order again."; }
  });
  const over = p.over_budget ? el("div", "warn", `This is ${rupees(p.total - p.budget)} above your budget of ${rupees(p.budget)}.`) : null;
  add(d, title, el("p", "muted", "Delivering to " + p.delivery_address), p.restaurants.length > 1 ? el("p", "muted", `Arrives as ${p.restaurants.length} separate deliveries.`) : null, lines, bill(p), over, again, err, go, add(el("div", "dialog-row"), button("ghost", "Keep editing", () => d.close())));
  d.showModal();
}

/* ---------- group orders (bonus): friends add food through a link, only the host orders ---------- */
let myGroup = null, groupCode = "", group = null, groupRun = 0;
const groupLink = (code) => `${location.origin}/#/g/${code}`;
const friendsOf = (g) => g.people.filter((p) => !p.is_host);
async function loadMyGroup() { try { myGroup = await get("/api/group"); } catch (_) { return; } drawGroupBox(); }
function onGroupEvent(code) { refreshCart(); loadMyGroup(); if (code === groupCode) loadGroup(); }
function drawGroupBox() {
  const box = $("#groupBox"); box.textContent = "";
  if (!myGroup || !myGroup.code) {
    add(box, button("ghost wide", "Order with friends", async () => { try { myGroup = await api("/api/group"); drawGroupBox(); } catch (e) { toast(e.message); } }), el("p", "muted", "Share a link. Friends add their own food and you place one order."));
    return;
  }
  const link = el("input"); link.readOnly = true; link.value = groupLink(myGroup.code); link.setAttribute("aria-label", "Group order link"); link.onfocus = () => link.select();
  const copy = button("primary", "Copy link", async () => { try { await navigator.clipboard.writeText(link.value); toast("Link copied. Send it to your friends."); } catch (_) { link.select(); toast("Press Ctrl+C to copy the link."); } });
  add(box, el("b", null, "Group order is open"), link, copy);
  if (/^(localhost|127\.)/.test(location.hostname)) add(box, el("p", "muted", "This link works only on this computer until the site is online."));
  const friends = friendsOf(myGroup);
  if (!friends.length) add(box, el("p", "muted", "Waiting for friends to join."));
  friends.forEach((p) => add(box, add(el("div", "friend"), el("span", null, p.name), el("span", "muted", p.items.length ? rupees(p.total) : "Choosing"))));
  add(box, button("ghost wide", "Stop group order", async () => {
    if (friends.some((p) => p.items.length) && !confirm("Stop the group order? Your friends' dishes will be removed from your cart.")) return;
    try { await api("/api/group/" + myGroup.code, null, true, "DELETE"); } catch (e) { toast(e.message); }
    loadMyGroup(); refreshCart();
  }));
}
function removeFriendDish(i) {
  const b = button("remove", "Remove", async () => { try { await api(`/api/group/${myGroup.code}/items`, { dish_id: i.dish_id, quantity: 0, member_id: i.member_id }, true, "PUT"); } catch (e) { toast(e.message); } refreshCart(); loadMyGroup(); });
  b.setAttribute("aria-label", `Remove ${i.name} for ${i.added_by}`); return b;
}
/* the friend's page */
async function openGroup(code) {
  groupCode = code; group = null; $("#view-group").textContent = "";
  await loadGroup();
}
async function loadGroup() {
  const code = groupCode, box = $("#view-group"); let g;
  try { g = await get("/api/group/" + encodeURIComponent(code)); } catch (e) {
    if (code === groupCode) { box.textContent = ""; add(box, add(el("div", "blank"), el("b", null, "We couldn't open this group order"), e.message)); }
    return;
  }
  if (code === groupCode) drawGroup(g);
}
function drawGroup(g) {
  const box = $("#view-group"), fresh = !group || group.joined !== g.joined || group.status !== g.status; group = g;
  if (!fresh) { drawGroupPeople(); document.querySelectorAll("[data-gdish]").forEach(fillGroupSlot); return; } // keep the search and scroll position
  box.textContent = "";
  add(box, el("h2", null, g.is_host ? "Your group order" : `${g.host_name}'s group order`));
  if (g.status === "closed") { add(box, add(el("div", "blank"), el("b", null, "This group order has ended"), g.is_host ? "Start a new one from your cart." : `Ask ${g.host_name} for a new link.`)); return; }
  const food = `Your food is checked for you: ${dietWord()} food` + (me.allergens.length ? `, no ${me.allergens.map((a) => a.replace("_", " ")).join(", ")}.` : ".");
  if (!g.joined) {
    const f = el("form", "card join"), name = Object.assign(el("input"), { name: "name", maxLength: 60, required: true, value: me.first_name || "" });
    add(f, el("p", null, `Add your own food. ${g.host_name} places the order, and it is delivered to them in ${g.city}.`), el("p", "muted", food + " Change this in your profile."), add(el("label", null, "Your name"), name), Object.assign(el("button", "primary", "Join group order"), { type: "submit" }));
    f.onsubmit = async (e) => { e.preventDefault(); try { drawGroup(await api(`/api/group/${groupCode}/join`, { name: name.value })); } catch (err) { toast(err.message); } };
    add(box, f); return;
  }
  const people = el("div", "card people"); people.id = "groupPeople"; add(box, people); drawGroupPeople();
  if (g.status !== "open" || g.is_host) return;
  const s = Object.assign(el("input"), { type: "search", id: "groupSearch", placeholder: "Search for a dish", maxLength: 60 }), list = el("div"); s.setAttribute("aria-label", "Search for a dish"); list.id = "groupDishes";
  let wait = 0; s.oninput = () => { clearTimeout(wait); wait = setTimeout(() => loadGroupDishes(s.value.trim()), 350); };
  add(box, el("h2", null, "Add your food"), el("p", "muted", food), s, list); loadGroupDishes("");
}
function drawGroupPeople() {
  const box = $("#groupPeople"), g = group; if (!box) return; box.textContent = "";
  if (g.status === "ordered") { add(box, el("h3", null, "Order placed")); g.orders.forEach((o) => add(box, add(el("div", "friend"), el("span", null, o.restaurant_name), el("b", "live-status", STATUS[o.status])))); }
  g.people.forEach((p) => {
    const mine = p.member_id !== null && p.member_id === g.my_member_id;
    add(box, add(el("div", "friend who"), el("b", null, mine ? `${p.name} (you)` : p.name), el("b", null, rupees(p.total))));
    if (!p.items.length) add(box, el("div", "muted", "Nothing added yet"));
    p.items.forEach((i) => add(box, add(el("div", "line"), el("span", null, i.name), mine && g.status === "open" ? stepper(i.dish_id, i.name, i.quantity, true, setGroupQty) : el("span", null, "× " + i.quantity), el("span", null, rupees(i.line_total)))));
  });
  add(box, add(el("div", "friend sum"), el("b", null, "Total"), el("b", null, rupees(g.total))));
  if (g.status === "open") add(box, el("p", "muted", g.is_host ? "Review and place the order from your cart." : `When everyone is ready, ${g.host_name} places the order.`));
}
async function loadGroupDishes(query) {
  const run = ++groupRun, code = groupCode; let data;
  try { data = await get(`/api/group/${code}/dishes` + (query ? "?query=" + encodeURIComponent(query) : "")); } catch (e) { toast(e.message); return; }
  const list = $("#groupDishes"); if (run !== groupRun || !list) return;
  list.textContent = "";
  const found = data.restaurants.flatMap((r) => r.matching_dishes.map((d) => [d, r])).slice(0, 24);
  found.forEach(([d, r]) => { const row = dishRow(d, r, true, (x) => { const s = el("span"); s.dataset.gdish = x.id; s.dataset.name = x.name; fillGroupSlot(s); return s; }); row.querySelectorAll("a").forEach((a) => a.removeAttribute("href")); add(list, row); });
  if (!found.length) add(list, add(el("div", "blank"), el("b", null, "Nothing matches that"), "Try another dish."));
}
function fillGroupSlot(slot) {
  const mine = group.people.find((p) => p.member_id !== null && p.member_id === group.my_member_id), line = mine && mine.items.find((i) => i.dish_id === slot.dataset.gdish), id = slot.dataset.gdish, name = slot.dataset.name;
  slot.textContent = "";
  if (line) { add(slot, stepper(id, name, line.quantity, false, setGroupQty)); return; }
  const b = button("add", "ADD", () => setGroupQty(id, 1)); b.setAttribute("aria-label", "Add " + name + " to the group order"); add(slot, b);
}
let groupQueue = Promise.resolve();
function setGroupQty(dish_id, quantity) {
  const code = groupCode;
  groupQueue = groupQueue.then(() => api(`/api/group/${code}/items`, { dish_id, quantity }, true, "PUT")).then((g) => { if (code === groupCode) drawGroup(g); }).catch((e) => { toast(e.message); if (code === groupCode) loadGroup(); });
}
// the host's order events are private, so friends ask for the status while it is on the way
setInterval(() => { if (groupCode && group && group.status === "ordered" && group.orders.some(isActive)) loadGroup(); }, 4000);

/* ---------- Genie chat ---------- */
function renderMd(target, text) { // only **bold** and lists; everything else stays plain text
  target.textContent = "";
  let ul = null;
  for (const line of String(text).split("\n")) {
    const m = /^\s*[-•]\s+(.*)$/.exec(line) || /^\s*\d+\.\s+(.*)$/.exec(line);
    const holder = m ? (ul = ul || target.appendChild(el("ul"))) : (ul = null, target);
    const node = m ? holder.appendChild(el("li")) : holder;
    (m ? m[1] : line).split(/(\*\*[^*]+\*\*)/).forEach((part) => {
      if (/^\*\*[^*]+\*\*$/.test(part)) node.appendChild(el("b", null, part.slice(2, -2)));
      else if (part) node.appendChild(document.createTextNode(part));
    });
    if (!m) node.appendChild(document.createTextNode("\n"));
  }
}
function say(kind, text) { const m = el("div", "msg " + kind); renderMd(m, text); $("#log").appendChild(m); scroll(); return m; }
function scroll() { const l = $("#log"); l.scrollTop = l.scrollHeight; }
const greet = () => say("bot", `Hello${comma()}! I'm Genie. What are you in the mood for? Tell me your budget, spice level or how soon you want it. I'll only pick food that's safe for you, and I won't order until you say "yes".`);
async function loadHistory() {
  $("#log").textContent = "";
  if (sessionId) try { (await get("/api/chat/" + encodeURIComponent(sessionId))).messages.forEach((m) => say(m.role === "user" ? "user" : "bot", m.content)); } catch (_) { sessionId = null; localStorage.removeItem("twiggy_session"); }
  if (!$("#log").children.length) greet();
}
function setupChat() {
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); const t = $("#input").value.trim(); if (t && !busy) { $("#input").value = ""; send(t); } });
  $("#askForm").addEventListener("submit", (e) => { e.preventDefault(); const t = $("#ask").value.trim(); $("#ask").value = ""; askGenie(t); });
  $("#hero h1").textContent = moment()[1];
  moment()[2].forEach((t) => add($("#tries"), button("", t, () => askGenie(t))));
  $("#newChat").onclick = () => { if (busy) return; sessionId = null; localStorage.removeItem("twiggy_session"); $("#log").textContent = ""; $("#quick").textContent = ""; greet(); };
}
/* Small chat window on every page. It is the Genie page itself shown as a popup, so there is one conversation. */
let chatOpen = false;
function drawChatWindow() {
  const page = document.body.dataset.page === "genie", box = $("#view-genie");
  box.hidden = !page && !chatOpen; box.classList.toggle("popup", !page && chatOpen);
  document.body.classList.toggle("chat-open", !page && chatOpen);
  $("#chatFab").hidden = page || chatOpen || document.body.dataset.page === "group"; // Genie fills your own cart, not the shared one $("#chatFab").setAttribute("aria-expanded", chatOpen);
}
function setupChatWindow() {
  const close = () => { chatOpen = false; drawChatWindow(); $("#chatFab").focus(); };
  $("#chatFab").onclick = () => { chatOpen = true; drawChatWindow(); scroll(); (matchMedia("(min-width:901px)").matches ? $("#input") : $("#chatClose")).focus({ preventScroll: true }); };
  $("#chatClose").onclick = close;
  addEventListener("keydown", (e) => { if (e.key === "Escape" && chatOpen && !document.querySelector("dialog[open]")) close(); });
}
function askGenie(text) { location.hash = "#/genie"; if (text) send(text); }

/* ---------- voice (bonus): the browser turns speech into text and reads replies aloud.
   A spoken "yes" goes through the same server-side confirmation check as a typed one. ---------- */
const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
let spoken = false; // answer aloud only when the user spoke
function setupVoice() {
  if (!Speech) return; // e.g. Firefox: typing still works
  const mic = $("#mic"), lang = $("#voiceLang"); let rec = null;
  mic.hidden = false; lang.hidden = false;
  mic.onclick = () => {
    if (rec) { rec.stop(); return; }
    if (busy) return;
    if (window.speechSynthesis) speechSynthesis.cancel(); // never listen to our own reply
    rec = new Speech(); rec.lang = lang.value; rec.interimResults = true;
    let text = "";
    rec.onresult = (e) => { text = [...e.results].map((r) => r[0].transcript).join(" ").trim(); $("#input").value = text; };
    rec.onerror = (e) => { if (e.error !== "no-speech" && e.error !== "aborted") toast(e.error === "not-allowed" ? "Allow the microphone in your browser to order by voice." : "Voice isn't available right now. You can type instead."); };
    rec.onend = () => { rec = null; mic.setAttribute("aria-pressed", false); if (text) { $("#input").value = ""; spoken = true; send(text); } };
    try { rec.start(); mic.setAttribute("aria-pressed", true); } catch (_) { rec = null; }
  };
}
function speak(text) {
  if (!window.speechSynthesis) return;
  const u = new SpeechSynthesisUtterance(text.replace(/\*\*|[•🎉⚠️📦]/gu, "").replace(/₹(\d+)/g, "$1 rupees").replace(/ord_\w+/g, "").replace(/→/g, ", "));
  u.lang = $("#voiceLang").value; speechSynthesis.cancel(); speechSynthesis.speak(u);
}

async function send(text) {
  if (busy) return;
  busy = true; $("#send").disabled = true; $("#quick").textContent = "";
  say("user", text);
  let bot = null, botText = "", traceBox = null; const calls = {};
  try {
    const r = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
      body: JSON.stringify({ message: text, session_id: sessionId }),
    });
    if (!r.ok) throw new Error(((await r.json().catch(() => ({}))).error || {}).message || "Chat failed");
    await readSSE(r, (ev) => {
      switch (ev.type) {
        case "session": sessionId = ev.session_id; localStorage.setItem("twiggy_session", sessionId); break;
        case "tool_call": {
          if (!traceBox) { traceBox = el("div", "trace"); $("#log").appendChild(traceBox); }
          const d = el("details"), s = el("summary"); add(s, "… ", el("b", null, ev.name), " " + brief(ev.args));
          d.appendChild(s); traceBox.appendChild(d); calls[ev.id] = { d, s }; scroll(); break;
        }
        case "tool_result": {
          const c = calls[ev.id]; if (!c) break;
          c.s.textContent = ""; add(c.s, el("span", ev.ok ? "ok" : "bad", ev.ok ? "✓ " : "✗ "), el("b", null, ev.name), ` ${ev.ms}ms` + (ev.ok ? "" : ` · ${ev.error.code}`));
          c.d.appendChild(el("pre", null, JSON.stringify(ev.ok ? ev.data : ev.error, null, 2))); break;
        }
        case "delta": if (!bot) { bot = say("bot", ""); traceBox = null; } botText += ev.text; renderMd(bot, botText); scroll(); break;
        case "message": if (!bot) bot = say("bot", ""); renderMd(bot, ev.text); scroll(); if (spoken) { spoken = false; speak(ev.text); } break;
        case "confirmation": showQuick(); break;
        case "cart": drawCart(ev.cart); break;
        case "notice": say("sys", ev.text); break;
        case "error": say("sys", ev.message); break;
        case "done": $("#log").appendChild(el("div", "stats", `${ev.brain} · ${ev.tool_calls} tool call${ev.tool_calls === 1 ? "" : "s"} · ${ev.latency_ms} ms` + (ev.cost_usd ? ` · $${ev.cost_usd}` : ""))); scroll(); break;
      }
    });
  } catch (e) { say("sys", e.message); }
  busy = false; $("#send").disabled = false;
}
const brief = (a) => { const s = JSON.stringify(a); return s.length > 90 ? s.slice(0, 87) + "…" : s; };
async function readSSE(resp, onEvent) {
  const reader = resp.body.getReader(), dec = new TextDecoder(); let buf = "";
  for (;;) {
    const { value, done } = await reader.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let i; while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
      const line = chunk.split("\n").find((l) => l.startsWith("data:"));
      if (line) { try { onEvent(JSON.parse(line.slice(5))); } catch (_) { /* ignore malformed frame */ } }
    }
  }
}
function showQuick() { const q = $("#quick"); q.textContent = ""; add(q, button("yes", "Yes, place order", () => send("yes")), button("", "No, change something", () => send("no"))); scroll(); }

/* ---------- live tracking (pushed over SSE) ---------- */
const isActive = (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED";
const canCancel = (o) => ["PLACED", "ACCEPTED", "PREPARING"].includes(o.status);
async function loadOrders() {
  try {
    const r = await get("/api/orders"), now = Date.now();
    (r.orders || []).forEach((o) => { orders[o.order_id] = { ...o, outAt: now + o.cancel_seconds_left * 1000, doneAt: now + o.delivery_seconds_left * 1000 }; });
    drawOrders();
  } catch (_) { /* the next pushed update retries */ }
}
/* Clearing only hides finished orders in this browser: the account keeps them, so "my usual" still works. */
const readCleared = () => { try { return new Set(JSON.parse(localStorage.getItem("twiggy_cleared_orders")) || []); } catch (_) { return new Set(); } };
let cleared = readCleared();
function setCleared(ids) { cleared = new Set(ids); localStorage.setItem("twiggy_cleared_orders", JSON.stringify([...cleared])); drawOrders(); }
let tickers = [];
function drawOrders() {
  tickers = [];
  const all = Object.values(orders).sort((a, b) => b.placed_at.localeCompare(a.placed_at)), active = all.filter(isActive), past = all.filter((o) => !isActive(o)), done = past.filter((o) => !cleared.has(o.order_id));
  const shown = active.length + done.length;
  $("#ordersCount").textContent = active.length; $("#ordersCount").hidden = !active.length;
  const side = $("#tracking"); side.textContent = "";
  // only orders still on their way; finished ones are on the Orders page
  active.forEach((o) => add(side, orderCard(o)));
  showTrackCard();
  $("#rail").classList.toggle("tracking-first", active.length > 0);
  drawTrackBar(active);
  const page = $("#orderList"); page.textContent = "";
  const live = $("#liveList"); live.textContent = "";
  active.forEach((o) => add(live, liveCard(o)));
  $("#currentOrders").hidden = !active.length;
  $("#orderListTitle").textContent = active.length ? "Past orders" : "Your orders"; $("#orderListTitle").hidden = active.length > 0 && !done.length;
  done.forEach((o) => add(page, orderCard(o)));
  const clear = $("#clearPast"); clear.hidden = !past.length;
  clear.textContent = done.length ? "Clear past orders" : "Show past orders";
  clear.onclick = () => setCleared(done.length ? past.map((o) => o.order_id) : []);
  if (!shown) { const a = el("a", "ghost", "Find something to eat"); a.href = "#/"; a.style.cssText = "display:inline-block;margin-top:14px"; add(page, add(el("div", "blank"), el("b", null, past.length ? "Past orders cleared" : "No orders yet"), "Your orders and their live status will appear here.", el("br"), a)); }
}
/* The order that arrives first, always one tap away on small screens (wide screens show the side panel). */
function drawTrackBar(active) {
  const bar = $("#trackBar"), o = [...active].sort((a, b) => a.doneAt - b.doneAt)[0]; bar.textContent = ""; bar.hidden = !o;
  document.body.classList.toggle("has-track", !!o);
  if (!o) return;
  const time = el("b", "bar-time"), more = active.length > 1 ? ` · +${active.length - 1} more` : "";
  add(bar, icon("bike"), add(el("span", "bar-text"), el("b", null, STATUS[o.status]), el("small", null, o.restaurant_name + more)), time);
  const tick = () => { time.textContent = clock(o.doneAt); }; tick(); tickers.push(tick);
}
/* Big tracker: the rider leaves when the order is out for delivery; the position comes from the time left. */
function liveCard(o) {
  const card = el("div", "live"), at = STEPS.indexOf(o.status), when = Object.fromEntries(o.timeline.map((t) => [t.status, t.at]));
  const eta = el("b", "live-time"), road = el("div", "road"), rider = add(el("span", "rider"), icon("bike"));
  add(card, add(el("div", "live-top"), add(el("div"), el("h3", null, STATUS[o.status]), el("div", "muted", `${o.restaurant_name} · ${rupees(o.total)}`)), add(el("div", "live-eta"), eta, el("small", "muted", "until delivery"))));
  road.setAttribute("aria-hidden", "true");
  add(road, el("i", "line"), el("i", "line done"), add(el("span", "stop"), icon("bag")), add(el("span", "stop end"), icon("home")), rider);
  add(card, road, add(el("div", "ends muted"), el("span", null, o.restaurant_name), el("span", null, o.delivery_address)));
  const list = el("ol", "stages");
  STEPS.forEach((s, i) => {
    const li = el("li", i < at ? "past" : i === at ? "now" : "", STATUS[s]); if (i === at) li.setAttribute("aria-current", "step");
    if (i <= at && when[s]) add(li, el("small", null, new Date(when[s]).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })));
    add(list, li);
  });
  add(card, list, el("div", "muted", o.items.map(itemText).join(", ")));
  addCountdown(card, o);
  const left = Date.parse(when.OUT_FOR_DELIVERY || 0), tick = () => {
    eta.textContent = clock(o.doneAt);
    const part = o.status === "OUT_FOR_DELIVERY" ? Math.min(1, Math.max(0, (Date.now() - left) / Math.max(1, o.doneAt - left))) : 0;
    road.style.setProperty("--p", part.toFixed(3));
  };
  tick(); tickers.push(tick);
  return add(card, el("div", "muted id", o.order_id));
}
const itemText = (i) => `${i.quantity} × ${i.name}` + (i.added_by ? ` (for ${i.added_by})` : "");
function orderCard(o) {
  const card = el("div", "order" + (o.status === "CANCELLED" ? " off" : "")), bar = el("div", "steps"), at = STEPS.indexOf(o.status);
  add(card, add(el("div", "order-top"), el("span", null, o.restaurant_name), el("span", null, rupees(o.total))));
  o.items.forEach((i) => add(card, el("div", "muted", itemText(i))));
  STEPS.forEach((s, i) => add(bar, el("i", o.status === "CANCELLED" ? "cancel" : i <= at ? "on" : "")));
  add(card, el("div", "status", STATUS[o.status]), bar); addCountdown(card, o);
  return add(card, el("div", "muted id", o.order_id));
}
const clock = (at) => { const s = Math.max(0, Math.ceil((at - Date.now()) / 1000)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
/* The button is a convenience: the server itself refuses once the order is out for delivery. */
function addCountdown(card, o) {
  if (!isActive(o)) return;
  const time = el("div", "count"), open = canCancel(o), end = open ? o.outAt : o.doneAt; add(card, time);
  let btn = null, refreshed = false;
  if (open) { btn = button("cancelBtn", "Cancel order", () => cancelOrder(o, btn)); add(card, btn); }
  else add(card, el("div", "muted", "On its way, so it can no longer be cancelled."));
  const tick = () => {
    time.textContent = (open ? "Out for delivery in " : "Arriving in ") + clock(end);
    if (btn && Date.now() >= end) btn.disabled = true;
    if (Date.now() >= end + 2500 && !refreshed) { refreshed = true; loadOrders(); } // a pushed update was missed
  };
  tick(); tickers.push(tick);
}
setInterval(() => tickers.forEach((t) => t()), 500);
async function cancelOrder(o, btn) {
  if (!confirm(`Cancel your order from ${o.restaurant_name} (${rupees(o.total)})?`)) return;
  btn.disabled = true;
  try { await api(`/api/orders/${o.order_id}/cancel`); } catch (e) { toast(e.message); }
  await loadOrders();
}
async function showOrderEvent(ev) {
  await loadOrders(); // brings the new status, step times and countdowns together
  const o = orders[ev.order_id]; if (!o) return;
  say("track", `${o.restaurant_name} (${o.items.map((i) => `${i.quantity} × ${i.name}`).join(", ")}): ${STATUS[ev.status]}`);
  if (ev.status === "PLACED") refreshCart();
  if (ev.status === "DELIVERED") toast(`Your food from ${o.restaurant_name} is here. Enjoy your meal${comma()}!`);
}
async function listenOrderEvents() {
  for (;;) {
    try {
      const r = await fetch("/api/events", { headers: { Authorization: "Bearer " + token } });
      loadMyGroup(); if (groupCode) loadGroup();
      loadOrders(); // catch up on anything missed while disconnected
      let queue = Promise.resolve(); // one at a time, so updates of several orders stay in order
      await readSSE(r, (ev) => { if (ev.type === "group") onGroupEvent(ev.code); if (ev.type === "order_status") queue = queue.then(() => showOrderEvent(ev)).catch(() => {}); });
    } catch (_) { /* reconnect below */ }
    await new Promise((res) => setTimeout(res, 3000));
  }
}

/* ---------- start ---------- */
document.querySelectorAll("[data-icon]").forEach((s) => s.append(icon(s.dataset.icon)));
const plates = (box, list) => list.forEach(([dish, w, x, y]) => { const s = pic(Art.dish(dish), ""); s.style.cssText = `--w:${w};--x:${x};--y:${y}`; box.append(s); });
plates($("#heroArt"), [["veg thali", "66%", "26%", "-14%"], ["masala dosa", "40%", "-4%", "44%"], ["gulab jamun", "27%", "84%", "58%"]]);
plates($("#posterArt"), [["veg thali", "min(62%,430px)", "38%", "0"], ["hyderabadi chicken biryani", "min(46%,310px)", "-6%", "34%"]]);
setupAuth(); setupChat(); setupChatWindow(); setupVoice(); drawFilters();
let typing = 0;
const runSearch = () => { clearTimeout(typing); filters.query = $("#search").value.trim(); if (location.hash && location.hash !== "#/") location.hash = "#/"; else { $("#hero").hidden = !!filters.query; loadRestaurants(); } };
$("#searchForm").addEventListener("submit", (e) => { e.preventDefault(); runSearch(); });
$("#search").addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(runSearch, 350); });
addEventListener("hashchange", route);
if (token) start(); else $("#auth").hidden = false;
