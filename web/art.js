/* Food illustrations, drawn in code: the dataset has no photos. Top-down plates, picked from the dish name.
   Output contains only fixed markup and numbers, never text from the server. */
"use strict";
const Art = (() => {
  const rng = (text) => { let h = 2166136261; for (const ch of text) h = Math.imul(h ^ ch.charCodeAt(0), 16777619); return () => { h = Math.imul(h ^ (h >>> 15), 2246822507) + 0x6d2b79f5 | 0; return ((h ^ (h >>> 13)) >>> 0) / 4294967296; }; };
  const n = (v) => Math.round(v * 10) / 10;
  const dot = (x, y, r, fill) => `<circle cx="${n(x)}" cy="${n(y)}" r="${n(r)}" fill="${fill}"/>`;
  const oval = (x, y, a, b, rot, fill) => `<ellipse cx="${n(x)}" cy="${n(y)}" rx="${n(a)}" ry="${n(b)}" fill="${fill}" transform="rotate(${n(rot)} ${n(x)} ${n(y)})"/>`;
  const box = (x, y, w, h, rot, fill, r = 4) => `<rect x="${n(x - w / 2)}" y="${n(y - h / 2)}" width="${w}" height="${h}" rx="${r}" fill="${fill}" transform="rotate(${n(rot)} ${n(x)} ${n(y)})"/>`;
  const scatter = (rand, count, radius, fn, cx = 100, cy = 100) => { let s = ""; for (let i = 0; i < count; i++) { const a = rand() * 6.283, d = Math.sqrt(rand()) * radius; s += fn(cx + Math.cos(a) * d, cy + Math.sin(a) * d, rand, i); } return s; };
  const ring = (count, radius, fn, turn = 0) => { let s = ""; for (let i = 0; i < count; i++) { const a = turn + i * 6.283 / count; s += fn(100 + Math.cos(a) * radius, 100 + Math.sin(a) * radius, a * 57.3, i); } return s; };
  const plate = `<circle cx="104" cy="108" r="88" fill="#000" opacity=".16"/>` + dot(100, 100, 88, "#fff") + dot(100, 100, 74, "#efece4") + dot(98, 98, 72, "#faf8f3");
  const bowl = (food, rim = "#3b2a20") => `<circle cx="105" cy="110" r="86" fill="#000" opacity=".18"/>` + dot(100, 100, 85, rim) + dot(100, 100, 76, "#0003") + dot(100, 101, 73, food);
  const cup = (x, y, r, fill) => dot(x + 2, y + 3, r, "#0002") + dot(x, y, r, "#fff") + dot(x, y, r - 4, fill) + dot(x - r / 4, y - r / 4, r / 5, "#fff6");
  const leaf = (x, y, rand) => { const a = rand() * 360; return oval(x, y, 6, 2.8, a, "#3f8f3a") + oval(x + 3, y + 3, 5, 2.4, a + 70, "#62ad4a"); };
  const chunk = (fill, light) => (x, y, rand) => { const a = rand() * 180; return oval(x + 1.5, y + 3, 14, 10, a, "#0002") + oval(x, y, 14, 10, a, fill) + oval(x - 3, y - 3, 7, 3.5, a, light); };
  const cube = (x, y, rand) => { const a = rand() * 90; return box(x + 1.5, y + 3, 21, 21, a, "#0002") + box(x, y, 21, 21, a, "#fff3d6") + box(x - 1, y - 1, 13, 13, a, "#f3d79a"); };
  const egg = (x, y, rand) => { const a = rand() * 180; return oval(x + 1.5, y + 3, 16, 12, a, "#0002") + oval(x, y, 16, 12, a, "#fff") + dot(x, y, 7, "#f5a623"); };
  const prawn = (x, y, rand) => `<g transform="translate(${n(x)} ${n(y)}) rotate(${n(rand() * 360)})"><path d="M-14 6A15 15 0 1 1 10 11" fill="none" stroke="#f0703a" stroke-width="10" stroke-linecap="round"/><path d="M-14 6A15 15 0 1 1 10 11" fill="none" stroke="#ffb489" stroke-width="3" stroke-dasharray="3 6"/></g>`;
  const lemon = (x, y) => dot(x, y, 13, "#f2c51d") + dot(x, y, 10.5, "#fdf0a4") + [0, 60, 120].map((a) => box(x, y, 20, 1.6, a, "#f2c51d", 0)).join("");
  const onion = (x, y) => `<circle cx="${n(x)}" cy="${n(y)}" r="9" fill="none" stroke="#b5518a" stroke-width="2.6"/>`;

  const rice = (grain, top) => (r) => bowl(grain[0]) + scatter(r, 150, 68, (x, y, q) => oval(x, y, 5.5, 1.7, q() * 180, grain[1 + Math.floor(q() * (grain.length - 1))])) + (top ? ring(top.count || 4, 32, (x, y) => top.draw(x, y, r), r() * 6) : "") + scatter(r, 6, 55, (x, y, q) => leaf(x, y, q));
  const curry = (fill, piece, cream, count = 6) => (r) => bowl(fill, "#8a5a34") + dot(92, 92, 60, "#ffffff14") + ring(count, 36, (x, y) => piece(x, y, r), r() * 6) + (cream ? `<path d="M62 92q18-28 40-8t38-6" fill="none" stroke="#fff4dc" stroke-width="5" stroke-linecap="round"/>` : "") + scatter(r, 7, 48, (x, y, q) => leaf(x, y, q));
  const sticks = (x1, x2) => `<path d="M${x1} 24l34 152" stroke="#8a4b2a" stroke-width="5" stroke-linecap="round"/><path d="M${x2} 24l22 154" stroke="#a65f36" stroke-width="5" stroke-linecap="round"/>`;
  const saffron = ["#eab244", "#f6d27a", "#fff1c9", "#e2962e"], white = ["#f0e6cf", "#fffaf0", "#fff", "#e9dcbd"];

  const dishes = [
    [/egg biryani/, rice(saffron, { draw: egg })],
    [/paneer biryani/, rice(saffron, { draw: cube })],
    [/mutton biryani/, rice(saffron, { draw: chunk("#6d3a20", "#9a5a36") })],
    [/chicken biryani/, rice(saffron, { draw: chunk("#b65a24", "#e08b4a") })],
    [/biryani/, rice(saffron, { count: 6, draw: (x, y, r) => box(x, y, 16, 8, r() * 180, r() > .5 ? "#ee7b30" : "#5da43f") })],
    [/lemon rice/, rice(["#f0cf3b", "#ffe778", "#fff3b0", "#e6b820"], { count: 3, draw: lemon })],
    [/fried rice/, rice(["#dc9a4a", "#f3c37d", "#ffe0aa", "#c97a35"], { count: 6, draw: (x, y, r) => box(x, y, 15, 7, r() * 180, ["#d8412f", "#5da43f", "#ffd34e"][Math.floor(r() * 3)]) })],
    [/khichdi|upma/, rice(["#e6b954", "#f3d489", "#fff0c4", "#cf9a35"], { count: 5, draw: (x, y, r) => dot(x, y, 5, r() > .5 ? "#ee7b30" : "#5da43f") })],
    [/rice/, rice(white)],
    [/dosa/, (r) => plate + `<g transform="rotate(-24 100 100)"><rect x="24" y="88" width="152" height="46" rx="22" fill="#0002"/><rect x="22" y="82" width="156" height="46" rx="22" fill="#d98b2f"/><rect x="28" y="86" width="144" height="17" rx="9" fill="#f3bb62"/>` + scatter(r, 26, 60, (x, y, q) => Math.abs(y - 105) < 17 ? oval(x, y, 5, 2.4, 0, "#a95f1a88") : "") + `</g>` + cup(76, 52, 19, "#fbf7ea") + cup(122, 50, 19, "#dd6a2b") + cup(132, 156, 15, "#8cb84a")],
    [/idli/, () => plate + [[76, 78], [124, 78], [100, 122]].map(([x, y]) => dot(x + 2, y + 4, 25, "#0002") + dot(x, y, 25, "#fffdf6") + dot(x - 5, y - 5, 14, "#fff")).join("") + cup(152, 128, 20, "#d9742c") + cup(48, 128, 18, "#a8c96a")],
    [/vada pav/, (r) => plate + box(102, 108, 108, 92, 0, "#0002", 40) + box(100, 100, 108, 92, 0, "#d88a35", 40) + box(96, 92, 88, 62, 0, "#eeb060", 30) + `<path d="M50 118q50 22 100 0v14q-50 22-100 0z" fill="#f2c230"/>` + scatter(r, 14, 34, (x, y) => dot(x, y - 8, 1.8, "#fff3d8")) + leaf(66, 130, r) + leaf(132, 131, r)],
    [/vada/, () => plate + [[74, 80], [126, 80], [100, 126]].map(([x, y]) => dot(x + 2, y + 4, 27, "#0002") + dot(x, y, 27, "#c67a2a") + dot(x - 3, y - 4, 20, "#e29d49") + dot(x, y, 8, "#8a4c14")).join("") + cup(154, 130, 18, "#fbf7ea")],
    [/noodle/, (r) => bowl("#c9812f", "#a3322a") + scatter(r, 60, 48, (x, y, q) => `<path d="M${n(x - 18)} ${n(y)}q9 ${n(-22 + q() * 44)} 18 0t18 0" fill="none" stroke="${q() > .5 ? "#f6cf7f" : "#e8ae52"}" stroke-width="3.6" stroke-linecap="round"/>`) + scatter(r, 14, 52, (x, y, q) => box(x, y, 17, 4.5, q() * 180, ["#d8412f", "#5da43f", "#ee7b30"][Math.floor(q() * 3)], 2)) + sticks(128, 144)],
    [/manchurian|kung pao|chilli paneer/, (r) => curry("#8c2f1b", chunk("#b5472a", "#e27c4c"), false, 7)(r) + scatter(r, 8, 52, (x, y, q) => box(x, y, 13, 7, q() * 180, q() > .5 ? "#4f9a3b" : "#d8322a", 2))],
    [/paneer tikka salad/, (r) => salad(r, cube)],
    [/salad/, (r) => salad(r, (x, y) => dot(x, y, 9, "#e8483a") + dot(x, y, 6, "#ff8069"))],
    [/paneer/, curry("#d8611f", cube, true)],
    [/makhani/, curry("#6b2d1c", (x, y) => oval(x, y, 7, 4.5, x, "#9a4a30"), true, 9)],
    [/prawn/, curry("#e08a2c", prawn, false, 5)],
    [/crab/, curry("#c9481f", (x, y, r) => oval(x, y, 18, 13, r() * 180, "#e8542a") + dot(x - 4, y - 4, 4, "#ffa17c"), false, 4)],
    [/fish/, (r) => plate + [[96, 76, -14], [104, 120, -14]].map(([x, y, a]) => `<g transform="translate(${x} ${y}) rotate(${a})"><path d="M-56 4q40-32 84 0l24-16v40l-24-16q-44 28-84-8z" fill="#0002"/><path d="M-56 0q40-32 84 0l24-16v36l-24-16q-44 28-84-4z" fill="#c8641f"/><path d="M-36-4q30-14 56 2" stroke="#f0a55c" stroke-width="5" fill="none" stroke-linecap="round"/><circle cx="-42" cy="-3" r="2.6" fill="#3a1a08"/></g>`).join("") + lemon(154, 64) + leaf(48, 140, r) + leaf(150, 146, r) + onion(52, 58)],
    [/grilled/, (r) => bowl("#f5ead0", "#2f4a3a") + scatter(r, 70, 66, (x, y, q) => oval(x, y, 5.5, 1.7, q() * 180, "#fff")) + [70, 94, 118].map((y) => box(92, y, 74, 18, -12, "#a9531f", 9) + box(92, y - 2, 60, 3, -12, "#5a2508", 1)).join("") + dot(148, 96, 11, "#e8483a") + dot(140, 122, 11, "#e8483a") + scatter(r, 10, 24, (x, y, q) => leaf(x, y, q), 128, 142)],
    [/butter chicken/, curry("#e3671d", chunk("#c14a17", "#f59456"), true)],
    [/chicken kathi roll/, (r) => plate + [[82, 84], [118, 118]].map(([x, y]) => `<g transform="translate(${x} ${y}) rotate(-38)"><rect x="-56" y="-15" width="116" height="38" rx="18" fill="#0002"/><rect x="-58" y="-20" width="116" height="38" rx="18" fill="#e8b868"/><rect x="-50" y="-16" width="96" height="11" rx="6" fill="#f8d898"/><rect x="-58" y="-20" width="46" height="38" rx="14" fill="#fff"/><circle cx="50" cy="-1" r="15" fill="#a4481c"/><circle cx="53" cy="-4" r="5" fill="#5da43f"/></g>`).join("") + onion(146, 62) + leaf(54, 140, r)],
    [/chicken|josh/, curry("#a5371a", chunk("#7c2f14", "#c0633a"), false)],
    [/paratha/, (r) => plate + dot(98, 104, 60, "#0002") + dot(96, 100, 60, "#dea04d") + dot(94, 97, 52, "#eebd72") + scatter(r, 22, 48, (x, y, q) => oval(x, y, 7, 4, q() * 180, "#a7621f77"), 96, 100) + box(92, 94, 22, 22, 18, "#fff2a8") + cup(154, 142, 20, "#fdfaf0") + cup(156, 62, 15, "#c9381f")],
    [/bhature/, () => plate + dot(78, 88, 46, "#0002") + dot(75, 84, 46, "#e5a04a") + oval(66, 72, 24, 14, -30, "#f8cf8c") + cup(130, 124, 38, "#8a4a22") + ring(7, 16, (x, y) => dot(x + 30, y + 24, 6.5, "#d79a56")) + onion(142, 60)],
    [/pav bhaji|dabeli/, (r) => plate + box(68, 68, 52, 52, -8, "#0002", 16) + box(66, 64, 52, 52, -8, "#d88a35", 16) + box(63, 60, 38, 32, -8, "#efb466", 12) + box(126, 58, 50, 50, 10, "#d88a35", 16) + box(123, 54, 36, 30, 10, "#efb466", 12) + cup(104, 130, 42, "#d2451e") + box(104, 128, 15, 15, 20, "#ffe98f") + leaf(86, 136, r) + leaf(122, 122, r)],
    [/pani puri/, () => plate + ring(6, 46, (x, y) => dot(x + 2, y + 3, 21, "#0002") + dot(x, y, 21, "#dda04a") + dot(x - 5, y - 6, 9, "#f6cf8d") + dot(x + 2, y + 2, 8, "#6b3d14")) + cup(100, 100, 23, "#7ba63a")],
    [/bhel|chaat/, (r) => bowl("#d9a552", "#2f6d6a") + scatter(r, 120, 64, (x, y, q) => dot(x, y, 3 + q() * 3, ["#fbe3ae", "#f2c777", "#d8412f", "#5da43f", "#8a4c1c", "#fff6df"][Math.floor(q() * 6)])) + scatter(r, 8, 50, (x, y, q) => leaf(x, y, q))],
    [/thali/, (r) => `<circle cx="104" cy="108" r="88" fill="#0002"/>` + dot(100, 100, 88, "#c9ced3") + dot(100, 100, 80, "#e8ebee") + dot(100, 104, 30, "#fff") + scatter(r, 50, 26, (x, y, q) => oval(x, y, 4.5, 1.5, q() * 180, "#eadfc4"), 100, 104) + ["#d8611f", "#8a4a22", "#7ba63a", "#f2c230", "#fbf7ea"].map((f, i) => { const a = -2.7 + i * 1.12; return cup(100 + Math.cos(a) * 55, 100 + Math.sin(a) * 55, 20, f); }).join("")],
    [/gulab/, () => bowl("#d88b2e", "#f2e6d2") + ring(5, 34, (x, y) => dot(x + 2, y + 4, 21, "#0003") + dot(x, y, 21, "#7a3412") + dot(x - 6, y - 7, 7, "#b9683a")) + dot(100, 100, 14, "#8a3d17") + ring(6, 14, (x, y) => dot(x, y, 2, "#9ccb5a"))],
    [/rasmalai/, (r) => bowl("#fbe6a2", "#e9d7b4") + ring(4, 32, (x, y) => dot(x + 2, y + 3, 24, "#0001") + dot(x, y, 24, "#fff9e4") + dot(x - 5, y - 6, 12, "#fff")) + scatter(r, 22, 52, (x, y, q) => oval(x, y, 4, 1.8, q() * 180, q() > .5 ? "#7cb342" : "#e2761b"))],
    [/brownie/, (r) => plate + [[80, 84, -10], [122, 112, 14]].map(([x, y, a]) => box(x + 3, y + 5, 62, 62, a, "#0003", 6) + box(x, y, 62, 62, a, "#4a2413", 6) + box(x - 1, y - 2, 52, 50, a, "#6b3820", 6)).join("") + `<path d="M46 78q30 20 54 0t58 40" fill="none" stroke="#2c1208" stroke-width="5" stroke-linecap="round"/>` + scatter(r, 12, 42, (x, y) => dot(x, y, 3, "#e6c08a"))],
    [/chikki/, (r) => plate + [[76, 78, 0], [124, 78, 6], [76, 126, -5], [124, 126, 3]].map(([x, y, a]) => box(x + 2, y + 4, 42, 42, a, "#0002") + box(x, y, 42, 42, a, "#b9671d")).join("") + scatter(r, 60, 48, (x, y, q) => oval(x, y, 5, 3.4, q() * 180, q() > .4 ? "#f3cd90" : "#8a4512"))],
    [/custard/, (r) => bowl("#fbe08a", "#e8f0ee") + scatter(r, 22, 54, (x, y, q) => dot(x, y, 8, ["#d8344a", "#8bc34a", "#ff9b2f", "#6a2c70"][Math.floor(q() * 4)]) + dot(x - 2, y - 2, 3, "#fff7"))],
  ];
  function salad(r, top) { return bowl("#4c8f38", "#f0e4cf") + scatter(r, 46, 60, (x, y, q) => oval(x, y, 16, 8, q() * 180, ["#8bc34a", "#5da43f", "#b4d96c", "#3f8534"][Math.floor(q() * 4)])) + ring(6, 36, (x, y) => top(x, y, r), 1) + scatter(r, 26, 54, (x, y) => dot(x, y, 2.4, "#fbe9bd")) + onion(100, 100); }

  const fallback = curry("#d8611f", chunk("#b65a24", "#e08b4a"), true);
  const grounds = { Biryani: "#7a2e1d", Chinese: "#b3261e", "South Indian": "#5b2a6e", "North Indian": "#c2571a", "Street Food": "#e5a412", Healthy: "#8fb63c", Seafood: "#13667a", Desserts: "#a63f60" };
  const draw = (name) => { const key = String(name).toLowerCase(); return (dishes.find(([re]) => re.test(key)) || [0, fallback])[1](rng(key)); };
  const svg = (view, body, extra = "") => `<svg viewBox="${view}" aria-hidden="true" focusable="false" ${extra}>${body}</svg>`;
  return {
    dish: (name) => svg("0 0 200 200", draw(name)),
    /* restaurant cover: two plates cropped on the cuisine's colour */
    cover: (cuisine, a, b) => svg("0 0 320 190", `<rect width="320" height="190" fill="${grounds[cuisine] || "#5b2a6e"}"/><g transform="translate(150 -34) scale(1.18)">${draw(a)}</g><g transform="translate(-44 48) scale(.95)">${draw(b || a)}</g>`, 'preserveAspectRatio="xMidYMid slice"'),
    ground: (cuisine) => grounds[cuisine] || "#5b2a6e",
    cuisines: { Biryani: "chicken biryani", "North Indian": "paneer butter masala", "South Indian": "masala dosa", Chinese: "veg hakka noodles", "Street Food": "pani puri", Healthy: "quinoa salad", Seafood: "prawn curry", Desserts: "gulab jamun" },
  };
})();
