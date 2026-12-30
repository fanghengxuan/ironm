// IronM 网页：首页（练 / 干饭）、IronM（对话）、图鉴、记录、我，都在这一个页面里（§121，§175 改成五格）。
// 只调用 mirobody 与 iron-m 的接口，不加载外部资源；浏览器里只存登录凭证。
"use strict";

const KEY = "iron.token";
const store = {
  get() { try { return localStorage.getItem(KEY) || ""; } catch { return ""; } },
  set(v) { try { v ? localStorage.setItem(KEY, v) : localStorage.removeItem(KEY); } catch { /* 隐私模式 */ } },
};
let cache = { metrics: null, profile: null, exercises: null, files: null, me: null };

// ---- 小工具 -------------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
// replaceChildren、append 和 h() 一样跳过 null、false（否则页面上会显示 "null"）
for (const name of ["replaceChildren", "append"]) {
  const raw = Element.prototype[name];
  Element.prototype[name] = function (...kids) { return raw.apply(this, kids.flat(Infinity).filter((k) => k != null && k !== false)); };
}

function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : String(kid));
  return el;
}
const SVG = "http://www.w3.org/2000/svg";
function s(tag, attrs = {}) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}
// 图标：造型来自 Lucide（lucide.dev，ISC 许可，见 web/THIRD-PARTY.md），按原样内联，不加载外部资源（spec [2026-10-23] §28）
const P = (d) => ["path", { d }];
const ICONS = {
  home: [P("M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"), P("M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z")],
  dumbbell: [P("M17.596 12.768a2 2 0 1 0 2.829-2.829l-1.768-1.767a2 2 0 0 0 2.828-2.829l-2.828-2.828a2 2 0 0 0-2.829 2.828l-1.767-1.768a2 2 0 1 0-2.829 2.829z"), P("m2.5 21.5 1.4-1.4"), P("m20.1 3.9 1.4-1.4"), P("M5.343 21.485a2 2 0 1 0 2.829-2.828l1.767 1.768a2 2 0 1 0 2.829-2.829l-6.364-6.364a2 2 0 1 0-2.829 2.829l1.768 1.767a2 2 0 0 0-2.828 2.829z"), P("m9.6 14.4 4.8-4.8")],
  coach: [P("M12 8V4H8"), ["rect", { width: "16", height: "12", x: "4", y: "8", rx: "2" }], P("M2 14h2"), P("M20 14h2"), P("M15 13v2"), P("M9 13v2")],
  food: [P("M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"), P("M7 2v20"), P("M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7")],
  chart: [P("M22 12h-4l-3 9L9 3l-3 9H2")],
  droplet: [P("M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z")],
  body: [["circle", { cx: "12", cy: "5", r: "1" }], P("m9 20 3-6 3 6"), P("m6 8 6 2 6-2"), P("M12 10v4")],
  user: [P("M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2"), ["circle", { cx: "12", cy: "7", r: "4" }]],
  trophy: [P("M6 9H4.5a2.5 2.5 0 0 1 0-5H6"), P("M18 9h1.5a2.5 2.5 0 0 0 0-5H18"), P("M4 22h16"), P("M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"), P("M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"), P("M18 2H6v7a6 6 0 0 0 12 0V2Z")],
  back: [P("m15 18-6-6 6-6")],
  image: [["rect", { width: "18", height: "18", x: "3", y: "3", rx: "2" }], ["circle", { cx: "9", cy: "9", r: "2" }], P("m21 15-3.1-3.1a2 2 0 0 0-2.8 0L6 21")],
  plus: [P("M5 12h14"), P("M12 5v14")],
  history: [P("M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"), P("M3 3v5h5"), P("M12 7v5l4 2")],
  send: [P("m5 12 7-7 7 7"), P("M12 19V5")],
  stop: [["rect", { x: "6", y: "6", width: "12", height: "12", rx: "2" }]],
  chevron: [P("m9 18 6-6-6-6")],
  search: [["circle", { cx: "11", cy: "11", r: "8" }], P("m21 21-4.3-4.3")],
  close: [P("M18 6 6 18"), P("m6 6 12 12")],
  check: [P("M20 6 9 17l-5-5")],
  timer: [["circle", { cx: "12", cy: "13", r: "8" }], P("M12 9v4l2 2"), P("M10 2h4")],
  arrowUp: [P("m18 15-6-6-6 6")],
  arrowDown: [P("m6 9 6 6 6-6")],
  bell: [P("M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"), P("M10.3 21a1.94 1.94 0 0 0 3.4 0")],
  mute: [P("M6 8a6 6 0 0 1 9.3-5"), P("M18 8c0 7 3 9 3 9H9"), P("M10.3 21a1.94 1.94 0 0 0 3.4 0"), P("m2 2 20 20")],
  x: [P("M18 6 6 18"), P("m6 6 12 12")],
  info: [["circle", { cx: "12", cy: "12", r: "10" }], P("M12 16v-4"), P("M12 8h.01")],
  alert: [P("m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"), P("M12 9v4"), P("M12 17h.01")],
  heart: [P("M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z")],
  wave: [P("M22 12h-4l-3 9L9 3l-3 9H2")],
  moon: [P("M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z")],
  up: [P("M7 10v12"), P("M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z")],
  down: [P("M17 14V2"), P("M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z")],
  logout: [P("m16 17 5-5-5-5"), P("M21 12H9"), P("M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4")],
  edit: [P("M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"), P("m15 5 4 4")],
  upload: [P("M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"), P("m17 8-5-5-5 5"), P("M12 3v12")],
  download: [P("M12 15V3"), P("M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"), P("m7 10 5 5 5-5")],
  note: [P("M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"), P("M14 2v4a2 2 0 0 0 2 2h4"), P("M10 9H8"), P("M16 13H8"), P("M16 17H8")],
  phone: [["rect", { width: "14", height: "20", x: "5", y: "2", rx: "2" }], P("M12 18h.01")],
  dna: [P("m10 16 1.5 1.5"), P("m14 8-1.5-1.5"), P("M15 2c-1.798 1.998-2.518 3.995-2.807 5.993"), P("m16.5 10.5 1 1"), P("m17 6-2.891-2.891"), P("M2 15c6.667-6 13.333 0 20-6"), P("m20 9 .891.891"), P("M3.109 14.109 4 15"), P("m6.5 12.5 1 1"), P("m7 18 2.891 2.891"), P("M9 22c1.798-1.998 2.518-3.995 2.807-5.993")],
  watch: [["circle", { cx: "12", cy: "12", r: "6" }], P("M12 10v2l1 1"), P("m16.13 7.66-.81-4.05a2 2 0 0 0-2-1.61h-2.68a2 2 0 0 0-2 1.61l-.78 4.05"), P("m7.88 16.36.8 4a2 2 0 0 0 2 1.61h2.72a2 2 0 0 0 2-1.61l.81-4.05")],
  file: [P("M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"), P("M14 2v4a2 2 0 0 0 2 2h4")],
  open: [P("M15 3h6v6"), P("M10 14 21 3"), P("M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6")],
  more: [["circle", { cx: "12", cy: "12", r: "1" }], ["circle", { cx: "19", cy: "12", r: "1" }], ["circle", { cx: "5", cy: "12", r: "1" }]],
  sun: [["circle", { cx: "12", cy: "12", r: "4" }], P("M12 2v2"), P("M12 20v2"), P("m4.93 4.93 1.41 1.41"), P("m17.66 17.66 1.41 1.41"), P("M2 12h2"), P("M20 12h2"), P("m6.34 17.66-1.41 1.41"), P("m19.07 4.93-1.41 1.41")],
  cloud: [P("M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z")],
  rain: [P("M4 14.899A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.242"), P("M16 14v6"), P("M8 14v6"), P("M12 16v6")],
  storm: [P("M6 16.326A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 .5 8.973"), P("m13 12-3 5h4l-3 5")],
  camera: [P("M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"), ["circle", { cx: "12", cy: "13", r: "3" }]],
  mic: [P("M12 19v3"), P("M19 10v2a7 7 0 0 1-14 0v-2"), ["rect", { x: "9", y: "2", width: "6", height: "13", rx: "3" }]],
  play: [P("M6 3l14 9-14 9z")],
  clapper: [P("M20.2 6 3 11l-.9-2.4c-.3-1.1.3-2.2 1.3-2.5l13.5-4c1.1-.3 2.2.3 2.5 1.3Z"), P("m6.2 5.3 3.1 3.9"), P("m12.4 3.4 3.1 4"), P("M3 11h18v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z")],
  // 底部五格（§175）：首页哑铃、IronM 对话气泡、图鉴书本、记录柱状、我（Lucide 造型）
  bubble: [P("M7.9 20A9 9 0 1 0 4 16.1L2 22Z")],
  book: [P("M12 7v14"), P("M3 18a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h5a4 4 0 0 1 4 4 4 4 0 0 1 4-4h5a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1h-6a3 3 0 0 0-3 3 3 3 0 0 0-3-3z")],
  bars: [P("M3 3v16a2 2 0 0 0 2 2h16"), P("M18 17V9"), P("M13 17V5"), P("M8 17v-3")],
  // §121 的四个旧标签图标（别处还在用）
  hexhome: [["polygon", { points: "12,2 21,7 21,17 12,22 3,17 3,7" }], ["circle", { cx: "12", cy: "12", r: "3" }]],
  atlas: [["rect", { x: "4", y: "3", width: "16", height: "18", rx: "1" }], P("M8 8h8M8 12h8M8 16h5")],
  record: [P("M4 20V10M10 20V4M16 20V13M22 20H2")],
  pilot: [P("M7 4h10l2 6-7 10-7-10z"), P("M9 10h6")],
  // 建档的图标卡片和饮食的替换、删除（§244 需求 7、§245）：火苗、二头肌、替换、垃圾桶照 Lucide，其余照同样的线条自己画
  male: [["circle", { cx: "10", cy: "14", r: "5" }], P("M13.6 10.4 19 5"), P("M15 5h4v4")],
  female: [["circle", { cx: "12", cy: "9", r: "5" }], P("M12 14v8"), P("M9 19h6")],
  flame: [P("M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z")],
  biceps: [P("M12.409 13.017A5 5 0 0 1 22 15c0 3.866-4 7-9 7-4.077 0-8.153-.82-10.371-2.462-.426-.316-.631-.832-.62-1.362C2.118 12.723 2.627 2 10 2a3 3 0 0 1 3 3 2 2 0 0 1-2 2c-1.105 0-1.64-.444-2-1"), P("M15 14a5 5 0 0 0-7.584 2"), P("M9.964 6.825C8.019 7.977 9.5 13 8 15")],
  barbell: [P("M2.5 12h19"), ["rect", { x: "5", y: "6.5", width: "3", height: "11", rx: "1" }], ["rect", { x: "16", y: "6.5", width: "3", height: "11", rx: "1" }], P("M3.5 9.5v5"), P("M20.5 9.5v5")],
  kettlebell: [P("M9 9.5V7a3 3 0 0 1 6 0v2.5"), ["circle", { cx: "12", cy: "15", r: "6" }]],
  band: [P("M5 8c0-3 3.5-4 7-1.5S19 10 19 8"), P("M5 8v8c0 3 3.5 4 7 1.5S19 14 19 16V8")],
  pullup: [P("M2 4h20"), P("M8 4v5"), P("M16 4v5"), ["circle", { cx: "12", cy: "9", r: "2" }], P("M8 9l4 3 4-3"), P("M12 12v5"), P("m10 21 2-4 2 4")],
  machine: [["rect", { x: "3", y: "3", width: "5", height: "18", rx: "1" }], P("M8 6h9.5l2.5 4"), P("M20 10v4"), P("M18 14h4"), P("M8 18h12v3")],
  gym: [P("M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18"), P("M2 22h20"), P("M10 6h4"), P("M10 10h4"), P("M10 14h4"), P("M10 22v-4h4v4")],
  both: [P("M8 3 4 7l4 4"), P("M4 7h16"), P("m16 21 4-4-4-4"), P("M20 17H4")],
  replace: [P("M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"), P("M21 3v5h-5"), P("M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"), P("M8 16H3v5")],
  flag: [P("M4 22V4"), P("M4 4h13l-2.5 4.5L17 13H4")],  // 举报（§279），照同样的线条画
  trash: [P("M3 6h18"), P("M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"), P("M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2")],
  // 训练计划页（§278）：调顺序、到那天再练、今天没练（Lucide 的 arrow-down-up、calendar、circle-help）
  pvSort: [P("m3 16 4 4 4-4"), P("M7 20V4"), P("m21 8-4-4-4 4"), P("M17 4v16")],
  pvCal: [["rect", { width: "18", height: "18", x: "3", y: "4", rx: "2" }], P("M16 2v4"), P("M8 2v4"), P("M3 10h18")],
  pvHelp: [["circle", { cx: "12", cy: "12", r: "10" }], P("M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"), P("M12 17h.01")],
  // 登录页输入框（§280）：邮箱、锁、盾牌勾（验证码）、带锁孔的锁（再输一遍），照 Lucide
  mail: [["rect", { width: "20", height: "16", x: "2", y: "4", rx: "2" }], P("m22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7")],
  lock: [["rect", { width: "18", height: "11", x: "3", y: "11", rx: "2" }], P("M7 11V7a5 5 0 0 1 10 0v4")],
  shieldCheck: [P("M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"), P("m9 12 2 2 4-4")],
  lockKey: [["circle", { cx: "12", cy: "16", r: "1" }], ["rect", { x: "3", y: "10", width: "18", height: "12", rx: "2" }], P("M7 10V7a5 5 0 0 1 10 0v3")],
};
function glyph(list, cls = "") {
  const svg = s("svg", { viewBox: "0 0 24 24", class: `i ${cls}`.trim(), "aria-hidden": "true" });
  for (const [tag, attrs] of list) svg.append(s(tag, attrs));
  return svg;
}
function icon(name, cls = "") {
  const svg = glyph(ICONS[name] || [], cls);
  if (name === "stop" || name === "play") svg.style.fill = "currentColor";
  return svg;
}
// 一格格往上的强度（日常活动五档、训练水平四档）：前 n 格填满
function meterIcon(n, of, cls = "") {
  const w = 20 / of;
  return glyph(Array.from({ length: of }, (_, k) => ["rect", { x: String(2 + k * w + 0.8), y: String(20 - (k + 1) * (16 / of)), width: String(w - 1.6),
    height: String((k + 1) * (16 / of)), rx: "1", fill: "currentColor", stroke: "none", opacity: k < n ? "1" : "0.25" }]), cls);
}
// 小人身上点一个关节（建档问伤病，§244）
const JOINT_DOTS = { "joint.shoulder": [[9, 7.5], [15, 7.5]], "joint.elbow": [[7.2, 11.2], [16.8, 11.2]], "joint.wrist": [[6, 14.6], [18, 14.6]],
  "joint.lumbar": [[12, 12]], "joint.hip": [[10.3, 14.6], [13.7, 14.6]], "joint.knee": [[9.6, 18.2], [14.4, 18.2]], "joint.ankle": [[9, 21.8], [15, 21.8]] };
function jointIcon(code, cls = "") {
  return glyph([["circle", { cx: "12", cy: "4", r: "2" }], P("M9 7.5h6"), P("M12 6v8.6"), P("M9 7.5 7.2 11.2 6 14.6"), P("M15 7.5l1.8 3.7 1.2 3.4"),
    P("M10.3 14.6h3.4"), P("M10.3 14.6 9.6 18.2 9 21.8"), P("M13.7 14.6l.7 3.6.6 3.6"),
    ...(JOINT_DOTS[code] || []).map(([x, y]) => ["circle", { cx: String(x), cy: String(y), r: "1.7", fill: "currentColor", class: "dot" }])], cls);
}

// IronM 的头像（§209 需求 3，取代 §175 的小黄鸡）：负责人在 Stitch 做的铁甲人图，整张原样缩小用、不裁剪，圆形深色底
function mech(size = 34) {
  return h("img", { src: "/iron/avatar-v1.png", width: String(size), height: String(size), class: "mech", alt: "", "aria-hidden": "true" });
}

async function api(path, opts = {}) {
  const headers = { "content-type": "application/json", ...(opts.headers || {}) };
  const token = store.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  let res;
  try { res = await fetch(path, { ...opts, headers }); } catch { throw new Error("连不上服务，请检查网络后再试"); }
  if (res.status === 401 || res.status === 403) { signOut(); throw new Error("登录已失效，请重新登录"); }
  const body = await res.json().catch(() => ({}));
  if (res.status === 428) throw noModelError(body);
  if (!res.ok) {
    const e = new Error(body.detail || body.msg || `请求失败（${res.status}）`);
    e.stale = res.headers.get("x-iron-stale") === "1";  // 计划在出卡后改过（§333 需求 3）：可以"仍然覆盖"
    throw e;
  }
  return body;
}
// 确认卡片的地址；force：计划在出卡后改过、他看了提示仍要用这张覆盖（§333 需求 3）
const draftUrl = (id, action, force = false) => `/iron/api/drafts/${encodeURIComponent(id)}/${action}${force ? "?force=true" : ""}`;
// 没填自己的模型（§167）：服务端回 428；出错的地方用 errLine 给"去填模型"的入口
// §436：和 README 里的地址一致
const APP_URL = "https://github.com/thetahealth/ironm/releases/latest";
function projectLink(label, repo = "ironm") {
  return h("a", { href: "https://github.com/thetahealth/" + repo, target: "_blank", rel: "noopener" }, label);
}
const NO_MODEL = "先在「我 → 模型和 API」填你自己的模型，这个功能要用你的模型。";
function noModelError(body) { const e = new Error(body?.detail || NO_MODEL); e.noModel = true; return e; }
function errLine(err, cls = "error") {
  return h("p", { class: cls, role: "alert" }, err.message,
    err.noModel ? h("button", { class: "link", type: "button", onclick: () => modelSheet() }, " 去填模型") : null);
}
// mirobody 的接口外面包了一层 {code, msg, data}
async function apiData(path, opts) {
  const body = await api(path, opts);
  if (body.code !== undefined && body.code !== 0) throw new Error(body.msg || "请求没有成功");
  return body.data ?? body;
}

async function metrics(force = false) {
  if (!cache.metrics || force) cache.metrics = await api("/iron/api/metrics");
  return cache.metrics;
}
async function profile(force = false) {
  if (!cache.profile || force) cache.profile = await api("/iron/api/profile");
  return cache.profile;
}
async function exercises() {
  if (!cache.exercises) cache.exercises = await api("/iron/api/exercises");
  return cache.exercises;
}
const byKey = (list) => Object.fromEntries(list.metrics.map((m) => [m.key, m]));

function num(v) {
  if (v == null) return "—";
  if (Math.abs(v) >= 1000) return Math.round(v).toLocaleString("zh-CN");
  return String(Math.round(v * 100) / 100);
}
function md(iso) {
  const [, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  return m && d ? `${m}月${d}日` : "";
}
function todayLabel() {
  const d = new Date();
  return `${d.getMonth() + 1}月${d.getDate()}日 星期${"日一二三四五六"[d.getDay()]}`;
}
function tokenEmail() {
  try {
    const part = store.get().split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(decodeURIComponent(escape(atob(part + "=".repeat((4 - (part.length % 4)) % 4))))).email || "";
  } catch { return ""; }
}
function signOut() { store.set(""); cache = { metrics: null, profile: null, exercises: null, files: null, me: null }; myMovesCache = null; resetChat(); render(); }

// ---- 通用组件 -----------------------------------------------------------------------------
function section(title, action, ...body) {
  const head = title || action ? h("div", { class: "section-head" }, title ? h("h2", {}, title) : null, action) : null;
  return h("section", { class: "section" }, head, ...body);
}
// 示意照片的署名收成页面底部一行「照片来源」，点开再列作者（12-22 页面检查）
function photoCredits(used) {
  return used.length ? h("details", { class: "pv-credit" }, h("summary", {}, "图片来源"),
    [...new Map(used.map((im) => [im.page || im.author, im])).values()].map((im, i) => [i ? "、" : "", im.page ? h("a", { href: im.page, target: "_blank", rel: "noopener" }, im.author) : im.author])) : null;
}
function more(label, href) { return h("a", { href }, label, icon("chevron", "xs")); }
function chip(text, tone = "") { return text ? h("span", { class: `chip ${tone}` }, text) : null; }
function failed(err, retry) {
  return h("div", { class: "card" },
    h("div", { class: "error-card" }, icon("alert"), h("div", {}, h("strong", {}, "没能加载"), h("p", { class: "muted" }, err.message || String(err)))),
    retry ? h("button", { class: "btn ghost small", type: "button", onclick: retry }, "重试") : null);
}
function skeleton(...heights) { return heights.map((px) => h("div", { class: "skeleton", style: `height:${px}px` })); }

// 趋势图：bars 为柱状（步数），其余为折线；最后一个点标出来
function spark(series, { bars = false } = {}) {
  const vs = series.map((p) => p[1]);
  const n = vs.length;
  let lo = Math.min(...vs), hi = Math.max(...vs);
  if (bars) { lo = 0; hi = hi * 1.08 || 1; } else { const pad = (hi - lo || Math.abs(hi) || 1) * 0.15; lo -= pad; hi += pad; }
  const X = (i) => (n === 1 ? 50 : (i / (n - 1)) * 100);
  const Y = (v) => 100 - ((v - lo) / (hi - lo)) * 100;
  const svg = s("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" });
  if (bars) {
    const w = 100 / n;
    vs.forEach((v, i) => svg.append(s("rect", { class: `bar${i === n - 1 ? " last" : ""}`, x: i * w + w * 0.18, width: w * 0.64, y: Y(v), height: 100 - Y(v), rx: 0.6 })));
  } else {
    const pts = vs.map((v, i) => `${X(i).toFixed(2)},${Y(v).toFixed(2)}`).join(" ");
    svg.append(s("polygon", { class: "area", points: `0,100 ${pts} 100,100` }), s("polyline", { class: "line", points: pts }));
  }
  const box = h("div", { class: "spark" }, svg);
  if (!bars) box.append(h("span", { class: "end", style: `left:${X(n - 1)}%;top:${Y(vs[n - 1])}%` }));
  return box;
}
function chart(m) {
  const vs = m.series.map((p) => p[1]);
  return h("div", { class: "section" },
    spark(m.series, { bars: m.key === "steps" }),
    h("div", { class: "tile-foot" },
      h("span", {}, `${md(m.series[0][0])} – ${md(m.series[m.series.length - 1][0])}`),
      h("span", {}, `最高 ${num(Math.max(...vs))} · 最低 ${num(Math.min(...vs))}`)));
}

function valueText(m) {
  if (m.display) return m.display;
  if (m.value == null) return "—";
  if (m.key === "weight_trend") return `${m.value > 0 ? "+" : m.value < 0 ? "−" : ""}${Math.abs(m.value).toFixed(2)}`;
  return num(m.value);
}
// 带单位的数（§246）：按住左右拖一格一格改，点一下照旧用键盘填。step 是拖一格变多少（不给就用格子的 step），
// start() 是空格子从哪开始拖（不给就用格子里淡淡写着的数，再没有用下限）。拖的时候发 input、松手发 change，原来的处理照旧
const SCRUB_PX = 12;  // 拖多远算一格
function scrub(el, { step, start } = {}) {
  const by = step || Number(el.step) || 1;
  const min = el.min === "" ? -Infinity : Number(el.min), max = el.max === "" ? Infinity : Number(el.max);
  const digits = (String(by).split(".")[1] || "").length;
  el.classList.add("scrub");
  let x0 = null, y0 = 0, v0 = 0, last = null, moved = false;
  const from = () => {
    if (el.value !== "" && Number.isFinite(Number(el.value))) return Number(el.value);
    const s = start?.();
    if (s != null && Number.isFinite(Number(s))) return Number(s);
    const p = Number(el.placeholder);
    return el.placeholder && Number.isFinite(p) ? p : Number.isFinite(min) ? min : 0;
  };
  el.addEventListener("pointerdown", (e) => {
    if (e.button > 0 || el.disabled || el.readOnly) return;
    x0 = e.clientX; y0 = e.clientY; moved = false; last = null;
  });
  el.addEventListener("pointermove", (e) => {
    if (x0 == null) return;
    const dx = e.clientX - x0, dy = e.clientY - y0;
    if (!moved) {
      if (Math.abs(dx) < 6) return;
      if (Math.abs(dy) > Math.abs(dx)) { x0 = null; return; }  // 上下滑是在翻页
      moved = true; v0 = from();
      el.classList.add("dragging");
      try { el.setPointerCapture(e.pointerId); } catch { /* 拿不到也照样拖 */ }
      if (document.activeElement === el) el.blur();
    }
    e.preventDefault();
    const raw = v0 + Math.round(dx / SCRUB_PX) * by;
    const v = Number(Math.min(max, Math.max(min, Math.round(raw / by) * by)).toFixed(digits));
    el.style.backgroundPositionX = `${Math.round(dx)}px`;
    if (v === last) return;
    if (last != null) navigator.vibrate?.(4);
    last = v; el.value = String(v);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const end = () => {
    if (x0 == null && !moved) return;
    x0 = null;
    if (!moved) return;
    el.classList.remove("dragging");
    el.style.backgroundPositionX = "";
    if (last != null) el.dispatchEvent(new Event("change", { bubbles: true }));
    setTimeout(() => { moved = false; }, 0);
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);
  el.addEventListener("click", (e) => { if (moved) { e.preventDefault(); el.blur(); } });  // 刚拖完不弹键盘
  return el;
}
function pressable(el, action) {
  el.setAttribute("role", "button"); el.setAttribute("tabindex", "0");
  el.addEventListener("click", action);
  el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); action(); } });
  return el;
}
function tile(m, { wide = false, brief, tone, empty } = {}) {
  const series = m.series || [];
  const shown = m.value == null && empty ? empty : valueText(m);  // 没数时写一句，不写"—"
  return pressable(h("div", { class: `tile${wide ? " wide" : ""}`, "aria-label": `${m.name}，点开看怎么算的` },
    h("div", { class: "tile-head" }, h("span", { class: "tile-name" }, m.name), chip(brief ?? m.brief, tone ?? m.tone)),
    h("div", { class: `tile-value${shown.length > 6 ? " long" : ""}` }, shown, m.unit ? h("small", {}, m.unit) : null),
    series.length > 1 ? spark(series, { bars: m.key === "steps" }) : null,
    wide && series.length > 1 ? h("div", { class: "tile-foot" }, h("span", {}, md(series[0][0])), h("span", {}, md(series[series.length - 1][0]))) : null),
  () => metricSheet(m));
}

// ---- 详情：底部弹出 -----------------------------------------------------------------------
let sheetAsk = null;  // 他自己关弹窗时先问一句（改记录没存，§535）：返回 true 就先不关
const leaveSheet = () => { if (!sheetAsk?.()) closeSheet(); };
function openSheet(title, ...content) {
  closeSheet();
  const close = h("button", { class: "icon-btn", type: "button", "aria-label": "关闭", onclick: leaveSheet }, icon("close", "sm"));
  const sheet = h("div", { class: "sheet", role: "dialog", "aria-modal": "true", "aria-label": title },
    h("div", { class: "sheet-grip" }),
    h("div", { class: "sheet-head" }, h("h2", {}, title), close),
    h("div", { class: "sheet-body" }, ...content));
  $("sheet-root").replaceChildren(h("div", { class: "sheet-overlay", onclick: leaveSheet }), sheet);
  document.body.classList.add("locked");
  close.focus({ preventScroll: true });
}
function closeSheet() {
  sheetAsk = null;
  const root = $("sheet-root");
  if (root && root.childElementCount) root.replaceChildren();
  document.body.classList.remove("locked");
}
document.addEventListener("keydown", (e) => { if (e.key === "Escape") leaveSheet(); });

function metricSheet(m) {
  const facts = [["结论", m.text], ["怎么算的", m.how], ["用了哪些数据", m.data], ["依据", m.source]].filter(([, v]) => v);
  openSheet(m.name,
    m.value != null ? h("div", { class: "sheet-big" }, h("span", { class: "v" }, valueText(m), m.unit ? h("small", {}, m.unit) : null), chip(m.brief, m.tone)) : null,
    (m.series || []).length > 1 ? chart(m) : null,
    h("dl", { class: "facts" }, facts.map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))),
    (m.missing || []).some((x) => x.includes("个人中心")) ? h("a", { class: "btn block", href: "#me" }, "去「我」里填写") : null,
    (m.missing || []).some((x) => x.includes("手表")) ? h("button", { class: "btn block", type: "button", onclick: appleSheet }, icon("phone", "sm"), "导入苹果健康数据") : null,
    CALC_FROM[m.key] ? h("div", { class: "calc-from" }, h("h3", {}, "这个数不能直接改"), h("p", {}, CALC_FROM[m.key][0]), h("p", { class: "muted" }, CALC_FROM[m.key][1]),
      h("a", { class: "btn ghost block", href: "#me", onclick: closeSheet }, "去「我」里修改")) : null,
    MANUAL[m.key] ? h("div", {}, h("h3", {}, "自己记一条、改或删"), recordBox(MANUAL[m.key])) : null,
    h("button", { class: "btn ghost block", type: "button", onclick: () => askCoach(`我的${m.name}最近怎么样？说明什么？`) }, icon("coach", "sm"), "问问教练"));
}

// ---- 首页：状态卡、计划表、训练日历（spec [2026-10-23] §13）-------------------------------------
const QUICK = {
  "只有 30 分钟": "今天只有 30 分钟，怎么练最有效？",
  "在家没有器械": "今天在家、没有器械，怎么练？",
  "今天想练腿": "今天想练腿，怎么安排？",
  "今天有点累": "今天有点累，还要练吗？怎么安排？",
};
const WEEK = ["一", "二", "三", "四", "五", "六", "日"];
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

// 首页（§175 照参照图）：一页里放 今天练什么 和 今天吃；"饮食账单"进原来的干饭整页（#home/eat）
const HOME_SEGS = [["home", "练"], ["home/eat", "干饭"]];  // 旧的两段，只留给测试和旧地址参照
function homeSeg(cur) {
  return h("div", { class: "seg page-seg", role: "tablist", "aria-label": "首页" }, HOME_SEGS.map(([k, label]) =>
    h("a", { href: `#${k}`, role: "tab", class: k === cur ? "on" : "", "aria-selected": String(k === cur) }, label)));
}
async function homePage(view, sub) {
  if (sub === "eat") {
    return food(view);  // 底栏"饮食"（§434）
  }
  if (sub === "eat-plan") {  // 改计划（§251）
    return dietPlanPage(view);
  }
  return home(view);
}

// 首页（§252，取代 §175、§197 的排法）：顶栏热搜；继续训练、填模型、器材、提醒、打卡状态（有才有）；今天练（人体图当主角）和
// 今天的动作；今天吃、睡眠心率两格；这周每天一张卡；IronM 的待确认（一行）
async function home(view) {
  const [brief, training, week, lib, gear, photos, mine, meals, m, , , water] = await Promise.all([
    api("/iron/api/brief").catch(() => null),
    api("/iron/api/training").catch(() => null),
    api("/iron/api/week").catch(() => null),
    exercises().catch(() => null),
    api("/iron/api/gear").catch(() => null),
    api("/iron/api/train-images").catch(() => null),
    api("/iron/api/my-model").catch(() => null),
    api("/iron/api/meals").catch(() => null),
    metrics().then(byKey).catch(() => ({})),
    checkLive(),
    profile().catch(() => null),  // 人体图按性别画
    api("/iron/api/water").catch(() => null),
  ]);
  planSessions = training?.plan?.sessions || []; planTargets = training?.targets || {}; planWeights = training?.weights || {};
  view.append(
    liveNow ? liveEntry({ today_plan: true }) : null,  // 继续时也补上今天计划（§123）
    gearCard(gear),
    alertsBox(brief),
    brief?.checkin ? h("section", { class: "card hc" }, checkinRow(brief.checkin)) : null,
    trainCard(brief, training, week, lib, photos?.images || {}, mine),
    training?.plan ? modelCard(mine) : null,  // 先有计划练起来，再提填模型（§545）
    h("div", { class: "home-duo" }, eatCard(meals, m), vitalsRow(brief, m)),
    waterRow(water),
    coachCard());
}

// 这周七天（§434 取代 §252 的日卡，和 App 一样一条玻璃）：周几、几号、练哪（练完的打勾）；今天白底。点哪天进计划页停在那天
function weekStrip(tr, week, lib = null) {
  if (!tr?.plan || !week?.days?.length) return null;
  return h("nav", { class: "card wk7", "aria-label": "这周七天" }, week.days.map((c) => {
    const v = c.session ? c.version || c.session : null;
    const go = () => { planDay = c.date; location.hash = "#plan"; };
    return h("button", { type: "button", class: c.today ? "on" : "", "aria-label": `${c.weekday}${c.today ? "（今天）" : ""}：${v ? v.name : "休息"}${c.done ? "，练过了" : ""}`, onclick: go },
      h("small", {}, c.weekday.slice(1)), h("b", { class: "num" }, String(Number(c.date.slice(8)))),
      c.done ? icon("check", "xs") : h("small", {}, v ? (pvPart(v.items, lib) || v.name).slice(0, 1) : "休"));
  }));
}

// 人体图（§252）：正面、背面，今天主要练到的肌肉亮珊瑚红；部位用大白话标在图旁边（大腿前侧、臀……）。
// 图是一份共用的文件，读到了再画，读不到就不放
const hitsOf = (lib, name) => (lib ?? cache.exercises)?.exercises?.find((x) => x.name === name)?.hits || { main: [], assist: [] };
const PLAIN_GROUP = {
  "group.chest": "胸", "group.shoulders": "肩", "group.traps": "斜方", "group.middle_back": "中背", "group.lats": "背",
  "group.lower_back": "下背", "group.biceps": "上臂前侧", "group.triceps": "上臂后侧", "group.forearms": "前臂",
  "group.abdominals": "腹", "group.glutes": "臀", "group.quadriceps": "大腿前侧", "group.hamstrings": "大腿后侧",
  "group.adductors": "大腿内侧", "group.calves": "小腿", "group.hip_flexors": "髋前侧", "group.neck": "颈",
};
function todayMuscles(items, lib) {
  const main = new Set(), groups = new Map();
  for (const it of items || []) {
    for (const x of hitsOf(lib, it.exercise).main) {
      x.flat.forEach((f) => main.add(f));
      const key = x.group || x.name;
      const g = groups.get(key) || { word: PLAIN_GROUP[x.group] || x.name, sets: 0, flat: x.flat[0] };
      g.sets += it.sets || 1;  // 练到的部位按组数排
      groups.set(key, g);
    }
  }
  return { main, groups: [...groups.values()].sort((a, b) => b.sets - a.sets) };
}
// 热力晕染（§324）：练到的肌肉底下垫一层模糊的同形色块，往外晕开；上面用由亮到深的渐变。
// 每张图自己一份 defs（id 不重复）；颜色都取 CSS 变量，渐变和模糊交给样式用 --heat-fill、--heat-blur
let heatSeq = 0;
function heatDefs(svg) {
  const n = ++heatSeq, defs = s("defs", {});
  const blur = s("filter", { id: `hblur${n}`, x: "-40%", y: "-40%", width: "180%", height: "180%" });
  blur.append(s("feGaussianBlur", { stdDeviation: "16" }));
  const grad = s("radialGradient", { id: `hgrad${n}`, cx: ".45", cy: ".4", r: ".75" });
  for (const [o, c] of [["0", "--amber"], [".55", "--load-hot"], ["1", "--fire"]]) grad.append(s("stop", { offset: o, style: `stop-color:var(${c})` }));
  defs.append(blur, grad);
  svg.append(defs);
  svg.style.setProperty("--heat-fill", `url(#hgrad${n})`);
  return `url(#hblur${n})`;
}
// 晕开的那一层：只是垫在底下的影子，不接点按
const heatGlow = (blur, parts, cls) => {
  const g = s("g", { class: `heat-glow ${cls}`, filter: blur, "aria-hidden": "true" });
  for (const d of parts) g.append(s("path", { d }));
  return g;
};
function bodyFigs(main, cls, drawn = null) {
  const box = h("div", { class: cls, "aria-hidden": "true" });
  loadFlat().then((data) => {
    const figs = data.figures[cache.profile?.sex === "female" ? "female" : "male"] || data.figures.male;
    box.replaceChildren(...["front", "back"].map((side) => {
      const f = figs[side], [x, y, w, hgt] = f.viewBox;
      const svg = s("svg", { viewBox: `${x} ${y} ${w} ${hgt}` });
      const blur = heatDefs(svg);
      const hot = f.parts.filter((part) => main.has(`${side}:${part.slug}`)).flatMap((part) => part.d);
      if (hot.length) svg.append(heatGlow(blur, hot, "bf-glow"));
      for (const part of f.parts) {
        const k = `${side}:${part.slug}`;
        const g = s("g", { class: main.has(k) ? "bf-main" : part.slug === "hair" ? "bf-hair" : "bf-base", "data-k": k });
        for (const d of part.d) g.append(s("path", { d }));
        svg.append(g);
      }
      return svg;
    }));
    drawn?.(box);
  }).catch(() => box.remove());
  return box;
}

// 大字天气（§252）：温度大字，下面天气和城市；没设城市、读不到就不写
// 今天的天气一行（§197，放在今日委托里）：没设城市、读不到就不写
function questWeather(week) {
  const wx = week?.days?.find((d) => d.today)?.weather;
  if (!wx) return null;
  const range = wx.tmin != null && wx.tmax != null ? `（${wx.tmin}–${wx.tmax}°）` : "";
  const ic = /雷/.test(wx.text) ? "storm" : /雨|雪/.test(wx.text) ? "rain" : /阴|云|雾|霾/.test(wx.text) ? "cloud" : "sun";
  return h("p", { class: `quest-wx${wx.level && wx.level !== "good" ? " warn" : ""}` }, icon(ic, "xs"),
    h("span", {}, `${wx.text} ${wx.temp}°${range}${wx.name ? ` · ${wx.name}` : ""}`));
}

// ---- 填自己的模型（§167）：没填时首页提示，填了就不再出现；"以后再说"这次先收起（浏览器只存登录凭证） ----
let modelLater = false;
function modelCard(mine) {
  if (!mine || mine.model || modelLater) return null;  // 读不到就不提示，免得误报
  const card = h("section", { class: "card hc model-card" });
  card.append(hcHead("填你自己的模型"),
    h("p", { class: "muted" }, "IronM 用你自己的模型回答问题、估热量、认器械。先填一个（DeepSeek、通义千问、智谱等都可以），记训练、看计划不用填也能用。"),
    h("button", { class: "btn block", type: "button", onclick: () => modelSheet() }, "去填模型"),
    h("button", { class: "link gear-later", type: "button", onclick: () => { modelLater = true; card.remove(); } }, "以后再说"));
  return card;
}

// ---- 场所与器材（spec [2026-10-23] §107）：首页卡片和"我的"用同一张表，存进记忆里同一份 ----
const GEAR_PLACES = [["gym", "健身房"], ["home", "家里"], ["both", "都有"]];
const GEAR = [["哑铃", "哑铃"], ["壶铃", "壶铃"], ["弹力带", "弹力带"], ["杠铃", "杠铃"], ["单杠", "单杠"], ["器械", "健身器械"]];
const GEAR_WORDS = Object.fromEntries(GEAR);
const GEAR_HEAVY = ["哑铃", "壶铃", "杠铃"];  // 可以填"最重几公斤"的几样（§327）
// 自己加的"1kg哑铃""5 公斤壶铃"：认成勾上那一样、带上重量（§327）
const gearWithKg = (v) => {
  const a = v.match(/^(?:一对|一副|两个|一个|一只|可调)?(\d{1,3}(?:\.\d{1,2})?)(kg|KG|Kg|公斤|千克|斤)的?(?:可调)?(哑铃|壶铃|杠铃)$/);
  const b = a ? null : v.match(/^(?:可调)?(哑铃|壶铃|杠铃)(\d{1,3}(?:\.\d{1,2})?)(kg|KG|Kg|公斤|千克|斤)$/);
  const [num, unit, kind] = a ? [a[1], a[2], a[3]] : b ? [b[2], b[3], b[1]] : [];
  if (!kind) return null;
  const kg = Number(num) / (unit === "斤" ? 2 : 1);
  return kg >= 0.5 && kg <= 300 ? { kind, kg } : null;
};
const GEAR_STEPPED = ["哑铃", "壶铃"];  // 可以填有哪几档的（§521）
// "5、7.5、10"认成几档：去重、从轻到重；写得不对返回 null
const tierList = (text) => {
  const parts = String(text || "").replace(/公斤|千克|kg/gi, " ").split(/[、，,；;/\s]+/).filter(Boolean), nums = parts.map(Number);
  if (nums.length > 30 || nums.some((x) => !(x >= 0.5 && x <= 300))) return null;
  return [...new Set(nums)].sort((a, b) => a - b);
};
// 加减一档：到他有的下一档；没有更重、更轻的就停在头上
const tierMove = (tiers, kg, d) => {
  const v = kg ?? 0, more = d > 0 ? tiers.find((x) => x > v) : tiers.findLast((x) => x < v);
  return more ?? (d > 0 ? tiers[tiers.length - 1] : tiers[0]);
};
const gearTiersOf = (g) => Object.fromEntries(Object.entries(g?.tiers || {}).map(([k, v]) => [k, v.join("、")]));
// 填的几档：写错了抛出原因，页面照样显示
const gearTiersBody = (st) => {
  const out = {};
  for (const k of GEAR_STEPPED) {
    if (!st.gear.has(k)) continue;
    const got = tierList(st.tiers[k]);
    if (!got) throw new Error(`${k}的几档写 0.5 到 300 的数，用顿号隔开，如 5、10`);
    if (got.length) out[k] = got;
  }
  return out;
};
// 勾了哑铃、壶铃、杠铃时的"最重几公斤"（选填）；哑铃、壶铃能写有哪几档，写了就不用再填最重
const gearKgRow = (st) => {
  const on = GEAR_HEAVY.filter((k) => st.gear.has(k));
  if (!on.length) return null;
  return h("div", { class: "gear-kg" }, on.flatMap((k) => {
    const input = scrub(h("input", { type: "number", inputmode: "decimal", min: "0.5", max: "300", step: "0.5", value: st.kg[k] ?? "",
      placeholder: "选填", "aria-label": `${k}最重几公斤` }));
    input.addEventListener("input", () => { const v = Number(input.value); if (input.value && v >= 0.5 && v <= 300) st.kg[k] = v; else delete st.kg[k]; });
    const most = h("label", {}, h("span", {}, `${k}最重`), input, h("span", {}, "公斤"));
    if (!GEAR_STEPPED.includes(k)) return [most];
    const steps = h("input", { class: "gear-steps", type: "text", maxlength: "120", value: st.tiers[k] ?? "", placeholder: "如 5、10，选填", "aria-label": `${k}有哪几档，一只几公斤` });
    steps.addEventListener("input", () => { st.tiers[k] = steps.value; most.hidden = !!steps.value.trim(); });
    most.hidden = !!steps.value.trim();
    return [h("label", {}, h("span", {}, `${k}有`), steps, h("span", {}, "公斤")), most];
  }));
};
const gearKgBody = (st) => Object.fromEntries(Object.entries(st.kg).filter(([k]) => st.gear.has(k)));
const gearLine = (g) => {
  const kg = g.max_kg || {}, tiers = g.tiers || {};
  const have = [...g.gear.map((x) => tiers[x] ? `${GEAR_WORDS[x]}（${tiers[x].join("、")} 公斤）` : kg[x] ? `${GEAR_WORDS[x]}（最重 ${kg[x]} 公斤）` : GEAR_WORDS[x]), ...(g.custom || [])];
  const home = have.length ? `家里有${have.join("、")}` : "家里只有自重";
  return g.place === "gym" ? "在健身房练，器械都有" : g.place === "both" ? `健身房和家里都练，${home}` : `在家练，${home.slice(2)}`;
};
let gearLater = false;  // 首页卡片点了"以后再说"：这次先收起，下次进首页再出现

function gearForm(g, done) {
  const st = { place: g?.place || null, gear: new Set(g?.gear || []), custom: [...(g?.custom || [])], kg: { ...(g?.max_kg || {}) }, tiers: gearTiersOf(g) };
  const home = h("div", { class: "st-row" });
  const msg = h("p", { class: "muted", role: "status" });
  const save = h("button", { class: "btn block", type: "button", onclick: async () => {
    save.disabled = true;
    try { done(await api("/iron/api/gear", { method: "PUT", body: JSON.stringify({ place: st.place, gear: [...st.gear], custom: st.custom, max_kg: gearKgBody(st), tiers: gearTiersBody(st) }) })); }
    catch (err) { msg.className = "error"; msg.textContent = err.message; save.disabled = false; }
  } }, "好了");
  // 自己加器材（§107 补充）：只写有的；和上面同名的、重复的不再加
  const input = h("input", { type: "text", maxlength: "12", placeholder: "其他器材，比如跳绳、TRX", "aria-label": "其他器材", enterkeyhint: "done" });
  const add = () => {
    const v = input.value.replace(/[、，,；;。\s]+/g, "");
    msg.className = "muted"; msg.textContent = "";
    if (!v) return;
    if (/没有|无|不/.test(v)) { msg.textContent = "写有的器材就行，没有的不用写"; return; }
    if (st.custom.length >= 8) { msg.textContent = "最多加 8 样"; return; }
    const same = GEAR.find(([k, w]) => k === v || w === v), withKg = gearWithKg(v);
    if (same) st.gear.add(same[0]); else if (withKg) { st.gear.add(withKg.kind); if (st.tiers[withKg.kind]?.trim()) st.tiers[withKg.kind] += `、${withKg.kg}`; else st.kg[withKg.kind] = withKg.kg; }
    else if (!st.custom.includes(v)) st.custom.push(v);
    input.value = ""; draw(); input.focus();
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); add(); } });  // 输入法选字时的回车不算
  const draw = () => {
    home.hidden = !st.place || st.place === "gym";
    home.replaceChildren(h("span", { class: "label" }, "家里有什么"),
      choice([...GEAR, ["none", "只有自重"]], (k) => k === "none" ? !st.gear.size && !st.custom.length : st.gear.has(k),
        (k) => { if (k === "none") { st.gear.clear(); st.custom = []; } else if (!st.gear.delete(k)) st.gear.add(k); draw(); }),
      gearKgRow(st),
      st.custom.length ? h("div", { class: "st-chips" }, st.custom.map((n) => h("span", { class: "gear-tag" }, n,
        h("button", { type: "button", "aria-label": `删掉${n}`, onclick: () => { st.custom = st.custom.filter((x) => x !== n); msg.textContent = ""; draw(); } }, icon("x", "xs"))))) : null,
      h("div", { class: "gear-add" }, input, h("button", { class: "btn small ghost", type: "button", onclick: add }, "加上")));
    save.disabled = !st.place;
  };
  draw();
  return h("div", { class: "gear-form" },
    h("div", { class: "st-row" }, h("span", { class: "label" }, "一般在哪练"),
      choice(GEAR_PLACES, (k) => st.place === k, (k) => { st.place = k; draw(); })),
    home, save, msg);
}

// 存完：计划里有要用他没有的器械的动作时，给一个进对话的按钮，改不改由他和管家定
function gearResult(r) {
  if (!r.lacking?.length) return null;
  return h("div", { class: "gear-lack" },
    h("p", {}, `计划里有 ${r.lacking.length} 个动作要用你没有的器械：${r.lacking.join("、")}`),
    h("button", { class: "btn small", type: "button", onclick: () => askCoach(`我刚在器材页改了器材，计划里${r.lacking.join("、")}要用我没有的器械，帮我按现在的器械调一下计划`, "plan") }, icon("coach", "sm"), "让 IronM 按现在的器械调"));
}

function gearCard(g) {
  if (!g || g.known || gearLater) return null;
  const card = h("section", { class: "card hc gear-card" });
  card.append(hcHead("场所与器材"),
    h("p", { class: "muted" }, "填一次就好，排计划、换动作都按这个。以后在「我」里改，或者直接跟 IronM 说。"),
    gearForm(null, (r) => {
      flash("记下了");
      const lack = gearResult(r);
      if (lack) card.replaceChildren(hcHead("场所与器材"), h("p", { class: "muted" }, gearLine(r)), lack); else card.remove();
    }),
    h("button", { class: "link gear-later", type: "button", onclick: () => { gearLater = true; card.remove(); } }, "以后再说"));
  return card;
}

function gearSection() {
  const row = h("div", { class: "card gear-row" }, h("p", { class: "muted" }, "正在读取…"));
  const draw = (g) => row.replaceChildren(
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, g.known && g.place ? gearLine(g) : g.known ? "IronM 记过，但没说在哪练" : "还没填"),
      g.text && !g.form ? h("span", { class: "row-sub" }, `IronM 记的：${g.text}`) : null,
      h("span", { class: "row-sub" }, "也可以直接跟 IronM 说，比如「搬家了，家里只有哑铃」。")),
    h("div", { class: "btn-row" },
      h("button", { class: "btn small", type: "button", onclick: () => {
        const box = h("div", { class: "sheet-stack" });
        box.append(gearForm(g, (r) => {
          draw(r); flash("记下了");
          const lack = gearResult(r);
          if (lack) box.replaceChildren(lack); else closeSheet();
        }));
        openSheet("场所与器材", box);
      } }, g.known ? "修改" : "填一下"),
      h("button", { class: "btn quiet small", type: "button", onclick: () => { location.hash = "#chat"; } }, icon("coach", "sm"), "跟 IronM 说")));
  api("/iron/api/gear").then(draw).catch(() => row.replaceChildren(h("p", { class: "muted" }, "暂时读不到，稍后再试。")));
  return section("场所与器材", null, row);
}

// ---- 首页三块（spec [2026-10-23] §104 需求 3）：看一部分，点开就地展开 ----
const exImg = (lib, name) => {
  const x = lib?.exercises?.find((e) => e.name === name);
  return (x?.gif?.own ? x.images?.[0] : x?.gif || x?.images?.[0])?.url || "";  // 有动图先用动图（§144）；IronM 动作图用第 3 帧（§352）
};
function thumb(lib, name, cls = "thumb") {
  const url = exImg(lib, name);
  return url ? h("img", { class: cls, src: url, alt: "", loading: "lazy" }) : h("span", { class: `${cls} none` }, icon("dumbbell", "sm"));
}
const hcHead = (label, extra) => h("div", { class: "hc-head" }, h("span", { class: "label" }, label), extra || null);
// 读不到和没有分开：读不到时说读不到，不当成"没有计划"（§104 需求 1）
const notLoaded = (label, what) => h("section", { class: "card hc" }, hcHead(label),
  h("p", { class: "muted" }, `没读到${what}。`), h("button", { class: "btn ghost small", type: "button", onclick: () => render() }, "重试"));

const partOf = (lib, name) => lib?.exercises?.find((x) => x.name === name)?.part || "";
const fig = (n, unit) => h("div", { class: "fig" }, h("b", { class: "fig-n" }, String(n)), h("span", {}, unit));
function weekDots(brief) {
  const planned = brief?.week?.planned || brief?.week?.due || 0, done = brief?.week?.done || 0;
  if (!planned) return null;
  return h("div", { class: "week-line" },
    h("div", { class: "week-dots", role: "img", "aria-label": `这周练了 ${done} 次，计划 ${planned} 次` },
      Array.from({ length: Math.max(planned, done) }, (_, i) => h("i", { class: i < done ? "on" : "" }))),
    h("span", {}, `这周练了 ${done} 次，计划 ${planned} 次`));
}
// 今日委托的照片（§131）：按今天练得最多的部位取，带署名；没下好时不放
function questPic(img) {
  if (!img?.url) return null;
  return h("div", { class: "quest-pic" }, h("img", { src: img.url, alt: "", loading: "lazy" }),
    h("a", { class: "credit", href: img.page, target: "_blank", rel: "noopener" }, `照片：${img.author}，${img.license}`));
}
// 一行组数：力量写"4 组 × 10 次"，有氧写时长（§130）
const setsLine = (it, lib) => {
  if (partOf(lib, it.exercise) === "有氧" || /分钟/.test(it.reps)) return it.reps;
  return `${it.sets} 组 × ${it.reps}${/[\d–-]$/.test(it.reps) ? " 次" : ""}`;
};
// 今日委托（§131 的说法）：§252 起要练的那天人体图当主角——大字"今天练 + 名字"、天气；人体图亮今天主要练到的肌肉（辅助的浅），
// 写练到哪几块、几个动作、约几分钟、热身；开始训练、直接打卡；下面一排横滑的动作卡（图、序号、名字、组数、建议重量）。
// 管家对今天的说法和调整照旧（§163）。没计划、休息日、生病先休息、练完了还是小卡片
function trainCard(brief, tr, week, lib, photos = {}, mine = null) {
  if (!tr || !week) return notLoaded("训练", "今天的训练安排");
  const t = brief?.today?.training, today = week.days?.find((d) => d.today);
  // 先露背景，大字写今天怎么安排（§434）
  const card = (title, sub, ...more) => h("section", { class: "hb" },
    h("h2", { class: "hb-title" }, title), sub ? h("p", { class: "hb-meta" }, sub) : null, questWeather(week), weekStrip(tr, week, lib), ...more);
  if (!tr.plan) {
    return card("挑一套就开练", "按你的资料从方案库挑的。", planPicks(), noPlanButtons(mine));
  }
  if (!today?.session) return card("今天休息", "散散步、拉拉伸，让身体恢复。", h("a", { class: "btn ghost", href: "#plan" }, "整周计划"));
  if (week.sick?.mode === "rest" && !(t?.done || today.done)) return card("今天先休息", week.sick.why);
  const v = today.version || today.session;
  // 练完那一句：和上次比最明显的进步，没得比就说练完了（§188）
  if (t?.done || today.done) return card("练完了", [v.name, doneLine(t?.progress, 0, false).replace(/^练完了[，。]?/, "")].filter(Boolean).join("，"), h("a", { class: "btn ghost", href: "#record" }, "看记录"));
  const coachNote = h("div", { class: "today-coach", role: "status", hidden: true });  // 管家对今天的说法（§163）
  const planned = Object.fromEntries(today.session.items.map((it) => [it.exercise, it.sets]));  // 被减掉的组（§121 需求 4）
  const list = h("div", { class: "card hb-list" });
  const meta = h("p", { class: "hb-meta" });
  let shownVersion = today.version || null;  // 直接打卡带上的版本：管家调整过就是调整后的
  const drawList = (items) => {
    const warm = today.warmup;
    list.replaceChildren(
      warm ? h("a", { class: "hb-move", href: "#plan" }, h("span", { class: "hb-im ic" }, icon("timer", "sm")),
        h("span", { class: "hb-tx" }, h("b", {}, `先热身，${warm.minutes} 分钟`), h("small", {}, "活动开再上重量")), icon("chevron", "xs")) : "",
      ...items.map((it) => {
        const cut = (planned[it.exercise] || 0) - (it.sets || 0);
        const x = (lib ?? cache.exercises)?.exercises?.find((e) => e.name === it.exercise);
        const pic = x?.images?.[0]?.url || x?.gif?.url;  // 用静止的图
        return h(x ? "button" : "div", { class: "hb-move", type: x ? "button" : null, onclick: x ? () => exerciseSheet(x, lib?.note, new Set(), false, () => {}) : null },
          h("span", { class: "hb-im" }, pic ? h("img", { src: pic, alt: "", loading: "lazy" }) : icon("dumbbell")),
          h("span", { class: "hb-tx" }, h("b", {}, it.exercise),
            h("small", {}, partOf(lib, it.exercise) === "有氧" || /分钟/.test(it.reps) ? it.reps : `${it.sets} 组 × ${it.reps}${/^[\d–-]+$/.test(it.reps) ? " 次" : ""}`),
            it.load || cut > 0 ? h("small", { class: cut > 0 ? "move-cut" : "" }, [it.load, cut > 0 ? `比计划少 ${cut} 组` : ""].filter(Boolean).join("，")) : null),
          weightTag(it.exercise));
      }));
    const mins = today.session.minutes;
    meta.textContent = [`${items.length} 个动作`, `${items.reduce((n, it) => n + (it.sets || 0), 0)} 组`, mins ? `约 ${mins} 分钟` : ""].filter(Boolean).join("，");
  };
  drawList(v.items);
  // 管家定的今天（§163）：调整过就把动作表换成调整后的，和上面那一行说法一致
  const onToday = (tv, ctl) => {
    heroCoach(coachNote, tv, ctl);
    if (tv.status === "ok" && tv.changed && tv.today) { drawList(tv.today.items); shownVersion = tv.today; }
  };
  const detail = h("div", { class: "hc-detail", hidden: true }, todayVersion(today.session, { compact: true, onStatus: onToday }));
  return h("section", { class: "hb" },
    h("h2", { class: "hb-title" }, `练${v.name}`), meta, questWeather(week),
    coachNote, weekStrip(tr, week, lib),
    h("div", { class: "hb-sec" }, h("h2", {}, "今天的动作"), h("a", { class: "link", href: "#plan" }, "整周计划")),
    list, detail,
    h("div", { class: "dock" },
      h("button", { class: "btn", type: "button", onclick: () => startLive({ today_plan: true }) }, icon("play", "sm"), liveNow ? "接着练" : "开练"),
      h("button", { class: "btn ghost", type: "button", onclick: () => doneSheet(v.name, shownVersion) }, "直接打卡")));
}

// 今天吃（§202 先排后确认）→ §252 取代四行字；"吃了什么"那一行还在首页，见 home）：一格，还能吃多少的环和数，
// 四顿各一个小圆照片（吃了的是照片，计划里还没吃的是虚线），点了进饮食；没目标时引导去填资料
function eatCard(d, m) {
  if (!d) return h("a", { class: "he", href: "#home/eat" }, h("span", { class: "he-k" }, "今天吃", icon("chevron", "xs")), h("p", { class: "muted" }, "这次没读到，点开再看。"));
  const t = d.target, tot = d.totals;
  const left = t ? Math.round(t.kcal - tot.kcal) : null;
  const R = 26, C = 2 * Math.PI * R, pct = t ? Math.min(1, tot.kcal / t.kcal) : 0;
  const ring = s("svg", { viewBox: "0 0 64 64", class: "he-ring" });
  ring.append(s("circle", { cx: "32", cy: "32", r: String(R), class: "he-track" }),
    s("circle", { cx: "32", cy: "32", r: String(R), class: "he-done", "stroke-dasharray": `${(pct * C).toFixed(1)} ${C.toFixed(1)}`, transform: "rotate(-90 32 32)" }));
  const plates = h("div", { class: "he-plates" });
  const drawPlates = (plan) => {
    const set = plan?.sets?.[plan.today_set] || {};
    plates.replaceChildren(...MAIN_KINDS.map((k) => {
      const x = d.meals.find((y) => y.kind === k), p = set[k] && !set[k].missing ? set[k] : null;
      const el = h("i", { class: x ? "on" : p ? "todo" : "none", title: `${k}${x ? `：${x.name}` : p ? `：计划 ${p.name}` : "：还没记"}` });
      if (x?.has_photo) authedImg(`/iron/api/meals/${x.id}/photo`, el, "");
      else if ((x || p)?.image?.url) el.append(h("img", { src: (x || p).image.url, alt: "", loading: "lazy" }));
      else if (x) el.append(foodTile(x.name, null));
      else if (!p) el.textContent = k.slice(0, 1);  // 还没记也没计划：写"早、午、晚、加"，不让它只是个灰圆
      return el;
    }));
  };
  drawPlates(null);
  api("/iron/api/diet/plan").then(drawPlates).catch(() => {});
  return h("a", { class: "he", href: "#home/eat", "aria-label": "今天吃，进饮食" },
    h("span", { class: "he-k" }, "今天吃", icon("chevron", "xs")),
    t ? h("div", { class: "he-row" }, ring, h("div", { class: "he-num" }, h("b", { class: "num" }, String(Math.abs(left))), h("small", {}, left >= 0 ? "千卡还能吃" : "千卡多吃了")))
      : h("p", { class: "he-fill" }, "填好资料算目标"),
    plates);
}

// 首页大卡片上管家对今天的说法（§163）：正在看、出错了（能重试）、调整过、定了休息；按原计划的不多说。
// 下面列的动作是原计划：管家没看完、出错时不按规则替它减量
function heroCoach(el, v, ctl) {
  const line = (cls, ...kids) => { el.className = `today-coach ${cls}`; el.replaceChildren(...kids); el.hidden = false; };
  if (v.status === "reviewing") line("wait", h("span", {}, "IronM 正在看今天的情况，下面先列原计划"), h("span", { class: "typing" }, h("i"), h("i"), h("i")));
  else if (v.status === "coach_error") {
    line("err", icon("alert", "sm"), h("span", {}, "IronM 出错了，还没看今天的情况，下面是原计划"),
      h("button", { class: "btn small", type: "button", onclick: (e) => ctl.retry(e.currentTarget) }, "重试"));
  } else if (v.status === "rest_today") line("rest", icon("coach", "sm"), h("span", {}, v.message));
  else if (v.status === "ok" && v.changed) line("adj", icon("coach", "sm"), h("span", {}, `IronM 调整了今天：${v.changes.join("；") || "点「更多」看今天的版本"}`));
  else el.hidden = true;
}

// 睡眠、静息心率小格（§121 需求 4；天气挪进今日委托，§197）：大数字是今天的那一条，小字写近 7 天平均；
// 点开看近一周、近一个月，最下面能自己记（§225）。用数据页同一份指标（series 一天一个数）；
// 两格一直在（没记录也能自己记），只有指标整个读不到时不放
const VITALS = [["sleep", "sleep", "睡眠"], ["resting_hr", "hr", "静息心率"]];
// 从 today 往前数 days 天（含今天），每天 [日期, 值或 null]；按日期算，不按条数
function vitalDays(series, today, days) {
  const by = {};
  for (const [d, v] of series || []) if (v != null) by[String(d).slice(0, 10)] = v;
  const [y, mo, dd] = String(today).slice(0, 10).split("-").map(Number);
  const out = [];
  for (let i = days - 1; i >= 0; i--) {
    const iso = new Date(Date.UTC(y, mo - 1, dd - i)).toISOString().slice(0, 10);
    out.push([iso, iso in by ? by[iso] : null]);
  }
  return out;
}
function vitalStats(days) {
  const vs = days.map((p) => p[1]).filter((v) => v != null);
  return vs.length ? { n: vs.length, avg: vs.reduce((a, b) => a + b, 0) / vs.length, hi: Math.max(...vs), lo: Math.min(...vs) } : null;
}
const vitalNum = (key, v) => (v == null ? "—" : key === "resting_hr" ? String(Math.round(v)) : String(Math.round(v * 10) / 10));
function vitalsRow(brief, m) {
  const today = brief?.today?.date || isoDay(new Date());
  const cells = VITALS.map(([key, cls, name]) => {
    const x = m?.[key];
    if (!x) return null;
    const month = vitalDays(x.series, today, 30);
    const had = month.filter((p) => p[1] != null);
    const now = month[month.length - 1][1], last = had[had.length - 1];
    const sub = now != null ? `近 7 天平均 ${vitalNum(key, vitalStats(month.slice(-7)).avg)}`
      : last ? `最近 ${md(last[0])} ${vitalNum(key, last[1])}` : "点这里记一条";
    const week7 = month.slice(-7), vals = week7.map((p) => p[1]).filter((v) => v != null);  // 近 7 天小柱（§252）：按这 7 天的高低拉开
    const lo = Math.min(...vals), hi = Math.max(...vals), barH = (v) => (v == null ? 8 : hi > lo ? Math.round(30 + ((v - lo) / (hi - lo)) * 70) : 60);
    return pressable(h("div", { class: `vt ${cls}`, "aria-label": `${name}，点开看近一周、近一个月` },
      h("span", { class: "vt-k" }, name),
      now == null && !last ? h("b", { class: "vt-empty" }, "点这里记一条") : h("b", { class: "num" }, vitalNum(key, now), now != null ? h("small", {}, ` ${x.unit}`) : null),
      !vals.length ? null : h("span", { class: "vt-bars", "aria-hidden": "true" }, week7.map((p, i) => h("i", { class: i === 6 ? "now" : p[1] == null ? "none" : "", style: `height:${barH(p[1])}%` }))),
      now == null && !last ? null : h("span", { class: "vt-sub" }, sub)), () => vitalSheet(x, today));  // 没数据：不画"—"和空柱，只写一句
  }).filter(Boolean);
  return cells.length ? h("div", { class: "vitals", style: `--n:${cells.length}` }, cells) : null;
}
// 详情（§225）：切近一周、近一个月；图、平均、最高、最低、有几天记录跟着换；近一周列出每天的值
// 今天还没记录时记录框放最上面（§228）：点进来多半是要记，不让他先划过一屏历史
function vitalSheet(m, today) {
  let span = 7;
  const seg = h("div", { class: "seg seg-2", role: "tablist", "aria-label": "时间范围" });
  const body = h("div", { class: "vital-body" });
  const draw = () => {
    seg.replaceChildren(...[[7, "近一周"], [30, "近一个月"]].map(([n, label]) => h("a", {
      href: "#home", role: "tab", class: span === n ? "on" : "", "aria-selected": String(span === n),
      onclick: (e) => { e.preventDefault(); span = n; draw(); },
    }, label)));
    const days = vitalDays(m.series, today, span), st = vitalStats(days), pts = days.filter((p) => p[1] != null);
    const stat = (k, v, u) => h("div", {}, h("span", {}, k), h("b", { class: "num" }, v, h("small", {}, ` ${u}`)));
    body.replaceChildren(
      pts.length > 1 ? chart({ ...m, series: pts }) : null,
      st ? h("div", { class: "vital-stats" }, stat("平均", vitalNum(m.key, st.avg), m.unit), stat("最高", vitalNum(m.key, st.hi), m.unit),
        stat("最低", vitalNum(m.key, st.lo), m.unit), stat("有记录", String(st.n), `/ ${span} 天`)) : h("p", { class: "muted" }, `这 ${span} 天没有记录。`),
      span === 7 ? h("ul", { class: "vital-days" }, days.slice().reverse().map(([d, v]) =>
        h("li", {}, h("span", {}, d === today ? "今天" : md(d)), h("b", { class: "num" }, vitalNum(m.key, v), v != null ? h("small", {}, ` ${m.unit}`) : null)))) : null);
  };
  draw();
  const facts = [["结论（近 7 天）", m.text], ["依据", m.source]].filter(([, v]) => v);
  const history = [seg, body, h("dl", { class: "facts" }, facts.map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))))];
  const month = vitalDays(m.series, today, 30), hasToday = month[month.length - 1][1] != null;
  const record = h("div", {}, h("h3", {}, hasToday ? "自己记一条、改或删" : "记今天的"), recordBox(MANUAL[m.key]));
  const importBtn = vitalStats(month) ? null : h("button", { class: "btn ghost block", type: "button", onclick: appleSheet }, icon("phone", "sm"), "导入苹果健康数据");
  if (hasToday) openSheet(m.name, ...history, record, importBtn);
  else openSheet(m.name, record, importBtn, ...history);
}

// 搭子的调整（§104 需求 3、§121 需求 4；§235 起历史在消息页）。点"暂不""不用这样调"：记下选择，这一行换成一句话
const coachDecide = (key, decision, row, done) => async () => {
  for (const b of row.querySelectorAll("button")) b.disabled = true;
  try {
    await api("/iron/api/coach/decide", { method: "POST", body: JSON.stringify({ key, decision }) });
    row.replaceChildren(h("p", { class: "muted" }, done));
    row.className = `${row.className} done`;  // 操作过：当场变绿（§238）
    refreshBell(true);
  } catch (err) {
    row.append(h("p", { class: "msg-note" }, err.message));
    for (const b of row.querySelectorAll("button")) b.disabled = false;
  }
};
// 一条要他确认的调整：标题、预览（有的话）、"好""暂不"。首页卡片和消息页用同一个（§235）
function pendingRow(x, extra = null) {
  const decide = coachDecide;
  const row = h("div", { class: "hc-msg" });
  const id = x.value?.draft;
  // 拒绝修改（§237）：每日复查提的走撤销（同一件事 14 天内不再提，§182），别的走暂不
  const later = h("button", { class: "btn quiet small", type: "button", onclick: decide(x.key, x.key.startsWith("review:") ? "undo" : "later", row, "好的，这条不改了。") }, "先不改");
  const yes = h("button", { class: "btn small", type: "button", disabled: !!id }, "好");
  const detail = h("div", { class: "hc-draft" });
  const btns = h("div", { class: "btn-row" }, yes, later);
  row.append(h("p", {}, x.title), x.why ? h("p", { class: "muted hc-why" }, `理由：${x.why}`) : null, extra, detail, btns);
  if (id) {  // IronM 提的改计划、临时调整已经存成预览（§163）：列出改了什么，点"好"就确认这份预览，和对话里的卡片一样
    api(`/iron/api/drafts/${encodeURIComponent(id)}`).then(({ draft }) => {
      if (draft.state === "pending" && !draft.expired) {
        if (draft.kind === "temp") detail.replaceChildren(tempBody(draft), h("p", { class: "caption" }, `${TEMP_RULE}${tempExpire(draft.temp)}`));
        else {  // 改计划的建议：改了什么一条条列出，能展开看改完的整份计划；想自己动手去计划页改（§237）
          const lines = String(draft.changes || "").split(/[；;]/).map((t) => t.trim()).filter(Boolean);
          const sessions = draft.plan?.sessions || [];
          detail.replaceChildren(
            lines.length ? h("ul", { class: "tips hc-changes" }, lines.map((t) => h("li", {}, t))) : null,
            sessions.length ? h("details", { class: "hc-plan" }, h("summary", {}, "看改完的整份计划"),
              h("ol", { class: "plan-items" }, sessions.map((s) => h("li", {}, `${weekdayName(s.day)} ${s.name}：${s.items.map((it) => `${it.exercise} ${it.sets}×${it.reps}`).join("、")}`)))) : null,
            h("p", { class: "caption" }, "确认后替换现在的计划，之后可以撤销。"));
          btns.append(h("a", { class: "btn quiet small", href: "#plan" }, "自己改"));
        }
        yes.disabled = false;
        yes.addEventListener("click", () => confirmPending(x, draft, row));
      } else {
        row.replaceChildren(h("p", { class: "muted" }, draft.state === "confirmed" ? `${x.title}：已经确认过了。`
          : draft.expired ? `${x.title}：没确认，已经作废了；想调可以再跟 IronM 说。` : `${x.title}：已经处理过了。`));
      }
    }).catch(() => { detail.replaceChildren(h("p", { class: "muted" }, "预览没读到，可以到对话里看看。")); });
  } else yes.addEventListener("click", () => acceptPending(x, row));
  return row;
}
// 首页"IronM 说"（§104 需求 3、§121 需求 4；§235 起只留要他点的，刚做的自动调整到消息里看）
function coachCard() {
  const box = h("section", { class: "hm-say", hidden: true });
  api("/iron/api/coach/inbox").then((r) => {
    if (!r.pending.length) return;
    box.replaceChildren(sayRow(r.pending[0], r.pending.length));
    box.hidden = false;
  }).catch(() => {});
  return box;
}
// 首页一行（§252）：头像、要他确认的那件事和理由、"好"；点这一行进消息页看全部（能不改、看改了什么）
function sayRow(x, n) {
  const row = h("div", { class: "hm-row" });
  const yes = h("button", { class: "btn small hm-yes", type: "button" }, "好");
  const id = x.value?.draft;
  row.append(mech(34), h("a", { class: "hm-text", href: "#messages", "aria-label": `${x.title}，点开看全部消息` },
    h("b", {}, x.title), x.why ? h("small", {}, x.why) : null, n > 1 ? h("small", {}, `还有 ${n - 1} 条`) : null), yes);
  if (id) {  // IronM 提的改计划、临时调整是预览：读到了还在等确认才能点"好"（§163）
    yes.disabled = true;
    api(`/iron/api/drafts/${encodeURIComponent(id)}`).then(({ draft }) => {
      if (draft.state === "pending" && !draft.expired) { yes.disabled = false; yes.addEventListener("click", () => confirmPending(x, draft, row)); }
      else yes.remove();
    }).catch(() => yes.remove());
  } else yes.addEventListener("click", () => acceptPending(x, row));
  return row;
}

// 首页点"好"确认一份预览（§163）：先确认预览（真正生效），再把这条待确认收起；刷新首页，撤销放在提示里
async function confirmPending(x, draft, row, force = false) {
  for (const b of row.querySelectorAll("button")) b.disabled = true;
  try {
    await api(draftUrl(draft.id, "confirm", force), { method: "POST", body: "{}" });
  } catch (err) {
    row.append(h("p", { class: "msg-note" }, err.message,
      err.stale ? h("button", { class: "link", type: "button", onclick: () => confirmPending(x, draft, row, true) }, " 仍然覆盖") : null));
    for (const b of row.querySelectorAll("button")) b.disabled = false;
    return;
  }
  await api("/iron/api/coach/decide", { method: "POST", body: JSON.stringify({ key: x.key, decision: "accept" }) }).catch(() => {});  // 收不起也不影响已确认的
  cache.metrics = null;
  render();
  const undo = h("button", { class: "link", type: "button", onclick: async () => {
    undo.disabled = true;
    try { await api(`/iron/api/drafts/${encodeURIComponent(draft.id)}/undo`, { method: "POST", body: "{}" }); flash(draftUndone(draft)); render(); }
    catch (err) { flash(err.message); }
  } }, "撤销");
  flash(h("span", { class: "flash-row" }, h("span", {}, draftDone(draft)), undo), 8000);
}
// 没带预览的待确认（要现出方案的）：和对话里一样，点了再出方案，方案确认后才生效
async function acceptPending(x, row) {
  for (const b of row.querySelectorAll("button")) b.disabled = true;
  const out = h("div", { class: "inbox-result" });
  try {
    await api("/iron/api/coach/decide", { method: "POST", body: JSON.stringify({ key: x.key, decision: "accept" }) });
    row.replaceChildren(h("p", {}, x.title), out);
    if (x.kind !== "proposal" && x.kind !== "alert") { out.append(h("p", { class: "muted" }, "好的，已经按这个安排。")); return; }
    out.append(h("p", { class: "muted" }, "正在拿 IronM 的方案…"));
    const trigger = x.kind === "alert" && x.value?.trigger ? `?trigger=${encodeURIComponent(x.value.trigger)}` : "";
    const p = await api(`/iron/api/review/proposal${trigger}`, { method: "POST" });
    if (p.status === "ok") draftView(out, p.draft, p.answer, p.warning);
    else out.replaceChildren(h("p", { class: "muted" }, p.message || "这次没能生成方案，可以直接告诉 IronM 想怎么改。"));
  } catch (err) {
    row.append(h("p", { class: "msg-note" }, err.message));
    for (const b of row.querySelectorAll("button")) b.disabled = false;
  }
}

// "＋"快捷记录（§104 需求 7）：补打卡、记一餐、记体重（直接填）、记腰围体脂
async function quickAdd() {
  const meals = await api("/iron/api/meals").catch(() => null);
  // 身体数据都走同一张拨尺子的记录表（§467），这里只放入口（12-22：体重不再单独一套加减号）
  const rec = (title, kinds) => () => recordSheet(title, kinds);
  const tile = (ic, title, sub, go) => h("button", { class: "qa-tile", type: "button", onclick: go },
    h("span", { class: "qa-icon" }, icon(ic, "sm")), h("span", { class: "qa-text" }, h("b", {}, title), h("small", {}, sub)));
  const checkin = async () => {
    const [wk, tr] = await Promise.all([api("/iron/api/week").catch(() => null), api("/iron/api/training").catch(() => null)]);
    if (tr) { planSessions = tr.plan?.sessions || []; planTargets = tr.targets || {}; planWeights = tr.weights || {}; }  // 从记录页打开时也带上每组的表（§175）
    const d = wk?.days?.find((x) => x.today);
    if (d?.session && !d.done) doneSheet((d.version || d.session).name, d.version || null);
    else if (d?.done) doneSheet("训练");  // 今天打过卡了：再记一次加练
    else restSheet(h("p", { class: "muted" }, "今天计划里没有训练。练了别的，直接跟 IronM 说一句练了什么，它会帮你记下。"));
  };
  openSheet("记一下",
    h("div", { class: "qa-grid" },
      tile("check", "练完打卡", "没练也能记", checkin),
      tile("food", "记一餐", "拍一张或说一句", () => logMealSheet(null, meals || { meals: [] }, () => render())),
      tile("note", "记围度体脂", "腰、臀、胸、臂、腿", () => recordSheet("围度和体脂", ["waist", "hip", "chest", "arm", "thigh", "body_fat"])),
      tile("upload", "上传化验单", "自动识别指标", () => uploadSheet())),
    h("div", { class: "qa-recs" }, ...[["体重", ["weight"]], ["睡眠", ["sleep"]], ["静息心率", ["resting_hr"]], ["血压", ["systolic", "diastolic"]]]
      .map(([t, kinds]) => h("button", { class: "qa-rec", type: "button", onclick: rec(t, kinds) }, t))));
}

// ---- 训练（§104 需求 4、5）：计划 / 轨迹 / 动作库 ----
// 图鉴（§121，§175 照参照图）：动作 / 器械 / 食物 / 方案
const ATLAS_SEGS = [["moves", "动作"], ["machines", "器械"], ["food", "食物"], ["plans", "方案"]];
// 图鉴去重（§161）：图鉴只放资料；打分、排名、评论都在排行榜（首页最上面"今日热搜"进去）
const ATLAS_CHIPS = {
  food: [["", "食材"], ["recipes", "食谱"], ["chains", "连锁店"]],  // 连锁店（§203）
  plans: [["", "训练"], ["diet", "饮食"]],  // 饮食方案库（§184）
};
function pageSeg(base, segs, cur, label) {
  return h("div", { class: "seg page-seg", role: "tablist", "aria-label": label, style: `grid-template-columns:repeat(${segs.length},minmax(0,1fr))` }, segs.map(([k, name]) =>
    h("a", { href: `#${base}${k ? `/${k}` : ""}`, role: "tab", class: k === cur ? "on" : "", "aria-selected": String(k === cur) }, name)));
}
// 图鉴首页（§434，和 App 一样）：五张图进动作、方案、食物、器械、排行榜
const DOORS = [["moves", "动作", "怎么做、练哪", "#atlas/moves"], ["plans", "方案", "训练和饮食", "#atlas/plans"], ["food", "食物", "食材和食谱", "#atlas/food"],
  ["machines", "器械", "拍一张就认", "#atlas/machines"], ["rank", "排行榜", "大家评的", "#rank"]];
async function atlas(view, sub, rest) {
  if (!sub) {
    await checkLive();
    barHot();  // 今日热搜，点开进排行榜（§161）
    view.append(h("nav", { class: "doors", "aria-label": "图鉴" }, DOORS.map(([id, name, tip, to]) =>
      h("a", { class: `door d-${id}`, href: to, style: `background-image:url(/iron/door-${id}-v2.webp)` }, h("b", {}, name), h("small", {}, tip)))),
      h("div", { class: "card hb-list" },
        h("button", { class: "hb-move", type: "button", onclick: () => startLive({ free: true }) }, h("span", { class: "hb-im ic" }, icon("dumbbell", "sm")), h("span", { class: "hb-tx" }, h("b", {}, liveNow ? "接着练" : "自由训练"), h("small", {}, "不按计划，想练什么加什么")), icon("chevron", "xs")),
        h("a", { class: "hb-move", href: "#atlas/plans" }, h("span", { class: "hb-im ic" }, icon("clapper", "sm")), h("span", { class: "hb-tx" }, h("b", {}, "跟着博主练"), h("small", {}, "传一段视频，整理成方案")), icon("chevron", "xs"))));
    return;
  }
  const cur = ATLAS_SEGS.some(([k]) => k === sub) ? sub : "moves";
  const [chip = ""] = (rest || "").split("/");
  view.append(pageSeg("atlas", ATLAS_SEGS, cur, "图鉴"),
    ATLAS_CHIPS[cur] ? h("div", { class: "pills atlas-chips" }, ATLAS_CHIPS[cur].map(([k, name]) =>
      h("a", { class: `pill${k === chip ? " on" : ""}`, href: `#atlas/${cur}${k ? `/${k}` : ""}` }, name))) : null);
  if (cur === "plans") return chip === "diet" ? dietLibAtlas(view) : plansAtlas(view);
  if (cur === "machines") return machinesPage(view);
  if (cur === "food") return chip === "recipes" ? recipesPage(view) : chip === "chains" ? chainsPage(view) : foodAtlas(view);
  return moves(view);
}

// 方案库（§161）：适合谁、目标、每周几天、在哪练；点开看每次练什么。打分在排行榜的训练计划榜
// 图鉴方案栏"一周摆在眼前"（§282 需求 6、7，取代 §161、§175 这一页的排法）：每份方案画出每周练几次、按顺序轮哪几次（不标周几），
// 每次练什么的动作图串；博主方案排前面。方案库的内容、"跟 IronM 说一声"用方案、我的方案都照旧
const PK_FIRST = 5;  // 方案库先露几份
const pkState = { all: false, days: {} };  // 展开了全部；每份方案看的是哪一档天数（只记在这一页的内存里）
// 一份方案里的几种训练按出现顺序编色（色块、动作串标签、详情分组同一个颜色）
const pkTone = (x, name) => `pk-s${Math.max(0, x.sessions.findIndex((s) => s.name === name)) % 6}`;
const pkWeeks = (x, d) => x.weeks?.[String(d)] || x.sessions.map((s) => s.name).slice(0, d);
function pkThumb(lib, name) {
  const e = (lib ?? cache.exercises)?.exercises?.find((x) => x.name === name);
  const url = (e?.images?.[0] || e?.gif)?.url;
  return url ? h("img", { class: "pk-th", src: url, alt: name, title: name, loading: "lazy" })
    : h("span", { class: `pk-th pk-nopic ${avHue(e?.part || "")}`, title: name }, name.slice(0, 1));
}
// 轮练色块：一块是一次训练，写全训练名；一周按顺序练完这几次，下周从头再来
function pkRound(x, d) {
  const names = pkWeeks(x, d);
  return h("div", { class: "pk-round", role: "img", "aria-label": `每周 ${d} 天，按顺序练：${names.join("、")}` },
    names.map((n) => h("span", { class: pkTone(x, n) }, n)), h("i", { class: "pk-loop", "aria-hidden": "true" }, icon("history", "xs")));
}
const pkLaps = (x, d) => { const names = pkWeeks(x, d), kinds = new Set(names).size; return kinds && names.length % kinds === 0 ? `一周轮 ${names.length / kinds} 遍` : ""; };
const pkWho = (x) => (x.people[0] === "成年人" ? x.levels.join("、") : x.people.join("、"));
async function plansAtlas(view) {
  const [r, lib, photos] = await Promise.all([api("/iron/api/plan-library"), exercises().catch(() => null), api("/iron/api/train-images").catch(() => null)]);
  const plans = [...r.plans].sort((a, b) => (b.blogger ? 1 : 0) - (a.blogger ? 1 : 0));  // 博主方案排前面，其余照原来的顺序
  const box = h("div", { class: "plan-lib pk-list" });
  const draw = () => box.replaceChildren(...(pkState.all ? plans : plans.slice(0, PK_FIRST)).map((x) => pkCard(x, lib, draw, photos?.images?.[`plan:${x.id}`]?.url)),
    plans.length > PK_FIRST ? h("button", { class: "av-more", type: "button", onclick: () => { pkState.all = !pkState.all; draw(); } }, pkState.all ? "收起" : `看全部 ${plans.length} 份方案`) : null);
  draw();
  view.append(videoTextBlock(),
    h("div", { class: "pk-hd" }, h("h2", {}, "方案库"), h("span", {}, `${plans.length} 份 · 博主方案排在前面`)),
    h("p", { class: "pk-note" }, "色块是一周练的几次，按顺序轮，不分周几。"),
    box,
    h("p", { class: "caption" }, "方案库由 IronM 整理，排计划时按你的器械和伤病换成合适的动作。想看大家怎么评，去首页最上面的排行榜。"),
    ...(plans.some((x) => photos?.images?.[`plan:${x.id}`]) ? [h("p", { class: "caption" }, "人物图由 AI 生成。")] : []),
    myPlansBlock());
}
function pkCard(x, lib, redraw, pic) {
  const d = x.days.includes(pkState.days[x.id]) ? pkState.days[x.id] : x.days[0];
  const kinds = [...new Set(pkWeeks(x, d))];
  const tap = (fn) => (e) => { e.stopPropagation(); fn(); };
  return pressable(h("div", { class: "card pk-card", "aria-label": `${x.name}，点开看每次练什么` },
    h("div", { class: "pk-top" }, pic ? h("img", { class: "pk-pic", src: pic, alt: "", loading: "lazy" }) : null, h("b", {}, x.name), x.blogger ? chip(`博主方案 · ${x.blogger}`, "pk-blog") : null),
    h("dl", { class: "pk-facts" }, h("dt", {}, "适合"), h("dd", {}, pkWho(x)), h("dt", {}, "目标"), h("dd", {}, x.goals.join("、"))),
    h("p", { class: "pk-meta" }, icon("timer", "xs"), `每次 ${x.minutes[0]}–${x.minutes[1]} 分钟`, icon("hexhome", "xs"), x.place),
    h("div", { class: "pk-dayrow" }, h("span", {}, "每周"),
      x.days.length > 1 ? h("span", { class: "pk-seg" }, x.days.map((n) => h("button", { type: "button", class: n === d ? "on" : "", "aria-pressed": String(n === d),
        onclick: tap(() => { pkState.days[x.id] = n; redraw(); }) }, `${n} 天`))) : h("b", {}, `${d} 天`),
      h("small", {}, `${kinds.length} 种轮着练`)),
    pkRound(x, d),
    h("div", { class: "pk-moves" }, kinds.map((n) => {
      const s = x.sessions.find((y) => y.name === n), items = s?.items || [];
      return h("div", { class: "pk-mrow" }, h("span", { class: `pk-tag ${pkTone(x, n)}` }, n),
        h("span", { class: "pk-ths" }, items.slice(0, 5).map((it) => pkThumb(lib, it.move))), h("small", {}, `${items.length} 个`));
    }))), () => planLibSheet(x, lib));
}
function planLibSheet(x, lib = null) {
  const ask = h("button", { class: "btn block", type: "button", onclick: () => askCoach(`我想用「${x.name}」这个训练计划，按我的情况改一下`, "plan") }, "按我的情况用这个计划");  // §315
  const use = h("button", { class: "btn ghost block", type: "button", onclick: async () => {  // 不问 IronM，直接启用（§545）
    use.disabled = true;
    try { await usePick(x.id, x.days.includes(pkState.days[x.id]) ? pkState.days[x.id] : null); closeSheet(); location.hash = "#plan"; } catch (err) { flash(err.message); use.disabled = false; }
  } }, "直接用这套");
  api("/iron/api/my-model").then((r) => { if (!r.model) { ask.remove(); use.classList.remove("ghost"); } }).catch(() => {});
  openSheet(x.name,
    x.blogger ? h("div", { class: "tags" }, chip(`博主方案 · ${x.blogger}`, "pk-blog")) : null,
    h("p", { class: "lede" }, x.blurb),
    h("div", { class: "pk-rounds" }, h("p", {}, "轮着练", h("small", {}, "只定练几次、先后顺序，不分周几")),
      x.days.map((d) => h("div", {}, h("small", {}, `每周 ${d} 天${pkLaps(x, d) ? ` · ${pkLaps(x, d)}` : ""}`), pkRound(x, d)))),
    h("div", { class: "jx-facts pk-4" },
      h("div", {}, h("small", {}, "目标"), h("b", {}, x.goals.join("、"))), h("div", {}, h("small", {}, "在哪练"), h("b", {}, x.place)),
      h("div", {}, h("small", {}, "每周"), h("b", {}, `${x.days.join(" 或 ")} 天`)), h("div", {}, h("small", {}, "每次"), h("b", {}, `${x.minutes[0]}–${x.minutes[1]} 分钟`))),
    h("div", {}, h("h3", {}, "适合谁"), h("div", { class: "tags" }, (x.people[0] === "成年人" ? x.levels : x.people).map((t) => chip(t)))),
    x.why ? h("div", {}, h("h3", {}, "为什么这么排"), h("p", {}, x.why)) : null,
    h("div", {}, h("h3", {}, "每次练什么", h("small", { class: "jx-h3s" }, `${x.sessions.length} 种，颜色对应上面的色块`)),
      ...x.sessions.map((s) => h("div", { class: "pk-sess" }, h("div", { class: `pk-sh ${pkTone(x, s.name)}` }, h("i"), h("b", {}, s.name), h("small", {}, `${s.items.length} 个动作 · ${s.items.reduce((a, it) => a + (it.sets || 0), 0)} 组`)),
        s.items.map((it) => h("div", { class: "pk-it" }, pkThumb(lib, it.move),
          h("span", {}, h("b", {}, it.move), h("small", {}, `${it.sets} 组 × ${it.reps}`), it.note ? h("small", { class: "pk-itn" }, it.note) : null)))))),
    x.intensity ? h("div", {}, h("h3", {}, "强度"), h("p", {}, x.intensity)) : null,
    x.progress ? h("div", {}, h("h3", {}, "怎么加量"), h("p", {}, x.progress)) : null,
    h("p", { class: "caption" }, "都会照你的器材、伤处和时间换动作。"), ask, use);
}

// 饮食方案库（§184）：每份是一整天怎么吃；点开看适合谁、怎么吃、一天吃什么，能套用成饮食计划（换之前的存一份，能撤销一次）
async function dietLibAtlas(view) {
  // §282 需求 8：每份画工作日四顿（照片、热量）和一条按热量分段的色条；工作日、周末每天热量和蛋白质
  const r = await api("/iron/api/diet/library");
  view.append(h("div", { class: "pk-hd" }, h("h2", {}, "饮食方案"), h("span", {}, `${r.plans.length} 份 · 每份是一整天怎么吃`)),
    h("div", { class: "plan-lib pk-list" }, r.plans.map((x) => pressable(h("div", { class: "card pk-card", "aria-label": `${x.name}，点开看一天吃什么` },
      h("div", { class: "pk-top" }, h("b", {}, x.name), h("span", { class: "pk-goals" }, x.goals.map((g) => chip(g)))),
      h("p", { class: "pk-sum" }, x.summary),
      x.weekday?.length ? pkMeals(x.weekday) : null,
      h("p", { class: "pk-per" }, h("span", {}, "工作日 ", h("b", {}, String(x.per_day.weekday.kcal)), " 千卡 · 蛋白质 ", h("b", {}, String(x.per_day.weekday.protein_g)), " 克"),
        h("span", {}, "周末 ", h("b", {}, String(x.per_day.weekend.kcal)), " 千卡")),
      h("small", { class: "pk-suit" }, `适合：${x.suits[0]}`)), () => dietLibSheet(x.id)))),
    h("p", { class: "caption" }, r.note));
}
// 一天四顿：照片（食物库里的图，没有用首字块）、哪一顿、热量、名字；下面一条按热量分段的色条
function pkMeals(meals) {
  const sum = meals.reduce((a, m) => a + (m.kcal || 0), 0) || 1;
  return h("div", { class: "pk-meals" },
    h("div", { class: "pk-mgrid" }, meals.map((m, i) => h("div", { class: "pk-meal" }, foodTile(m.name, m.image, "", "cover"),
      h("small", { class: `pk-mk pk-s${i}` }, h("i"), m.slot), h("b", {}, String(m.kcal), h("small", {}, "千卡")), h("small", { class: "pk-mn" }, m.name.replace(/（[\d.]+ 份）$/, ""))))),
    h("div", { class: "pk-mbar" }, meals.map((m, i) => h("i", { class: `pk-s${i}`, style: `flex:${Math.max(1, Math.round(((m.kcal || 0) / sum) * 100))}` }))));
}
const DIET_SETS = [["weekday", "工作日"], ["weekend", "周末"]];
const servingsText = (n) => (n === 1 ? "" : ` · ${n} 份`);
async function dietLibSheet(id) {
  let x;
  try { x = await api(`/iron/api/diet/library/${encodeURIComponent(id)}`); } catch (err) { flash(err.message); return; }
  const mine = x.scaled.target ? x.scaled : null;  // 有热量目标时按目标缩放后的份数
  const days = (mine || x).days;
  let set = "weekday";
  const dayBox = h("div", { class: "diet-day" });
  const drawDay = () => {
    const d = days[set];
    dayBox.replaceChildren(
      h("div", { class: "seg seg-2", role: "tablist", "aria-label": "工作日或周末" }, DIET_SETS.map(([k, n]) => h("a", { href: "#atlas/plans/diet", role: "tab", class: set === k ? "on" : "", "aria-selected": String(set === k), onclick: (e) => { e.preventDefault(); set = k; drawDay(); } }, n))),
      h("div", { class: "rows" }, Object.entries(d.slots).map(([k, s]) => h("div", { class: "row-item" },
        h("div", { class: "row-main" }, h("span", { class: "row-title" }, `${k} · ${s.name.replace(/（[\d.]+ 份）$/, "")}`),
          h("span", { class: "row-sub" }, s.foods.map((f) => `${f.name} ${f.grams} 克`).join("、"))),
        h("span", { class: "row-end" }, `${Math.round(s.kcal)} 千卡${servingsText(s.servings)}`)))),
      h("p", { class: "diet-day-total" }, `一天合计 ${d.total.kcal} 千卡 · 蛋白质 ${d.total.protein_g} 克 · 碳水 ${d.total.carbs_g} 克 · 脂肪 ${d.total.fat_g} 克`),
      h("p", { class: "caption" }, mine ? `按你每天 ${mine.target.kcal} 千卡的目标算了份数；${x.note}` : `按推荐份数算；${x.note}`));
  };
  drawDay();
  const msg = h("p", { class: "muted", role: "status" });
  const apply = twoStep("用这份当我的饮食计划", "再点一次，换掉现在的饮食计划", async (b) => {
    b.disabled = true;
    try {
      await api(`/iron/api/diet/library/${encodeURIComponent(x.id)}/apply`, { method: "POST", body: "{}" });
      closeSheet();
      const undo = h("button", { class: "link", type: "button", onclick: async () => {
        undo.disabled = true;
        try { await api("/iron/api/diet/library/undo", { method: "POST", body: "{}" }); flash("撤销了，饮食计划回到换之前"); render(); }
        catch (err) { flash(err.message); }
      } }, "撤销");
      flash(h("span", { class: "flash-row" }, h("span", {}, `饮食计划换成了「${x.name}」`), undo), 8000);
      render();
    } catch (err) { msg.className = "error"; msg.textContent = err.message; b.disabled = false; }
  }, "btn block");
  const top = Object.entries(days.weekday.slots).filter(([, s]) => s).map(([k, s]) => ({ slot: k, name: s.name, kcal: Math.round(s.kcal), image: s.image }));
  openSheet(x.name,
    top.length ? pkMeals(top) : null,  // §282 需求 8：最上面工作日四顿和热量
    h("div", { class: "tags" }, ...x.goals.map((g) => chip(g))),
    h("p", { class: "lede" }, x.summary),
    h("div", { class: "jx-facts" }, h("div", {}, h("small", {}, "工作日每天约"), h("b", {}, `${days.weekday.total.kcal} 千卡`), h("small", {}, `蛋白质 ${days.weekday.total.protein_g} 克`)),
      h("div", {}, h("small", {}, "周末每天约"), h("b", {}, `${days.weekend.total.kcal} 千卡`), h("small", {}, `蛋白质 ${days.weekend.total.protein_g} 克`))),
    h("div", {}, h("h3", {}, "适合"), markList(x.suits, "ok", "check")),
    h("div", {}, h("h3", {}, "先问医生或营养师"), markList(x.not_for, "bad", "alert")),
    h("div", {}, h("h3", {}, "热量怎么定"), h("p", {}, x.energy)),
    h("div", {}, h("h3", {}, "三大营养素"), h("ul", { class: "tips" }, h("li", {}, `蛋白质：${x.macros.protein}`), h("li", {}, `碳水：${x.macros.carbs}`), h("li", {}, `脂肪：${x.macros.fat}`))),
    h("div", {}, h("h3", {}, "吃法要点"), h("ul", { class: "tips" }, x.points.map((t) => h("li", {}, t)))),
    h("div", {}, h("h3", {}, "一天吃什么"), dayBox),
    apply, msg,
    h("p", { class: "caption" }, "确认后把饮食计划的工作日、周末四顿换成这一份，之后在饮食计划里照常能改；换之前的计划存了一份，能撤销一次。"),
    h("details", { class: "diet-refs" }, h("summary", {}, "依据"), h("ul", { class: "tips" }, x.refs.map((t) => h("li", {}, t)))));
}

// 排行榜（§161）：首页"今日热搜"进来；榜单首页（搜索、热搜、六个榜）、榜单页、条目详情
async function rankPage(view, sub, rest) {
  const board = sub ? decodeURIComponent(sub) : "";
  if (!board) {
    return rankHome(view);  // 返回那一行在 rankHome 里（右边带"我评过"，§275）
  }
  const [part = ""] = (rest || "").split("/");
  return tierPage(view, board, part);
}

// 首页最上面：今日热搜（§161）。露出前 3 条，整条点了进排行榜；没人搜、没人评时照实写
// 顶栏热搜（§252，取代 §161 首页上的热搜一行）：只在首页，"首页"旁边一条，几秒换下一条（前三条），点了进排行榜
// 它是排行榜唯一的入口（§277）：热搜词 → 上榜条目 → 待评条目 → "排行榜"三个字，在首页一直在
let hotTick = null;
const byPeople = (list) => list.sort((a, b) => (b.votes || 0) - (a.votes || 0)).slice(0, 3).map((x) => x.name);
async function barHot() {
  const el = $("bar-hot");
  let d = {};
  try { d = cache.rank || (cache.rank = await api("/iron/api/rank")); setTimeout(() => { cache.rank = null; }, 60_000); } catch { /* 读不到也留入口 */ }
  const boards = d.boards || [];
  let rows = (d.hot || []).slice(0, 3).map((x) => x.term);
  if (!rows.length) rows = byPeople(boards.flatMap((b) => b.top || []));
  if (!rows.length) rows = byPeople(boards.flatMap((b) => b.fill || []));
  if (!el || location.hash !== "#atlas") return;
  let i = 0;
  const show = () => {
    if (!rows.length) {
      el.replaceChildren(h("span", { class: "bh-fl" }, icon("flame", "xs")), h("span", { class: "bh-w" }, "排行榜"));
      el.setAttribute("aria-label", "排行榜，点开看");
      return;
    }
    el.replaceChildren(h("span", { class: "bh-fl" }, icon("flame", "xs")), h("b", { class: "num" }, String(i + 1)), h("span", { class: "bh-w" }, rows[i]));
    el.setAttribute("aria-label", `今日热搜第 ${i + 1}：${rows[i]}，点开看排行榜`);
  };
  show();
  el.hidden = false;
  clearInterval(hotTick);
  if (rows.length > 1 && !matchMedia("(prefers-reduced-motion: reduce)").matches) hotTick = setInterval(() => { i = (i + 1) % rows.length; show(); }, 4000);
}

// 认器械（§149）：拍一张（识别器还没有模型时如实说，引导从清单里选）；点开看怎么调、能练什么
// 图鉴器械栏"按练哪儿找"（§282 需求 1、2，取代 §149、§175 这一页的排法）：拍照收成一条窄入口，下面先选部位，再按三组列能练它的器械。
// 识别、清单、详情的内容和接口照旧。
const MACHINE_GROUPS = [["gym", "健身房器械"], ["free", "自由重量和小器材"], ["cardio", "有氧器械"]];
const JX_GROUP_SHORT = { gym: "健身房", free: "自由重量", cardio: "有氧" };
// 部位归法：只看 trains 括号外的主说法（"全身（深蹲、卧推…）"只算全身，括号里举的例子不算）；部位名和动作页同一套（§281）。
// 腿、臀合成腿臀；腹部算核心；腰背、背阔算背；心肺算有氧；放松、拉伸算拉伸放松；一个都对不上的归"护具"（比如举重腰带）
const JX_RULES = [["腿臀", /腿|臀/], ["胸", /胸/], ["背", /背/], ["肩", /肩/], ["手臂", /臂/], ["核心", /核心|腹/],
  ["全身", /全身/], ["有氧", /心肺|有氧/], ["拉伸放松", /放松|拉伸/]];
const JX_GEAR = "护具";
const jxMain = (m) => String(m.trains || "").replace(/（.*?）|\(.*?\)/g, "");
function jxParts(m) {
  const main = jxMain(m), got = JX_RULES.filter(([, re]) => re.test(main)).map(([p]) => p);
  return got.length ? got : [JX_GEAR];
}
const jxFilter = { part: "全部", group: "" };  // 离开再回来停在上次选的（只记在这一页的内存里，§281 同样做法）
async function machinesPage(view) {
  const [r, lib, photos] = await Promise.all([api("/iron/api/machines"), exercises().catch(() => null), api("/iron/api/train-images").catch(() => null)]);
  const list = r.machines || [];
  const byId = Object.fromEntries(list.map((m) => [m.id, m]));
  const pics = photos?.images || {};
  const exOf = (id) => (id && lib?.exercises?.find((e) => e.id === id)) || null;
  const partsOf = Object.fromEntries(list.map((m) => [m.id, jxParts(m)]));
  const parts = [...(lib?.parts || JX_RULES.map(([p]) => p)), JX_GEAR].filter((p) => list.some((m) => partsOf[m.id].includes(p)));
  if (jxFilter.part !== "全部" && !parts.includes(jxFilter.part)) jxFilter.part = "全部";
  const body = h("div", { class: "jx-body" });
  const msg = h("div", { class: "machine-msg", role: "status" });
  const input = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", capture: "environment", class: "sr-only" });
  input.addEventListener("change", async () => {
    const f = input.files[0]; input.value = "";
    if (!f) return;
    msg.className = "machine-msg muted"; msg.replaceChildren("正在认…");
    try {
      const form = new FormData();
      form.append("photo", await shrinkPhoto(f), "machine.jpg");
      const got = await send("/iron/api/machines/recognize", form);
      if (got.status === "ok" || got.status === "unsure") {
        msg.className = "machine-msg";
        msg.replaceChildren(h("button", { class: "btn ghost small", type: "button", onclick: () => foundSheet(got, byId[got.match], lib) }, `${got.status === "unsure" ? "不太确定，可能是" : "认出来了："}${got.name}`));
        foundSheet(got, byId[got.match], lib);
      } else {
        msg.className = "machine-msg muted";
        msg.replaceChildren(got.status === "no_model" ? "识别还在训练中，先从下面的清单里找一下。"
          : got.status === "failed" ? (got.message || "这次没认出来，稍后再试，或者从下面的清单里找。") : "照片里没看到健身器械，换个角度再拍一张，或者从下面的清单里找。");
        body.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" });
      }
    } catch (err) { msg.className = "machine-msg"; msg.replaceChildren(errLine(err)); }
  });
  const pick = (p, jump = false) => {
    jxFilter.part = p; jxFilter.group = ""; draw();
    const strip = body.querySelector(".av-strip"), on = strip?.querySelector(".on");  // 选中的部位卡挪到这一排中间（同动作页）
    if (on) { const a = strip.getBoundingClientRect(), b = on.getBoundingClientRect(); strip.scrollLeft += b.left - a.left - (a.width - b.width) / 2; }
    if (jump) body.querySelector(".jx-hd")?.scrollIntoView({ block: "start" });
  };
  const hits = (p) => (p === "全部" ? list : list.filter((m) => partsOf[m.id].includes(p)));
  // 写着"全身"、但有动作练这个部位的（按器械各动作自带的部位筛，不靠猜）
  const wholeFor = (p) => (["全部", "全身", JX_GEAR].includes(p) ? []
    : list.filter((m) => partsOf[m.id].includes("全身") && !partsOf[m.id].includes(p) && m.moves.some((x) => exOf(x.id)?.part === p)));
  function strip() {
    return h("div", { class: "av-strip", role: "group", "aria-label": "选部位" }, ["全部", ...parts].map((p) => {
      const on = p === jxFilter.part, n = hits(p).length;
      const c = p === "全部" || p === JX_GEAR ? {} : avCover(lib || { exercises: [] }, pics, p);
      return h("button", { class: `av-part ${p === "全部" ? "jx-all" : `${avHue(p)}${c.url ? "" : " bare"}`}${c.draw ? " draw" : ""}${on ? " on" : ""}`, type: "button",
        "aria-pressed": String(on), "aria-label": `${p}，${n} 台`, onclick: () => pick(p) },
      c.url ? (c.draw ? h("span", { class: "av-frame" }, avCoverImg(c)) : [avCoverImg(c), h("span", { class: "av-shade" })])
        : h("span", { class: "av-mark" }, p === "全部" ? icon("gym") : p === JX_GEAR ? "护" : PART_MARK[p] || p[0]),
      on && p !== "全部" ? h("span", { class: "av-now" }, "正在看") : null,
      h("span", { class: "av-cap" }, h("b", {}, p), h("small", {}, `${n} 台`)));
    }));
  }
  function draw() {
    const part = jxFilter.part, mine = hits(part);
    const counts = MACHINE_GROUPS.map(([g]) => [g, mine.filter((m) => m.group === g).length]);
    if (jxFilter.group && !counts.some(([g, n]) => g === jxFilter.group && n)) jxFilter.group = "";
    const shown = jxFilter.group ? mine.filter((m) => m.group === jxFilter.group) : mine;
    const whole = wholeFor(part);
    const sx = body.querySelector(".av-strip")?.scrollLeft || 0;
    body.replaceChildren(
      h("div", { class: "av-hd av-hd-sm" }, h("h2", {}, "按部位"), h("span", { class: "av-sub" }, "一台器械可能在几个部位里")),
      strip(),
      h("div", { class: "jx-hd" }, h("h2", {}, part === "全部" ? "全部器械" : `能练${part}的 ${mine.length} 台`),
        h("span", { class: "av-sub" }, part === "全部" ? `${list.length} 台，分三组` : whole.length ? `另有 ${whole.length} 台写着全身` : "")),
      h("div", { class: "av-chips", role: "group", "aria-label": "按分组筛" }, [["", "全部", mine.length], ...counts.filter(([, n]) => n).map(([g, n]) => [g, JX_GROUP_SHORT[g], n])].map(([g, name, n]) =>
        h("button", { class: `av-chip${g === jxFilter.group ? " on" : ""}`, type: "button", "aria-pressed": String(g === jxFilter.group), onclick: () => { jxFilter.group = g; draw(); } }, name, h("i", {}, String(n))))),
      MACHINE_GROUPS.map(([g, name]) => {
        const xs = shown.filter((m) => m.group === g);
        return xs.length ? h("section", { class: "jx-group" },
          h("div", { class: `jx-gh jx-g-${g}` }, h("i", { class: "jx-dot" }), h("h3", {}, name), h("span", {}, `${xs.length} 台`)),
          h("div", { class: "jx-grid" }, xs.map((m) => jxCard(m, part, lib, () => machineSheet(m, lib))))) : null;
      }),
      whole.length ? [h("div", { class: "jx-hd" }, h("h2", {}, `这些写的是全身，也能练${part}`), h("span", { class: "av-sub" }, "看里面哪些动作")),
        h("div", { class: "jx-whole" }, whole.map((m) => pressable(h("div", { class: "jx-wc", "aria-label": `${m.name}，点开看怎么用` },
          h("span", { class: "jx-wpic" }, m.picture ? h("img", { src: m.picture.url, alt: "", loading: "lazy" }) : h("b", {}, m.name[0])),
          h("b", {}, m.name), h("small", {}, m.moves.filter((x) => exOf(x.id)?.part === part).map((x) => x.name).join("、"))), () => machineSheet(m, lib))))] : null,
      part === "全部" ? null : [h("div", { class: "jx-hd" }, h("h2", {}, "其他部位"), h("span", { class: "av-sub" }, `器械一共 ${list.length} 台`)),
        h("div", { class: "av-others" }, parts.filter((p) => p !== part).map((p) => {
          const c = p === JX_GEAR ? {} : avCover(lib || { exercises: [] }, pics, p), xs = hits(p);
          return pressable(h("div", { class: "av-o", "aria-label": `${p}，${xs.length} 台，点了切过去` },
            h("span", { class: `av-th ${avHue(p)}${c.draw ? " draw" : ""}` }, c.url ? avCoverImg(c) : h("b", {}, p === JX_GEAR ? "护" : PART_MARK[p] || p[0])),
            h("span", { class: "av-om" }, h("b", {}, p, h("i", {}, `${xs.length} 台`)), h("small", {}, xs.slice(0, 4).map((m) => m.name).join("、"))),
            icon("chevron", "sm")), () => pick(p, true));
        }))]);
    const el = body.querySelector(".av-strip");
    if (el) el.scrollLeft = sx;
  }
  draw();
  view.append(
    h("label", { class: "jx-shot" }, input, icon("camera", "sm"), h("b", {}, "拍一张认器械"), h("small", {}, "认完不保存"), h("span", { class: "jx-go" }, icon("camera", "xs"), "拍照")),
    h("p", { class: "caption jx-cap" }, "照片会发给识别服务，认完不保存。"),
    msg, body);
}
// 一台器械一张卡（§282 需求 1）：图（角上"N 个动作"）、名字、也叫、练哪（选了部位时命中的字标出来）、能练哪些动作
function jxCard(m, part, lib, open) {
  const re = JX_RULES.find(([p]) => p === part)?.[1];
  const segs = String(m.trains || "").split(/(（.*?）|\(.*?\))/);  // 括号里举的例子原样写，只给括号外的字标色
  const mark = (t) => { if (!re) return t; const g = new RegExp(re.source, "g"); const out = []; let i = 0;
    for (const x of t.matchAll(g)) { out.push(t.slice(i, x.index), h("mark", {}, x[0])); i = x.index + x[0].length; }
    out.push(t.slice(i)); return out; };
  const moves = re && part !== "全身" ? m.moves.filter((x) => lib?.exercises?.find((e) => e.id === x.id)?.part === part) : m.moves;
  return pressable(h("div", { class: "jx-card", "aria-label": `${m.name}，点开看怎么用` },
    h("span", { class: "jx-pic" }, m.picture ? h("img", { src: m.picture.url, alt: "", loading: "lazy" }) : h("b", {}, m.name[0]),
      m.moves.length ? h("i", { class: "jx-n" }, `${m.moves.length} 个动作`) : null),
    h("b", { class: "jx-name" }, m.name),
    m.aka?.length ? h("small", { class: "jx-aka" }, `也叫 ${m.aka.join("、")}`) : null,
    h("span", { class: "jx-tr" }, segs.map((t) => (/^[（(]/.test(t) ? t : mark(t)))),
    moves.length ? h("small", { class: "jx-can" }, h("em", {}, re && part !== "全身" ? `练${part}：` : "能练："), moves.map((x) => x.name).join("、")) : null), open);
}
const markList = (items, cls, ic) => h("ul", { class: `marks ${cls}` }, items.map((t) => h("li", {}, icon(ic, "xs"), h("span", {}, t))));
// 能练的动作一行：动作库里有的能点开做法，没有的只写名字
function machineMove(x, lib) {
  const ex = x.id && lib?.exercises?.find((e) => e.id === x.id);
  if (!ex) return h("div", { class: "row-item" }, h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.name), h("span", { class: "row-sub" }, "图鉴里还没有")));
  return h("button", { class: "row-item", type: "button", onclick: () => exerciseSheet(ex, lib.note, new Set(), false, () => {}) },
    thumb(lib, x.name), h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.name), h("span", { class: "row-sub" }, `${ex.part} · ${ex.level}`)),
    h("span", { class: "row-end" }, icon("chevron", "sm")));
}
// 器械详情和拍照认出来的结果共用一套排法（§282 需求 2）：图、也叫、练哪；分组·难度·怎么调几步三格；动作分在几个部位；
// 怎么调（步骤带序号）、要注意（浅色警示块）、能练的动作；拍照的多"不太确定"提醒和"看图鉴里的 xx"
function jxSheetBody(m, lib, group) {
  const exs = m.moves.map((x) => x.id && lib?.exercises?.find((e) => e.id === x.id)).filter(Boolean);
  const levels = [...new Set(exs.map((e) => e.level))];
  const byPart = {};
  for (const e of exs) byPart[e.part] = (byPart[e.part] || 0) + 1;
  const ps = Object.entries(byPart);
  return [
    ...(m.picture?.own ? jxMarked(m) : [m.picture ? moveImages([m.picture]) : null]),
    m.aka?.length ? h("div", { class: "jx-aka-row" }, h("span", {}, "也叫"), ...m.aka.map((a) => chip(a))) : null,
    m.trains ? h("p", { class: "jx-trains" }, h("span", {}, "练哪"), h("b", {}, m.trains)) : null,
    h("div", { class: "jx-facts" },
      group ? h("div", {}, h("small", {}, "分组"), h("b", {}, group)) : null,
      levels.length ? h("div", {}, h("small", {}, "难度"), h("b", {}, levels.length === 1 ? `都是${levels[0]}` : levels.join("到"))) : null,
      m.setup?.length ? h("div", {}, h("small", {}, "怎么调"), h("b", {}, `${m.setup.length} 步`)) : null),
    ps.length > 1 ? h("div", { class: "jx-parts" }, h("p", {}, `${exs.length} 个动作分在 ${ps.length} 个部位`),
      h("div", { class: "jx-pgrid" }, ps.map(([p, n]) => h("span", { class: avHue(p) }, h("b", {}, `${n}`, h("small", {}, "个")), p)))) : null,
    m.setup?.length ? h("div", {}, h("h3", {}, "怎么调"), h("ol", { class: "jx-steps" }, m.setup.map((t) => h("li", {}, t)))) : null,
    m.use?.length ? h("div", {}, h("h3", {}, "怎么用"), h("ol", { class: "jx-steps" }, m.use.map((t) => h("li", {}, t)))) : null,  // §406
    m.careful?.length ? h("div", {}, h("h3", {}, "要注意"), h("ul", { class: "jx-warn" }, m.careful.map((t) => h("li", {}, icon("alert", "xs"), h("span", {}, t))))) : null,
    m.moves?.length ? h("div", {}, h("h3", {}, "能练的动作", h("small", { class: "jx-h3s" }, `${m.moves.length} 个，点开看怎么做`)), h("div", { class: "rows" }, m.moves.map((x) => machineMove(x, lib)))) : null,
  ];
}
// 器械自己的图（§406）：图上橙色的地方按 ①②③ 标号（页面上的字，读屏走下面的说明），图下逐个说叫什么、怎么调
function jxMarked(m) {
  const pts = m.points || [];
  return [
    h("div", { class: "jx-mpic", role: "img", "aria-label": `${m.name}，图上标了 ${pts.length} 处` },
      h("img", { src: m.picture.url, alt: "", loading: "lazy" }),
      ...pts.map((p, i) => h("span", { class: "jx-dot", "aria-hidden": "true", style: `left:${p.at[0] * 100}%;top:${p.at[1] * 100}%` }, `${i + 1}`))),
    pts.length ? h("div", {}, h("h3", {}, "图上标的"), h("ol", { class: "jx-pts" }, pts.map((p) => h("li", {}, h("b", {}, p.name), h("span", {}, p.how))))) : null,
  ];
}
// 拍照认出来的（模型看照片直接写的）：和清单里同一种时多一个"看图鉴里的详情"
function foundSheet(f, known, lib) {
  openSheet(f.name,
    f.status === "unsure" ? h("div", { class: "notice-line jx-unsure" }, icon("alert", "xs"), "不太确定，看着像这个；不对的话从清单里找一下。") : null,
    ...jxSheetBody({ ...f, picture: known?.picture || null, moves: f.moves || [] }, lib, known ? JX_GROUP_SHORT[known.group] : ""),
    known ? h("button", { class: "btn block", type: "button", onclick: () => machineSheet(known, lib) }, `看图鉴里的${known.name}`) : null,
    h("p", { class: "caption" }, "IronM 看照片说的，可能不准，以现场说明为准。"));
}
function machineSheet(m, lib) {
  openSheet(m.name, ...jxSheetBody(m, lib, JX_GROUP_SHORT[m.group]),
    h("p", { class: "caption" }, "器械资料由 IronM 整理，各家器械细节可能不一样，以现场说明为准。"));
}
// 战绩（§137）：不分段，一页到底——这周、打卡日历、成就、每天的记录
async function record(view, sub) { return sub === "timeline" ? timelinePage(view) : sub === "achievements" ? achievementsPage(view) : recordPage(view); }  // 训练时间线、成就勋章（§196）各自一页（§139）

// ---- 训练计划页"一周的照片"（spec [2026-10-23] §278，取代 §106、§175 里这一页的排法）：七天照片卡横排、选中那天、
// 每个动作写清这次多重和上次每组、点开一个动作看详情和换动作。计划怎么排、换动作、调顺序、让 IronM 改、开始训练、打卡、今天没练、热身都照旧
// 动作库的"股四头肌、臀大肌、小腿（腓肠肌、比目鱼肌）"按顶层的顿号切开（括号里的不切），只留括号外的叫法
function pvSplitMuscles(s) {
  const out = []; let cur = "", depth = 0;
  for (const ch of String(s || "")) {
    if (ch === "（" || ch === "(") depth++;
    if (ch === "）" || ch === ")") depth = Math.max(0, depth - 1);
    if (ch === "、" && depth === 0) { out.push(cur); cur = ""; } else cur += ch;
  }
  out.push(cur);
  return out.map((m) => m.replace(/（.*?）|\(.*?\)/g, "").trim()).filter(Boolean);
}
const pvExOf = (lib, name) => (lib ?? cache.exercises)?.exercises?.find((x) => x.name === name) || null;
// 一课练到的肌肉：合并各动作，去重，最多 4 个
const pvMuscles = (items, lib) => [...new Set(items.flatMap((it) => pvSplitMuscles(pvExOf(lib, it.exercise)?.muscles)))].slice(0, 4);
// 一课主要练哪个部位（组数最多的），照片按它取
function pvPart(items, lib) {
  const n = {};
  for (const it of items) { const p = pvExOf(lib, it.exercise)?.part; if (p) n[p] = (n[p] || 0) + (it.sets || 1); }
  return Object.entries(n).sort((a, b) => b[1] - a[1])[0]?.[0] || "";
}
// 这套计划用到第几周：从开始那周的周一数起
function pvWeekNo(start, todayIso) {
  if (!start || !todayIso) return 0;
  const monday = (iso) => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d; };
  const n = Math.round((monday(todayIso) - monday(start)) / 864e5 / 7) + 1;
  return n >= 1 ? n : 0;
}
// 上次练这个动作的每组（训练记录里最近的一次）：{ day, sets: [{ kg, reps }] }；没练过是 null
function pvLast(workouts, name) {
  const rows = [...(workouts || [])].filter((w) => !w.rest && w.done !== false).sort((a, b) => String(b.day).localeCompare(String(a.day)));
  for (const w of rows) {
    const it = (w.items || []).find((x) => x.exercise === name);
    if (!it) continue;
    const main = (it.done_sets || []).filter((x) => x.kind !== "warmup" && x.kind !== "drop");  // 上次做了多少只看正式组（§519）
    const sets = main.length
      ? main.map((x) => ({ kg: x.weight_kg ?? null, reps: x.reps || (x.seconds ? `${x.seconds}秒` : 0) }))
      : Array.from({ length: it.sets || 1 }, () => ({ kg: it.weight_kg ?? null, reps: it.reps || "" }));
    return { day: w.day, sets };
  }
  return null;
}
// 上次每组精简成一行："62.5 公斤 × 8/8/7/6"；每组重量不一样时逐组写
function pvLastLine(last) {
  const kgs = [...new Set(last.sets.map((x) => x.kg))];
  if (kgs.length === 1) return `${kgs[0] ? `${kgs[0]} 公斤` : "自重"} × ${last.sets.map((x) => x.reps).join("/")}`;
  return last.sets.map((x) => `${x.kg ?? "自重"}×${x.reps}`).join("  ");
}
const pvReps = (r) => (/^\d+(\s*[–~\-]\s*\d+)?$/.test(String(r).trim()) ? `${r} 次` : String(r));
// 这次多重：有下次目标的写"这次 65 公斤 × 6–8"；记过重量的写"这次 60 公斤"；没练过的只写建议（建议 N 公斤 / 从最轻的试 / 先找合适的重量）
// fresh 为 false（今天被管家改过、或今天改过）时不套下次目标，和原来一样
function pvLoad(it, { tg = null, w = null, last = null, fresh = true } = {}) {
  if (tg && fresh) {
    const v = tg.weight_kg ? `${tg.weight_kg} 公斤 × ${tg.reps}` : pvReps(tg.reps);
    return { text: `这次 ${v}`, value: v, kind: "now", first: false, reps: true, why: tg.why || "" };
  }
  if (w?.kind === "known") return { text: `这次 ${w.text}`, value: w.text, kind: "now", first: false, reps: false, why: "" };
  if (w?.kind === "again") return { text: w.text, value: w.text, kind: "now", first: false, reps: false, why: w.hint || "" };
  const first = !last && !!w && ["suggest", "light", "trial"].includes(w.kind);
  if (w?.kind === "suggest") return { text: w.text, value: w.text, kind: "now", first, reps: false, why: w.hint || "" };
  if (w?.kind === "light") { const v = /试$/.test(w.text) ? w.text : `${w.text}试`; return { text: v, value: v, kind: "light", first, reps: false, why: w.hint || "" }; }
  if (w?.kind === "trial") return { text: "先找合适的重量", value: "先找合适的重量", kind: "try", first, reps: false, why: w.hint || "" };
  if (!w && last?.sets.length && last.sets.every((x) => !x.kg)) return { text: `这次 自重 × ${it.reps}`, value: `自重 × ${it.reps}`, kind: "now", first: false, reps: true, why: "" };
  return null;  // 没记过的自重动作、有氧不写
}
const pvCardio = (it, lib) => pvExOf(lib, it.exercise)?.part === "有氧" || /分钟/.test(it.reps);
const pvPic = (lib, name, cls = "pv-pic") => {
  const u = exImg(lib, name);
  return u ? h("img", { class: cls, src: u, alt: "", loading: "lazy" }) : h("span", { class: `${cls} none` }, icon("dumbbell", "sm"));
};

// 一周里的一天：训练日是部位照片卡（今天最大），休息日窄卡写"休"
function pvDayCard(c, on, imgs, lib, pick) {
  const v = c.version || c.session, dn = Number(String(c.date).slice(8));
  const label = `${c.weekday}${c.today ? "（今天）" : ""}：${v ? v.name : "休息"}${c.done ? "，练了" : ""}`;
  if (!v) {
    return h("button", { type: "button", class: `pv-rest${c.past ? " past" : ""}${on ? " sel" : ""}${c.today ? " today" : ""}`, "aria-pressed": String(on), "aria-label": label, onclick: pick },
      h("span", {}, `${c.weekday} ${dn}`), h("b", {}, "休"), h("i", {}, c.today ? "今天" : ""));  // 跟练的天一样写「周三 23」（12-22）
  }
  const im = imgs[pvPart(v.items, lib)] || imgs["全身"];
  return h("button", { type: "button", class: `pv-day${c.today ? " today" : ""}${on ? " sel" : ""}${c.past && !c.done ? " past" : ""}`, "aria-pressed": String(on), "aria-label": label, onclick: pick },
    im ? h("img", { src: im.url, alt: "", loading: "lazy" }) : null,
    h("span", { class: "pv-shade" }),
    h("span", { class: "pv-top" }, h("span", {}, `${c.weekday} ${dn}`),
      c.done ? h("span", { class: "pv-done" }, icon("check", "xs"), "练了") : c.today ? h("span", { class: "pv-now" }, "今天") : null),
    h("span", { class: "pv-bot" }, h("b", {}, v.name), h("span", {}, `${v.minutes} 分钟${c.today ? ` · ${v.items.length} 个动作` : ""}`)));
}

// 没有计划时直接挑一套（§545）：服务端照他存下的资料挑好、换好动作、排好周几，点「用这套」就是当前计划，不用模型
function planPicks(done = null) {
  const box = h("div", { class: "pp" }, h("p", { class: "muted" }, "正在挑…"));
  const load = async () => {
    try { draw(await api("/iron/api/plan-picks")); }
    catch (err) { box.replaceChildren(h("p", { class: "error", role: "alert" }, err.message, h("button", { class: "link", type: "button", onclick: load }, " 重试"))); }
  };
  const use = async (e, x) => {
    const btn = e.currentTarget; btn.disabled = true;
    try { await usePick(x.id, x.days); } catch (err) { flash(err.message); btn.disabled = false; return; }
    if (done) done(); else render();
  };
  const draw = (r) => {
    if (r.note) { box.replaceChildren(h("p", { class: "ob-doctor", role: "note" }, icon("alert", "xs"), " ", r.note)); return; }
    if (!r.plans.length) { box.replaceChildren(h("p", { class: "muted" }, "现成的方案里没有合你条件的。")); return; }
    box.replaceChildren(r.hint ? h("p", { class: "caption" }, r.hint) : "", ...r.plans.map((x, i) => h("section", { class: "card pp-card" },
      h("div", { class: "pp-top" }, h("b", {}, x.name), i ? null : chip("最适合你")),
      h("small", { class: "muted" }, `每周 ${x.days} 次，每次约 ${x.minutes} 分钟`),
      h("div", { class: "pp-week", role: "img", "aria-label": `练周${x.sessions.map((s) => "一二三四五六日"[s.day - 1]).join("、")}` }, x.week.map((w) => h("span", { class: w === "休" ? "" : "on" }, w))),
      h("p", { class: "pp-first" }, x.sessions[0].items.map((it) => it.exercise).join("、")),
      h("details", {}, h("summary", {}, "每次练什么", icon("chevron", "xs")), ...x.sessions.map((s) => h("p", {}, h("b", {}, `周${"一二三四五六日"[s.day - 1]} ${s.name}`), h("small", {}, s.items.map((it) => it.exercise).join("、"))))),
      h("button", { class: `btn block${i ? " ghost" : " go"}`, type: "button", "aria-label": `用这套：${x.name}`, onclick: (e) => use(e, x) }, "用这套"))));
  };
  load();
  return box;
}
async function usePick(id, days = null) {
  const r = await api(`/iron/api/plan-picks/${encodeURIComponent(id)}/use`, { method: "POST", body: JSON.stringify({ days }) });
  flash(h("span", { class: "mf-undo" }, "排上了", h("button", { class: "link", type: "button", onclick: async (e) => {
    e.currentTarget.disabled = true;
    try { await api(`/iron/api/drafts/${r.draft.id}/undo`, { method: "POST", body: "{}" }); flash("撤销了"); render(); } catch (err) { flash(err.message); }
  } }, "撤销")), 6000);
}
// 没填模型的不给"让 IronM 排"，点了也走不下去；读不到设置时当作填了
function noPlanButtons(mine) {
  return h("div", { class: "btn-row" },
    mine && !mine.model ? null : h("button", { class: "btn ghost", type: "button", onclick: () => askCoach("帮我排一个每周训练计划", "plan") }, "让 IronM 排一份"),
    h("a", { class: "btn ghost", href: "#atlas/plans" }, "看全部方案"));
}

let planDay = null;  // 计划页选中的那天（日期），离开计划页再回来回到今天
async function trainPlan(view) {
  const [tr, week, lib, brief, photos] = await Promise.all([
    api("/iron/api/training").catch(() => null), api("/iron/api/week").catch(() => null), exercises().catch(() => null),
    api("/iron/api/brief").catch(() => null), api("/iron/api/train-images").catch(() => null), checkLive()]);
  if (!tr || !week) { view.append(notLoaded("计划", "训练计划")); return; }
  planSessions = tr.plan?.sessions || []; planTargets = tr.targets || {}; planWeights = tr.weights || {};
  if (!tr.plan) {
    const mine = await api("/iron/api/my-model").catch(() => null);
    view.append(h("div", { class: "card" }, h("div", { class: "empty" }, icon("dumbbell"), "还没有计划，挑一套就开练")), planPicks(), noPlanButtons(mine));
    return;
  }
  const imgs = photos?.images || {};
  const todayIdx = Math.max(0, week.days.findIndex((d) => d.today));
  let pick = week.days.findIndex((d) => d.date === planDay);  // 改完重画时停在刚才那天（§106）
  if (pick < 0) pick = week.days.findIndex((d) => d.today);
  if (pick < 0) pick = 0;
  const strip = h("div", { class: "pv-week" });
  const detail = h("div", { class: "pv-detail" });
  const t = brief?.today?.training;
  const rested = (tr.workouts || []).find((x) => x.rest && x.day === week.days.find((d) => d.today)?.date);
  let ordering = null;  // 排顺序时排到一半的动作名
  const orderScope = { v: "today" };
  let warmOpen = false;
  const go = (i) => { pick = i; planDay = i === todayIdx ? null : week.days[i].date; ordering = null; draw(); };
  const backToday = () => h("button", { class: "pv-sub", type: "button", onclick: () => go(todayIdx) }, "回到今天");
  const draw = () => {
    strip.replaceChildren(...week.days.map((c, i) => pvDayCard(c, i === pick, imgs, lib, () => go(i))));
    const c = week.days[pick], shown = c.version || c.session;
    const gap = pick - todayIdx;
    const when = c.today ? "今天" : c.past ? "过去了" : gap === 1 ? "明天练" : gap === 2 ? "后天练" : `${c.weekday}练`;
    if (!shown) {
      detail.replaceChildren(h("div", { class: "pv-sess" }, h("h3", {}, `${c.weekday} · 休息`, c.today ? h("em", {}, "今天") : null)),
        h("p", { class: "pv-tip" }, "这天休息。"), c.today ? null : h("div", { class: "pv-cta2" }, backToday()));
      return;
    }
    // 估算消耗怎么算的（§116）：点千卡数展开；没体重时直接说要先记体重
    const burnHow = c.burn ? h("p", { class: "pv-how", hidden: true }, c.burn.how) : h("p", { class: "pv-how" }, "记了体重才能估消耗");
    const live = c.today && !c.done && !t?.done;
    // 点动作看详情、换动作（§278 需求 4）；改按计划本身那一次改（管家改出的版本只是显示），今天那天可以只改今天
    const base = c.session, edited = c.edited || [];
    const fresh = !c.version && !edited.length;
    const ctx = { day: base.day, isToday: c.today, lib, items: base.items, name: weekdayName(base.day) };
    const saveOrder = async () => {
      if (await planEdit(ctx, orderScope, { kind: "order", names: ordering })) ordering = null;
    };
    const list = ordering
      ? [h("div", { class: "card pd-list" }, ordering.map((n, i) => h("div", { class: "pd-item" }, thumb(lib, n),
          h("div", { class: "row-main" }, h("span", { class: "row-title" }, n)),
          h("button", { class: "icon-btn", type: "button", "aria-label": `${n}上移`, disabled: i === 0, onclick: () => { [ordering[i - 1], ordering[i]] = [ordering[i], ordering[i - 1]]; draw(); } }, icon("arrowUp", "sm")),
          h("button", { class: "icon-btn", type: "button", "aria-label": `${n}下移`, disabled: i === ordering.length - 1, onclick: () => { [ordering[i + 1], ordering[i]] = [ordering[i], ordering[i + 1]]; draw(); } }, icon("arrowDown", "sm"))))),
        scopeSeg(c.today, orderScope),
        h("div", { class: "btn-row" },
          h("button", { class: "btn", type: "button", onclick: saveOrder }, "保存顺序"),
          h("button", { class: "btn quiet", type: "button", onclick: () => { ordering = null; draw(); } }, "取消"))]
      : [h("div", { class: "pv-list" }, shown.items.map((it) => {
        const mine = base.items.find((x) => x.exercise === it.exercise) || it;
        const last = pvLast(tr.workouts, it.exercise);
        const ld = pvLoad(it, { tg: planTargets[it.exercise], w: planWeights[it.exercise], last, fresh });
        const cardio = pvCardio(it, lib);
        // 一个动作一行：图、名字和组数、这次多重、上次每组或"第一次练"；右边换动作一直在，往左滑删除（§250）
        const row = pressable(h("div", { class: "pv-row" }, pvPic(lib, it.exercise),
          h("div", { class: "pv-main" },
            h("b", { class: "pv-name" }, it.exercise, h("small", {}, cardio ? it.reps : `${it.sets} 组${ld?.reps || last ? "" : ` × ${pvReps(it.reps)}`}`)),
            ld ? h("span", { class: `pv-w ${ld.kind}` }, ld.text) : null,
            last ? h("span", { class: "pv-last" }, h("b", {}, "上次 "), pvLastLine(last))
              : ld?.first ? h("span", { class: "pv-first" }, "第一次练") : null,
            it.load ? h("span", { class: "pv-last" }, it.load) : null),
          h("button", { class: "pv-swap", type: "button", "aria-label": `替换${it.exercise}`,
            onclick: (e) => { e.stopPropagation(); swapSheet(ctx, mine, { v: "today" }); } }, h("span", {}, icon("both", "sm")), "换动作")),
        () => pvMoveSheet(ctx, mine, it, { ld, last }));
        const inPlan = base.items.some((x) => x.exercise === it.exercise);
        return inPlan && base.items.length > 1 ? swipeRow(row, `删除${it.exercise}`, async () => {
          const r = await api("/iron/api/plan/edit", { method: "POST", body: JSON.stringify({ day: ctx.day, scope: "always", edit: { kind: "remove", exercise: it.exercise } }) });
          render(); planEdited(r, "always");  // 改计划本身，提示里能撤销
        }) : row;
      })), weightNote(shown.items)];
    const sets = shown.items.reduce((n, it) => n + Number(it.sets || 0), 0);
    const mus = pvMuscles(shown.items, lib);
    detail.replaceChildren(
      h("div", { class: "pv-sess" },
        h("h3", {}, `${c.weekday} · ${shown.name}`, h("em", { class: c.today ? "" : "later" }, when)),
        h("p", { class: "pv-meta" }, h("b", {}, `${shown.minutes} 分钟`), ` · ${shown.items.length} 个动作 · 共 ${sets} 组`,
          c.burn ? h("button", { class: "pv-burn", type: "button", "aria-expanded": "false", onclick: (e) => {
            const open = burnHow.hidden; burnHow.hidden = !open; e.currentTarget.setAttribute("aria-expanded", String(open));
          } }, `约 ${c.burn.low}–${c.burn.high} 千卡（估算）`) : null),
        burnHow,
        mus.length ? h("div", { class: "pv-mus" }, "练到", mus.map((m) => h("i", {}, m))) : null),
      ordering ? null : h("div", { class: "pv-tools" },
        h("button", { class: "pv-tool", type: "button", disabled: base.items.length < 2,
          onclick: () => { ordering = base.items.map((x) => x.exercise); orderScope.v = "today"; draw(); } }, icon("pvSort", "sm"), "调顺序"),
        h("button", { class: "pv-tool", type: "button", onclick: () => pvAskSheet(c, shown) }, mech(22), "让 IronM 改")),
      c.warmup && !ordering ? warmupCard(c.warmup, warmOpen, (v) => { warmOpen = v; }) : null,
      c.today && edited.length ? h("div", { class: "pd-edited" }, h("span", {}, `今天改过：${edited.join("；")}`),
        h("button", { class: "link", type: "button", onclick: async () => {
          try { await api("/iron/api/plan/today", { method: "DELETE" }); flash("回到原计划了"); render(); } catch (err) { flash(err.message); }
        } }, "恢复原计划")) : null,
      ...list,
      ordering ? null
        : live ? [h("div", { class: "pv-cta" },
            h("button", { class: "btn block go", type: "button", onclick: () => startLive({ today_plan: true }) }, icon("play", "sm"), liveNow ? "继续训练" : "开始训练")),
          h("div", { class: "pv-cta2" },
            h("button", { class: "pv-sub", type: "button", onclick: () => doneSheet(shown.name, c.version || null) }, icon("check", "sm"), "练完直接打卡"),
            rested ? h("span", { class: "pv-sub off" }, `今天记了没练（${REST_WORDS[rested.rest]}）`)
              : h("button", { class: "pv-sub", type: "button", onclick: () => restSheet() }, icon("pvHelp", "sm"), "今天没练？"))]
        : c.today ? h("p", { class: "pv-tip" }, c.done || t?.done ? "今天练完了。" : "")
        : c.past ? h("div", { class: "pv-cta2" }, backToday())
        : [h("div", { class: "pv-cta" }, h("button", { class: "btn block pv-wait", type: "button", disabled: true }, icon("pvCal", "sm"), `到${c.weekday}再练`)),
          h("div", { class: "pv-cta2" }, backToday()),
          h("p", { class: "pv-tip" }, "还没到这天，可以先看动作、换动作")]);
  };
  draw();
  const today = week.days[todayIdx], wx = today?.weather;
  const n = pvWeekNo(tr.plan_start, today?.date);
  // 照片的署名（许可要求）：这周用到的几张
  const used = [...new Map(week.days.map((c) => c.version || c.session).filter(Boolean)
    .map((v) => imgs[pvPart(v.items, lib)] || imgs["全身"]).filter((im) => im?.author).map((im) => [im.url, im])).values()];
  view.append(
    h("div", { class: "pv-hd" },
      h("div", { class: "pv-ttl" }, h("h2", {}, `${tr.plan.title}${n ? ` · 第 ${n} 周` : ""}`),
        h("p", {}, [`每周练 ${tr.plan.days_per_week} 天`, tr.plan.goal ? `目标${tr.plan.goal}` : ""].filter(Boolean).join(" · "))),
      wx ? h("div", { class: `pv-wx${wx.level && wx.level !== "good" ? " warn" : ""}` }, icon(wxIcon(wx.text), "xs"), h("b", {}, `${wx.temp}°`),
        `${wx.text}${week.place ? ` · ${week.place}` : ""}`) : null),
    strip,
    detail,
    photoCredits(used));  // 署名许可要求留着，放页底不挤在卡片下面
  strip.querySelector(".sel")?.scrollIntoView?.({ block: "nearest", inline: "center" });
}

// 点开一个动作（§278 需求 4）：图、部位·器械·难度、练哪的肌肉、这次多重和原因、上次每组、同部位换成别的三个；改组次、去掉照旧
async function pvMoveSheet(ctx, it, shownIt, { ld, last }) {
  const ex = pvExOf(ctx.lib, it.exercise);
  const st = { v: "today" };
  const msg = h("p", { class: "muted", role: "status" });
  const alts = h("div", { class: "pv-alt" }, ...skeleton(56, 56, 56));
  const more = h("div");
  const value = ld?.value || setsText(shownIt, ctx.lib);
  openSheet(it.exercise,
    h("div", { class: "pv-exh" }, pvPic(ctx.lib, it.exercise, "pv-big"),
      h("div", { class: "pv-main" },
        h("p", { class: "pv-sub-t" }, [ex?.part, ex?.equipment?.join("、"), ex?.level].filter(Boolean).join(" · ") || ctx.name),
        h("div", { class: "pv-mus" }, pvSplitMuscles(ex?.muscles).map((m) => h("i", {}, m))))),
    h("div", { class: "pv-box" },
      h("p", { class: "pv-k" }, "这次"),
      h("p", { class: "pv-v" }, value, pvCardio(shownIt, ctx.lib) ? null : h("small", {}, `${shownIt.sets} 组${ld?.reps ? "" : ` × ${pvReps(shownIt.reps)}`}`)),
      ld?.why ? h("p", { class: "pv-why" }, ld.why) : null),
    last ? h("div", {}, h("div", { class: "pv-subh" }, "上次每组", h("span", {}, md(last.day))),
      h("div", { class: "pv-setg" }, last.sets.map((x, i) => h("div", {}, h("i", {}, `第 ${i + 1} 组`), h("b", {}, `${x.kg ?? "自重"}×${x.reps}`))))) : null,
    h("div", {}, h("div", { class: "pv-subh" }, "换成别的动作", ex?.part ? h("span", {}, `同练${ex.part}`) : null),
      scopeSeg(ctx.isToday, st), alts, more, msg),
    h("button", { class: "btn ghost block", type: "button", onclick: () => itemSheet(ctx, it, { v: "today" }) }, icon("edit", "sm"), "改组次、去掉"));
  let r;
  try { r = await api(`/iron/api/plan/alternatives?day=${ctx.day}&exercise=${encodeURIComponent(it.exercise)}`); }
  catch (err) { alts.replaceChildren(failed(err, () => pvMoveSheet(ctx, it, shownIt, { ld, last }))); return; }
  if (!r.alternatives.length) {
    alts.replaceChildren(h("p", { class: "muted" }, "按你的器械和身体情况，没找到合适的替代动作。"));
  } else {
    alts.replaceChildren(...r.alternatives.slice(0, 3).map((a) => h("div", { class: "pv-alt-row" }, pvPic(ctx.lib, a.name, "pv-alt-pic"),
      h("div", { class: "pv-main" }, h("b", {}, a.name),
        h("small", {}, pvExOf(ctx.lib, a.name)?.muscles || (a.same ? "同一类" : "相近")),
        h("small", {}, [a.equipment.join("、"), a.level].filter(Boolean).join(" · ")),
        a.last ? h("small", {}, a.last) : null),
      h("button", { class: "pv-alt-go", type: "button", onclick: async (e) => {
        const b = e.currentTarget; b.disabled = true;
        if (!(await planEdit(ctx, st, { kind: "swap", exercise: it.exercise, to: a.name }, msg))) b.disabled = false;
      } }, "换"))));
  }
  more.replaceChildren(h("button", { class: "link", type: "button", onclick: () => r.alternatives.length > 3 ? swapSheet(ctx, it, st) : askCoach(`${ctx.name}的${it.exercise}想换个动作，换成什么好？`) },
    r.alternatives.length > 3 ? `还有 ${r.alternatives.length - 3} 个可换的` : "都不合适？问 IronM"));
}

// 让 IronM 改（§278）：一句话说情况，或点常见说法；发到对话里由管家改
function pvAskSheet(c, v) {
  const what = `${c.weekday}的${v.name}`;
  const ask = (said) => askCoach(said ? `帮我改一下${what}：${said}` : "帮我看看现在的训练计划，需要调整吗？", "plan");
  const box = h("textarea", { class: "pv-input", rows: "3", maxlength: "200", placeholder: "说说今天的情况，比如时间、身体、场地", "aria-label": "想怎么改" });
  openSheet("让 IronM 改",
    h("div", { class: "pv-ask-h" }, mech(40), h("p", {}, `改的是${what}，${v.items.length} 个动作`)),
    box,
    h("div", {}, h("p", { class: "pv-quick-t" }, "常见的说法，点一下就发"),
      h("div", { class: "pv-quick" }, [["timer", "今天只有 30 分钟"], ["body", "膝盖不舒服"], ["home", "换成在家练"]].map(([k, said]) =>
        h("button", { type: "button", onclick: () => ask(said) }, h("span", { class: "pv-qi" }, icon(k, "sm")), said, icon("chevron", "xs"))))),
    h("button", { class: "btn block go", type: "button", onclick: () => ask(box.value.trim()) }, icon("send", "sm"), "发给 IronM"));
}

// 热身（§116）：由代码按这天的动作生成，默认收起；收起写约几分钟和"怎么做"，展开是步骤和依据
function warmupCard(w, open = false, onToggle = () => {}) {
  const body = h("div", { class: "pv-warm-b", hidden: !open },
    h("ol", {}, w.steps.map((s, i) => h("li", {}, h("i", {}, String(i + 1)), h("span", {}, s)))),
    w.basis ? h("p", { class: "pv-how" }, w.basis) : null);
  const how = h("span", { class: "pv-warm-how" }, open ? "收起" : "怎么做", icon("chevron", `xs${open ? " pv-turn" : ""}`));
  return h("div", { class: "pv-warm" },
    h("button", { class: "pv-warm-h", type: "button", "aria-expanded": String(open), onclick: (e) => {
      const now = body.hidden; body.hidden = !now; e.currentTarget.setAttribute("aria-expanded", String(now)); onToggle(now);
      how.replaceChildren(now ? "收起" : "怎么做", icon("chevron", `xs${now ? " pv-turn" : ""}`));
    } }, icon("timer", "sm"), h("span", {}, `先热身约 ${w.minutes} 分钟`), how),
    body);
}

// ---- 计划页直接改（spec [2026-10-23] §106）----
// 只改今天 / 以后都改：今天那天才有得选，别的天改的就是计划本身
function scopeSeg(isToday, st) {
  if (!isToday) { st.v = "always"; return h("p", { class: "caption" }, "改的是每周这一天的计划"); }
  const seg = () => h("div", { class: "seg rep-seg scope-seg", role: "tablist", "aria-label": "改动范围" },
    [["today", "只改今天"], ["always", "以后都改"]].map(([k, w]) => h("button", {
      type: "button", role: "tab", class: st.v === k ? "on" : "", "aria-selected": String(st.v === k),
      onclick: (e) => { st.v = k; e.currentTarget.parentNode.replaceWith(seg()); } }, w)));
  return seg();
}

async function planEdit(ctx, st, edit, msg = null) {
  const scope = ctx.isToday ? st.v : "always";
  try {
    if (ctx.draft) {  // 计划卡片上改（§354）：改的是还没确认的预览
      const r = await api(`/iron/api/drafts/${encodeURIComponent(ctx.draft)}/edit`, { method: "POST", body: JSON.stringify({ day: ctx.day, edit }) });
      closeSheet(); ctx.onDone(r);
      return true;
    }
    const r = await api("/iron/api/plan/edit", { method: "POST", body: JSON.stringify({ day: ctx.day, scope, edit }) });
    closeSheet(); if (ctx.onDone) { ctx.onDone(r); return true; }  // 对话里改今天的（§516）：只重画那一块
    render(); planEdited(r, scope);
    return true;
  } catch (err) {
    if (msg) { msg.className = "error"; msg.textContent = err.message; } else flash(err.message);
    return false;
  }
}

// 改完的提示：以后都改的带"撤销"（回到改之前那一版）
function planEdited(r, scope) {
  const said = [...r.lines, ...r.notes, ...r.warnings.map((w) => `提醒：${w.split("：")[0]}`)].join("；");
  if (scope === "today" || !r.draft) { flash(`今天改好了：${said}`); return; }
  const undo = h("button", { class: "link", type: "button", onclick: async () => {
    undo.disabled = true;
    try { await api(`/iron/api/drafts/${r.draft.id}/undo`, { method: "POST" }); flash("撤销了，回到改之前"); render(); }
    catch (err) { flash(err.message); }
  } }, "撤销");
  flash(h("span", { class: "flash-row" }, h("span", {}, `改好了：${said}`), undo), 8000);
}

// 次数：一个数或一个范围才能加减（"每侧 8 次""30 秒"这类让管家改）
const parseReps = (s) => {
  const m = String(s).trim().match(/^(\d+)(?:\s*[–~\-]\s*(\d+))?$/);
  return m ? [Number(m[1]), ...(m[2] ? [Number(m[2])] : [])] : null;
};
const repsText = (r) => r.length === 2 ? `${r[0]}–${r[1]}` : String(r[0]);

// 和下一个动作交替做（超级组，§519）；已经连着的能分开
function pairButton(ctx, it, st, msg) {
  const k = ctx.items.findIndex((x) => x.exercise === it.exercise), me = ctx.items[k], next = ctx.items[k + 1];
  const mate = me?.pair ? ctx.items.find((x) => x !== me && x.pair === me.pair) : null;
  if (!mate && !next) return null;
  return h("button", { class: "btn ghost block", type: "button", onclick: () => planEdit(ctx, st, { kind: "pair", exercise: it.exercise, to: mate ? "" : next.exercise }, msg) },
    mate ? `和${mate.exercise}分开做` : `和${next.exercise}交替做`);
}

function itemSheet(ctx, it, st) {
  let sets = it.sets, reps = parseReps(it.reps);
  const was = reps ? repsText(reps) : it.reps;
  const msg = h("p", { class: "muted", role: "status" });
  const steps = h("div", { class: "ie-steps" });
  const save = h("button", { class: "btn block", type: "button", onclick: () => planEdit(ctx, st,
    { kind: "edit", exercise: it.exercise, sets, ...(reps && repsText(reps) !== was ? { reps: repsText(reps) } : {}) }, msg) }, "保存组次");
  const step = (label, value, unit, d, f) => h("div", { class: "stepper" },
    h("button", { class: "step-btn", type: "button", "aria-label": `${label}减`, onclick: () => { f(-d); draw(); } }, "−"),
    h("span", { class: "step-val" }, h("b", { class: "num" }, value), h("small", {}, unit)),
    h("button", { class: "step-btn", type: "button", "aria-label": `${label}加`, onclick: () => { f(d); draw(); } }, "+"));
  const draw = () => {
    steps.replaceChildren(
      step("组数", String(sets), "组", 1, (d) => { sets = Math.min(10, Math.max(1, sets + d)); }),
      reps ? step("每组次数", repsText(reps), "次", 1, (d) => { if (reps.every((x) => x + d >= 1 && x + d <= 50)) reps = reps.map((x) => x + d); })
        : h("p", { class: "caption" }, `每组 ${it.reps}：这种写法用加减改不了，可以让 IronM 改`));
    save.disabled = sets === it.sets && (!reps || repsText(reps) === was);
  };
  draw();
  const only = ctx.items.length <= 1;
  let sure = false;
  const drop = h("button", { class: "link danger-text", type: "button", disabled: only, onclick: () => {
    if (!sure) { sure = true; drop.textContent = "再点一次，确认去掉"; return; }
    planEdit(ctx, st, { kind: "remove", exercise: it.exercise }, msg);
  } }, only ? "这天只剩这一个动作，不能去掉" : "去掉这个动作");
  openSheet(it.exercise,
    h("div", { class: "ie-head" }, thumb(ctx.lib, it.exercise), h("p", { class: "muted" }, `${ctx.name} · 现在 ${it.sets} 组 × ${it.reps}`)),
    ctx.draft ? h("p", { class: "caption" }, "改的是这张预览，确认才保存") : ctx.onlyToday ? h("p", { class: "caption" }, "只改今天，每周的计划不变") : scopeSeg(ctx.isToday, st), steps, save,
    h("button", { class: "btn ghost block", type: "button", onclick: () => swapSheet(ctx, it, st) }, icon("dumbbell", "sm"), "换动作"),
    pairButton(ctx, it, st, msg), drop, msg);
}

async function swapSheet(ctx, it, st) {
  const box = h("div", { class: "alt-list" }, ...skeleton(64, 64, 64));
  const msg = h("p", { class: "muted", role: "status" });
  const q = `${ctx.name}的${it.exercise}想换个动作，换成什么好？`;
  openSheet(`换掉 ${it.exercise}`, ctx.draft || ctx.onlyToday ? null : scopeSeg(ctx.isToday, st), box, msg,
    h("button", { class: "link", type: "button", onclick: () => (ctx.draft || ctx.onlyToday ? (closeSheet(), ask(q)) : askCoach(q)) }, "都不合适？问 IronM"));
  const from = ctx.draft ? `/iron/api/drafts/${encodeURIComponent(ctx.draft)}/alternatives` : "/iron/api/plan/alternatives";
  let r;
  try { r = await api(`${from}?day=${ctx.day}&exercise=${encodeURIComponent(it.exercise)}`); }
  catch (err) { box.replaceChildren(failed(err, () => swapSheet(ctx, it, st))); return; }
  if (!r.alternatives.length) {
    box.replaceChildren(h("p", { class: "muted" }, "按你的器械和身体情况，没找到合适的替代动作，可以问问 IronM。"));
    return;
  }
  box.replaceChildren(...r.alternatives.map((a) => h("div", { class: "alt-row" }, thumb(ctx.lib, a.name),
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, a.name),
      h("span", { class: "row-sub" }, [a.same ? "同一类" : "相近", a.equipment.join("、"), a.level].join(" · ")),
      a.last ? h("span", { class: "row-sub num" }, a.last) : null),
    h("button", { class: "btn small ghost", type: "button", onclick: async (e) => {
      const b = e.currentTarget; b.disabled = true;
      if (!(await planEdit(ctx, st, { kind: "swap", exercise: it.exercise, to: a.name }, msg))) b.disabled = false;
    } }, "换"))));
}


// 战绩·本周小结（§121 需求 6）：练了几次（和上周比）、体重趋势、睡眠；每天练了几组；搭子这周的建议；PR 墙；打卡照片
const setsOf = (it) => (it.done_sets?.length ? it.done_sets.filter((x) => x.kind !== "warmup").length : it.sets || 0);  // 热身不算（§519）
function bestSet(it) {  // 这个动作这次最好的一组：重的优先，一样重次数多的优先
  const sets = it.done_sets?.length ? it.done_sets.filter((x) => x.kind !== "warmup" && x.kind !== "drop") : it.weight_kg ? [{ weight_kg: it.weight_kg, reps: parseInt(it.reps, 10) || 0 }] : [];
  return sets.filter((x) => x.weight_kg).reduce((a, x) => (!a || x.weight_kg > a.weight_kg || (x.weight_kg === a.weight_kg && x.reps > a.reps) ? x : a), null);
}
const better = (a, b) => a.weight_kg > b.weight_kg || (a.weight_kg === b.weight_kg && a.reps > b.reps);
// 成就勋章（§196）：小黄鸡贴纸风——粗描边、平涂加阴影块、斜纹和流光、闪光星；IronM 的小黄鸡蹲在勋章上，
// 没拿到的它在打瞌睡；档次看底下的星星（金三颗、银两颗、铜一颗）。程序画，不加载外部资源；勋章里不写他填的字
const STICKER_INK = "#2b2340";
const STICKER_BG = { body: ["#7ee0c3", "#3fb994"], streak: ["#ffb08a", "#ff7a4f"], power: ["#b9a8ff", "#8a72ff"], first: ["#ffe27a", "#ffc93c"], lock: ["#e4e0ea", "#c9c3d3"] };
const STICKER_TIER = { gold: ["#ffd84a", "#f2a91c"], silver: ["#eef0ff", "#b9bfdc"], bronze: ["#ffc79a", "#e08a4f"], best: ["#ffd84a", "#f2a91c"], lock: ["#d9d4e0", "#b3acc0"] };
const STICKER_ICON = (() => {  // 以勋章中心为原点，白底加粗描边
  const k = STICKER_INK, w = 'fill="#fff" stroke="' + k + '" stroke-width="5" stroke-linejoin="round" stroke-linecap="round"';
  return {
    tape: `<circle r="17" ${w}/><circle r="6" fill="${k}"/><path d="M14 8h22v10H10" ${w}/><path d="M20 8v5M27 8v6" stroke="${k}" stroke-width="3"/>`,
    scale: `<path d="M-24 -16h48l-6 40h-36z" ${w}/><circle cy="0" r="9" fill="#ffe7a6" stroke="${k}" stroke-width="3.5"/><path d="M0 0l5-5" stroke="${k}" stroke-width="3" stroke-linecap="round"/>`,
    drop: `<path d="M0 -26C10 -10 20 0 20 12a20 20 0 0 1-40 0c0-12 10-22 20-38z" ${w}/><path d="M-9 10a9 9 0 0 0 9 9" fill="none" stroke="#7ec8ff" stroke-width="4" stroke-linecap="round"/>`,
    target: `<circle r="24" ${w}/><circle r="13" fill="#ff8a8a" stroke="${k}" stroke-width="4.5"/><circle r="4.5" fill="${k}"/>`,
    flame: `<path d="M0 -26c6 12 20 18 20 34a20 20 0 0 1-40 0c0-9 5-14 9-19 1 7 4 10 7 11-3-10 0-18 4-26z" fill="#ffdf6b" stroke="${k}" stroke-width="5" stroke-linejoin="round"/><path d="M0 4c3 5 8 7 8 13a8 8 0 0 1-16 0c0-4 3-7 4-9 1 3 3 4 4 4-1-4 0-6 0-8z" fill="#ff7a4f"/>`,
    clock: `<circle r="24" ${w}/><path d="M0 -12v13l9 6" fill="none" stroke="${k}" stroke-width="5" stroke-linecap="round"/>`,
    calendar: `<rect x="-24" y="-18" width="48" height="42" rx="7" ${w}/><path d="M-24 -6h48" stroke="${k}" stroke-width="5"/><path d="M-12 -24v10M12 -24v10" stroke="${k}" stroke-width="5" stroke-linecap="round"/><path d="M-10 8l7 7 13-13" fill="none" stroke="#3fb994" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>`,
    check: `<circle r="24" ${w}/><path d="M-12 1l8 8 16-17" fill="none" stroke="#3fb994" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>`,
    return: `<path d="M-14 -8h20a14 14 0 0 1 0 28h-16" fill="none" stroke="${k}" stroke-width="6" stroke-linecap="round"/><path d="M-6 -20l-12 12 12 12" fill="none" stroke="${k}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>`,
    barbell: `<rect x="-36" y="-12" width="9" height="24" rx="3" ${w} stroke-width="4.5"/><rect x="-27" y="-19" width="10" height="38" rx="3" ${w} stroke-width="4.5"/><rect x="17" y="-19" width="10" height="38" rx="3" ${w} stroke-width="4.5"/><rect x="27" y="-12" width="9" height="24" rx="3" ${w} stroke-width="4.5"/><rect x="-17" y="-4" width="34" height="8" rx="3" ${w} stroke-width="4.5"/>`,
    body: `<circle cy="-17" r="8" ${w} stroke-width="4"/><path d="M-20 -4h40l-7 5v12l5 17h-9l-9-14-9 14h-9l5-17V1z" ${w} stroke-width="4"/>`,
    run: `<circle cx="9" cy="-19" r="7" ${w} stroke-width="4"/><path d="M-14 -4l12-6 10 7 8 3M-2 -10l-4 17 11 7-4 15M-6 7l-12 9" fill="none" stroke="${k}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>`,
    star: `<path d="M0 -26l8 16 18 3-13 12 3 18-16-9-16 9 3-18-13-12 18-3z" fill="#fff6c2" stroke="${k}" stroke-width="5" stroke-linejoin="round"/>`,
    up: `<path d="M0 -24L22 0H10v22h-20V0h-12z" fill="#fff" stroke="${k}" stroke-width="5" stroke-linejoin="round"/>`,
    photo: `<rect x="-24" y="-14" width="48" height="36" rx="7" ${w}/><circle cy="4" r="9" fill="#bfe3ff" stroke="${k}" stroke-width="4"/><path d="M-10 -14l4-7h12l4 7" ${w} stroke-width="4"/>`,
    egg: `<path d="M0 -24c12 0 20 18 20 30a20 20 0 0 1-40 0c0-12 8-30 20-30z" ${w}/><circle cy="8" r="7" fill="#ffd84a"/>`,
    lock: `<rect x="-17" y="-4" width="34" height="28" rx="6" ${w}/><path d="M-10 -4v-8a10 10 0 0 1 20 0v8" fill="none" stroke="${k}" stroke-width="5"/>`,
  };
})();
function stickerChick(x, y, s, sleepy) {  // IronM 的小黄鸡：圆身子、小呆毛、橙嘴、腮红
  const k = STICKER_INK;
  const eyes = sleepy ? `<path d="M-9 -2q3 3 6 0M3 -2q3 3 6 0" fill="none" stroke="${k}" stroke-width="2.2" stroke-linecap="round"/>`
    : `<circle cx="-6" cy="-3" r="2.6" fill="${k}"/><circle cx="6" cy="-3" r="2.6" fill="${k}"/><circle cx="-5" cy="-4" r=".9" fill="#fff"/><circle cx="7" cy="-4" r=".9" fill="#fff"/>`;
  return `<g transform="translate(${x} ${y}) scale(${s})"><path d="M-2 -20q2 -9 8 -10q-4 4 -2 9" fill="#ffd23f" stroke="${k}" stroke-width="2.4" stroke-linejoin="round"/>
<ellipse rx="17" ry="16" fill="#ffd84a" stroke="${k}" stroke-width="3"/><path d="M-15 6q15 10 30 0q-4 10 -15 10t-15 -10z" fill="#f2b51c"/>${eyes}
<ellipse cx="-11" cy="4" rx="3.2" ry="2" fill="#ff9a8a" opacity=".8"/><ellipse cx="11" cy="4" rx="3.2" ry="2" fill="#ff9a8a" opacity=".8"/>
<path d="M-4 2l4 4 4-4z" fill="#ff8a3d" stroke="${k}" stroke-width="1.8" stroke-linejoin="round"/></g>`;
}
let medalUid = 0;
function medal(b, size = 96) {
  const k = STICKER_INK, on = b.earned, id = `md${medalUid++}`;
  const bg = STICKER_BG[on ? b.group : "lock"] || STICKER_BG.lock, t = STICKER_TIER[on ? (b.tier || "best") : "lock"];
  const blob = "M100 22c34 0 66 22 70 58 4 38-22 76-70 78-48 2-74-36-70-78 4-36 36-58 70-58z";
  const sparkle = (x, y, s) => `<path transform="translate(${x} ${y}) scale(${s})" d="M0 -10Q1.5 -1.5 10 0Q1.5 1.5 0 10Q-1.5 1.5 -10 0Q-1.5 -1.5 0 -10z" fill="#fff" stroke="${k}" stroke-width="2"/>`;
  const n = on ? ({ gold: 3, silver: 2, bronze: 1 }[b.tier] || 0) : 0;
  const star = (cx, cy, r) => Array.from({ length: 10 }, (_, i) => { const rr = i % 2 ? r * 0.45 : r, a = (Math.PI * i) / 5 - Math.PI / 2; return `${(cx + rr * Math.cos(a)).toFixed(1)},${(cy + rr * Math.sin(a)).toFixed(1)}`; }).join(" ");
  const stars = Array.from({ length: n }, (_, i) => `<polygon points="${star(100 + (i - (n - 1) / 2) * 24, 172, 11)}" fill="${t[0]}" stroke="${k}" stroke-width="3" stroke-linejoin="round"/>`).join("");
  const stripes = Array.from({ length: 6 }, (_, i) => `<rect x="${-40 + i * 46}" y="0" width="16" height="220" transform="rotate(30 100 100)"/>`).join("");
  const el = h("span", { class: `medal${on ? "" : " locked"}`, role: "img", "aria-label": `${b.title}${on ? "，已拿到" : "，还没拿到"}` });
  el.innerHTML = `<svg viewBox="0 0 200 200" width="${size}" height="${size}" aria-hidden="true"><defs><clipPath id="${id}c"><path d="${blob}"/></clipPath></defs>
<path d="${blob}" transform="translate(5 7)" fill="${k}" opacity=".9"/>
<path d="${blob}" fill="${bg[0]}" stroke="${k}" stroke-width="5"/>
<g clip-path="url(#${id}c)"><path d="M30 120c40 30 100 30 150 -10v90H20z" fill="${bg[1]}"/><g opacity=".22" fill="#fff">${stripes}</g>
${on ? '<rect class="medal-sweep" x="0" y="0" width="34" height="220" fill="#fff" opacity=".35" transform="rotate(20 100 100)"/>' : ""}</g>
<circle cx="100" cy="92" r="40" fill="${t[0]}" stroke="${k}" stroke-width="5"/><path d="M64 100a36 36 0 0 0 72 0z" fill="${t[1]}" opacity=".85"/>
<circle cx="100" cy="92" r="40" fill="none" stroke="${k}" stroke-width="5"/>
<g transform="translate(100 92)">${STICKER_ICON[on ? b.icon : "lock"] || STICKER_ICON.star}</g>
${on ? sparkle(150, 46, 1) + sparkle(44, 64, 0.7) + sparkle(160, 128, 0.55) : ""}
${on ? `<g class="medal-bob">${stickerChick(150, 36, 1.25, false)}</g>` : ""}
${stars}</svg>`;
  return el;
}
function medalCell(b) {
  return h("button", { class: `medal-cell${b.earned ? "" : " locked"}`, type: "button", onclick: () => medalSheet(b) },
    medal(b), b.new ? h("span", { class: "medal-new" }, "新") : null,
    h("b", { class: "medal-value" }, b.earned ? b.value : (b.progress != null ? `${Math.round(b.progress * 100)}%` : "未拿到")),
    h("span", { class: "medal-title" }, b.title),
    !b.earned && b.progress != null ? h("i", { class: "medal-bar" }, h("b", { style: `width:${Math.round(b.progress * 100)}%` })) : null);
}
function medalSheet(b) {
  openSheet(b.title,
    h("div", { class: "medal-big" }, medal(b, 150),
      h("b", { class: "medal-big-value" }, b.earned ? b.value : "还没拿到"),
      b.day && b.earned ? h("span", { class: "muted" }, `${md(b.day)}拿到${b.detail ? ` · ${b.detail}` : ""}`) : b.detail ? h("span", { class: "muted" }, b.detail) : null),
    b.series?.length > 1 ? h("div", { class: "medal-chart" }, h("span", { class: "label" }, "这一路"), chart({ key: b.id, series: b.series })) : null,
    h("div", { class: "rows medal-facts" },
      b.hint ? h("div", { class: "row-item" }, h("span", { class: "row-sub" }, b.earned ? "下一档" : "怎么拿"), h("span", { class: "row-end" }, b.hint)) : null,
      b.how ? h("div", { class: "row-item" }, h("span", { class: "row-sub" }, "怎么算的"), h("span", { class: "row-end" }, b.how)) : null),
    b.link ? h("a", { class: "btn ghost block", href: b.link, onclick: closeSheet }, "看完整记录", icon("chevron", "xs")) : null);
}
async function achievementsPage(view) {
  const d = await api("/iron/api/achievements");
  const fresh = d.recent.find((x) => x.new);
  view.append(h("div", { class: "page-head" }, h("a", { class: "link", href: "#record" }, icon("back", "sm"), "记录")),
    h("div", { class: "ach-head" }, h("h1", {}, "成就"), h("span", { class: "muted" }, `已拿 ${d.earned} / ${d.total} 枚`)),
    fresh ? h("button", { class: "card ach-fresh", type: "button", onclick: () => medalSheet(fresh) }, medal(fresh, 60),
      h("span", {}, h("b", {}, `新拿到：${fresh.title}`), h("small", {}, `${fresh.value}${fresh.detail ? ` · ${fresh.detail}` : ""} · ${md(fresh.day)}`))) : null,
    ...d.groups.map((g) => section(g.title, null,
      h("div", { class: "medal-wall" }, g.badges.map(medalCell)), g.key === "body" ? h("p", { class: "caption" }, d.direction) : null)),
    h("p", { class: "caption" }, "只记做到的，没拿到的不着急。身体类按一周的平均算，单天的起伏不算。"));
}

// 最近 30 天每个动作最好的一组；比这 30 天里更早的都好的标"破 PR"（只有一次记录的不标）
function prWall(workouts) {
  const by = new Map();
  for (const w of [...workouts].filter((x) => x.done !== false && !x.rest).sort((a, b) => a.day.localeCompare(b.day))) {
    for (const it of w.items || []) {
      const b = bestSet(it);
      if (!b) continue;
      const cur = by.get(it.exercise) || { best: null, day: "", times: 0, broke: false };
      cur.broke = cur.times > 0 && better(b, cur.best);
      if (!cur.best || better(b, cur.best)) { cur.best = b; cur.day = w.day; }
      cur.times += 1;
      by.set(it.exercise, cur);
    }
  }
  return [...by.entries()].map(([name, x]) => ({ name, ...x })).sort((a, b) => Number(b.broke) - Number(a.broke) || b.day.localeCompare(a.day));
}
// ---- 记录页（§272，取代 §175 需求 7 的版式）：这段时间练了多少、一个部位一行、肌肉图按周按天、月历、身体数据、勋章、最近练的、周报 ----
const REC_PARTS = ["腿臀", "背", "胸", "手臂", "肩", "核心"];
const PART_CHAR = { 腿臀: "腿", 背: "背", 胸: "胸", 手臂: "臂", 肩: "肩", 核心: "核", 全身: "全", 有氧: "氧", 拉伸放松: "伸" };
const heatLv = (n, max) => (n ? Math.min(3, Math.floor((n / max) * 3.999)) : -1);
const tonsText = (kg) => (kg >= 1000 ? [(kg / 1000).toFixed(1), "吨"] : [String(Math.round(kg || 0)), "公斤"]);
const addDaysIso = (iso, n) => { const d = new Date(`${iso}T00:00:00`); d.setDate(d.getDate() + n); return isoDay(d); };
const weekdayOf = (iso) => `周${WEEK[(new Date(`${iso}T00:00:00`).getDay() + 6) % 7]}`;
const dayWord = (iso) => { const t = isoDay(new Date()); return iso === t ? "今天" : iso === addDaysIso(t, -1) ? "昨天" : md(iso); };
let recRange = "month", recOpen = null;  // 停在哪一段、点开了哪个部位：翻回来还在

// 一路的小曲线：只有一个点时不画
function miniLine(vals, w = 54, hgt = 18, color = "var(--accent)") {
  if (!vals || vals.length < 2) return null;
  const lo = Math.min(...vals), hi = Math.max(...vals), sx = (w - 6) / (vals.length - 1);
  const y = (v) => 3 + (hgt - 6) * (1 - (v - lo) / (hi - lo || 1));
  const svg = s("svg", { width: w, height: hgt, viewBox: `0 0 ${w} ${hgt}`, "aria-hidden": "true" });
  svg.append(s("polyline", { points: vals.map((v, i) => `${(3 + i * sx).toFixed(1)},${y(v).toFixed(1)}`).join(" "), fill: "none", stroke: color, "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round" }),
    s("circle", { cx: w - 3, cy: y(vals[vals.length - 1]).toFixed(1), r: "3", fill: color }));
  return svg;
}
// 动作线稿的小图；动作库里没有图的放一个哑铃图标
function exThumb(name) {
  const u = exPic(name);
  return u ? h("img", { class: "rec-ex", src: u, alt: "", loading: "lazy" }) : h("span", { class: "rec-ex none" }, icon("dumbbell", "sm"));
}
// 一批动作各练了几组 → 六个部位各几组、每块肌肉几组、每个部位有哪些肌肉、每块肌肉算哪个部位（照动作库，和首页的小人同一套）
function muscleLoad(items, lib) {
  const parts = {}, sets = {}, keys = {}, votes = {};
  for (const it of items) {
    const mine = REC_PARTS.includes(it.part);
    if (mine) parts[it.part] = (parts[it.part] || 0) + it.sets;
    for (const x of hitsOf(lib, it.exercise).main) for (const k of x.flat) {
      sets[k] = (sets[k] || 0) + it.sets;
      if (mine) { (keys[it.part] ||= new Set()).add(k); (votes[k] ||= {})[it.part] = (votes[k][it.part] || 0) + it.sets; }
    }
  }
  const owner = Object.fromEntries(Object.entries(votes).map(([k, v]) => [k, Object.entries(v).sort((a, b) => b[1] - a[1])[0][0]]));
  return { parts, sets, keys, owner };
}
// 前后两面人体图，按练到每块肌肉的组数分四档深浅；hot 里的描出来；给了 onPick 时点上了色的肌肉回调它的键
function heatFigs(sets, { hot = new Set(), onPick = null, cls = "rec-figs", labels = true } = {}) {
  const box = h("div", { class: cls, "aria-hidden": "true" });
  const max = Math.max(1, ...Object.values(sets));
  loadFlat().then((data) => {
    const figs = data.figures[cache.profile?.sex === "female" ? "female" : "male"] || data.figures.male;
    box.replaceChildren(...["front", "back"].map((side) => {
      const f = figs[side], [x, y, w, hgt] = f.viewBox;
      const svg = s("svg", { viewBox: `${x} ${y} ${w} ${hgt}` });
      for (const part of f.parts) {
        const k = `${side}:${part.slug}`, lv = heatLv(sets[k] || 0, max);
        const g = s("g", { class: `${lv >= 0 ? `rf-h${lv}` : part.slug === "hair" ? "rf-hair" : "rf-base"}${hot.has(k) ? " rf-hot" : ""}` });
        for (const d of part.d) g.append(s("path", { d }));
        if (lv >= 0 && onPick) { g.style.cursor = "pointer"; g.addEventListener("click", () => onPick(k)); }
        svg.append(g);
      }
      return labels ? h("div", {}, svg, h("small", {}, side === "front" ? "正面" : "背面")) : svg;
    }));
  }).catch(() => box.remove());
  return box;
}

// 肌肉图弹层（§272 需求 4）：只按周、按天看。上面翻周，中间一排"整周 + 七天"，点一天只看那天
async function muscleSheet(lib) {
  const box = h("div", { class: "rec-ms" }, h("p", { class: "muted" }, "正在加载…"));
  openSheet("练到的肌肉", box);
  let wk = null, day = null, pick = null;
  const load = async (week) => {
    try { wk = await api(`/iron/api/record/muscles${week ? `?week=${week}` : ""}`); day = null; pick = null; draw(); }
    catch (err) { box.replaceChildren(failed(err, () => load(week))); }
  };
  const nav = (ic, label, go) => h("button", { class: "icon-btn", type: "button", "aria-label": label, disabled: !go, onclick: go }, icon(ic, "sm"));
  const draw = () => {
    const days = wk.days, one = day ? days.find((d) => d.day === day) : null;
    const L = muscleLoad((one ? [one] : days).flatMap((d) => d.items), lib);
    if (pick && !L.parts[pick]) pick = null;
    const tog = (p) => () => { pick = pick === p ? null : p; draw(); };
    const name = wk.week === wk.this_week ? "这周" : wk.week === addDaysIso(wk.this_week, -7) ? "上周" : "";
    const span = `${md(wk.week)}–${md(addDaysIso(wk.week, 6))}`;
    const trained = days.filter((d) => d.done);
    const sum = one ? `${weekdayOf(one.day)} ${one.session}${one.minutes ? `，${one.minutes} 分钟` : ""}，${one.sets} 组。`
      : trained.length ? `练了 ${trained.length} 次，一共 ${trained.reduce((a, d) => a + d.sets, 0)} 组。` : "这一周没有训练记录。";
    const parts = REC_PARTS.map((p) => [p, L.parts[p] || 0]).sort((a, b) => b[1] - a[1]).filter(([, n]) => !day || n);
    box.replaceChildren(
      h("div", { class: "rec-wk" }, h("b", { class: "rec-n" }, name || span, name ? h("small", {}, span) : null),
        h("span", {}, nav("back", "上一周", wk.week > wk.first_week ? () => load(addDaysIso(wk.week, -7)) : null),
          nav("chevron", "下一周", wk.week < wk.this_week ? () => load(addDaysIso(wk.week, 7)) : null))),
      h("div", { class: "rec-days", role: "group", "aria-label": "看整周还是某一天" },
        h("button", { type: "button", class: `all${day ? "" : " on"}`, "aria-pressed": String(!day), onclick: () => { day = null; draw(); } }, "整周"),
        days.map((d, i) => h("button", { type: "button", class: `${d.done ? "tr" : ""}${day === d.day ? " on" : ""}`, disabled: !d.done, "aria-pressed": d.done ? String(day === d.day) : null,
          "aria-label": `周${WEEK[i]}${d.done ? `，${d.session}` : d.plan_part ? `，计划练${d.plan_part}` : "，没练"}`,
          onclick: d.done ? () => { day = day === d.day ? null : d.day; draw(); } : null },
          WEEK[i], d.done ? h("small", {}, PART_CHAR[d.part] || "练") : d.plan_part ? h("small", { class: "plan" }, PART_CHAR[d.plan_part] || "") : null))),
      h("p", { class: "rec-ms-sum rec-n" }, sum),
      heatFigs(L.sets, { hot: (pick && L.keys[pick]) || new Set(), onPick: (k) => { if (L.owner[k]) tog(L.owner[k])(); } }),
      h("div", { class: "rec-legend" }, "少", [0, 1, 2, 3].map((k) => h("i", { class: `h${k}` })), "多", h("span", {}, "按练到它的组数")),
      h("div", { class: "rec-chips" }, parts.map(([p, n]) => h("button", { type: "button", class: `rec-chip${pick === p ? " on" : ""}${n ? "" : " zero"}`, disabled: !n, "aria-pressed": n ? String(pick === p) : null, onclick: n ? tog(p) : null },
        h("b", {}, p), h("span", { class: "rec-n" }, n ? `${n} 组` : wk.coming?.[p] ? `${wk.coming[p]}练` : "没练到")))));
  };
  await load("");
}

// 一次训练的详情（§272 需求 9）：照片、四个数、每个动作每一组，破纪录的那组标出来；能删、能晒，点一组能改类型（§519）
// 练完以后改一组的类型（§519）
function setKindSheet(d, item, set) {
  const now = d.items[item].sets[set].kind || "", msg = h("p", { class: "error" });
  openSheet(`${d.items[item].exercise}第 ${set + 1} 组是哪种`, h("div", { class: "kind-pick" }, LIVE_KINDS.map(([k, t]) => h("button", { class: `btn block${now === k ? "" : " ghost"}`, type: "button", onclick: async () => {
    try { await api(`/iron/api/record/workout/${encodeURIComponent(d.id)}/kind`, { method: "PUT", body: JSON.stringify({ item, set, kind: k }) }); render(); workoutSheet(d.id); }
    catch (err) { msg.textContent = err.message; }
  } }, t))), h("p", { class: "caption" }, "热身不算训练量和纪录"), msg);
}
// 改练过的一次（§535）：每组的数、加组删组、删动作，总时长、多累、备注；点"存"才算
function recEditSheet(d) {
  const val = (v) => (v === "" || v == null ? null : Number(v));
  const E = {
    minutes: d.minutes ?? null, rpe: d.rpe ?? null, note: d.note || "",
    items: d.items.map((it, i) => ({ item: i, name: it.exercise, mode: it.mode, km: it.distance_km, min: it.minutes, touched: false, bySet: it.sets.length > 0,
      sets: it.sets.length ? it.sets.map((x, j) => ({ was: j, weight_kg: x.weight_kg, reps: x.reps, seconds: x.seconds, kind: x.kind || "" }))
        : it.mode === "cardio" ? [] : Array.from({ length: it.n || 1 }, () => ({ weight_kg: it.weight_kg ?? null, reps: 0, seconds: null, kind: "" })) })),
  };
  const send = () => ({ rev: d.rev, minutes: E.minutes, rpe: E.rpe, note: E.note.trim(),
    items: E.items.map((x) => ({ item: x.item, ...(x.touched ? { sets: x.sets.map((q) => ({ ...q, reps: q.reps || 0 })) } : {}), ...(x.mode === "cardio" ? { distance_km: x.km, minutes: x.min } : {}) })) });
  const first = JSON.stringify(send());
  const bad = () => {
    const out = (v, top, low = 0) => v != null && !(v >= low && v <= top);
    if (out(E.minutes, 300, 1) && E.minutes !== d.minutes) return "总时长写 1 到 300 分钟";
    if (!E.items.length) return "至少留一组。这次都不要了，用「删掉这次」";
    for (const x of E.items) {
      if (out(x.km, 300, 0.01) && x.km !== d.items[x.item].distance_km) return `${x.name}：距离写 300 公里以内`;
      if (out(x.min, 600, 1) && x.min !== d.items[x.item].minutes) return `${x.name}：时长写 1 到 600 分钟`;
      if (x.touched && x.sets.some((q) => !(q.reps > 0) && !(q.seconds > 0))) return `${x.name}：有一组没填${x.mode === "strength" ? "做了几次" : "多久"}`;
      if (x.touched && x.sets.some((q) => q.weight_kg < 0)) return `${x.name}：重量不能小于 0`;
    }
    return "";
  };
  const list = h("div", { class: "rec-ed-items" }), msg = h("p", { class: "error", role: "alert" });
  const box = (label, value, on, attrs = {}) => {
    const el = scrub(h("input", { type: "number", class: "live-in", inputmode: "decimal", min: "0", value: value ?? "", "aria-label": label, ...attrs }));
    el.addEventListener("input", () => { on(val(el.value)); msg.textContent = ""; });
    return el;
  };
  const row = (x, q, j) => {
    const at = (key, k = 1) => (v) => { q[key] = v == null ? (key === "reps" ? 0 : null) : k === 1 && key !== "seconds" && key !== "reps" ? v : Math.round(v * k); x.touched = true; };
    const n = `${x.name}第 ${j + 1} 组`;
    return h("div", { class: "rec-ed-row" }, h("span", { class: "set-n" }, { warmup: "热", drop: "减", failure: "竭" }[q.kind] || String(j + 1)),
      x.mode === "cardio" ? [box(`${n}分钟`, q.seconds ? Math.round(q.seconds / 60) : null, at("seconds", 60), { max: "600" }), h("span", { class: "unit" }, "分钟")]
        : x.mode === "timed" ? [box(`${n}秒数`, q.seconds, at("seconds"), { max: "3600" }), h("span", { class: "unit" }, "秒")]
          : [box(`${n}重量`, q.weight_kg, at("weight_kg"), { max: "500", step: "0.5", placeholder: "—" }), h("span", { class: "unit" }, "公斤 ×"), box(`${n}次数`, q.reps || null, at("reps"), { max: "100", placeholder: "—" }), h("span", { class: "unit" }, "次")],
      h("button", { class: "icon-btn", type: "button", "aria-label": `删掉${n}`, onclick: () => { x.sets.splice(j, 1); x.touched = true; if (!x.sets.length) E.items.splice(E.items.indexOf(x), 1); draw(); } }, icon("x", "xs")));
  };
  const draw = () => list.replaceChildren(...E.items.map((x) => h("section", { class: "rec-ed-item" },
    h("div", { class: "hd" }, h("b", {}, x.name), h("button", { class: "link danger-link", type: "button", "aria-label": `删掉${x.name}`, onclick: () => { E.items.splice(E.items.indexOf(x), 1); draw(); } }, "删掉")),
    x.mode === "cardio" ? h("div", { class: "rec-ed-row two" }, box(`${x.name}公里`, x.km, (v) => { x.km = v; }, { step: "0.1", placeholder: "没记" }), h("span", { class: "unit" }, "公里"),
      ...(x.bySet ? [] : [box(`${x.name}分钟`, x.min, (v) => { x.min = v == null ? null : Math.round(v); }, { placeholder: "没记" }), h("span", { class: "unit" }, "分钟")])) : null,
    ...x.sets.map((q, j) => row(x, q, j)),
    x.mode === "cardio" && !x.bySet ? null : h("button", { class: "link", type: "button", onclick: () => { const q = x.sets.at(-1) || {}; x.sets.push({ weight_kg: q.weight_kg ?? null, reps: q.reps || 0, seconds: q.seconds ?? null, kind: "" }); x.touched = true; draw(); } }, icon("plus", "xs"), x.mode === "cardio" ? "加一段" : "加一组"))));
  const chips = h("div", { class: "rpe-pick" });
  const drawChips = () => chips.replaceChildren(...Array.from({ length: 10 }, (_, k) => h("button", { type: "button", class: E.rpe === k + 1 ? "on" : "", "aria-pressed": String(E.rpe === k + 1), onclick: () => { E.rpe = E.rpe === k + 1 ? null : k + 1; drawChips(); } }, String(k + 1))));
  const note = h("textarea", { rows: "2", maxlength: String(Math.max(80, E.note.length)), "aria-label": "备注" });
  note.value = E.note;
  note.addEventListener("input", () => { E.note = note.value; });
  const sure = h("div", { class: "btn-row", hidden: true, role: "alert" }, h("span", { class: "muted" }, "改的还没存"),
    h("button", { class: "btn danger small", type: "button", onclick: () => workoutSheet(d.id) }, "丢掉"), h("button", { class: "btn ghost small", type: "button", onclick: () => { sure.hidden = true; } }, "接着改"));
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    msg.textContent = bad();
    if (msg.textContent) return;
    if (JSON.stringify(send()) === first) { workoutSheet(d.id); return; }
    go.disabled = true;
    try { await api(`/iron/api/record/workout/${encodeURIComponent(d.id)}`, { method: "PUT", body: JSON.stringify(send()) }); cache.metrics = null; render(); workoutSheet(d.id); flash("改好了"); }
    catch (err) { msg.textContent = `没存上：${typeof err.message === "string" ? err.message : ""}`; go.disabled = false; }  // 改的还在，能再点
  } }, "存");
  draw(); drawChips();
  openSheet("改记录", h("div", { class: "sheet-stack" }, list,
    h("div", { class: "rec-ed-row two" }, h("span", {}, "总时长"), box("总时长几分钟", E.minutes, (v) => { E.minutes = v == null ? null : Math.round(v); }, { min: "1", max: "300", placeholder: "没记" }), h("span", { class: "unit" }, "分钟")),
    h("div", {}, h("h3", {}, "有多累（1 很轻松 … 10 到极限）"), chips), h("div", {}, h("h3", {}, "备注"), note), msg, go, sure));
  sheetAsk = () => {
    if (JSON.stringify(send()) === first) return false;
    sure.hidden = false; sure.scrollIntoView?.({ block: "nearest" });
    return true;
  };
}
async function workoutSheet(id, imgs = {}) {
  const box = h("div", { class: "rec-wo" }, h("p", { class: "muted" }, "正在加载…"));
  openSheet("这次训练", box);
  let d;
  try { d = await api(`/iron/api/record/workout/${encodeURIComponent(id)}`); } catch (err) { box.replaceChildren(h("p", { class: "error" }, err.message)); return; }
  const pic = h("span", { class: "rec-ph big" });
  if (d.photo) authedImg(`/iron/api/workouts/${d.id}/photo`, pic, "打卡照片");
  else { const im = imgs[d.part] || imgs["全身"]; if (im) pic.append(h("img", { src: im.url, alt: "" })); }
  const [vol, unit] = tonsText(d.volume_kg);
  const nums = [[d.minutes, "分钟"], [d.sets, "组"], [d.volume_kg ? vol : null, unit], [d.rpe, "感受"]].filter(([v]) => v != null && v !== 0);
  const setText = (x) => (x.weight_kg ? `${num(x.weight_kg)}×${x.reps}` : x.seconds ? `${x.seconds} 秒` : `${x.reps} 次`);
  const msg = h("p", { class: "muted", role: "status" });
  const del = h("button", { class: "btn ghost block", type: "button" }, "删掉这次");
  let armed = false;
  del.addEventListener("click", async () => {
    if (!armed) { armed = true; del.textContent = "确定删掉"; msg.textContent = "删了找不回来。再点一次确定。"; return; }  // 再确认一次
    del.disabled = true;
    try { await api(`/iron/api/workouts/${encodeURIComponent(d.id)}`, { method: "DELETE" }); closeSheet(); render(); }
    catch (err) { msg.className = "error"; msg.textContent = err.message; del.disabled = false; }
  });
  box.replaceChildren(
    h("div", { class: "rec-wo-head" }, pic, h("div", {}, h("b", {}, d.session), h("span", { class: "rec-n" }, `${md(d.day)} ${weekdayOf(d.day)}${d.at ? ` · ${d.at} 打卡` : ""}`))),
    nums.length ? h("div", { class: "rec-wo-nums rec-n", style: `grid-template-columns:repeat(${nums.length},1fr)` }, nums.map(([v, u]) => h("div", {}, h("b", {}, String(v)), h("span", {}, u)))) : null,
    h("div", { class: "rec-wo-items" }, d.items.map((it, i) => h("div", { class: "rec-wo-item" }, exThumb(it.exercise),
      h("div", {}, h("div", { class: "hd" }, h("b", {}, it.exercise), it.pr ? h("span", { class: "rec-tag" }, "破纪录") : null),
        it.sets.length ? h("div", { class: "rec-sets rec-n" }, it.sets.map((x, j) => h("button", { type: "button", class: x.pr ? "pr" : "", title: "改成热身、递减或力竭", onclick: () => setKindSheet(d, i, j) },
          `${x.kind ? `${LIVE_KINDS.find(([k]) => k === x.kind)?.[1]} ` : ""}${setText(x)}`))) : h("span", { class: "muted" }, it.line),
        it.sets.map((x, j) => (x.look ? h("p", { class: "caption" }, `第 ${j + 1} 组：${x.look}`) : null)))))),  // 摄像头看完的总结（§558）
    d.source ? h("p", { class: "rec-note" }, `从 ${LOG_APPS[d.source]} 导入`) : null,
    d.note ? h("p", { class: "rec-note" }, `备注：${d.note}`) : null,
    msg,
    h("button", { class: "btn ghost block", type: "button", onclick: () => recEditSheet(d) }, icon("edit", "sm"), "改记录"),
    h("div", { class: "rec-wo-btns" }, del, h("button", { class: "btn block", type: "button", onclick: () => shareSheet(d.id) }, icon("upload", "sm"), "晒一下")));
}

// 吃的（§272 需求 11）：只按周看、自己翻周。七根柱子是每天吃的千卡，虚线是目标热量；点一天，下面列那天的每一顿。只看不改
function recEatCard(first) {
  const box = h("div", { class: "card rec-eat" });
  let wk = first, day = null;
  const load = async (week) => {
    box.setAttribute("aria-busy", "true");
    try { wk = await api(`/iron/api/record/meals?week=${week}`); day = null; draw(); }
    catch (err) { box.replaceChildren(failed(err, () => load(week))); }
    box.removeAttribute("aria-busy");
  };
  const nav = (ic, label, go) => h("button", { class: "icon-btn", type: "button", "aria-label": label, disabled: !go, onclick: go }, icon(ic, "sm"));
  const draw = () => {
    if (!wk) { box.replaceChildren(h("p", { class: "muted" }, "饮食记录没加载出来。")); return; }
    const logged = wk.days.filter((d) => d.logged), T = wk.kcal_target;
    if (!logged.some((d) => d.day === day)) day = logged.length ? logged[logged.length - 1].day : null;  // 默认看这一周最近记的那天
    const hit = logged.filter((d) => d.on_target).length, top = Math.max(T ? T * 1.2 : 0, ...logged.map((d) => d.kcal), 1);
    const name = wk.week === wk.this_week ? "这周" : wk.week === addDaysIso(wk.this_week, -7) ? "上周" : "";
    const span = `${md(wk.week)}–${md(addDaysIso(wk.week, 6))}`;
    const one = wk.days.find((d) => d.day === day);
    const pic = (m) => {
      const el = h("span", { class: "pic" });
      if (m.has_photo) authedImg(`/iron/api/meals/${m.id}/photo`, el, "");
      else if (m.image?.url) el.append(h("img", { src: m.image.url, alt: "", loading: "lazy" }));
      else el.append(icon("food", "sm"));
      return el;
    };
    box.replaceChildren(
      h("div", { class: "rec-wk" }, h("b", { class: "rec-n" }, name || span, name ? h("small", {}, span) : null),
        h("span", {}, nav("back", "上一周", wk.week > wk.first_week ? () => load(addDaysIso(wk.week, -7)) : null),
          nav("chevron", "下一周", wk.week < wk.this_week ? () => load(addDaysIso(wk.week, 7)) : null))),
      h("p", { class: "rec-eat-s rec-n" }, !logged.length ? "这一周没有饮食记录。" : T ? `记了 ${logged.length} 天，${hit} 天在目标热量上下。` : `记了 ${logged.length} 天。`),
      logged.length ? h("div", { class: "rec-eat-bars", role: "group", "aria-label": "每天吃了多少，点一天看那天的每一顿" },
        T ? h("div", { class: "goal", style: `bottom:${(T / top) * 92 + 22}px` }, h("span", { class: "rec-n" }, `目标 ${T}`)) : null,
        wk.days.map((d, i) => h("button", { type: "button", class: `${d.logged ? "has" : "none"}${d.logged && d.day === wk.today ? " now" : d.on_target ? " in" : ""}${day === d.day ? " on" : ""}`,
          disabled: !d.logged, "aria-pressed": d.logged ? String(day === d.day) : null,
          "aria-label": `周${WEEK[i]}${d.logged ? `，${d.kcal} 千卡${d.on_target ? "，在目标上下" : ""}` : "，没记"}`,
          onclick: d.logged ? () => { day = d.day; draw(); } : null },
          h("i", { style: d.logged ? `height:${Math.max(4, (d.kcal / top) * 92)}px` : "" }), d.day === wk.today ? "今天" : WEEK[i]))) : null,
      logged.length && T ? h("div", { class: "rec-eat-key" }, h("span", {}, h("i", { class: "in" }), "在目标上下"), h("span", {}, h("i", {}), "不在目标上下"),
        logged.some((d) => d.day === wk.today) ? h("span", {}, h("i", { class: "now" }), "今天还在记") : null) : null,
      one ? h("div", { class: "rec-eat-day" }, h("b", { class: "rec-n" }, `${dayWord(one.day)} ${weekdayOf(one.day)}`, h("small", {}, `${one.kcal} 千卡 · 蛋白质 ${one.protein_g} 克`)),
        one.meals.map((m) => h("div", { class: "rec-meal" }, pic(m),
          h("div", { class: "mm" }, h("b", {}, m.name), h("span", { class: "rec-n" }, `${m.kind} · 蛋白质 ${m.protein_g} 克`)),
          h("span", { class: "k rec-n" }, String(m.kcal), h("small", {}, "千卡"))))) : null);
  };
  draw();
  return box;
}

async function recordPage(view) {
  const quiet = (p) => p.catch(() => null);
  const [rec0, cal, rep, ach, lib, photos, goal, weekNow, eat, , water] = await Promise.all([
    quiet(api(`/iron/api/record?range=${recRange}`)), quiet(api("/iron/api/calendar")), quiet(api("/iron/api/report/week")), quiet(api("/iron/api/achievements")),
    quiet(exercises()), quiet(api("/iron/api/train-images")), quiet(api("/iron/api/goal")), quiet(api("/iron/api/record/muscles")), quiet(api("/iron/api/record/meals?week=")), quiet(profile()), quiet(api("/iron/api/water"))]);
  if (!rec0 && !cal) { view.append(notLoaded("记录", "训练记录")); return; }
  const imgs = photos?.images || {};
  const month = new Date().getMonth() + 1;
  const RANGES = [["week", "这周"], ["month", `${month} 月`], ["all", "全部"]];
  const hero = h("section", { class: "card rec-hero" }), seg = h("div", { class: "rec-seg", role: "tablist", "aria-label": "看哪一段时间" });
  let rec = rec0;
  const pick = async (k) => {
    if (k === recRange && rec) return;
    recRange = k; drawSeg(); hero.setAttribute("aria-busy", "true");
    try { rec = await api(`/iron/api/record?range=${k}`); if (recOpen && !rec.parts.find((p) => p.part === recOpen)?.sets) recOpen = null; drawHero(); }
    catch (err) { hero.replaceChildren(failed(err, () => { rec = null; pick(k); })); }
    hero.removeAttribute("aria-busy");
  };
  const drawSeg = () => seg.replaceChildren(...RANGES.map(([k, t]) => h("button", { type: "button", role: "tab", class: k === recRange ? "on" : "", "aria-selected": String(k === recRange), onclick: () => pick(k) }, t)));
  const drawHero = () => {
    if (!rec) { hero.replaceChildren(h("p", { class: "muted" }, "训练记录没加载出来。")); return; }
    const label = RANGES.find(([k]) => k === recRange)[1], max = Math.max(1, ...rec.parts.map((p) => p.sets));
    const [vol, unit] = tonsText(rec.volume_kg), long = rec.minutes >= 100;
    const cells = [["做了", String(rec.sets), "组"], ["一共", long ? (rec.minutes / 60).toFixed(1) : String(rec.minutes), long ? "小时" : "分钟"], ["总重量", vol, unit]];
    const row = (p) => {
      const on = recOpen === p.part && p.sets > 0, t = p.top, im = imgs[p.part];
      return [h("button", { type: "button", class: `rec-part${on ? " on" : ""}${p.sets ? "" : p.coming ? " later" : " zero"}`, disabled: !p.sets, "aria-expanded": p.sets ? String(on) : null,
        onclick: p.sets ? () => { recOpen = on ? null : p.part; drawHero(); } : null },
        (p.sets || p.coming) && im ? h("img", { class: "rec-ph", src: im.url, alt: "", loading: "lazy" }) : h("span", { class: "rec-ph none" }),
        h("span", { class: "rec-pm" }, h("span", { class: "l1" }, h("b", {}, p.part), h("span", { class: "trk" }, p.sets ? h("i", { class: `h${heatLv(p.sets, max)}`, style: `width:${Math.max(6, (p.sets / max) * 100)}%` }) : null)),
          t && p.sets && !on ? h("small", { class: "rec-n" }, h("span", {}, `${t.exercise} ${t.gain > 0 ? `${t.from_kg} → ${t.to_kg}` : t.to_kg} 公斤`), t.gain > 0 ? h("em", {}, `+${t.gain}`) : null) : null),
        h("span", { class: "n rec-n" }, p.sets ? [String(p.sets), h("small", {}, "组")] : p.coming ? `${p.coming}练` : "没练到"),
        p.sets ? icon("chevron", "xs") : h("span")),
      on ? h("div", { class: "rec-moves" }, p.moves.length ? p.moves.map((m) => h("div", { class: "rec-mv" }, exThumb(m.exercise),
        h("div", { class: "mm" }, h("b", {}, m.exercise), h("span", { class: "rec-n" }, `${m.from_kg} → ${m.to_kg} 公斤 × ${m.reps}`)),
        h("div", { class: "rt rec-n" }, h("b", { class: m.gain > 0 ? "" : "flat" }, m.gain > 0 ? `+${m.gain}` : m.gain < 0 ? `−${-m.gain}` : "没变"), miniLine(m.series))))
        : h("p", { class: "muted" }, "这个部位的动作没有记重量。")) : null];
    };
    const nowLoad = muscleLoad((weekNow?.days || []).flatMap((d) => d.items), lib);
    hero.replaceChildren(
      h("h2", { class: "rec-n" }, `${recRange === "all" ? "一共" : label}练了 ${rec.count} 次`), rec.sub ? h("p", { class: "sub" }, rec.sub) : null,
      rec.count ? h("div", { class: "rec-nums rec-n" }, cells.map(([k, v, u]) => h("div", {}, h("span", {}, k), h("b", {}, v, h("small", {}, u))))) : null,
      rec.count || rec.parts.some((p) => p.coming) ? h("div", { class: "rec-parts" }, rec.parts.flatMap(row)) : null,  // 这段时间没练、也没有还没到的计划：只留那一句
      rec.first_day ? h("button", { class: "rec-figrow", type: "button", onclick: () => muscleSheet(lib) },
        heatFigs(nowLoad.sets, { cls: "rec-mini", labels: false }),
        h("span", { class: "tx" }, h("b", {}, "肌肉图"), h("small", {}, "按周、按天看练到哪了")), icon("chevron", "xs")) : null);
  };
  drawSeg(); drawHero();
  view.append(h("div", { class: "rec-top" }, seg), hero,
    h("button", { class: "btn ghost block rec-add", type: "button", onclick: quickAdd }, icon("plus", "sm"), "记一下"));  // 不悬浮，跟着页面走（12-22 用户：全部都改）
  // 哪些天练了：月历照旧能翻月，练的那天写练得最多的部位，点了看那次（需求 5）
  if (cal) view.append(section("哪些天练了", h("span", { class: "rec-hint" }, "点一天看那次"), calendarCard(cal, { streak: rec0?.streak_weeks || 0, onDay: (id) => workoutSheet(id, imgs) })));
  view.append(section("吃的", more("饮食", "#home/eat"), recEatCard(eat)));  // 需求 11：练、吃、身体变化
  if (water) view.append(section("喝水", null, waterRow(water, false)));  // §448
  view.append(section("身体数据", more("全部", "#body"), await recBodyCard(goal)));
  // 勋章（§196）：最近拿到的 4 枚，点进整页勋章墙
  if (ach) view.append(section("勋章", h("a", { href: "#record/achievements" }, `全部 ${ach.earned}/${ach.total}`, icon("chevron", "xs")), ach.recent.length
    ? h("div", { class: "card" }, h("div", { class: "medal-wall ach-strip" }, ach.recent.slice(0, 4).map(medalCell)))
    : h("a", { class: "card ach-empty", href: "#record/achievements" }, h("p", { class: "muted" }, "练完第一次就拿到第一枚勋章。点这里看都有哪些。"))));
  // 最近练的（需求 8，取代 §139 的时间线入口）：最近三次，点开看每一组
  const recent = rec0?.recent || [];
  view.append(section("最近练的", more("全部", "#record/timeline"), h("div", { class: "card rec-recent" }, recent.length ? recent.map((x) => {
    const pic = h("span", { class: "rec-ph mid" }), [v, u] = tonsText(x.volume_kg);
    if (x.photo) authedImg(`/iron/api/workouts/${x.id}/photo`, pic, "打卡照片");
    else { const im = imgs[x.part] || imgs["全身"]; if (im) pic.append(h("img", { src: im.url, alt: "", loading: "lazy" })); }
    const facts = [x.minutes ? `${x.minutes} 分钟` : "", x.sets ? `${x.sets} 组` : "", x.volume_kg ? `${v} ${u}` : ""].filter(Boolean).join(" · ");
    return h("button", { class: "rec-row", type: "button", onclick: () => workoutSheet(x.id, imgs) }, pic,
      h("span", { class: "mm" }, h("span", { class: "l1" }, h("b", {}, x.session), h("em", {}, dayWord(x.day), h("i", {}, ` ${weekdayOf(x.day)}`)), x.records ? h("span", { class: "rec-tag" }, `破 ${x.records} 个纪录`) : null),
        facts ? h("span", { class: "rec-n" }, facts) : null),
      icon("chevron", "xs"));
  }) : h("p", { class: "muted" }, "还没有训练记录"))));
  if (rep) view.append(section("上周周报", null, weekReport(rep, imgs)));  // 周报放最下面（§147）
}

// 记录页的身体数据（§272 需求 6）：体重一个大数；设了目标时带从开始到目标的进度条和预计哪天到（数取目标进度，§93、§182）；下面体脂、腰围、BMI
async function recBodyCard(state) {
  const m = byKey(await metrics().catch(() => ({ metrics: [] })));
  const w = m.weight, trend = m.weight_trend, p = state?.progress || null;
  const cur = p?.current ?? w?.value;
  const head = h("div", { class: "rec-goal-h" }, h("div", {}, h("span", {}, "体重"), cur != null ? h("b", { class: "rec-n" }, Number(cur).toFixed(1), h("small", {}, "公斤")) : h("b", { class: "none" }, "还没记录")));
  const out = [w && cur != null ? pressable(head, () => metricSheet(w)) : head];
  if (p && p.start != null && p.changed) {
    const toward = (p.target - p.start) * p.changed > 0;
    head.append(h("span", { class: `d rec-n${toward ? "" : " off"}` }, `比开始${p.changed < 0 ? "少" : "多"} ${num(Math.abs(p.changed))}`));
  }
  if (p && p.start != null && p.percent != null) out.push(
    h("div", { class: "rec-goal-bar", role: "img", "aria-label": `从开始到目标走了 ${p.percent}%` }, h("i", { style: `width:${p.percent}%` }), h("b", { style: `left:${p.percent}%` })),
    h("div", { class: "rec-goal-x rec-n" }, h("span", {}, `开始 ${Number(p.start).toFixed(1)}`), h("span", {}, `目标 ${Number(p.target).toFixed(1)}`)));
  const weekly = p?.weekly ?? trend?.value;
  if (weekly != null && cur != null) {
    const speed = Math.abs(weekly) < 0.05 ? "这几周体重基本没变" : `每周${weekly < 0 ? "掉" : "涨"} ${Math.abs(weekly).toFixed(1)} 公斤`;
    const y = p?.predicted ? Number(p.predicted.slice(0, 4)) : 0, thisYear = new Date().getFullYear();
    const eta = p?.predicted && !p.reached ? `，照这个速度${y === thisYear ? "" : y === thisYear + 1 ? "明年 " : ` ${y} 年 `}${md(p.predicted)}到` : "";
    out.push(h("p", { class: "rec-goal-s rec-n" }, `${speed}${eta}。`));
  }
  const small = (x, name, unit) => {
    const series = [...(x?.series || [])].sort((a, b) => (a[0] < b[0] ? -1 : 1));  // 从早到晚
    if (!x || x.value == null) return h("div", { class: "t" }, h("small", {}, name), h("b", { class: "none" }, "还没记录"));
    const d = series.length > 1 ? Math.round((series[series.length - 1][1] - series[0][1]) * 10) / 10 : 0;
    return pressable(h("div", { class: "t", "aria-label": `${name}，点开看怎么算的` }, h("small", {}, name, d ? h("span", { class: "rec-n" }, `${d < 0 ? "−" : "+"}${num(Math.abs(d))}`) : null),
      h("b", { class: "rec-n" }, valueText(x), h("span", {}, unit)), h("div", { class: "v" }, miniLine(series.map((q) => q[1]), 84, 24, "var(--good)"))), () => metricSheet(x));
  };
  const bmi = m.bmi && m.bmi.value != null
    ? pressable(h("div", { class: "t", "aria-label": "BMI，点开看怎么算的" }, h("small", {}, "BMI"), h("b", { class: "rec-n" }, valueText(m.bmi)), h("div", { class: "v" }, h("span", {}, m.bmi.brief || ""))), () => metricSheet(m.bmi))
    : h("div", { class: "t" }, h("small", {}, "BMI"), h("b", { class: "none" }, "要先填身高体重"));
  out.push(h("div", { class: "rec-body" }, small(m.body_fat, "体脂", "%"), small(m.waist, "腰围", "厘米"), bmi));
  return h("div", { class: "card rec-bodycard" }, out);
}

// 训练时间线（§139）：从新到旧一条竖线串起每一次训练；每次配一张图——打卡照片，没有就用这次练得最多的部位的训练照片
async function timelinePage(view) {
  const [tr, lib, photos] = await Promise.all([api("/iron/api/training"), exercises().catch(() => null), api("/iron/api/train-images").catch(() => null)]);
  const imgs = photos?.images || {};
  const mainPart = (x) => {
    const n = {};
    for (const it of x.items || []) { const p = partOf(lib, it.exercise); if (p) n[p] = (n[p] || 0) + Math.max(1, setsOf(it)); }
    return Object.entries(n).sort((a, b) => b[1] - a[1])[0]?.[0] || "";
  };
  const pic = (x) => {
    if (x.photo) { const box = h("div", { class: "tl-pic" }); authedImg(`/iron/api/workouts/${x.id}/photo`, box, "打卡照片"); return box; }
    const im = imgs[mainPart(x)];
    if (im && !credits.includes(im)) credits.push(im);
    return im ? h("div", { class: "tl-pic" }, h("img", { src: im.url, alt: "", loading: "lazy" })) : null;
  };
  const credits = [];
  const rows = (tr.workouts || []).filter((x) => x.done !== false || x.rest);
  view.append(h("a", { class: "link tl-back", href: "#record" }, icon("back", "xs"), "记录"),
    h("div", { class: "tl-head" }, h("span", { class: "plank-label" }, "训练时间线"), h("span", { class: "muted" }, "最近 30 天")));
  if (!rows.length) { view.append(h("div", { class: "card" }, h("p", { class: "muted" }, "还没有训练记录。练完打个卡，这里就会一条条排出来。"))); return; }
  view.append(h("ol", { class: "timeline" }, rows.map((x) => {
    if (x.rest) return h("li", { class: "tl-item rest" }, h("span", { class: "tl-date" }, md(x.day)), h("div", { class: "tl-rest" }, `没练（${REST_WORDS[x.rest]}）`));
    const sets = (x.items || []).reduce((a, it) => a + setsOf(it), 0);
    const facts = [x.minutes ? `${x.minutes} 分钟` : "", sets ? `${sets} 组` : "", x.rpe ? `感受 ${x.rpe} 分` : "", stateText(x)].filter(Boolean).join("，");
    return h("li", { class: "tl-item" }, h("span", { class: "tl-date" }, md(x.day), x.at ? h("small", { class: "tl-at num" }, x.at) : null),  // 几点打的卡（§247）
      h("article", { class: "card tl-card" }, pic(x),
        h("b", { class: "tl-title" }, x.session || "训练"),
        facts ? h("p", { class: "today-sub" }, facts) : null,
        (x.items || []).length ? h("p", { class: "tl-moves" }, x.items.map((it) => it.exercise).join("、")) : null,
        x.note ? h("p", { class: "muted" }, x.note) : null,
        h("button", { class: "link tl-share", type: "button", onclick: () => shareSheet(x.id) }, "晒一下")));
  })), photoCredits(credits));
}

// 月历（§137，§272 需求 5）：能翻月；练的那天写练得最多的部位，点了看那次；下面一句这个月练了几天、连着几周
function calendarCard(first, opts = {}) {
  let cal = first;
  const box = h("section", { class: "card cal-card rec-cal" });
  const load = async (month) => {
    try { cal = await api(`/iron/api/calendar?month=${month}`); draw(); }
    catch (err) { box.replaceChildren(failed(err, () => load(month))); }
  };
  const shift = (n) => {
    const [y, m] = cal.month.split("-").map(Number);
    load(isoDay(new Date(y, m - 1 + n, 1)).slice(0, 7));
  };
  const draw = () => {
    const now = cal.month === cal.today.slice(0, 7), m = Number(cal.month.slice(5));
    box.replaceChildren(monthGrid(cal, now, shift, opts),
      h("p", { class: "today-sub" }, `${now ? "这个月" : `${m} 月`}练了 ${cal.done_days.length} 天${now && opts.streak >= 2 ? `，已经连着 ${opts.streak} 周每周都练了` : ""}。`));
  };
  draw();
  return box;
}

// ---- 身体（§104 需求 2，§146 只留三项）----
async function body(view) {
  await dataPart(view);
}

// 进度环（spec [2026-10-23] §19）：本周按次数，本月按天数（§64）
function ring(done, planned, label = "本周", unit = "次") {
  const p = planned ? Math.min(1, done / planned) : 0;
  const el = h("div", { class: `ring${planned && done >= planned ? " full" : ""}`, style: `--p:${matchMedia("(prefers-reduced-motion: reduce)").matches ? p : 0}`, role: "img", "aria-label": planned ? `${label}完成 ${done} / ${planned} ${unit}` : `${label}还没有计划` },
    h("div", { class: "ring-in" }, h("b", {}, String(done)), h("span", {}, planned ? `/ ${planned}` : unit), h("small", {}, label)));
  setTimeout(() => { if (el.style.getPropertyValue("--p") === "0") el.style.setProperty("--p", String(p)); }, 60);  // 打开时从 0 涨上来（§93）
  return el;
}

// 练完那一句（§188）：先说和上次比的进步，再说这周第几练；不催、不喊口号
function doneLine(progress, n, won) {
  const p = progress && progress !== "练完了，好好恢复。" ? progress : "";
  const wk = n ? `这周第 ${n} 练${won ? "，这周的都练到了" : ""}。` : "";
  return [p, wk].filter(Boolean).join("") || "练完了，好好恢复。";
}

// 打卡成功的庆祝画面：写明本周第几练；点一下或 2.4 秒后自动消失
async function celebrate() {
  const b = await api("/iron/api/brief").catch(() => null);
  const w = b?.week, n = w?.done || 0;
  const won = w?.planned && n >= w.planned;
  const el = h("div", { class: "cheer", role: "status" },
    h("div", { class: "cheer-burst" }, icon("check")),
    h("b", { class: "cheer-title" }, "练完了"),
    h("p", {}, doneLine(b?.today?.training?.progress, n, won)));
  const close = () => el.remove();
  el.addEventListener("click", close);
  document.body.append(el);
  if (won) confetti();
  setTimeout(close, 2400);
}

// ---- 打卡分享卡和周报（§147）：在浏览器里画成一张图（§175 白底圆角卡片风），存成图片或交给系统分享；不上传 ----
const CARD = { w: 1080, h: 1350, bg: "#f6f4fa", paper: "#ffffff", soft: "#f6f5fa", line: "#ebebf2",
  ink: "#1d1d26", muted: "#757588", coral: "#f2603f", coralSoft: "#fdece7", green: "#1e8a47", red: "#d6452a" };
const SYS = '-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif';
const kgText = (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)} 吨` : `${Math.round(v)} 公斤`);
// 一行写不下就按字换行（中文没有空格），最多 max 行
function wrapText(g, text, width, max = 2) {
  const out = [];
  let line = "";
  for (const ch of String(text)) {
    if (g.measureText(line + ch).width > width && line) { out.push(line); line = ""; if (out.length === max) break; }
    line += ch;
  }
  if (out.length < max && line) out.push(line);
  return out;
}
const rrect = (g, x, y, w, h, r) => { g.beginPath(); g.roundRect ? g.roundRect(x, y, w, h, r) : g.rect(x, y, w, h); };
// c：{ title, date, head, sub, stats: [[名, 数, 单位]], lines: [..], foot }；photo：ImageBitmap（可没有）
async function drawCard(c, photo = null) {
  const cv = document.createElement("canvas");
  // 高度随内容：没照片、行少时收成方图，最高 4:5
  const H0 = Math.min(CARD.h, Math.max(CARD.w, 640 + (photo ? 468 : 0) + (c.sub ? 44 : 0) + c.lines.length * 72));
  cv.width = CARD.w; cv.height = H0;
  const g = cv.getContext("2d");
  g.fillStyle = CARD.bg; g.fillRect(0, 0, CARD.w, H0);
  const X = 60, Y = 60, W = CARD.w - 120, H = H0 - 120;  // 白色大圆角卡片
  g.save(); g.shadowColor = "rgb(40 30 60 / 8%)"; g.shadowBlur = 40; g.shadowOffsetY = 12;
  g.fillStyle = CARD.paper; rrect(g, X, Y, W, H, 56); g.fill(); g.restore();
  const L = X + 72, R = X + W - 72, inner = R - L;
  let y = Y + 72;
  // 标题：珊瑚红胶囊
  g.font = `bold 44px ${SYS}`; g.textBaseline = "middle";
  const tw = g.measureText(c.title).width + 64;
  g.fillStyle = CARD.coralSoft; rrect(g, L, y, tw, 84, 42); g.fill();
  g.fillStyle = CARD.red; g.fillText(c.title, L + 32, y + 44);
  g.font = `32px ${SYS}`; g.fillStyle = CARD.muted; g.textAlign = "right"; g.fillText(c.date, R, y + 44); g.textAlign = "left";
  y += 132;
  if (photo) {  // 打卡照片：裁成横图、圆角，放在标题下面
    const ph = 420, s = Math.max(inner / photo.width, ph / photo.height);
    const sw = inner / s, sh = ph / s;
    g.save(); rrect(g, L, y, inner, ph, 36); g.clip();
    g.drawImage(photo, (photo.width - sw) / 2, (photo.height - sh) / 2, sw, sh, L, y, inner, ph); g.restore();
    y += ph + 48;
  }
  g.fillStyle = CARD.ink; g.font = `bold 56px ${SYS}`;
  for (const t of wrapText(g, c.head, inner, 1)) { g.fillText(t, L, y + 28); y += 72; }
  if (c.sub) { g.font = `32px ${SYS}`; g.fillStyle = CARD.muted; for (const t of wrapText(g, c.sub, inner, 2)) { g.fillText(t, L, y + 16); y += 44; } }
  y += 28;
  // 三个大数：放在浅底圆角块里
  const gap = 20, cw = (inner - gap * (c.stats.length - 1)) / c.stats.length;
  c.stats.forEach(([name, v, unit], i) => {
    const x = L + i * (cw + gap);
    g.fillStyle = CARD.soft; rrect(g, x, y - 8, cw, 150, 28); g.fill();
    g.font = `28px ${SYS}`; g.fillStyle = CARD.muted; g.fillText(name, x + 24, y + 28);
    g.font = `bold 64px ${SYS}`; g.fillStyle = i === 0 ? CARD.coral : CARD.ink; g.fillText(String(v), x + 24, y + 92);
    const vw = g.measureText(String(v)).width;
    g.font = `28px ${SYS}`; g.fillStyle = CARD.muted; g.fillText(unit, x + 32 + vw, y + 100);
  });
  y += 180;
  g.fillStyle = CARD.line; g.fillRect(L, y, inner, 3); y += 44;
  // 下面几行：破纪录、连续打卡、下周重点……
  g.font = `36px ${SYS}`;
  for (const [mark, text, tone] of c.lines) {
    if (y > Y + H - 200) break;
    g.fillStyle = tone === "red" ? CARD.red : CARD.green; g.fillText(mark, L, y + 20);
    g.fillStyle = CARD.ink;
    for (const t of wrapText(g, text, inner - 64, 2)) { g.fillText(t, L + 64, y + 20); y += 52; }
    y += 12;
  }
  g.font = `bold 40px ${SYS}`; g.fillStyle = CARD.coral; g.fillText("IronM", L, Y + H - 84);
  g.font = `28px ${SYS}`; g.fillStyle = CARD.muted; g.textAlign = "right"; g.fillText(c.foot || "练完打卡，一起变强", R, Y + H - 84); g.textAlign = "left";
  return cv;
}
// 预览加"存成图片"，手机上支持系统分享的再加"分享"
function cardActions(cv, name) {
  const box = h("div", { class: "share-box" });
  const msg = h("p", { class: "muted", role: "status" });
  const img = h("img", { class: "share-img", alt: "分享卡预览" });
  cv.toBlob((blob) => {
    if (!blob) { msg.textContent = "图片没画出来，稍后再试。"; return; }
    const url = URL.createObjectURL(blob);
    img.src = url;
    const file = new File([blob], name, { type: "image/png" });
    const canShare = navigator.canShare?.({ files: [file] });
    box.append(h("div", { class: "btn-row" },
      h("a", { class: "btn", href: url, download: name }, icon("download", "sm"), "存成图片"),
      canShare ? h("button", { class: "btn ghost", type: "button", onclick: async () => {
        try { await navigator.share({ files: [file], title: "IronM" }); } catch { /* 取消了 */ }
      } }, "分享") : null), msg);
  }, "image/png");
  box.append(img);
  return box;
}
async function photoBitmap(id) {
  try {
    const res = await fetch(`/iron/api/workouts/${id}/photo`, { headers: { Authorization: `Bearer ${store.get()}` } });
    return res.ok ? await createImageBitmap(await res.blob()) : null;
  } catch { return null; }
}
function workoutCard(d) {
  const lines = [
    ...d.records.slice(0, 3).map((r) => ["★", `破纪录：${r.exercise} ${r.weight_kg} 公斤 × ${r.reps}`, "red"]),
    d.streak_days > 1 ? ["▲", `连续打卡 ${d.streak_days} 天`] : null,
    d.moves.length ? ["■", d.moves.join("、")] : null,
  ].filter(Boolean);
  return { title: "委托完成", date: md(d.day), head: d.session, sub: d.rpe ? `感受 ${d.rpe} 分` : "",
    stats: [["时长", d.minutes || "—", d.minutes ? "分钟" : ""], ["组数", d.sets || "—", d.sets ? "组" : ""],
      ["总重量", d.volume_kg >= 1000 ? (d.volume_kg / 1000).toFixed(1) : Math.round(d.volume_kg) || "—", d.volume_kg ? (d.volume_kg >= 1000 ? "吨" : "公斤") : ""]],
    lines };
}
async function shareSheet(id) {
  const box = h("div", { class: "sheet-stack" }, h("p", { class: "muted" }, "正在画分享卡…"));
  openSheet("晒一下", box);
  let d;
  try { d = await api(`/iron/api/share/workout/${encodeURIComponent(id)}`); } catch (err) { box.replaceChildren(h("p", { class: "error" }, err.message)); return; }
  const name = `ironm-${d.day}.png`;
  const slot = h("div");
  let withPhoto = Boolean(d.photo);
  const draw = async () => {
    const cv = await drawCard(workoutCard(d), withPhoto ? await photoBitmap(d.id) : null);
    slot.replaceChildren(cardActions(cv, name));
  };
  const toggle = d.photo ? h("label", { class: "check-row" }, h("input", { type: "checkbox", checked: true, onchange: (e) => { withPhoto = e.target.checked; draw(); } }), "带上打卡照片") : null;
  box.replaceChildren(toggle || "", slot, h("p", { class: "caption" }, "卡上只有训练的数，不放体重、体脂。"));
  await draw();
}
function weekImage(r) {
  const lines = [
    ...r.records.slice(0, 2).map((x) => ["★", `破纪录：${x.exercise} ${x.weight_kg} 公斤 × ${x.reps}`, "red"]),
    r.weight ? ["▲", `体重 ${r.weight.from} → ${r.weight.to} 公斤（${r.weight.change > 0 ? "+" : ""}${r.weight.change}）`] : null,
    r.diet ? ["■", `饮食 ${r.diet.on_target} / ${r.diet.logged} 天在目标热量上下`] : null,
    ["→", `下周重点：${r.focus}`],
  ].filter(Boolean);
  return { title: "上周周报", date: `${md(r.from)}–${md(r.to)}`, head: `练了 ${r.done} 次${r.planned ? `，计划 ${r.planned} 次` : ""}`,
    sub: r.rpe != null ? `平均感受 ${r.rpe} 分` : "",
    stats: [["时长", r.minutes || "—", r.minutes ? "分钟" : ""], ["组数", r.sets || "—", r.sets ? "组" : ""],
      ["总重量", r.volume_kg >= 1000 ? (r.volume_kg / 1000).toFixed(1) : Math.round(r.volume_kg) || "—", r.volume_kg ? (r.volume_kg >= 1000 ? "吨" : "公斤") : ""]],
    lines, foot: "每周一出上周的周报" };
}
async function reportSheet(r) {
  const box = h("div", { class: "sheet-stack" }, h("p", { class: "muted" }, "正在画周报…"));
  openSheet("上周周报", box);
  box.replaceChildren(cardActions(await drawCard(weekImage(r)), `ironm-week-${r.from}.png`));
}
// 战绩页最上面的周报（§147 需求 2）
// 上周周报（§147 的数，§272 需求 10 的样子）：上半截页头那个深色——结论、七天一排、三个数；下半截破纪录、体重、饮食、下周重点
function weekReport(r, imgs = {}) {
  const head = !r.done ? "上周没有训练记录" : r.planned && r.done >= r.planned ? `计划的 ${r.planned} 次都练了` : `练了 ${r.done} 次${r.planned ? `，计划 ${r.planned} 次` : ""}`;
  const [vol, unit] = tonsText(r.volume_kg);
  const days = WEEK.map((x, i) => {
    const iso = addDaysIso(r.from, i), d = r.days?.[iso];
    if (!d) return h("div", {}, h("i"), x);
    const pic = h("span", { class: "pic" });
    if (d.photo) authedImg(`/iron/api/workouts/${d.id}/photo`, pic, "");
    else { const im = imgs[d.part] || imgs["全身"]; if (im) pic.append(h("img", { src: im.url, alt: "", loading: "lazy" })); }
    return h("div", { class: "on" }, pic, x);
  });
  const ws = [...(cache.metrics ? byKey(cache.metrics).weight?.series || [] : [])].sort((a, b) => (a[0] < b[0] ? -1 : 1)).filter((q) => q[0] >= r.from && q[0] <= r.to).map((q) => q[1]);
  const change = r.weight ? Math.round((r.weight.to - r.weight.from) * 10) / 10 : 0;
  const tiles = [
    r.weight ? h("div", { class: "t" }, h("small", {}, "体重", change ? h("em", { class: "rec-n" }, `${change < 0 ? "−" : "+"}${num(Math.abs(change))}`) : null),
      h("b", { class: "rec-n" }, Number(r.weight.to).toFixed(1), h("span", {}, "公斤")), h("div", { class: "v" }, miniLine(ws, 130, 24, "var(--good)"))) : null,
    r.diet ? h("div", { class: "t" }, h("small", {}, "热量在目标上下"), h("b", { class: "rec-n" }, `${r.diet.on_target}/${r.diet.logged}`, h("span", {}, "天")),
      h("div", { class: "v" }, h("span", { class: "rec-segs", "aria-hidden": "true" }, WEEK.map((_, i) => h("i", { class: i < r.diet.on_target ? "on" : i < r.diet.logged ? "" : "no" }))))) : null,
  ].filter(Boolean);
  return h("section", { class: "card week-report rec-rep" },
    h("div", { class: "rec-rep-top" },
      h("small", { class: "rec-n" }, `${md(r.from)}–${md(r.to)}`), h("h3", {}, head),
      h("div", { class: "rec-rep-days", "aria-label": r.done ? `练了 ${Object.keys(r.days || {}).length} 天` : "没有练" }, days),
      r.done ? h("div", { class: "rec-rep-n rec-n" }, [["一共", r.minutes, "分钟"], ["做了", r.sets, "组"], ["总重量", vol, unit]].map(([k, v, u]) => h("div", {}, h("span", {}, k), h("b", {}, String(v), h("small", {}, u))))) : null),
    h("div", { class: "rec-rep-b" },
      r.records.length ? h("p", { class: "rec-rep-k" }, `破了 ${r.records.length} 个纪录`) : null,
      r.records.length ? h("div", { class: "rec-rep-pr" }, r.records.slice(0, 3).map((x) => h("div", {}, exThumb(x.exercise), h("b", { class: "rec-n" }, `${num(x.weight_kg)}×${x.reps}`), h("span", {}, x.exercise)))) : null,
      tiles.length ? h("div", { class: `rec-rep-2${tiles.length === 1 ? " one" : ""}` }, tiles) : null,
      h("div", { class: "rec-rep-s" }, mech(28), h("span", {}, h("b", {}, "下周重点："), r.focus)),
      h("button", { class: "btn ghost block", type: "button", onclick: () => reportSheet(r) }, icon("download", "sm"), "存成图片")));
}
// 对话页：IronM 每周第一次发的周报消息（§147 需求 3），点掉这周不再出
let weekMsg = null;
async function loadWeekMsg() {
  try { const r = await api("/iron/api/report/week"); weekMsg = r.seen ? null : r; } catch { weekMsg = null; }
}
function weekMsgView(r) {
  const close = async () => { weekMsg = null; el.remove(); try { await api("/iron/api/report/week/seen", { method: "POST" }); } catch { /* 下次再点 */ } };
  const said = [r.done ? `上周练了 ${r.done} 次${r.planned ? `（计划 ${r.planned} 次）` : ""}${r.minutes ? `，一共 ${r.minutes} 分钟` : ""}。` : "上周没有训练记录。",
    r.records.length ? `破了 ${r.records.length} 个纪录，${r.records[0].exercise} 做到了 ${r.records[0].weight_kg} 公斤 × ${r.records[0].reps}。` : "",
    `下周重点：${r.focus}`].filter(Boolean).join("");
  const el = h("div", { class: "msg-coach inbox week-msg" },
    h("div", { class: "inbox-head" }, icon("coach", "sm"), h("b", {}, "IronM"), h("span", { class: "muted" }, "上周周报"),
      h("button", { class: "icon-btn", type: "button", "aria-label": "这周不再显示", onclick: close }, icon("close", "sm"))),
    h("a", { class: "week-msg-line", href: "#record", onclick: close }, h("span", {}, said), icon("chevron", "xs")));  // 一行，不占半屏
  return el;
}

// ---- 完成反馈（spec [2026-10-23] §92）：系统设了减少动态效果时只留文字和静态标记 ----------------------
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
// 删的按钮点两下才删：第一下变红写"删除"，3 秒不点就恢复（训练中手滑，12-22）
const twoTap = (fn) => (e) => {
  const b = e.currentTarget;
  if (b.classList.contains("arm")) { fn(); return; }
  b.classList.add("arm"); b.dataset.was = b.getAttribute("aria-label") || ""; b.setAttribute("aria-label", "再点一下删掉");
  setTimeout(() => { b.classList.remove("arm"); b.setAttribute("aria-label", b.dataset.was); }, 3000);
};
const liveBest = (it) => (it.best_kg && it.best_reps ? { weight_kg: it.best_kg, reps: it.best_reps } : null);  // 以前最好的一组
const e1rm = (w, r) => (w && r && r <= 30 ? (r === 1 ? w : w * (1 + r / 30)) : null);  // 和服务端同一个公式
const buzz = (p) => { try { if (!calm()) navigator.vibrate?.(p); } catch { /* 不支持振动 */ } };

// 彩带：撒一阵，1.5 秒内结束；颜色取主题里的
function confetti() {
  if (calm()) return;
  const cs = getComputedStyle(document.documentElement);
  const colors = ["--accent", "--warn", "--ink", "--heat"].map((v) => cs.getPropertyValue(v).trim()).filter(Boolean);
  const dpr = devicePixelRatio || 1;
  const c = h("canvas", { class: "confetti", "aria-hidden": "true" });
  document.body.append(c);
  const W = (c.width = innerWidth * dpr), H = (c.height = innerHeight * dpr);
  const g = c.getContext("2d");
  const bits = Array.from({ length: 90 }, () => ({
    x: W / 2 + (Math.random() - 0.5) * W * 0.3, y: H * 0.38,
    vx: (Math.random() - 0.5) * 18 * dpr, vy: (-Math.random() * 16 - 6) * dpr,
    r: Math.random() * Math.PI, vr: (Math.random() - 0.5) * 0.4, s: (4 + Math.random() * 5) * dpr,
    k: colors[Math.floor(Math.random() * colors.length)],
  }));
  const t0 = performance.now();
  const step = (t) => {
    const p = (t - t0) / 1500;
    g.clearRect(0, 0, W, H);
    for (const b of bits) {
      b.vy += 0.55 * dpr; b.x += b.vx; b.y += b.vy; b.r += b.vr;
      g.save(); g.translate(b.x, b.y); g.rotate(b.r); g.globalAlpha = Math.max(0, 1 - p); g.fillStyle = b.k;
      g.fillRect(-b.s / 2, -b.s / 4, b.s, b.s / 2); g.restore();
    }
    if (p < 1) requestAnimationFrame(step); else c.remove();
  };
  requestAnimationFrame(step);
}

// 从 0 数到目标，0.9 秒
function countUp(el, to, fmt = (x) => String(Math.round(x))) {
  if (calm()) { el.textContent = fmt(to); return; }
  const t0 = performance.now();
  const step = (t) => {
    const p = Math.min(1, (t - t0) / 900);
    el.textContent = fmt(to * (1 - (1 - p) ** 3));
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// 一句短提示，2.4 秒后消失（破纪录时用）
function flash(node, ms = 2400) {
  const el = h("div", { class: "flash", role: "status" }, node);
  if (ms !== 2400) el.style.animationDuration = `.35s, ${ms}ms`;  // 淡出跟着停留时间走（带撤销的停久一点）
  document.querySelectorAll(".flash").forEach((x) => x.remove());  // 同时只留一条
  document.body.append(el);
  setTimeout(() => el.remove(), ms);
}

// 目标与进度（spec [2026-10-23] §18 需求 6；§65 设定和进度合成一块，放在个人中心）
const fmtDay = (iso) => { const [y, m, d] = iso.split("-").map(Number); return `${y}年${m}月${d}日`; };
function goalBlock() {
  const box = h("div", { class: "goal-box" });
  let state = { goal: null };
  const btn = h("button", { class: "link", type: "button", onclick: () => edit(state.goal) });
  const draw = (st) => {
    state = st;
    const g = st.goal, p = st.progress;
    btn.hidden = false; btn.replaceChildren(icon("edit", "xs"), g ? "修改" : "设置");
    if (!g) {
      box.replaceChildren(h("div", { class: "card" }, h("p", { class: "muted" }, "还没有设目标体重和日期。设好后这里显示起点、当前、目标和按体重趋势预计达成的日期，每 4 周提醒复测一次。")));
      return;
    }
    const kg = (v) => (v == null ? "—" : `${num(v)}`);
    if (p.status === "reached") {  // 达到目标（§93）：换成"目标达成"，第一次看到放彩带，服务端记下
      const days = Math.max(0, Math.floor((Date.now() - new Date(`${g.set_day}T00:00:00`).getTime()) / 86400000));
      const moved = p.changed != null ? `${p.changed < 0 ? "减了" : "增了"} ${num(Math.abs(p.changed))} 公斤` : "";
      box.replaceChildren(h("div", { class: "card goal goal-won" },
        h("div", { class: "done-hero" }, h("div", { class: "cheer-burst" }, icon("check")),
          h("b", { class: "done-title" }, "目标达成"),
          h("p", {}, p.start != null ? `从 ${kg(p.start)} 到 ${kg(p.current)} 公斤，${moved}，用了 ${days} 天` : `现在 ${kg(p.current)} 公斤，到目标了`)),
        h("button", { class: "btn block", type: "button", onclick: () => edit(null) }, "定下一个目标"),
        h("p", { class: "muted" }, "也可以转为保持：体重在目标上下波动就算保持住了。")));
      if (p.celebrate) {
        p.celebrate = false;  // 取消改目标再画一次时不重放
        confetti(); buzz([40, 60, 40]);
        api("/iron/api/goal/celebrated", { method: "POST" }).catch(() => {});
      }
      return;
    }
    const pct = p.percent;
    const bar = pct != null ? h("div", { class: "goal-bar", role: "img", "aria-label": `完成 ${pct}%` },
      h("div", { class: "goal-fill", style: `width:${calm() ? pct : 0}%` }),
      ...[25, 50, 75, 100].map((m) => h("i", { class: `goal-dot${pct >= m ? " on" : ""}`, style: `left:${m}%` }))) : null;
    if (bar && !calm()) setTimeout(() => { bar.firstChild.style.width = `${pct}%`; }, 60);
    box.replaceChildren(h("div", { class: "card goal" },
      h("div", { class: "goal-head" }, h("b", {}, `目标体重 ${kg(g.value)} 公斤`), h("span", { class: "muted" }, `${fmtDay(g.by)}前`)),
      h("div", { class: "goal-nums" },
        ...[["起点", p.start], ["当前", p.current], ["目标", p.target]].map(([k, v]) => h("div", {}, h("span", { class: "muted" }, k), h("b", {}, kg(v)), h("span", { class: "muted" }, "公斤")))),
      bar ? h("div", { class: "goal-progress" }, bar,
        h("p", {}, p.changed ? `已${p.changed < 0 ? "减" : "增"} ${num(Math.abs(p.changed))} 公斤 · ` : "", h("b", {}, `完成 ${pct}%`))) : null,
      p.predicted ? h("p", {}, "按现在的速度预计：", h("b", {}, fmtDay(p.predicted))) : null,
      p.weekly != null ? h("p", {}, "每周变化：", h("b", {}, `${p.weekly > 0 ? "+" : ""}${num(p.weekly)} 公斤`), h("span", { class: "muted" }, `（体重的 ${num(Math.abs(p.weekly_pct ?? 0))}%）`)) : null,
      p.need_weekly != null ? h("p", { class: "muted" }, `按期到每周要${p.need_weekly < 0 ? "减" : "增"} ${num(Math.abs(p.need_weekly))} 公斤`) : null,
      p.missing ? h("p", { class: "muted" }, p.missing) : null,
      p.retest.due ? h("div", { class: "notice-line" }, icon("alert", "xs"), h("div", {}, p.retest.text,
        h("button", { class: "link", type: "button", onclick: async () => draw(await api("/iron/api/goal/retest", { method: "POST" })) }, "已复测"))) : null));
  };
  const edit = (g) => {
    btn.hidden = true;
    const value = scrub(h("input", { type: "number", inputmode: "decimal", min: "30", max: "250", step: "0.1", value: g ? String(g.value) : "", placeholder: "比如 65" }),
      { start: () => cache.metrics?.find?.((m) => m.key === "weight")?.value ?? 65 });
    const by = h("input", { type: "date", value: g ? g.by : "" });
    const msg = h("div", { class: "error" });
    const form = h("form", {}, h("label", {}, "目标体重（公斤）", value), h("label", {}, "目标日期", by), msg,
      h("div", { class: "form-actions" },
        g ? h("button", { class: "btn ghost", type: "button", onclick: async () => draw(await api("/iron/api/goal", { method: "DELETE" })) }, "清除") : null,
        h("button", { class: "btn ghost", type: "button", onclick: () => draw(state) }, "取消"),
        h("button", { class: "btn", type: "submit" }, "保存")));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!value.value || !by.value) { msg.textContent = "目标体重和日期都要填"; return; }
      msg.textContent = "正在保存…";
      try { draw(await api("/iron/api/goal", { method: "PUT", body: JSON.stringify({ value: Number(value.value), by: by.value }) })); }
      catch (err) { msg.textContent = err.message; }
    });
    box.replaceChildren(h("div", { class: "card" }, form)); value.focus();
  };
  api("/iron/api/goal").then(draw).catch(() => draw({ goal: null }));
  return section("我的目标", btn, box);
}

function wxIcon(text) {
  if (/雷/.test(text)) return "storm";
  if (/雨|雪/.test(text)) return "rain";
  if (/云|阴|雾/.test(text)) return "cloud";
  return "sun";
}
const aqiTone = (a) => (a <= 100 ? "good" : a <= 150 ? "mid" : "bad");

// ---- 首页各块（spec [2026-10-23] §34） ----
function cardHead(title, extra) {
  return h("div", { class: "home-head" }, h("h3", {}, title), extra || null);
}


// 生病追问（spec [2026-10-23] §46）：从第二天起每天问一次"好些了吗"，三个按钮，回答后显示一句回复
function checkinRow(c) {
  if (!c) return null;
  const box = h("div", { class: "checkin" });
  const reply = (answer) => async () => {
    for (const b of box.querySelectorAll("button")) b.disabled = true;
    try {
      const r = await api(`/iron/api/illness/${encodeURIComponent(c.id)}/check`, { method: "POST", body: JSON.stringify({ answer }) });
      box.replaceChildren(h("p", {}, r.message));
      cache.metrics = null;
    } catch (err) {
      box.append(h("p", { class: "msg-note" }, err.message));
      for (const b of box.querySelectorAll("button")) b.disabled = false;
    }
  };
  box.append(
    h("b", {}, c.text),
    c.doctor ? h("p", { class: "msg-note" }, c.doctor) : null,
    h("div", { class: "btn-row" },
      h("button", { class: "btn small", type: "button", onclick: reply("resolved") }, "好了"),
      h("button", { class: "btn quiet small", type: "button", onclick: reply("better") }, "好一些"),
      h("button", { class: "btn quiet small", type: "button", onclick: reply("unwell") }, "还不舒服")));
  return box;
}

// 安全提醒放首页（spec [2026-10-23] §42；§64 挪到今日任务上面）：一行标题，点开看原文
function alertsBox(brief) {
  const alerts = brief?.alerts || [];
  return alerts.length ? h("div", { class: "home-alerts" }, alerts.map((a) => h("details", { class: "rep-alert" },
    h("summary", {}, icon("alert", "sm"), a.title), h("p", {}, a.text)))) : null;
}

// 战报（spec [2026-10-23] §64）：本周 / 本月两档统计，下面是月历；在本周翻到别的月份自动切到本月

// 月历：练过的日子点亮，点一天看那天的记录；本周范围时本周那一行高亮（§64 不再显示天气）
function monthGrid(cal, markWeek, shift, opts = {}) {
  const [y, m] = cal.month.split("-").map(Number);
  const days = new Date(y, m, 0).getDate(), lead = (new Date(y, m - 1, 1).getDay() + 6) % 7;
  const lit = new Set(cal.done_days), rested = new Set(cal.rest_days || []);
  const t = new Date(`${cal.today}T00:00:00`), mon = new Date(t.getFullYear(), t.getMonth(), t.getDate() - (t.getDay() + 6) % 7);
  const thisWeek = new Set(Array.from({ length: 7 }, (_, i) => isoDay(new Date(mon.getFullYear(), mon.getMonth(), mon.getDate() + i))));
  const cells = Array.from({ length: lead }, () => h("span", { class: "cal-cell blank" }));
  for (let d = 1; d <= days; d++) {
    const iso = `${cal.month}-${String(d).padStart(2, "0")}`;
    const entries = cal.days[iso] || [];
    const n = cal.sets?.[iso] || 0, lv = n >= 16 ? 3 : n >= 8 ? 2 : 1, rest = rested.has(iso);
    const cls = `cal-cell${lit.has(iso) ? ` lit lv${lv}` : ""}${rest ? " rest" : ""}${iso === cal.today ? " today" : ""}${entries.length ? " has" : ""}${markWeek && thisWeek.has(iso) ? " wk" : ""}`;
    const top = cal.top_parts?.[iso], did = opts.onDay ? entries.find((e) => e.done) : null;
    const cell = h("span", { class: cls, "aria-label": `${m}月${d}日${lit.has(iso) ? `，练过${top ? `${top}` : ""}${n ? ` ${n} 组` : ""}` : rest ? "，记了没练" : ""}` }, String(d),
      top && lit.has(iso) ? h("small", {}, PART_CHAR[top] || "") : null);
    cells.push(did ? pressable(cell, () => opts.onDay(did.id)) : entries.length ? pressable(cell, () => openSheet(`${m}月${d}日`,
      h("div", { class: "rows" }, entries.map((e) => h("div", { class: "row-item" },
        h("span", { class: `dot-state ${e.done ? "on" : ""}` }), h("div", { class: "row-main" }, h("span", { class: "row-title" }, e.line))))))) : cell);
  }
  return h("div", { class: "cal" },
    h("div", { class: "cal-head" },
      h("button", { class: "icon-btn", type: "button", "aria-label": "上个月", onclick: () => shift(-1) }, icon("back", "sm")),
      h("b", {}, `${y}年${m}月`),
      h("button", { class: "icon-btn", type: "button", "aria-label": "下个月", onclick: () => shift(1), disabled: cal.today.slice(0, 7) === cal.month }, icon("chevron", "sm"))),
    h("div", { class: "cal-grid cal-week" }, WEEK.map((x) => h("span", {}, x))),
    h("div", { class: "cal-grid" }, cells));
}


function weatherSheet(wx) {
  const rows = [
    ["天气", `${wx.text}，${wx.temperature}℃（体感 ${wx.feels_like}℃）`],
    wx.humidity != null ? ["湿度", `${Math.round(wx.humidity)}%`] : null,
    wx.wind_kmh != null ? ["风速", `${Math.round(wx.wind_kmh)} 公里/小时`] : null,
    wx.aqi != null ? ["空气质量", `${wx.aqi_level}（指数约 ${wx.aqi}，按 PM2.5、PM10 估算）`] : null,
  ].filter(Boolean);
  openSheet(`${wx.place}的天气`,
    h("div", {}, rows.map(([k, v]) => h("div", { class: "kv" }, h("span", {}, k), h("span", {}, v)))),
    h("div", {}, h("h3", {}, "对训练的影响"), h("p", { class: "lede" }, wx.advice.name),
      wx.advice.reasons.length ? h("ul", { class: "tips" }, wx.advice.reasons.map((t) => h("li", {}, t))) : null),
    wx.advice.sources.length ? h("p", { class: "caption" }, `依据：${wx.advice.sources.join("；")}`) : null,
    h("button", { class: "btn ghost block", type: "button", onclick: () => askCoach("按今天的天气，我今天怎么练比较合适？") }, icon("coach", "sm"), "按天气问问教练"));
}

let planSessions = [], planTargets = {}, planWeights = {};
// 动作旁的重量（§229、§249）：记过的写多重，没记过的写建议重量或"从最轻的"（信息不够时"试重量"）；不用重量的动作不加
const weightTag = (name) => { const w = planWeights[name]; return w ? h("small", { class: `kg-tag ${w.kind}`, title: w.hint || null }, w.text) : null; };
// 有建议重量时列表下面一句（§249）
const weightNote = (items) => items.some((it) => planWeights[it.exercise]?.kind === "suggest") ? h("p", { class: "caption kg-note" }, "建议重量按体重和水平估的，太轻太重就改") : null;
// 今天的版本（spec [2026-10-23] §18 需求 3；§163 起由管家定，不再按规则改），原计划不变
const setsText = (it, lib) => (partOf(lib ?? cache.exercises, it.exercise) === "有氧" || /分钟/.test(it.reps) ? it.reps : `${it.sets}×${it.reps}`);  // 有氧写时长（§130）
const itemLine = (it) => `${it.exercise} ${setsText(it)}${it.load || it.note ? `（${[it.load, it.note].filter(Boolean).join("，")}）` : ""}`;
// §163：今天怎么练只由管家定。管家还没看完 → 说"正在看"、列原计划、过几秒再取一次；出错 → 说"管家出错了"、
// 列原计划、可以重试；都不按规则替管家减量。onStatus 把状态告诉首页大卡片（那里也要看得到、能重试）
const TODAY_POLL_MS = 5000, TODAY_POLL_MAX = 24;  // 最多自动看 2 分钟，之后让他自己点刷新
const TODAY_WAIT_MAX = 9;  // 点了重试、"有点累"后最多等 45 秒管家看完（后台重看，看完前服务端还是旧的）
function todayVersion(session, { compact = false, onStatus = null } = {}) {
  const box = h("div", { class: "tv" });
  const ask = { minutes: null, tired: false, sent: {} };  // 点过的：写进今日状态、叫醒管家重看，只发一次（§163）
  let timer = 0, polls = 0, last = null;
  let wait = null;  // 刚点了重试 / "有点累"：看完之前服务端给的还是出错、原来的版本，先当作正在看
  const sig = (v) => JSON.stringify([v.status, v.today, v.changes, v.reasons, v.message]);
  const poll = () => {
    clearTimeout(timer);
    if (polls >= TODAY_POLL_MAX) return false;
    timer = setTimeout(() => { if (box.isConnected) { polls += 1; draw(); } }, TODAY_POLL_MS);
    return true;
  };
  const retry = async (btn) => {
    if (btn) btn.disabled = true;
    try {
      const r = await api("/iron/api/coach/retry", { method: "POST", body: "{}" });
      polls = 0;
      wait = r.status === "reviewing" ? { error: true, left: TODAY_WAIT_MAX } : null;
      if (wait) show({ status: "reviewing", original: last?.original });
      await draw();
    } catch (err) { flash(err.message); if (btn) btn.disabled = false; }
  };
  const ctl = { retry, refresh: () => { polls = 0; draw(); } };
  const originalList = (o) => o?.items?.length ? h("div", { class: "tv-orig" },
    h("span", { class: "label" }, `原计划 · ${o.name}`),
    h("ol", { class: "plan-items tv-list" }, o.items.map((it) => h("li", {}, itemLine(it))))) : null;
  const show = (v) => {  // IronM 正在看、出错了、定了今天休息：不按规则替它定，列原计划
    if (v.status !== "reviewing") last = v;
    onStatus?.(v, ctl);
    const err = v.status === "coach_error", waiting = v.status === "reviewing", resting = v.status === "rest_today";
    const going = waiting && poll();
    const head = h("div", { class: `tv-coach${err ? " err" : ""}`, role: "status" },
      icon(err ? "alert" : "coach", "sm"),
      h("div", {}, h("b", {}, resting ? v.message : waiting ? "IronM 正在看今天的情况" : "IronM 出错了，还没看今天的情况"),
        h("p", { class: "muted" }, resting ? "IronM 看过你今天的情况，定了今天休息。"
          : waiting ? (going ? "看完会告诉你今天怎么练，这里会自己更新。" : "看得有点久，过一会儿点刷新看看。")
          : "可以点重试，或者直接问 IronM 今天怎么练。")),
      going ? h("div", { class: "typing" }, h("i"), h("i"), h("i")) : null);
    const btns = err
      ? [h("button", { class: "btn small", type: "button", onclick: (e) => retry(e.currentTarget) }, "重试"),
        h("button", { class: "btn quiet small", type: "button", onclick: () => askCoach("今天练什么？按我的计划和今天的状态说") }, icon("coach", "sm"), "问 IronM")]
      : waiting && !going ? [h("button", { class: "btn ghost small", type: "button", onclick: () => ctl.refresh() }, "刷新")] : [];
    box.replaceChildren(head, btns.length ? h("div", { class: "btn-row" }, btns) : null, originalList(v.original));
  };
  const draw = async () => {
    clearTimeout(timer);
    const q = new URLSearchParams();
    if (ask.minutes && !ask.sent.minutes) q.set("minutes", ask.minutes);
    if (ask.tired && !ask.sent.tired) q.set("tired", "true");
    if (q.size) {  // 自动刷新时不再带：带了会一直叫醒 IronM 重看
      ask.sent = { minutes: !!ask.minutes, tired: ask.tired };
      wait = { before: last?.status === "ok" ? sig(last) : null, left: TODAY_WAIT_MAX }; polls = 0;
    }
    let v;
    try { v = await api(`/iron/api/today${q.size ? `?${q}` : ""}`); }
    catch (err) { box.replaceChildren(failed(err, draw)); return; }
    if (wait) {
      const stale = wait.error ? v.status === "coach_error" : v.status === "reviewing" || (wait.before && sig(v) === wait.before);
      if (stale && wait.left > 0) { wait.left -= 1; show({ status: "reviewing", original: v.original || last?.original }); return; }
      wait = null;
    }
    if (["reviewing", "coach_error", "rest_today"].includes(v.status)) { show(v); return; }
    last = v; onStatus?.(v, ctl);
    if (v.status !== "ok") { box.replaceChildren(); return; }
    const toggle = (label, on, flip) => h("button", { type: "button", class: `pill${on ? " on" : ""}`, "aria-pressed": String(on), disabled: on, title: on ? "说过了，IronM 会按这个重看今天" : null, onclick: () => { flip(); draw(); } }, label);
    const items = (v.changed ? v.today : v.original).items;
    box.replaceChildren(
      compact ? null : h("div", { class: "tv-head" },
        h("div", {}, h("h3", {}, `今天 · ${v.today.name}`), h("p", { class: "muted" }, `约 ${v.today.minutes || session.minutes} 分钟 · ${items.length} 个动作`)),
        h("button", { class: "icon-btn", type: "button", "aria-label": "问教练怎么练", onclick: () => askCoach("今天练什么？按我的计划和今天的状态说") }, icon("coach", "sm"))),
      v.changed ? h("details", { class: "tv-adjusted" },
        h("summary", {}, icon("alert", "xs"), h("span", {}, "IronM 按你今天的情况调整过"), h("em", {}, "为什么"), icon("chevron", "xs")),
        h("p", {}, v.changes.join("；")),
        h("p", { class: "muted" }, `原因：${v.reasons.join("；")}`),
        h("p", { class: "muted" }, `原计划：${v.original.items.map(itemLine).join("、")}`)) : null,
      h("ol", { class: "plan-items tv-list" }, items.map((it) => {
        const tg = planTargets[it.exercise];
        return h("li", {}, h("span", {}, itemLine(it)), tg && !v.changed ? h("small", { class: "muted" }, `下次 ${tg.text}`) : null,
          tg?.weight_kg && !v.changed ? null : weightTag(it.exercise));
      })), weightNote(items),
      h("div", { class: "asks" },
        toggle("只有 30 分钟", ask.minutes === 30, () => { ask.minutes = ask.minutes === 30 ? null : 30; }),
        toggle("今天有点累", ask.tired, () => { ask.tired = !ask.tired; })),
      h("button", { class: compact ? "btn quiet block" : "btn block", type: "button", onclick: () => doneSheet(v.today.name, v.changed ? v.today : null) },
        icon("check", "sm"), compact ? "没用记录器，直接打卡" : "练完打卡"));  // 首页展开时"开始训练"是主按钮（§104）
  };
  draw();
  return box;
}

function sessionSheet(x, isToday, t) {
  openSheet(`${isToday ? "今天" : weekdayName(x.day)} · ${x.name}`,
    h("p", { class: "muted" }, `约 ${x.minutes} 分钟`),
    h("ol", { class: "plan-items" }, x.items.map((it) => {
      const tg = planTargets[it.exercise];
      return h("li", {}, itemLine(it), tg?.weight_kg ? null : weightTag(it.exercise),
        tg ? h("div", { class: `next-target ${tg.action}` }, `下次：${tg.text}`, h("span", { class: "muted" }, `（${tg.why}）`)) : null);
    })), weightNote(x.items),
    isToday && !t?.done ? h("button", { class: "btn block", type: "button", onclick: () => startLive({ today_plan: true }) }, icon("timer", "sm"), liveNow ? "继续训练" : "开始训练（边练边记）") : null,
    isToday && !t?.done ? h("button", { class: "btn ghost block", type: "button", onclick: () => doneSheet(x.name) }, icon("check", "sm"), "练完了，直接打卡") : null,
    h("button", { class: "btn ghost block", type: "button", onclick: () => askCoach(`${x.name}这次训练怎么练？每个动作要注意什么？`) }, icon("coach", "sm"), "问教练怎么练"));
}
const weekdayName = (d) => `周${WEEK[d - 1]}`;

// 打卡多记的状态（spec [2026-10-23] §105）：精力、昨晚睡得怎样、哪里酸，都可不填；和后端 SORE_PARTS 一致
const SORE_PARTS = ["胸", "背", "肩", "手臂", "大腿前", "大腿后", "臀", "小腿", "核心"];
const FEELINGS = [["good", "好"], ["ok", "一般"], ["poor", "差"]];
const FEELING_WORDS = Object.fromEntries(FEELINGS);
const REST_WHY = [["rest", "休息"], ["sick", "生病"], ["travel", "出差"], ["busy", "太忙"]];
const REST_WORDS = Object.fromEntries(REST_WHY);
const stateText = (x) => [x.energy ? `精力${FEELING_WORDS[x.energy]}` : "", x.slept ? `睡得${FEELING_WORDS[x.slept]}` : "",
  x.sore?.length ? `${x.sore.join("、")}酸` : ""].filter(Boolean).join("，");
const choice = (opts, isOn, tap) => h("div", { class: "st-chips" }, opts.map(([k, w]) =>
  h("button", { type: "button", class: `pill${isOn(k) ? " on" : ""}`, "aria-pressed": String(isOn(k)), onclick: (e) => {
    tap(k); e.currentTarget.parentNode.replaceWith(choice(opts, isOn, tap));
  } }, w)));
function stateBox() {
  const pick = { energy: null, slept: null, sore: new Set() };
  const one = (key) => choice(FEELINGS, (k) => pick[key] === k, (k) => { pick[key] = pick[key] === k ? null : k; });
  const shot = photoSlot("打卡照片", "随手拍一张，不用摆姿势");  // §117：挂在这次记录上，不进体态对比
  const el = h("details", { class: "state-pick" }, h("summary", {}, "更多：精力、睡眠、哪里酸、照片（可不填）"),
    h("div", { class: "st-body" },
      h("div", { class: "st-row" }, h("span", { class: "label" }, "精力"), one("energy")),
      h("div", { class: "st-row" }, h("span", { class: "label" }, "昨晚睡得"), one("slept")),
      h("div", { class: "st-row" }, h("span", { class: "label" }, "哪里酸"),
        choice(SORE_PARTS.map((p) => [p, p]), (p) => pick.sore.has(p), (p) => { if (!pick.sore.delete(p)) pick.sore.add(p); })),
      h("div", { class: "st-row" }, h("span", { class: "label" }, "照片"), shot.el)));
  const read = () => ({ ...(pick.energy ? { energy: pick.energy } : {}), ...(pick.slept ? { slept: pick.slept } : {}),
    ...(pick.sore.size ? { sore: [...pick.sore] } : {}) });
  // 记录存好以后再传照片；传不上不影响打卡，只提示一句
  const attach = async (workoutId) => {
    if (!shot.blob || !workoutId) return "";
    const form = new FormData(); form.append("photo", shot.blob, "checkin.jpg");
    try { await send(`/iron/api/workouts/${workoutId}/photo`, form); return ""; } catch (err) { return `打卡记下了，照片没传上：${err.message}`; }
  };
  return { el, read, attach };
}

// 今天没练也能打卡（§105）：记下原因，不算练了，连续打卡照算
function restSheet(lead = null) {
  let why = "rest";
  const note = h("input", { type: "text", maxlength: "60", placeholder: "备注（可不填）" });
  const msg = h("p", { class: "muted", role: "status" });
  const save = h("button", { class: "btn block", type: "button", onclick: async () => {
    save.disabled = true;
    try {
      await api("/iron/api/workouts", { method: "POST", body: JSON.stringify({ done: false, rest: why, note: note.value.trim() }) });
      closeSheet(); render(); flash("记下了，连续打卡照算");
    } catch (err) { msg.className = "error"; msg.textContent = err.message; save.disabled = false; }
  } }, "记下今天没练");
  openSheet("今天没练", lead, h("p", { class: "muted" }, "为什么没练？不算练了，连续打卡照算。"),
    choice(REST_WHY, (k) => why === k, (k) => { why = k; }), note, save, msg);
}

// 打卡时可以按计划里的动作填每组的重量和次数（spec [2026-10-23] §18 需求 4，可不填）
function setsForm(items) {
  const rows = items.map((it) => {
    const t = planTargets[it.exercise];
    const sets = Array.from({ length: Math.min(it.sets || 1, 8) }, (_, i) => {
      const w = scrub(h("input", { type: "number", inputmode: "decimal", min: "0", max: "500", step: "0.5", placeholder: String(t?.weight_kg || planWeights[it.exercise]?.weight_kg || ""), "aria-label": `${it.exercise}第 ${i + 1} 组重量` }), { start: () => sets.slice(0, i).reverse().find((x) => x.w.value)?.w.value });
      const r = scrub(h("input", { type: "number", inputmode: "numeric", min: "0", max: "100", "aria-label": `${it.exercise}第 ${i + 1} 组次数` }),
        { start: () => sets.slice(0, i).reverse().find((x) => x.r.value)?.r.value });
      w.addEventListener("change", () => { // 后面几组没填重量时沿用这一组的
        for (const x of sets.slice(i + 1)) if (!x.w.value) x.w.value = w.value;
      });
      r.placeholder = t?.reps || String(it.reps || "").replace(/\s*次$/, "");  // 次数格里淡淡写着目标或计划的次数；单位在格子里，不再重复写
      return { w, r };
    });
    const el = h("div", { class: "sets-ex" },
      h("div", { class: "sets-name" }, h("b", {}, it.exercise), h("span", { class: "muted" }, t ? `目标 ${t.text}` : `${it.sets}×${it.reps}`),
        t?.weight_kg ? null : weightTag(it.exercise)),
      // 每组一行（§232）：第几组的圆点、重量格（带"公斤"）、×、次数格（带"次"）
      h("div", { class: "sets-grid" }, sets.map((x, i) => h("div", { class: "fm-set" }, h("span", { class: "fm-n", "aria-hidden": "true" }, String(i + 1)),
        unitBox(x.w, "公斤"), h("small", {}, "×"), unitBox(x.r, "次")))));
    return { it, sets, el };
  });
  const read = () => rows.map(({ it, sets }) => {
    const done = sets.filter((x) => x.r.value !== "").map((x) => ({ reps: Number(x.r.value), weight_kg: x.w.value === "" ? null : Number(x.w.value) }));
    return done.length ? { exercise: it.exercise, sets: done.length, done_sets: done } : null;
  }).filter(Boolean);
  // 有第一次做、还没记过重量的动作：默认展开，让他记下用的重量（§229；建议重量写在格子里当提示，§249）；仍然可以不填
  const first = items.filter((it) => ["trial", "suggest", "light"].includes(planWeights[it.exercise]?.kind)).length;
  return { el: h("details", { class: "sets-form", open: first ? true : null }, h("summary", {}, "填每组的重量和次数（可不填，用来算下次目标）"),
    first ? h("p", { class: "caption" }, `有 ${first} 个动作第一次做，记下用的重量`) : null, rows.map((x) => x.el)), read };
}

function doneSheet(session, version = null) {
  let rpe = 0;
  const scale = h("div", { class: "rpe" });
  const draw = () => scale.replaceChildren(...Array.from({ length: 10 }, (_, i) => h("button", {
    type: "button", class: rpe === i + 1 ? "on" : "", "aria-pressed": String(rpe === i + 1), onclick: () => { rpe = i + 1; draw(); } }, String(i + 1))));
  draw();
  const planned = version?.items || planSessions.find((x) => x.name === session)?.items || [];
  const form = planned.length ? setsForm(planned) : null;
  const st = stateBox();
  const note = h("input", { type: "text", maxlength: "60", placeholder: "备注（可不填），比如有点累、膝盖没疼" });
  const when = timePick();  // 几点练的（§247），默认现在
  const msg = h("p", { class: "muted" });
  const save = h("button", { class: "btn block", type: "button", onclick: async () => {
    const at = when.read();
    if (!at) { msg.textContent = "只能选今天、不晚于现在的时间"; return; }
    save.disabled = true; msg.textContent = "正在记下…";
    const filled = form ? form.read() : [];
    const byName = Object.fromEntries(filled.map((x) => [x.exercise, x]));
    const items = version ? version.items.map((it) => byName[it.exercise] || { exercise: it.exercise, sets: it.sets, reps: it.reps }) : filled;
    try {
      const r = await api("/iron/api/workouts", { method: "POST", body: JSON.stringify({ session: session === "训练" ? "" : session, done: true, rpe: rpe || null,
        note: (version ? [note.value.trim(), "按今天的版本"].filter(Boolean).join("；") : note.value.trim()).slice(0, 80),
        items, at, ...(version ? { minutes: version.minutes } : {}), ...st.read() }) });
      const warn = await st.attach(r.workout?.id);
      closeSheet(); render(); celebrate(); if (warn) flash(warn);
      if (r.workout?.id) setTimeout(() => shareSheet(r.workout.id), 1200);  // 打卡成功后弹出分享卡（§147）
    } catch (err) { msg.textContent = err.message; save.disabled = false; }
  } }, "打卡");
  openSheet(`打卡：${session}${version ? "（今天的版本）" : ""}`,
    h("p", { class: "muted" }, "这次感觉怎么样？1 很轻松，10 到极限（可不选）"), scale, form?.el, st.el, note, when.el, save, msg,
    h("button", { class: "link", type: "button", onclick: () => restSheet() }, "今天没练？"));
}

function weekCard(w) {
  const rows = [];
  if (w.planned) rows.push(["训练", `完成 ${w.done} / ${w.planned} 次`, w.sessions.map((x) => `${x.day}${x.name}${x.done ? " ✓" : ""}`).join("　")]);
  else rows.push(["训练", `本周练了 ${w.done} 次`, "还没有计划"]);
  if (w.weight) rows.push(["体重", w.weight.brief || "—", w.weight.text]);
  if (w.sleep) rows.push(["睡眠", `平均 ${num(w.sleep.value)} 小时`, w.sleep.brief]);
  if (w.resting_hr) rows.push(["静息心率", `${num(w.resting_hr.value)} 次/分`, w.resting_hr.brief]);
  if (w.hrv) rows.push([w.hrv.name, `${num(w.hrv.value)} 毫秒`, w.hrv.brief]);
  return h("div", { class: "card" },
    h("div", { class: "rows" }, rows.map(([k, v, sub]) => h("div", { class: "row-item" },
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, k), sub ? h("span", { class: "row-sub" }, sub) : null),
      h("span", { class: "row-end" }, v)))),
    w.planned ? h("p", { class: "caption" }, "想改计划，咨询 IronM。") : null);  // 只给这周的事实，要不要调由管家提（§182）
}

// 临时调整（§163，kind "temp"）：哪几天这样练、改了什么、为什么；确认才生效，到期回到原计划，
// 没确认的过了开始日期作废（expires）。对话里的卡片、确认弹窗、首页"IronM 说"都用这几句
const tempSpan = (t) => !t?.start ? "" : t.end && t.end !== t.start ? `${md(t.start)}到${md(t.end)}` : md(t.start);
const TEMP_RULE = "这几天这样练，到期自动回到原计划；点确认才生效，确认后也能提前撤销。";
const tempExpire = (t) => t?.start ? `没确认的过了开始日期（${md(t.start)}）就作废。` : "没确认的过了开始日期就作废。";
function tempBody(d) {
  const t = d.temp || {};
  const lines = (d.items || []).length ? d.items : t.lines || [];
  return [
    t.start ? h("p", { class: "temp-span" }, h("b", {}, `${tempSpan(t)}这样练`), "，到期回到原计划") : null,
    lines.length ? h("ul", { class: "temp-lines" }, lines.map((x) => h("li", {}, x))) : null,
    t.why ? h("p", { class: "muted" }, `为什么：${t.why}`) : null,
  ];
}
const draftDone = (d) => d.kind === "temp" ? `已确认：${tempSpan(d.temp) || "这几天"}这样练，到期回到原计划。` : "已保存，新的计划从今天起生效。";
const draftUndone = (d) => d.kind === "temp" ? "已撤销，回到原计划。" : "已撤销，计划回到改之前的样子。";

function draftView(box, d, answer, warning) {
  const temp = d.kind === "temp";
  const msg = h("p", { class: "muted", role: "status" });
  const actions = h("div", { class: "btn-row" });
  const act = async (action, done, force = false) => {
    for (const b of actions.querySelectorAll("button")) b.disabled = true;
    try { await api(draftUrl(d.id, action, force), { method: "POST" }); done(); cache.metrics = null; }
    catch (err) {
      msg.className = "error"; msg.replaceChildren(err.message,
        err.stale ? h("button", { class: "link", type: "button", onclick: () => act(action, done, true) }, " 仍然覆盖") : "");
      for (const b of actions.querySelectorAll("button")) b.disabled = false;
    }
  };
  const undo = h("button", { class: "btn ghost", type: "button", onclick: () => act("undo", () => { msg.textContent = draftUndone(d); actions.replaceChildren(); }) }, "撤销");
  if (d.state === "confirmed") { actions.append(undo); msg.textContent = draftDone(d); }
  else if (d.state && d.state !== "pending") msg.textContent = CARD_STATE[d.state] || d.state;
  else if (d.expired) msg.textContent = temp ? "这份临时调整过了开始日期还没确认，已经作废；想调可以再跟 IronM 说。" : "这份方案已经过期，想调可以再跟 IronM 说。";
  else {
    actions.append(
      h("button", { class: "btn", type: "button", onclick: () => act("confirm", () => { msg.textContent = draftDone(d); actions.replaceChildren(undo); }) }, icon("check", "sm"), temp ? "确认这样练" : "确认"),
      h("button", { class: "btn ghost", type: "button", onclick: () => act("cancel", () => { msg.textContent = "已取消，计划没有改动。"; actions.replaceChildren(); }) }, "取消"));
  }
  const sessions = d.plan?.sessions || [];
  box.replaceChildren(
    answer ? h("p", { class: "lede" }, answer) : null,
    !temp && d.changes ? h("div", { class: "notice-line" }, icon("info", "xs"), `改了什么：${d.changes}`) : null,
    warning ? h("div", { class: "notice-line" }, icon("alert", "xs"), warning) : null,
    temp ? h("div", { class: "temp-box" }, tempBody(d))
      : h("ol", { class: "plan-items" }, sessions.map((x) => h("li", {}, `${weekdayName(x.day)} ${x.name}（约 ${x.minutes} 分钟）：${x.items.map((it) => `${it.exercise} ${it.sets}×${it.reps}`).join("、")}`))),
    actions, msg,
    h("p", { class: "caption" }, temp ? `${TEMP_RULE}${tempExpire(d.temp)}` : "确认后才会替换现在的计划，之后可以撤销；这份方案 24 小时内有效。"));
}

// ---- 动作：卡片流，官方视频，"没看懂"请训练教练用大白话讲（spec [2026-10-23] §13）--------------------
const PART_MARK = { 腿臀: "腿", 胸: "胸", 背: "背", 肩: "肩", 手臂: "臂", 核心: "核", 全身: "全", 有氧: "氧", 拉伸放松: "拉" };
// 图鉴动作栏先选部位（§281，取代 §161、§175 的排法）：默认腿臀，离开再回来停在上次选的（只记在这一页的内存里）
const moveFilter = { part: "腿臀", equip: "全部器械", q: "" };
const moveOpen = new Set();  // 展开了全部动作的"部位|器械"（spec [2026-10-23] §32）
const AV_FIRST = 8;  // 一个部位先露几个动作
// 部位卡封面的取景（设计稿 atlas-v2 逐张定的）：pos 取景，s 放大、o 放大中心。全身、有氧、拉伸放松没有合适的部位照片，
// 用这个部位一张动作图（move 是动作 id）；draw 是放进白框的线稿
const AV_COVER = {
  腿臀: { pos: "63% 50%" }, 胸: { pos: "67% 50%" }, 背: { pos: "75% 50%" },
  肩: { pos: "47% 50%", s: 1.12, o: "50% 30%" }, 手臂: { pos: "58% 50%", s: 1.06, o: "50% 70%" }, 核心: { pos: "47% 50%", s: 1.22, o: "30% 64%" },
  全身: { move: "kettlebell-swing", draw: true, pos: "100% 40%", s: 1.42, o: "80% 35%" },
  有氧: { move: "cycling", draw: true, pos: "50% 22%" },
  拉伸放松: { move: "quad-stretch", pos: "46% 50%", s: 1.22, o: "48% 52%" },
};
const AV_HUE = { 腿臀: "accent", 胸: "violet", 背: "good", 肩: "gold", 手臂: "accent", 核心: "violet", 全身: "good", 有氧: "accent", 拉伸放松: "good" };
const avHue = (p) => `av-h-${AV_HUE[p] || "violet"}`;
const VIDEO_EXT = [".mp4", ".webm", ".mov"];
const videoUrl = (id) => `/iron/api/exercises/${encodeURIComponent(id)}/video`;
async function whoami() {
  if (!cache.me) cache.me = await api("/iron/api/me").catch(() => ({ admin: false }));
  return cache.me;
}

function pills(options, current, onPick) {
  const box = h("div", { class: "pills", role: "group" });
  for (const opt of options) {
    box.append(h("button", { class: `pill${opt === current ? " on" : ""}`, type: "button", "aria-pressed": String(opt === current),
      onclick: (e) => {
        for (const b of box.children) { b.classList.remove("on"); b.setAttribute("aria-pressed", "false"); }
        e.currentTarget.classList.add("on"); e.currentTarget.setAttribute("aria-pressed", "true");
        onPick(opt);
      } }, opt));
  }
  return box;
}

async function moves(view) {
  const [lib, vids, me, tr, photos] = await Promise.all([exercises(), api("/iron/api/videos").catch(() => ({ videos: [] })), whoami(),
    api("/iron/api/training").catch(() => null), api("/iron/api/train-images").catch(() => null), checkLive()]);
  // 自由训练（§133）：空的开始、不带计划，训练页能加动作；§281 起是搜索下面一条窄入口，搜索时收起
  const free = liveNow ? liveEntry({ free: true }, "自由训练") : pressable(h("div", { class: "av-free", "aria-label": "自由训练，立即开启" },
    icon("dumbbell"), h("span", { class: "av-free-tx" }, h("b", {}, "自由训练"), h("small", {}, "自己加动作、加组，随心开练")),
    h("span", { class: "av-free-go" }, "开练")), () => startLive({ free: true }));
  const best = Object.fromEntries(prWall(tr?.workouts || []).map((x) => [x.name, x.best]));  // 行上的历史最佳，有才显示
  const has = new Set(vids.videos);
  const pics = photos?.images || {};
  if (!lib.parts.includes(moveFilter.part)) moveFilter.part = lib.parts[0];
  // 常见动作排在前面（§144），同样常见的有视频、动图或配图的在前
  const rank = (x) => (x.common === false ? 0 : 2) + (has.has(x.id) || x.gif || x.images?.length ? 1 : 0);
  const byPart = Object.fromEntries(lib.parts.map((p) => [p, lib.exercises.filter((x) => x.part === p).sort((a, b) => rank(b) - rank(a))]));
  const card = (x, q = "") => moveCard(x, has.has(x.id), () => exerciseSheet(x, lib.note, has, me.admin, draw, best[x.name] || null), best[x.name], q);
  const grid = h("div", { class: "av-body" });
  const input = h("input", { type: "search", placeholder: "搜动作或部位，比如深蹲、肩", value: moveFilter.q, "aria-label": "搜索动作" });
  const cancel = h("button", { class: "av-cancel", type: "button", onclick: () => { input.value = ""; moveFilter.q = ""; draw(); } }, "取消");
  const empty = () => h("div", { class: "card" }, h("div", { class: "empty" }, icon("search"), "没有符合的动作，换个条件试试，或者直接问训练教练。"));
  const pickEquip = (e) => { moveFilter.equip = e; draw(); };
  const pickPart = (p, jump = false) => {
    moveFilter.part = p; moveFilter.equip = "全部器械"; draw();
    if (!jump) return;
    centerPart();
    grid.querySelector(".av-hd")?.scrollIntoView({ block: "start" });
  };
  const centerPart = () => {  // 选中的部位卡挪到这一排中间
    const strip = grid.querySelector(".av-strip"), on = strip?.querySelector(".on");
    if (!on) return;
    const a = strip.getBoundingClientRect(), b = on.getBoundingClientRect();
    strip.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
  };
  const head = (title, sub, end = null) => h("div", { class: "av-hd" }, h("h2", {}, title), h("span", { class: "av-sub" }, sub), end);
  function byPartView() {
    const part = moveFilter.part, all = byPart[part] || [];
    if (!all.some((x) => x.equipment.includes(moveFilter.equip))) moveFilter.equip = "全部器械";
    const eq = moveFilter.equip === "全部器械" ? "" : moveFilter.equip;
    const list = eq ? all.filter((x) => x.equipment.includes(eq)) : all;
    const done = list.filter((x) => best[x.name]).length;
    const key = `${part}|${eq}`, opened = moveOpen.has(key), more = list.length > AV_FIRST;
    const toggle = () => { if (opened) moveOpen.delete(key); else moveOpen.add(key); draw(); };
    const sub = `${eq ? `用${eq}的 ${list.length} 个` : `${list.length} 个动作`}${done ? ` · ${done} 个有记录` : ""}`;
    return [
      free,
      h("div", { class: "av-hd av-hd-sm" }, h("h2", {}, "按部位"), h("span", { class: "av-sub" }, `${lib.parts.length} 个部位，横滑看全部`)),
      avStrip(lib, pics, byPart, part, pickPart),
      head(part, sub, more ? h("button", { class: "av-all", type: "button", "aria-expanded": String(opened), onclick: toggle }, opened ? "收起" : `看全部 ${list.length}`) : null),
      avChips(lib, all, moveFilter.equip, pickEquip),
      list.length ? h("div", { class: "av-list" }, (opened ? list : list.slice(0, AV_FIRST)).map((x) => card(x))) : empty(),
      more ? h("button", { class: "av-more", type: "button", "aria-expanded": String(opened), onclick: toggle }, opened ? "收起" : `看全部 ${list.length} 个${eq}${part}动作`) : null,
      head("其他部位", `动作库一共 ${lib.exercises.length} 个`),
      avOthers(lib, pics, byPart, part, (p) => pickPart(p, true)),
    ];
  }
  // 搜索（§281 需求 5）：搜法照旧（名字、练哪、部位里有这个词）；结果按部位分组，器械胶囊按结果统计，命中的字标出来
  function foundView(q) {
    const hit = lib.parts.flatMap((p) => byPart[p].filter((x) => avMatch(x, q)));
    if (!hit.some((x) => x.equipment.includes(moveFilter.equip))) moveFilter.equip = "全部器械";
    const list = moveFilter.equip === "全部器械" ? hit : hit.filter((x) => x.equipment.includes(moveFilter.equip));
    const groups = lib.parts.map((p) => [p, list.filter((x) => x.part === p)]).filter((g) => g[1].length);
    return [
      h("p", { class: "av-found" }, "找到 ", h("b", {}, String(list.length)), " 个动作，分在 ", h("b", {}, String(groups.length)), " 个部位"),
      hit.length ? avChips(lib, hit, moveFilter.equip, pickEquip) : null,
      list.length ? groups.map(([p, xs]) => [
        h("div", { class: `av-gh ${avHue(p)}` }, h("i", { class: "av-dot" }), h("h2", {}, p), h("span", {}, `${xs.length} 个`)),
        h("div", { class: "av-list" }, xs.map((x) => card(x, q)))]) : empty(),
    ];
  }
  function draw() {
    const q = moveFilter.q.trim();
    cancel.hidden = !q;
    const rows = [".av-strip", ".av-chips"], sx = rows.map((c) => grid.querySelector(c)?.scrollLeft || 0);  // 重画后两排横滑停在原处
    grid.replaceChildren(...(q ? foundView(q) : byPartView()).flat().filter(Boolean));
    rows.forEach((c, i) => { const el = grid.querySelector(c); if (el) el.scrollLeft = sx[i]; });
  }
  input.addEventListener("input", () => {
    if (!moveFilter.q.trim() && input.value.trim()) moveFilter.equip = "全部器械";  // 开始搜时器械从全部算起
    moveFilter.q = input.value; draw();
  });
  draw();
  // 回到这一页时停在上次选的部位：等这一页挂上去、排好版再挪
  let tries = 0;
  const centerSoon = () => { if (grid.isConnected && grid.offsetWidth) centerPart(); else if (++tries < 60) setTimeout(centerSoon, 30); };
  setTimeout(centerSoon, 0);
  view.append(
    h("div", { class: "av-sbar" }, h("label", { class: "search av-search" }, icon("search", "sm"), input), cancel),
    grid, myMovesBlock(lib));
}

function moveCard(x, video, open, best = null, q = "") {
  // 动作一行一个（§281 需求 3）：图（有视频放视频首帧；没图的用部位色浅底写首字）、名字、练哪、难度和器械，历史最佳有才显示
  const url = (x.gif?.own ? x.images?.[0] : x.gif || x.images?.[0])?.url;  // IronM 动作图封面用第 3 帧（§352）
  const pic = video ? h("span", { class: "av-pic av-vid" }, h("video", { src: `${videoUrl(x.id)}#t=0.5`, muted: true, playsinline: true, preload: "metadata", "aria-hidden": "true" }), icon("play", "xs"))
    : url ? h("img", { class: "av-pic", src: url, alt: "", loading: "lazy" })
      : h("span", { class: `av-nopic ${avHue(x.part)}` }, x.name.slice(0, 1));
  return pressable(h("div", { class: "av-row", "aria-label": `${x.name}，点开看做法` }, pic,
    h("span", { class: "av-mid" }, h("b", {}, avHl(x.name, q)), h("span", { class: "av-mu" }, avHl(x.muscles, q), q && !x.name.includes(q) && avSaid(x, q) ? ` · 也叫${avSaid(x, q)}` : null),
      h("span", { class: "av-meta" }, h("i", { class: `av-lv${x.level === "进阶" ? " adv" : ""}` }, x.level), h("span", {}, x.equipment.join("、")))),
    best ? h("span", { class: "av-best" }, h("b", {}, String(best.weight_kg), h("small", {}, "kg")), h("small", {}, "历史最佳")) : null), open);
}

// 部位卡的封面：有部位照片用照片；全身、有氧、拉伸放松（或照片没下好的部位）用这个部位一张动作图；都没有时只写字
function avCover(lib, pics, part) {
  if (lib.covers?.[part]) return { url: lib.covers[part].url };  // 自己画的部位图先用（§405），整张不裁、不署名
  const f = AV_COVER[part] || {};
  if (!f.move && pics[part]?.url) return { ...f, url: pics[part].url, credit: pics[part] };
  const x = (f.move && lib.exercises.find((e) => e.id === f.move)) || lib.exercises.find((e) => e.part === part && (e.images?.length || e.gif));
  const url = (x?.images?.[0] || x?.gif)?.url;
  if (!url) return {};
  return f.move && x.id === f.move ? { ...f, url } : { url, draw: true };
}
function avCoverImg(c) {
  const st = c.pos ? `object-position:${c.pos}${c.s ? `;transform:scale(${c.s});transform-origin:${c.o}` : ""}` : null;
  return h("img", { src: c.url, alt: "", loading: "lazy", style: st, title: c.credit ? `照片：${[c.credit.author, c.credit.license].filter(Boolean).join("，")}` : null });
}
// 一排能横滑的部位卡：部位名和"N 个动作"，选中的描边写"正在看"
function avStrip(lib, pics, byPart, sel, pick) {
  return h("div", { class: "av-strip", role: "group", "aria-label": "选部位" }, lib.parts.map((p) => {
    const c = avCover(lib, pics, p), on = p === sel;
    return h("button", { class: `av-part ${avHue(p)}${c.draw ? " draw" : ""}${c.url ? "" : " bare"}${on ? " on" : ""}`, type: "button",
      "aria-pressed": String(on), "aria-label": `${p}，${byPart[p].length} 个动作`, onclick: () => pick(p) },
    c.url ? (c.draw ? h("span", { class: "av-frame" }, avCoverImg(c)) : [avCoverImg(c), h("span", { class: "av-shade" })])
      : h("span", { class: "av-mark" }, PART_MARK[p] || p[0]),
    on ? h("span", { class: "av-now" }, "正在看") : null,
    h("span", { class: "av-cap" }, h("b", {}, p), h("small", {}, `${byPart[p].length} 个动作`)));
  }));
}
// 器械胶囊：带个数，只列这些动作用得上的
function avChips(lib, list, sel, pick) {
  const items = [["全部器械", list.length], ...lib.equipment.map((e) => [e, list.filter((x) => x.equipment.includes(e)).length]).filter((x) => x[1] > 0)];
  return h("div", { class: "av-chips", role: "group", "aria-label": "按器械筛" }, items.map(([e, n]) =>
    h("button", { class: `av-chip${e === sel ? " on" : ""}`, type: "button", "aria-pressed": String(e === sel), onclick: () => pick(e) }, e, h("i", {}, String(n)))));
}
// 其他部位：一行一个，封面小图、部位名和个数、前几个动作名；点了切到那个部位
function avOthers(lib, pics, byPart, sel, pick) {
  return h("div", { class: "av-others" }, lib.parts.filter((p) => p !== sel).map((p) => {
    const c = avCover(lib, pics, p), xs = byPart[p];
    return pressable(h("div", { class: "av-o", "aria-label": `${p}，${xs.length} 个动作，点了切过去` },
      h("span", { class: `av-th ${avHue(p)}${c.draw ? " draw" : ""}` }, c.url ? avCoverImg(c) : h("b", {}, PART_MARK[p] || p[0])),
      h("span", { class: "av-om" }, h("b", {}, p, h("i", {}, `${xs.length} 个`)), h("small", {}, xs.slice(0, 4).map((x) => x.name).join("、"))),
      icon("chevron", "sm")), () => pick(p));
  }));
}
// 搜到的字包成 <mark>
// 按常见说法也搜得到（§328 需求 7）：不分大小写，不看空格和连字符
const avKey = (s) => String(s || "").toLowerCase().replace(/[\s\-'’·]+/g, "");
const avSaid = (x, q) => (x.says || []).concat(x.en || []).find((s) => avKey(s).includes(avKey(q))) || "";
const avMatch = (x, q) => `${x.name}${x.muscles}${x.part}`.includes(q) || !!avSaid(x, q);
function avHl(text, q) {
  if (!q || !text.includes(q)) return text;
  return text.split(q).flatMap((t, i) => (i ? [h("mark", {}, q), t] : [t]));
}

// 动作详情（§281 调了排法，内容照旧）：图、练哪、器械·难度·历史最佳三格、怎么做、要点、常见错误、太难就换／想加码／先留意、
// 加进今天、看排行榜上怎么评。best 为 undefined 时（器械页点进来、不知道记录）不放历史最佳那格
function exerciseSheet(x, note, has, admin, redraw, best) {
  const list = (items, cls, ic) => h("ul", { class: `av-pts ${cls}` }, items.map((t) => h("li", {}, h("span", { class: "av-pm" }, icon(ic, "xs")), h("span", {}, t))));
  const video = has.has(x.id)
    ? h("video", { class: "move-video", src: videoUrl(x.id), controls: true, playsinline: true, preload: "metadata" })
    : x.gif ? moveImages([x.gif]) : x.images?.length ? moveImages(x.images)
      : h("div", { class: `move-video empty-video p-${x.part}` }, h("span", { class: "cover-mark" }, PART_MARK[x.part] || x.part[0]), h("span", { class: "caption" }, "示范图和视频还在补充，先看下面的做法和要点"));
  const main = (x.hits?.main || []).map((m) => m.name);
  const isMain = (m) => main.some((n) => n && (m.includes(n) || n.includes(m)));
  const fact = (k, v, cls = "") => h("div", {}, h("span", {}, k), h("b", { class: cls }, v));
  const rk = h("small", {}, "看大家的评分和评论"), tier = h("span", { class: "av-tier" });
  if (!x.custom) {
    api(`/iron/api/rank/item?board=move&key=${encodeURIComponent(x.id)}`).then((d) => {
      const it = d.item;
      rk.textContent = it.rank ? `动作榜第 ${it.rank} · ${it.votes} 人评过` : it.votes ? `${it.votes} 人评过，还没上榜` : "还没人评，去评第一个";
      tier.replaceChildren(tierTag(d, it) || "");
    }).catch(() => {});
  }
  openSheet(x.name,
    h("div", { class: "av-hero" }, video, h("i", { class: `av-lv${x.level === "进阶" ? " adv" : ""}` }, x.level)),
    h("div", { class: "av-mus" }, h("em", {}, x.part), h("em", {}, "练哪"), x.muscles.split("、").map((m) => h("i", { class: isMain(m) ? "main" : "" }, m))),
    x.says?.length ? h("p", { class: "caption av-aka" }, `也叫：${x.says.slice(0, 4).join("、")}`) : null,
    h("div", { class: `av-facts${best === undefined ? " two" : ""}` }, fact("器械", x.equipment.join("、")), fact("难度", x.level),
      best === undefined ? null : best ? h("div", {}, h("span", {}, "历史最佳"), h("b", { class: "hot" }, String(best.weight_kg), h("small", {}, "kg")))
        : fact("历史最佳", "还没练过", "none")),
    x.ironm ? followFrames(x)
      : h("div", { class: "av-sec" }, h("h3", {}, "怎么做"), h("ol", { class: "av-steps" }, x.steps.map((t, i) => h("li", {}, h("span", { class: "av-sn" }, String(i + 1)), h("span", {}, t))))),
    h("div", { class: "av-sec" }, h("h3", {}, "要点"), list(x.cues, "ok", "check")),
    h("div", { class: "av-sec" }, h("h3", {}, "常见错误"), list(x.mistakes, "bad", "x")),
    h("div", { class: "av-swap" },
      x.easier ? h("p", {}, h("span", {}, "太难就换"), h("b", {}, x.easier)) : null,
      x.harder ? h("p", {}, h("span", {}, "想加码"), h("b", {}, x.harder)) : null,
      x.avoid ? h("p", {}, h("span", {}, "先留意"), h("b", {}, x.avoid)) : null),
    h("button", { class: "btn block", type: "button", onclick: () => startLive({ exercises: [x.name] }) }, icon("plus", "sm"), liveNow ? "加到这次训练" : "加进今天"),
    x.custom ? null : h("a", { class: "av-rk", href: itemHref("move", x.id) },
      h("span", { class: "av-rk-t" }, h("b", {}, "看排行榜上怎么评"), rk), tier, icon("chevron", "sm")),
    h("div", { class: "btn-row" },
      h("button", { class: "btn ghost", type: "button", onclick: () => askCoach(`${x.name}我没看懂，请用大白话、打个比方再给我讲讲怎么做，最容易做错的地方是什么`) }, icon("coach", "sm"), "没看懂？讲简单点"),
      h("button", { class: "btn ghost", type: "button", onclick: () => askCoach(`${x.name}有什么替代动作？按我的器械和身体情况选`) }, "换个动作")),
    h("p", { class: "caption" }, note));  // 管理员上传视频的入口先不放（§231），videoAdmin 和接口留着
}

// 跟着图做（§352 需求 2）：IronM 三帧一帧一行，原步骤分到帧下；图上没画的返回步骤单独一行"回来"；用力格按帧加深，换边动作三格全亮
function followFrames(x) {
  const f = x.ironm;
  return h("div", { class: "av-sec" }, h("h3", {}, "跟着图做"),
    h("div", { class: "fw-list" }, f.frames.map((src, i) => h("div", { class: "fw-row" },
      h("img", { src, alt: `${x.name}：${f.labels[i]}`, loading: "lazy" }),
      h("div", { class: "fw-t" },
        h("div", { class: "fw-hd" }, h("b", {}, h("span", { class: "fw-n" }, String(i + 1)), f.labels[i]),
          h("span", { class: "fw-force", "aria-label": `用力 ${f.alt ? 3 : i + 1} 格，共 3 格` }, "用力", [0, 1, 2].map((k) => h("i", { class: f.alt || k <= i ? "on" : "" })))),
        h("p", { class: "fw-cap" }, f.captions[i]),
        f.at[i].length ? h("ul", {}, f.at[i].map((k) => h("li", {}, x.steps[k]))) : null)))),
    f.back != null ? h("p", { class: "fw-back" }, h("b", {}, "回来"), h("span", {}, x.steps[f.back])) : null,
    h("p", { class: "caption" }, "图上颜色越深，那块肌肉越用力"));
}

// 动作配图（来自 wger、Everkinetic，CC BY-SA）：起止两张并排，下面署名（spec [2026-10-23] §32）；合成的动图单张放，注明合成（§144）；自己画的不署名（§403）
function moveImages(images) {
  const link = (text, href) => (href ? h("a", { href, target: "_blank", rel: "noopener noreferrer" }, text) : h("span", {}, text));
  const im = images[0];
  return h("figure", { class: "move-figure" },
    h("div", { class: `move-frames n${images.length}` }, images.map((x, i) => h("img", { class: x.own ? "own" : null, src: x.url, alt: x.made || x.own ? "动作演示" : i ? "动作结束" : "动作开始", loading: "lazy" }))),
    im.own ? null : h("figcaption", { class: "caption" }, im.made ? "动图：" : "图：", link(im.author, im.author_url), im.made ? ` · ${im.made}` : "", " · 来自 ", link(im.site || "wger", im.page), " · ", link(im.license, im.license_url)));
}

// 管理员：给动作上传、更换、删除官方视频。暂时不在页面上（§231），接口保留，以后要用时放回动作详情
function videoAdmin(x, has, redraw) {
  const bar = progressBar();
  const msg = h("div", { class: "muted", role: "status" });
  const zone = picker({ accept: VIDEO_EXT, maxBytes: 200 * MB, multiple: false, hint: "MP4、WebM、MOV，不超过 200MB；只用自己拍的或有授权的视频",
    onPick: async (ok, bad) => {
      if (bad.length) { msg.className = "error"; msg.textContent = bad.join("；"); return; }
      if (!ok.length) return;
      const form = new FormData(); form.append("file", ok[0]);
      msg.className = "muted"; msg.textContent = "上传中…";
      try {
        await send(videoUrl(x.id), form, (p) => bar.set(p));
        has.add(x.id); msg.textContent = "已上传"; closeSheet(); redraw();
      } catch (err) { msg.className = "error"; msg.textContent = err.message; }
    } });
  const del = has.has(x.id) ? h("button", { class: "btn danger block", type: "button", onclick: async () => {
    if (!del.dataset.sure) { del.dataset.sure = "1"; del.textContent = `再点一次，删除「${x.name}」的视频`; return; }
    try { await api(videoUrl(x.id), { method: "DELETE" }); has.delete(x.id); closeSheet(); redraw(); }
    catch (err) { msg.className = "error"; msg.textContent = err.message; }
  } }, "删除视频") : null;
  return h("div", { class: "admin-box" }, h("h3", {}, has.has(x.id) ? "管理员：更换视频" : "管理员：上传视频"), zone, bar.el, msg, del);
}

// ---- 饮食：饮食记录（照片 + 描述）、推荐这一餐、减脂餐、今日目标（spec [2026-10-23] §13）----------------
const MEAL_KINDS = ["早餐", "午餐", "晚餐", "加餐", "夜宵", "练前", "练后"];
const APPETITES = ["清淡", "正常", "很饿"];
const SCENES = ["全部", "外卖", "食堂", "便利店", "自己做"];
const foodState = { kind: null, appetite: "正常", scene: "全部" };
function mealKindNow() {
  const hr = new Date().getHours();
  return hr < 5 ? "夜宵" : hr < 10 ? "早餐" : hr < 11 ? "加餐" : hr < 14 ? "午餐" : hr < 17 ? "加餐" : hr < 21 ? "晚餐" : "夜宵";
}
const macroLine = (m) => `${Math.round(m.kcal)} 千卡 · 蛋白质 ${Math.round(m.protein_g)} 克 · 碳水 ${Math.round(m.carbs_g)} 克 · 脂肪 ${Math.round(m.fat_g)} 克`;

// 手机照片常常好几 MB：先缩到长边 1600 像素、存成 JPEG 再上传
async function shrinkPhoto(file) {
  try {
    const img = await createImageBitmap(file);
    const scale = Math.min(1, 1600 / Math.max(img.width, img.height));
    const canvas = h("canvas", { width: Math.round(img.width * scale), height: Math.round(img.height * scale) });
    canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
    return await new Promise((ok) => canvas.toBlob((b) => ok(b || file), "image/jpeg", 0.85));
  } catch { return file; }
}

// 饮食账单（§251，取代 §125、§248 的布局）：余额 → 今天吃的（底下一个「拍一顿」；下面常吃的一排）→ 一条时间线；
// 记一顿从底下拉出（§248 的那张表），改计划是一页（#home/eat-plan）
async function food(view) {
  const [day, m] = await Promise.all([api("/iron/api/meals"), metrics().then(byKey).catch(() => ({}))]);
  let today = day, plan = null;
  const budget = h("div"), line = h("div");
  const record = (opts = {}) => openMealForm(redraw, { ...opts, day: () => today });
  function redraw(d) {
    if (d) today = d;
    budget.replaceChildren(todayBudget(today, m, plan));
    line.replaceChildren(todayPlan(today, redraw, plan, record));
  }
  redraw(day);
  api("/iron/api/diet/plan").then((p) => { plan = p; redraw(); }).catch(() => {});
  const usual = h("div", { class: "dz-usual", hidden: true });
  api("/iron/api/meals/usual").then((r) => {  // 常吃的：点一下按现在这一餐记下
    if (!r.usual?.length) return;
    usual.hidden = false;
    usual.replaceChildren(h("span", { class: "dz-usual-lab" }, "常吃的"), ...r.usual.slice(0, 8).map((u) => h("button", { class: "dz-usual-chip", type: "button",
      onclick: async () => { const k = mealKindNow(); try { redraw(await api("/iron/api/meals/usual", { method: "POST", body: JSON.stringify({ id: u.id, kind: k }) })); flash(`记下了：${k} · ${u.name}`); } catch (err) { flash(err.message); } } },
      foodTile(u.name, u.image, "", "sm"), h("span", {}, u.name), h("small", { class: "num" }, String(Math.round(u.kcal))))));
  }).catch(() => {});
  // 只有一个按钮，停在底栏上面；手动记在里面（§555，和 App 一样）
  const acts = h("div", { class: "dock one" },
    h("button", { class: "btn", type: "button", onclick: () => record() }, icon("camera", "sm"), "拍一顿"));
  view.append(budget, dietReviewLine(),
    h("div", { class: "dz-head" }, h("h2", {}, "今天吃的"), h("a", { class: "link", href: "#home/eat-plan" }, "饮食计划")),
    usual, line, acts);
}

// 热量目标调整过（IronM 复盘里调的）：一行写明、能撤销（原来在今天吃的上面，§163）
function dietReviewLine() {
  const box = h("div", { class: "diet-review", hidden: true });
  api("/iron/api/diet/review").then((r) => {
    const c = r.current;
    if (!c) return;
    const undo = async () => { try { await api("/iron/api/diet/adjust/undo", { method: "POST" }); cache.metrics = null; render(); } catch (err) { box.append(h("p", { class: "error" }, err.message)); } };
    box.hidden = false;
    box.replaceChildren(
      h("div", { class: "dr-text" }, h("b", {}, `热量目标调整过 ${c.kcal > 0 ? "+" : "−"}${Math.abs(c.kcal)} 千卡`),
        h("small", {}, `${c.reason}（${md(c.since)}起）`)),
      h("button", { class: "link", type: "button", onclick: undo }, "撤销"));
  }).catch(() => {});
  return box;
}

// 计划里有、今天还没记过的那几顿（§251）
function planTodo(d, plan) {
  const set = plan?.sets?.[plan.today_set] || {};
  return (plan?.slots || MAIN_KINDS).filter((k) => set[k] && !set[k].missing && !d.meals.some((x) => x.kind === k)).map((k) => ({ kind: k, slot: set[k] }));
}

// 图鉴·食物（§121 需求 7）：在食物库里搜；没搜时一排常搜的词；点开看营养素、带着它记一餐
const FOOD_STARTERS = ["鸡蛋", "米饭", "鸡胸", "牛奶", "燕麦", "香蕉", "豆腐", "牛肉", "西兰花", "面条"];
// 图鉴食物栏"一口里有什么"（§282 需求 3–5）：每样东西一条三段色条，蛋白质、碳水、脂肪按每克 4、4、9 千卡折算各占多少热量。
// 色条永远满宽、只表示比例；页面上的千卡一律用数据标的数（折算出来的总数和标的对不上，不拿它当千卡写）
function swPct(p) {
  const v = [(p?.protein_g || 0) * 4, (p?.carbs_g || 0) * 4, (p?.fat_g || 0) * 9], s = v[0] + v[1] + v[2];
  if (!s) return null;
  const r = v.map((x) => Math.round((x / s) * 100));
  r[1] = Math.max(0, 100 - r[0] - r[2]);
  return r;
}
const SW_KEYS = [["p", "蛋白质"], ["c", "碳水"], ["f", "脂肪"]];
function swBar(p, big = false) {
  const r = swPct(p);
  if (!r) return null;
  return h("div", { class: `sw-bar${big ? " big" : ""}`, role: "img", "aria-label": `热量从哪来：${SW_KEYS.map(([, n], i) => `${n} ${r[i]}%`).join("，")}` },
    SW_KEYS.map(([k, n], i) => (r[i] ? h("i", { class: `sw-${k}`, style: `flex:${r[i]}` }, big && r[i] >= 14 ? `${n} ${r[i]}%` : null) : null)));
}
const swLine = (p) => { const r = swPct(p); return r ? h("small", { class: "sw-line" }, SW_KEYS.map(([k, n], i) => h("span", { class: `sw-t-${k}` }, `${n} ${r[i]}%`))) : null; };
const swLegend = () => h("div", { class: "sw-legend" }, h("b", {}, "色条：热量从哪来"), SW_KEYS.map(([k, n]) => h("span", {}, h("i", { class: `sw-${k}` }), n)));
// 三格：克数和占比（详情里）
function swGrid(p, g = 1) {
  const r = swPct(p);
  return h("div", { class: "sw-grid" }, SW_KEYS.map(([k, n], i) => {
    const key = ["protein_g", "carbs_g", "fat_g"][i], v = Math.round((p?.[key] || 0) * g * 10) / 10;
    return h("div", { class: `sw-cell sw-t-${k}` }, h("small", {}, h("i", { class: `sw-${k}` }), n), h("b", {}, String(v), h("small", {}, "克")), r ? h("small", {}, `占 ${r[i]}%`) : null);
  }));
}
// 一行：图、名字、小字、右边千卡；下面色条和三项百分比
const swRow = (cover, name, sub, kcal, p, open) => h("button", { class: "sw-row", type: "button", onclick: open },
  cover, h("span", { class: "sw-mid" }, h("span", { class: "sw-top" }, h("b", {}, name), h("span", { class: "sw-kc" }, String(kcal), h("small", {}, "千卡"))),
    sub ? h("small", { class: "sw-sub" }, sub) : null, swBar(p), swLine(p)));
let foodAtlasQ = "";
async function foodAtlas(view) {
  const input = h("input", { type: "search", placeholder: "搜食物：米饭、鸡胸肉、番茄炒蛋…", value: foodAtlasQ, "aria-label": "在食物库里搜" });
  const list = h("div", { class: "sw-list" });
  const starters = h("div", { class: "pills" }, FOOD_STARTERS.map((w) => h("button", { class: "pill", type: "button", onclick: () => { input.value = w; go(); } }, w)));
  let seq = 0, timer = 0;
  const go = async () => {
    foodAtlasQ = input.value.trim();
    const mine = ++seq;
    if (!foodAtlasQ) { list.replaceChildren(h("p", { class: "caption" }, "在常见食物库里搜，营养按每 100 克算（内容待审定）。")); return; }
    const r = await api(`/iron/api/foods?q=${encodeURIComponent(foodAtlasQ)}`).catch(() => null);
    if (mine !== seq) return;
    if (!r) { list.replaceChildren(h("p", { class: "muted" }, "食物库这次没读到，稍后再试。")); return; }
    list.replaceChildren(...(r.foods.length ? [
      h("div", { class: "sw-found" }, h("span", {}, "找到 ", h("b", {}, String(r.foods.length)), " 样"), h("small", {}, "千卡按每 100 克，连锁店按一份")), swLegend(),
      h("div", { class: "sw-box" }, r.foods.map((f) => { const one = f.chain?.sizes[f.chain.size];  // 连锁店按一份（§203）
        const p = one || f.per100;
        return swRow(foodTile(f.name, f.image, f.cat, "md"), [f.name, f.mine ? h("em", { class: "mine-tag" }, "我的") : null],
          one ? `连锁店 · 一份 ${one.g} 克` : `${f.cat ? `${f.cat} · ` : ""}一${f.unit || "份"}约 ${Math.round(f.unit_g || 100)} 克`,
          one ? one.kcal : p.kcal, p, () => f.mine ? myFoodSheet(f) : one ? chainSheet(f.chain, f.chain.size) : foodSheet(f)); }))]
      : [h("p", { class: "muted" }, "库里没找到，换个叫法试试。")]));
  };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(go, 200); });
  view.append(h("div", { class: "search" }, icon("search", "sm"), input), starters, list, myFoodsBlock());
  go();
}
// 食材详情（§282 需求 5）：大图、每 100 克千卡、满宽色条、三格克数和占比；吃了多少（按克加减）、合计、记进哪一餐
function foodSheet(f, ...extra) {
  const n = f.per100;
  let g = Math.max(10, Math.round(f.unit_g || 100)), kind = mealKindNow();
  const shown = h("b", { class: "sw-g" }), tot = h("div", { class: "sw-tot" });
  const upd = () => {
    shown.replaceChildren(String(g), h("small", {}, "克"));
    const k = (v) => Math.round(((v || 0) * g) / 10) / 10;
    tot.replaceChildren(h("small", {}, `吃 ${g} 克一共`),
      h("div", {}, [["千卡", Math.round((n.kcal * g) / 100)], ["蛋白质", k(n.protein_g)], ["碳水", k(n.carbs_g)], ["脂肪", k(n.fat_g)]].map(([t, v], i) =>
        h("span", { class: i ? `sw-t-${SW_KEYS[i - 1][0]}` : "" }, h("b", {}, String(v), i ? h("small", {}, "克") : null), h("small", {}, t)))));
  };
  const step = (d) => () => { g = Math.min(2000, Math.max(10, g + d)); upd(); };
  upd();
  const msg = h("p", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    go.disabled = true;
    try {
      await api("/iron/api/meals/foods", { method: "POST", body: JSON.stringify({ kind, foods: [{ name: f.name, food_id: f.id, grams: g, oil: "正常" }] }) });
      closeSheet(); flash(`记下了：${f.name} ${g} 克`);
    } catch (err) { msg.className = "error"; msg.textContent = err.message; go.disabled = false; }
  } }, "记下");
  openSheet(f.name,
    h("div", { class: "sw-hero" }, foodTile(f.name, f.image, f.cat, "hero")), imageCredit(f.image),
    h("p", { class: "sw-meta" }, `${f.cat ? `${f.cat} · ` : ""}一${f.unit || "份"}约 ${Math.round(f.unit_g || 100)} 克`),
    h("div", { class: "sw-card" }, h("div", { class: "sw-head" }, h("b", {}, String(n.kcal), h("small", {}, "千卡")), h("small", {}, "每 100 克")),
      h("p", { class: "sw-why" }, "热量从哪来 · 按三大营养素折算的比例"), swBar(n, true), swGrid(n)),
    h("div", { class: "sw-card" },
      h("div", { class: "qa-row" }, h("span", { class: "label" }, "吃了多少"),
        h("button", { class: "icon-btn", type: "button", "aria-label": "少 10 克", onclick: step(-10) }, "−"), shown,
        h("button", { class: "icon-btn", type: "button", "aria-label": "多 10 克", onclick: step(10) }, "+")),
      tot, h("div", { class: "kind-pick" }, h("span", { class: "caption" }, "记进哪一餐"), pills(MEAL_KINDS, kind, (v) => { kind = v; })), go, msg),
    ...extra);
}

// ---- 自定义（spec [2026-11-09] §198）：我的食物、我的动作、我的方案，放在食物、动作、方案页最下面；只有自己能看到 ----
// 一块"自定义 · 我的…"：读的时候先占位，读不到说读不到；卡片后面跟一张"添加"
function mineBlock(what, title, card, addCard, empty, extra = null) {
  const box = h("section", { class: "mine-block" }, h("div", { class: "section-head" }, h("h2", {}, "自定义 · ", title)), h("p", { class: "muted" }, "正在读…"));
  const load = async () => {
    const r = await api(`/iron/api/mine/${what}`).catch(() => null);
    if (!r) { box.replaceChildren(box.firstChild, h("p", { class: "muted" }, "这次没读到，稍后再试。")); return; }
    box.replaceChildren(box.firstChild, h("div", { class: "mine-grid" }, ...r.items.map((x) => card(x, load)), addCard(load)),
      r.items.length ? null : h("p", { class: "caption" }, empty), extra ? extra(load, r.items) : null);
  };
  load();
  return box;
}
const mineAdd = (label, sub, onclick) => h("button", { class: "mine-card add", type: "button", onclick },
  h("span", { class: "mc-ic" }, icon("plus")), h("b", {}, label), h("small", {}, sub));
// 表单重做（§232）用的三样：大数字格（上面名字、下面数字加单位，点整格都能填）、带单位的小格、最上面的预览
const numTile = (label, input, unit) => h("label", { class: "fm-tile" }, h("span", { class: "fm-k" }, label),
  h("span", { class: "fm-v" }, input, h("small", {}, unit)));
const unitBox = (input, unit, cls = "") => h("span", { class: `fm-unit ${cls}`.trim() }, input, unit ? h("small", {}, unit) : null);
const fmPreview = (cover, title, sub, ...extra) => h("div", { class: "fm-preview" }, cover,
  h("div", { class: "fm-pv-main" }, title, sub, extra));
// 配一张图（§233）：预览里的方块就是入口，点它选一张或现拍，先缩小留着，条目存好以后再传；能换、能去掉
const minePhotoUrl = (what, id) => `/iron/api/mine/${what}/${encodeURIComponent(id)}/photo`;
function coverPick(cover, url) {
  const pic = { blob: null, removed: false };
  const input = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", class: "sr-only", "aria-label": "配一张图" });
  const shot = h("span", { class: "fm-shot", hidden: !url });
  const msg = h("small", { class: "fm-pic-msg", role: "status" });
  const off = h("button", { class: "link fm-pic-off", type: "button", hidden: !url, onclick: () => {
    pic.blob = null; pic.removed = !!url; shot.hidden = true; shot.replaceChildren(); off.hidden = true; msg.textContent = "";
  } }, "去掉图");
  if (url) authedImg(url, shot, "");
  input.addEventListener("change", async () => {
    const f = input.files[0]; input.value = "";
    if (!f) return;
    if (!/^image\/(jpeg|png|webp)$/.test(f.type)) { msg.textContent = "图片只支持 JPG、PNG、WebP"; return; }
    const b = await shrinkPhoto(f);
    if (b.size > 5 * MB) { msg.textContent = "图太大了，换一张试试"; return; }
    pic.blob = b; pic.removed = false; msg.textContent = "";
    shot.hidden = false; shot.replaceChildren(h("img", { src: URL.createObjectURL(b), alt: "" })); off.hidden = false;
  });
  pic.el = h("label", { class: "fm-pick" }, input, cover, shot, h("span", { class: "fm-cam", "aria-hidden": "true" }, icon("camera", "xs")));
  pic.off = off; pic.msg = msg;
  // 条目存好以后：选了新图就传，点过"去掉图"就删；没成返回一句话，条目照样算存好了
  pic.sync = async (what, id) => {
    try {
      if (pic.blob) { const form = new FormData(); form.append("photo", pic.blob, "photo.jpg"); await send(minePhotoUrl(what, id), form); }
      else if (pic.removed) await api(minePhotoUrl(what, id), { method: "DELETE" });
      return "";
    } catch (err) { return `存好了，图没传上：${err.message}`; }
  };
  return pic;
}
// 卡片上的小图、详情里的大图：有图才用，没图的照旧色块
const mineShot = (what, x, cls = "mc-cover shot") => { const box = h("span", { class: cls }); authedImg(minePhotoUrl(what, x.id), box, ""); return box; };
const numIn = (v, min, max, step, label, drag) => scrub(h("input", { type: "number", inputmode: "decimal", min: String(min), max: String(max), step: String(step), value: v == null ? "" : String(v), "aria-label": label }), { step: drag });
const delBtn = (what, id, reload, label = "删掉") => twoStep(label, "确认删掉？", async (b) => {
  try { await api(`/iron/api/mine/${what}/${encodeURIComponent(id)}`, { method: "DELETE" }); closeSheet(); flash("删掉了"); reload(); }
  catch (err) { b.textContent = err.message; }
}, "btn quiet small");

// 我的食物：名字、一份多少克、每 100 克的热量和三大营养素；对不上时提示（照样能存）
function myFoodsBlock() {
  return mineBlock("foods", "我的食物",
    (f, load) => h("button", { class: "mine-card", type: "button", onclick: () => myFoodSheet(f, load) },
      f.photo ? mineShot("foods", f) : foodTile(f.name, null, "", "sm"), h("b", {}, f.name), h("small", {}, `${f.per100.kcal} 千卡 · 蛋白质 ${f.per100.protein_g} 克 / 100 克`)),
    (load) => mineAdd("添加食物", "包装上的营养表照着填", () => myFoodEdit(null, load)),
    "常吃但库里没有的（自己做的、某个牌子的），照包装上的营养表加进来，以后搜得到、一点就能记。");
}
function myFoodSheet(f, reload = () => render()) {
  foodSheet(f, f.photo ? mineShot("foods", f, "fm-big") : null, f.warning ? h("p", { class: "msg-note" }, f.warning) : null,
    h("div", { class: "btn-row" },
      h("button", { class: "btn quiet small", type: "button", onclick: () => myFoodEdit(f, reload) }, icon("edit", "sm"), "改"),
      delBtn("foods", f.id, reload)),
    h("p", { class: "caption" }, "自己加的，只有你能看到；营养按你填的算。"));
}
const kcalOff = (p) => {  // 和服务端一样：蛋白质、碳水 ×4，脂肪 ×9，差两成以上提示
  const calc = p.protein_g * 4 + p.carbs_g * 4 + p.fat_g * 9;
  return Math.max(calc, p.kcal) >= 20 && Math.abs(p.kcal - calc) > 0.2 * Math.max(calc, p.kcal) ? Math.round(calc) : null;
};
function myFoodEdit(f, reload) {
  const name = h("input", { type: "text", maxlength: "20", placeholder: "名字，比如某牌子蛋白粉", value: f?.name || "", "aria-label": "食物名字" });
  const unit = h("input", { type: "text", maxlength: "6", placeholder: "份", value: f?.unit || "份", "aria-label": "一份叫什么", class: "short" });
  const ug = numIn(f?.unit_g ?? 100, 1, 2000, 1, "一份多少克", 5);
  const p = f?.per100 || {};
  const kc = numIn(p.kcal, 0, 900, 1, "每 100 克热量"), pr = numIn(p.protein_g, 0, 100, 0.1, "每 100 克蛋白质");
  const cb = numIn(p.carbs_g, 0, 100, 0.1, "每 100 克碳水"), ft = numIn(p.fat_g, 0, 100, 0.1, "每 100 克脂肪");
  const note = h("p", { class: "msg-note", hidden: true });
  const read = () => ({ kcal: Number(kc.value), protein_g: Number(pr.value) || 0, carbs_g: Number(cb.value) || 0, fat_g: Number(ft.value) || 0 });
  const check = () => {
    const off = kc.value !== "" ? kcalOff(read()) : null;
    note.hidden = off == null;
    if (off != null) note.textContent = `数对不上：按三大营养素算每 100 克约 ${off} 千卡，再看看包装（照样能存）`;
  };
  for (const x of [kc, pr, cb, ft]) x.addEventListener("input", check);
  const msg = h("p", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    const bad = (t) => { msg.className = "error"; msg.textContent = t; };
    if (!name.value.trim()) return bad("起个名字");
    if (kc.value === "") return bad("填一下每 100 克多少千卡");
    const body = { name: name.value.trim(), unit: unit.value.trim() || "份", unit_g: Number(ug.value) || 100, per100: read() };
    go.disabled = true;
    try {
      const r = await api(f ? `/iron/api/mine/foods/${encodeURIComponent(f.id)}` : "/iron/api/mine/foods", { method: f ? "PUT" : "POST", body: JSON.stringify(body) });
      const warn = await pic.sync("foods", r.item.id);
      closeSheet(); flash(warn || "存好了"); reload();
    }
    catch (err) { bad(err.message); go.disabled = false; }
  } }, "保存");
  // 预览（§232）：名字、一份多少克多少千卡、三大营养素各占热量多少的细条；边填边变
  const pvCover = h("span", { class: "fm-cover" }), pvName = h("b", {}), pvSub = h("small", {});
  const pvBar = h("div", { class: "fm-macro", hidden: true });
  const pic = coverPick(pvCover, f?.photo ? minePhotoUrl("foods", f.id) : null);
  const preview = () => {
    const nm = name.value.trim(), m = read(), g = Number(ug.value) || 100;
    pvCover.textContent = nm ? nm[0] : "食";
    pvName.textContent = nm || "新食物";
    pvSub.textContent = `一${unit.value.trim() || "份"} ${g} 克${kc.value !== "" ? ` · ${Math.round((m.kcal * g) / 100)} 千卡` : ""}`;
    const parts = [["p", m.protein_g * 4], ["c", m.carbs_g * 4], ["f", m.fat_g * 9]], sum = parts.reduce((a, [, v]) => a + v, 0);
    pvBar.hidden = !sum;
    pvBar.replaceChildren(...(sum ? parts.filter(([, v]) => v > 0).map(([k, v]) => h("i", { class: `fm-${k}`, style: `flex:${v}` })) : []));
  };
  for (const x of [name, unit, ug, kc, pr, cb, ft]) x.addEventListener("input", preview);
  check(); preview();
  openSheet(f ? "改我的食物" : "添加食物", fmPreview(pic.el, pvName, pvSub, pvBar, pic.off, pic.msg), name,
    h("div", { class: "fm-serving" }, h("span", {}, "一"), unitBox(unit, "", "word"), h("span", {}, "="), unitBox(ug, "克")),
    h("div", { class: "fm-group" }, h("h3", {}, "每 100 克"),
      h("div", { class: "fm-tiles" }, numTile("热量", kc, "千卡"), numTile("蛋白质", pr, "克"), numTile("碳水", cb, "克"), numTile("脂肪", ft, "克"))),
    note, go, msg, h("p", { class: "caption" }, "包装上写每份的，换算成每 100 克再填"));
}

// 我的动作：名字、部位、器械、怎么记（力量 / 计时 / 有氧）、要点
const MOVE_MODES = [["strength", "力量：重量 × 次数"], ["timed", "计时：记秒数"], ["cardio", "有氧：记时长"]];
const modeWord = (m) => (MOVE_MODES.find(([k]) => k === m) || MOVE_MODES[0])[1];
let myMovesCache = null;  // 训练中"加动作"用；改过就清掉
async function myMoves(force = false) {
  if (!myMovesCache || force) myMovesCache = await api("/iron/api/mine/moves").then((r) => r.items).catch(() => []);
  return myMovesCache;
}
function myMovesBlock(lib) {
  return mineBlock("moves", "我的动作",
    (x, load) => pressable(h("div", { class: "mine-card", "aria-label": `${x.name}，点开看` },
      x.photo ? mineShot("moves", x) : h("span", { class: `mc-cover p-${x.part}` }, PART_MARK[x.part] || x.part[0]), h("b", {}, x.name), h("small", {}, `${x.part} · ${x.equipment.slice(0, 2).join("、")}`)), () => myMoveSheet(x, lib, load)),
    (load) => mineAdd("添加动作", "库里没有的器械、变式", () => myMoveEdit(null, lib, load)),
    "健身房里特别的器械、自己常练的变式，加进来以后自由训练和训练中都能加。");
}
function myMoveSheet(x, lib, reload) {
  openSheet(x.name, x.photo ? mineShot("moves", x, "fm-big") : null,
    h("div", { class: "tags" }, chip(x.part), ...x.equipment.map((e) => chip(e)), chip(modeWord(x.mode))),
    x.note ? h("div", {}, h("h3", {}, "要点"), h("p", {}, x.note)) : null,
    h("button", { class: "btn block go", type: "button", onclick: () => startLive({ exercises: [x.name] }) }, icon("play", "sm"), liveNow ? "加到这次训练" : "开始练这个"),
    h("div", { class: "btn-row" },
      h("button", { class: "btn quiet small", type: "button", onclick: () => myMoveEdit(x, lib, reload) }, icon("edit", "sm"), "改"),
      delBtn("moves", x.id, () => { myMovesCache = null; reload(); })),
    h("p", { class: "caption" }, "自己加的，只有你能看到。已经练过、排进方案的，删掉后记录里照旧显示名字。"));
}
function myMoveEdit(x, lib, reload) {
  const st = { part: x?.part || null, equipment: new Set(x?.equipment || []), mode: x?.mode || "strength" };
  const name = h("input", { type: "text", maxlength: "20", placeholder: "名字，比如史密斯机臀推", value: x?.name || "", "aria-label": "动作名字" });
  const note = h("textarea", { rows: "3", maxlength: "200", placeholder: "要点（可不填），比如顶峰停一秒" });
  note.value = x?.note || "";
  const msg = h("p", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    const bad = (t) => { msg.className = "error"; msg.textContent = t; };
    if (!name.value.trim()) return bad("起个名字");
    if (!st.part) return bad("选一个部位");
    if (!st.equipment.size) return bad("至少选一样器械（不用器械选自重）");
    const body = { name: name.value.trim(), part: st.part, equipment: [...st.equipment], mode: st.mode, note: note.value.trim() };
    go.disabled = true;
    try {
      const r = await api(x ? `/iron/api/mine/moves/${encodeURIComponent(x.id)}` : "/iron/api/mine/moves", { method: x ? "PUT" : "POST", body: JSON.stringify(body) });
      const warn = await pic.sync("moves", r.item.id);
      myMovesCache = null; closeSheet(); flash(warn || "存好了"); reload();
    }
    catch (err) { bad(err.message); go.disabled = false; }
  } }, "保存");
  // 预览（§232）：按部位着色的方块、名字、部位和器械和怎么记；边填边变
  const pvCover = h("span", { class: "fm-cover" }), pvName = h("b", {}), pvSub = h("small", {});
  const pic = coverPick(pvCover, x?.photo ? minePhotoUrl("moves", x.id) : null);
  const preview = () => {
    pvCover.className = `fm-cover${st.part ? ` mark p-${st.part}` : ""}`;
    pvCover.textContent = st.part ? PART_MARK[st.part] || st.part[0] : "动";
    pvName.textContent = name.value.trim() || "新动作";
    pvSub.textContent = st.part || st.equipment.size
      ? [st.part, [...st.equipment].slice(0, 2).join("、"), modeWord(st.mode).split("：")[1]].filter(Boolean).join(" · ") : "选部位和器械";
  };
  name.addEventListener("input", preview);
  // 怎么记：一行三格，每格两行字（力量 / 重量 × 次数）
  const modes = h("div", { class: "fm-modes", role: "radiogroup", "aria-label": "怎么记" });
  const drawModes = () => modes.replaceChildren(...MOVE_MODES.map(([k, w]) => {
    const [big, small] = w.split("：");
    return h("button", { type: "button", role: "radio", class: st.mode === k ? "on" : "", "aria-checked": String(st.mode === k),
      onclick: () => { st.mode = k; drawModes(); preview(); } }, h("b", {}, big), h("small", {}, small));
  }));
  drawModes(); preview();
  openSheet(x ? "改我的动作" : "添加动作", fmPreview(pic.el, pvName, pvSub, pic.off, pic.msg), name,
    h("div", { class: "st-row" }, h("span", { class: "label" }, "部位"),
      choice(lib.parts.map((p) => [p, [h("i", { class: `fm-dot mark p-${p}` }), p]]), (k) => st.part === k, (k) => { st.part = k; preview(); })),
    h("div", { class: "st-row" }, h("span", { class: "label" }, "器械（可多选）"),
      choice(lib.equipment.map((e) => [e, e]), (k) => st.equipment.has(k), (k) => { if (!st.equipment.delete(k)) st.equipment.add(k); preview(); })),
    h("div", { class: "st-row" }, h("span", { class: "label" }, "怎么记"), modes),
    note, go, msg, h("p", { class: "caption" }, "动作库里已经有的不用加，直接用库里的"));
}

// 我的方案：存下的训练计划；新建（周一到周日选哪几天、每天的动作和组数）、把现在的计划存一份、用这套（能撤销）
const planDaysLine = (p) => `每周 ${p.sessions.length} 天 · ${p.sessions.map((s) => weekdayName(s.day)).join("、")}`;
// 从视频生成方案（spec [2026-10-23] §200，第一步：视频转文字）：传一个博主讲方案的视频，服务器取出声音转成按句带时间的文字；
// 转写在后台，离开页面再回来看得到进度；视频和声音转完就删，文字只存给自己。下一步按这些文字生成原版和按你改过的方案。
// §283：页面上只说在读视频，不露出转文字这一步
const VT_STATE = { queued: "排队中，前面还有人", audio: "正在读视频…", text: "正在读视频" };
const vtTried = new Set();  // 这次打开页面已经自动发起过的；出错过的由服务端记着（plan_failed，§332 需求 11），刷新后也不自动再出
const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;
function videoTextBlock() {
  // 特色卡（11-09 放到方案页最上面）：标题区固定，下面是上传、进度、等着生成方案的
  // §282 需求 6、§283：标题下面写清三步（传视频、出方案、IronM 按你调整），不露出转文字这一步
  const head = h("div", { class: "vt-top" }, h("div", { class: "vt-head" }, h("span", { class: "vt-ic" }, icon("clapper")),
    h("div", {}, h("h2", {}, "跟着博主练"), h("p", { class: "vt-lede" }, "博主讲的训练，帮你整理成计划"))),
    h("div", { class: "pk-steps" }, [["upload", "传视频", "博主讲训练的那段"], ["note", "出方案", "先整理博主原版"], ["coach", "IronM 调整", "按你的器械、伤病改"]].map(([ic, t, s], i) =>
      [i ? h("i", { class: "pk-arrow", "aria-hidden": "true" }, icon("chevron", "xs")) : null, h("span", {}, icon(ic, "sm"), h("b", {}, t), h("small", {}, s))])));
  const box = h("section", { class: "vt-block vt-feature" }, head, h("p", { class: "muted" }, "正在读…"));
  let watching = null, timer = 0, note = null;
  const load = async () => {
    clearTimeout(timer);
    const r = await api("/iron/api/video-text").catch(() => null);
    if (!r) { box.replaceChildren(box.firstChild, h("p", { class: "muted" }, "这次没读到，稍后再试。")); return; }
    if (watching && !r.job) {  // 刚才在转的那个不见了：转好了就在列表里，不在就是中断了
      if (!r.items.some((x) => x.id === watching)) note = errLine(new Error("视频没读完，再传一次"));
      watching = null;
    }
    if (r.job?.state === "failed") { note = errLine(new Error(r.job.error || "这次没读成，再传一次")); watching = null; }
    else if (r.job) watching = r.job.id;
    const pj = r.plan_job;  // 生成方案（§201）
    if (pj?.state === "failed") note = errLine(new Error(pj.error || "这次没整理出来"));
    let making = pj && pj.state !== "failed" ? r.items.find((x) => x.id === pj.id) : null;
    // §283：读完不用再点，自动开始出方案（一次一个；出过错、发起过的不再自动发）
    const next = !making && !(r.job && r.job.state !== "failed") ? r.items.find((x) => !x.planned && !x.plan_failed && !vtTried.has(x.id) && !(pj?.state === "failed" && pj.id === x.id)) : null;
    if (next) {
      vtTried.add(next.id);
      try { await api(`/iron/api/video-text/${encodeURIComponent(next.id)}/plan`, { method: "POST", body: "{}" }); making = next; }
      catch (err) { note = errLine(err); }
    }
    const dots = () => h("span", { class: "typing" }, h("i"), h("i"), h("i"));
    const status = r.job && r.job.state !== "failed"
      ? h("div", { class: "vt-status", role: "status" }, dots(),
        h("span", {}, `「${r.job.name}」${VT_STATE[r.job.state] || "正在处理"}${r.job.state === "text" ? ` ${Math.round((r.job.progress || 0) * 100)}%` : ""}`))
      : making ? h("div", { class: "vt-status", role: "status" }, dots(), h("span", {}, `「${making.name}」${VP_STEP[pj?.id === making.id ? pj.step : ""] || "正在出方案…"}`))
      : null;
    box.replaceChildren(box.firstChild,
      r.available ? uploadRow(r, load, (id) => { watching = id; note = null; }) : h("p", { class: "muted" }, "读视频的模型还没装好，暂时出不了方案。"),
      status, note,
      r.items.length ? h("h3", { class: "vt-sub" }, "你传的视频") : null,
      r.items.length ? h("div", { class: "mine-grid" }, ...r.items.map((x) => pressable(h("div", { class: `mine-card vt-card${x.planned ? " ready" : ""}` },
        h("b", {}, x.name), x.planned ? h("small", { class: "vt-ready" }, "方案好了，点开选存哪份") : h("small", {}, making?.id === x.id ? "正在出方案…" : x.plan_failed ? "上次没出成，点开再出" : "等着出方案"),
        x.poor ? h("small", { class: "vt-poor" }, "声音不清楚，方案可能不全") : null,
        h("small", {}, `视频 ${mmss(x.seconds)} · ${x.days_left <= 1 ? "明天自动删" : `${x.days_left} 天后自动删`}`)),
        () => (x.planned ? videoPlanSheet(x, load) : videoTextSheet(x, load, !!making)))))
      : null);
    if (((r.job && r.job.state !== "failed") || making) && box.isConnected) timer = setTimeout(load, 2000);
  };
  load();
  return box;
}
function vtFileSeconds(f) {  // 选文件时先在浏览器里读时长（§337 需求 11）；读不出（格式不认、超时）给 null，照常传、由服务端查
  return new Promise((resolve) => {
    const v = document.createElement("video");
    const url = URL.createObjectURL(f);
    const end = (secs) => { clearTimeout(timer); URL.revokeObjectURL(url); v.removeAttribute("src"); resolve(secs); };
    const timer = setTimeout(() => end(null), 5000);
    v.preload = "metadata"; v.muted = true;
    v.onloadedmetadata = () => end(Number.isFinite(v.duration) ? v.duration : null);
    v.onerror = () => end(null);
    v.src = url;
  });
}
function uploadRow(r, reload, started) {
  const msg = h("span", { class: "muted" });
  const input = h("input", { type: "file", accept: "video/*,audio/*,.mp4,.mov,.m4a,.mp3,.webm,.mkv", class: "sr-only", onchange: async (e) => {
    const f = e.currentTarget.files?.[0];
    e.currentTarget.value = "";
    if (!f) return;
    if (f.size > r.max_mb * 1024 * 1024) { msg.textContent = `视频太大了，最大 ${r.max_mb} MB`; return; }
    if (r.items.length >= r.limit) { msg.textContent = `最多存 ${r.limit} 条，先删掉几条不用的`; return; }
    label.classList.add("disabled"); input.disabled = true;
    const secs = await vtFileSeconds(f);  // §337 需求 11：太长的当场说，不白传
    if (secs && secs > r.max_minutes * 60) {
      msg.textContent = `这个视频 ${Math.ceil(secs / 60)} 分钟，最长 ${r.max_minutes} 分钟，剪短点再传`;
      label.classList.remove("disabled"); input.disabled = false; return;
    }
    const form = new FormData(); form.append("video", f, f.name);
    try {
      const body = await send("/iron/api/video-text", form, (p) => { msg.textContent = `正在上传 ${Math.round(p * 100)}%`; });
      started(body.job.id); reload();
    } catch (err) { msg.textContent = err.message; label.classList.remove("disabled"); input.disabled = false; }
  } });
  const label = h("label", { class: `btn block vt-pick${r.job && r.job.state !== "failed" ? " disabled" : ""}` }, input, icon("upload", "sm"), "选一个视频");
  if (r.job && r.job.state !== "failed") input.disabled = true;
  return h("div", { class: "vt-upload" }, label, h("small", { class: "muted" }, `最长 ${r.max_minutes} 分钟`), msg);
}
async function videoTextSheet(x, reload, busy = false) {
  // §283：还没出方案（或出错）时点开：只有"出方案"、时长和自动删、"删掉"；不显示转出来的文字
  const msg = h("div", { role: "status" });
  const make = h("button", { class: "btn block go", type: "button", disabled: busy, onclick: async () => {
    make.disabled = true; msg.replaceChildren();
    try { vtTried.add(x.id); await api(`/iron/api/video-text/${encodeURIComponent(x.id)}/plan`, { method: "POST", body: "{}" }); closeSheet(); reload(); }
    catch (err) { msg.replaceChildren(errLine(err)); make.disabled = false; }
  } }, busy ? "正在出另一个，好了再来" : "出方案");
  openSheet(x.name,
    h("p", { class: "lede" }, x.plan_failed ? "上次没出成，可以再出一次" : "出两份：博主原版，和 IronM 按你的情况调整的"),
    x.poor ? h("p", { class: "vp-look" }, "声音不清楚，方案可能不全") : null,
    make, msg,
    h("p", { class: "caption" }, `视频 ${mmss(x.seconds)} · ${x.days_left <= 1 ? "明天" : `${x.days_left} 天后`}自动删`),
    h("div", { class: "vt-actions" }, twoStep("删掉", "确认删掉？", async (b) => {
      try { await api(`/iron/api/video-text/${encodeURIComponent(x.id)}`, { method: "DELETE" }); closeSheet(); flash("删掉了"); reload(); }
      catch (err) { b.textContent = err.message; }
    }, "btn quiet small")));
}

// 生成的两份方案（§201）：博主原版（每项带出自第几秒和原话，没说的写"没说"）和按你改的（每处改动写为什么）；
// 勾选存哪份，"存好了"存进我的方案，"都不要了"不存；选完就删掉这段文字和结果。两份都不会自动换成当前计划。
const VP_STEP = { screen: "正在看视频画面…", original: "正在整理博主原版…", adapt: "正在按你的情况改…" };
function vpDays(sessions) {  // 内容一样的几天合成一行
  const groups = [];
  for (const s of sessions) {
    const key = JSON.stringify([s.name, s.items.map((x) => [x.exercise, x.sets, x.reps])]);
    const g = groups.find((y) => y.key === key);
    if (g) g.days.push(s.day); else groups.push({ key, days: [s.day], s });
  }
  return groups;
}
// §341 视频方案对照（12-02 定稿"动作图串"）：上面两串动作图，博主原版一串、按你调整一串，连线标出换了谁；
// 点哪串，下面列哪份的清单。改了的点开写"原：… → 你的：…"、因为、原话出自第几秒。
const VP_FIELD = { sets: "组数", reps: "次数", rest: "休息", load: "重量" };
const VP_KIND = { add: "加", swap: "换", edit: "改", remove: "删" };
const VP_BEAD = 56, VP_GAP = 4;  // 串里一颗的宽、间距（连线按这个算位置）
const svgBox = (cls, markup) => { const el = h("span", { class: cls }); el.innerHTML = markup; return el; };  // 只放代码拼的图形（数和固定字），不放用户文字
const vpShort = (name) => String(name || "").replace(/（.*?）/g, "");
function vpBead(name, cls = "vp-bead") {  // 有动作图放图，没有放名字首字
  const url = exImg(cache.exercises, name);
  return url ? h("span", { class: cls }, h("img", { src: url, alt: name, loading: "lazy" }))
    : h("span", { class: `${cls} vp-letter`, "aria-label": name }, String(name || "").trim().slice(0, 1));
}
function vpNumbered(o) {  // 原版各项编号（1.1、1.2…），和 conflicts / diffs 的 no 对上
  const out = [];
  (o.raw.sessions || []).forEach((s, si) => (s.items || []).forEach((it, ii) => out.push({ no: `${si + 1}.${ii + 1}`, it })));
  return out;
}
const vpDiffAt = (a, day, i) => (a.diffs || []).find((d) => (d.slots || []).some(([dd, ii]) => dd === day && ii === i));
function vpCanRevert(o, d) {  // 后端对动作库里没有的原版动作不让单独换回（加的去掉总可以）
  if (d.kind === "add") return true;
  const it = vpNumbered(o).find((x) => x.no === d.no)?.it;
  return !(it && it.in_library === false);
}
function vpUnclearAt(o, unclear) {  // 听不清的时刻落在出现时刻不晚于它的最后一项
  const items = vpNumbered(o), m = new Map();
  for (const u of unclear || []) {
    let hit = null;
    for (const x of items) if ((x.it.t || 0) <= u.t) hit = x;
    if (hit) m.set(hit.no, u);
  }
  return m;
}
function vpReel(d, o, a, { sel, onSel, keep, band, stale }) {
  const items = vpNumbered(o), conf = new Set((d.conflicts || []).filter((c) => c.plan === (d.originals.indexOf(o))).map((c) => c.no));
  const unc = vpUnclearAt(o, d.unclear);
  const day0 = a?.plan?.sessions?.[0];
  const slot = (name, dot, t) => h("span", { class: "vp-slot" }, h("span", { class: "vp-pin" }, vpBead(name), dot),
    h("span", { class: "vp-sn" }, vpShort(name)), t != null ? h("time", {}, mmss(t)) : null);
  const strip = (kids, n) => h("div", { class: "vp-strip" }, n > 1 ? h("span", { class: "vp-thread", style: `width:${(n - 1) * (VP_BEAD + VP_GAP)}px` }) : null, kids);
  const origStrip = strip(items.map((x) => slot(x.it.exercise,
    conf.has(x.no) ? h("i", { class: "vp-dot", title: "说的和画面上不一样" }) : unc.has(x.no) ? h("i", { class: "vp-dot gold", title: "听不清" }) : null,
    x.it.t)), items.length);
  let link = null, mineStrip = null;
  if (day0) {
    const n = day0.items.length, srcs = (a.srcs || {})[String(day0.day)] || [];
    const width = Math.max(n, items.length) * (VP_BEAD + VP_GAP) - VP_GAP;
    const cx = (i) => i * (VP_BEAD + VP_GAP) + VP_BEAD / 2;
    const paths = [], pills = [];
    day0.items.forEach((it, i) => {
      const df = vpDiffAt(a, day0.day, i), no = srcs[i], j = no ? items.findIndex((x) => x.no === no) : -1;
      if (j >= 0) paths.push(`<path class="${df ? "on" : ""}" d="M${cx(j)} 0 C${cx(j)} 16 ${cx(i)} 16 ${cx(i)} 32"/>`);
      else if (df) paths.push(`<path class="is-add" d="M${cx(i)} 12 L${cx(i)} 32"/>`);
      if (df) pills.push(h("i", { class: `vp-kind${df.kind === "add" ? " is-add" : ""}`, style: `left:${cx(i)}px` }, VP_KIND[df.kind] || "改"));
    });
    link = h("span", { class: "vp-link", style: `width:${width}px` },
      svgBox("", `<svg width="${width}" height="32" viewBox="0 0 ${width} 32">${paths.join("")}</svg>`), pills);
    mineStrip = strip(day0.items.map((it) => slot(it.exercise, null, null)), n);
  } else {
    mineStrip = strip(items.map(() => h("span", { class: "vp-slot" }, h("span", { class: "vp-bead vp-empty" }))), 0);
  }
  const box = (k) => h("label", { class: "vp-keep", onclick: (e) => e.stopPropagation() },
    h("input", { type: "checkbox", checked: keep.get(k), onchange: (e) => keep.set(k, e.currentTarget.checked) }), "存这份");
  const ver = (k, title, sub, keepKey) => h("div", { class: `vp-ver ${k}${sel === k ? " on" : ""}${k === "mine" && stale ? " stale" : ""}` },
    h("div", { class: "vp-vh", role: "tab", tabindex: "0", "aria-selected": String(sel === k), onclick: () => onSel(k),
      onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSel(k); } } },
      h("b", {}, title), h("small", {}, sub), keepKey != null ? box(keepKey) : null));
  const orig = ver("orig", "博主原版", o.raw.title || "", d.originals.indexOf(o));
  const mine = ver("mine", "IronM 按你调整", a?.plan?.title || "", a ? "adapted" : null);
  // 一个能横着滑的框里放两串和连线，动作多时一起滑，上下对得齐
  const lane = h("div", { class: "vp-lane" }, h("div", { onclick: () => onSel("orig") }, origStrip),
    link || h("div", { style: "height:8px" }), h("div", { class: stale ? "vp-faded" : "", onclick: () => onSel("mine") }, mineStrip));
  return h("div", { class: "vp-reel", role: "tablist" }, orig, lane, mine, band);
}
function vpPicks(d, oi, onPick) {  // 说的和画面上写的不一样：就地二选一
  const items = vpNumbered(d.originals[oi]);
  return (d.conflicts || []).map((c, k) => [c, k]).filter(([c]) => c.plan === oi).map(([c, k]) => {
    const it = items.find((x) => x.no === c.no)?.it;
    const now = c.chosen || (String(c.value).includes(c.screen) ? "screen" : "said");
    return h("div", { class: "vp-conflict" },
      h("small", {}, it ? h("time", {}, mmss(it.t)) : null, h("b", {}, it?.exercise || c.exercise), ` 的${VP_FIELD[c.field] || "数"}，说的和画面上写的不一样`),
      h("div", { class: "vp-opts" }, [["said", "mic", `说的 ${c.said}`], ["screen", "file", `画面上 ${c.screen}`]].map(([use, ic, label]) =>
        h("button", { type: "button", class: `vp-opt${now === use ? " on" : ""}`, "aria-pressed": String(now === use),
          onclick: (e) => now !== use && onPick(k, use, e.currentTarget) }, icon(ic, "xs"), label))));
  });
}
function vpLook(d) {  // 请看一眼：听不清的排前面（串上点了金点），先露两条，其余点开
  const xs = [...[...(d.unclear || [])].sort((x, y) => x.t - y.t).map((u) => ({ t: `${mmss(u.t)} ${u.text}`, u: true })),
    ...(d.flags || []).filter((t) => !t.includes("画面上写的不一样")).map((t) => ({ t }))];
  if (!xs.length) return null;
  const el = h("div", { class: "vp-look" }, h("div", { class: "vp-look-h" }, icon("info", "sm"), h("b", {}, "请看一眼"), h("small", {}, `${xs.length} 条`)),
    h("ul", {}, xs.map((x, i) => h("li", { class: `${x.u ? "u" : ""}${i >= 2 ? " more" : ""}` }, x.t))));
  if (xs.length > 2) {
    const label = h("span", {}, `还有 ${xs.length - 2} 条`);
    el.append(h("button", { class: "vp-more", type: "button", "aria-expanded": "false", onclick: (e) => {
      const all = el.classList.toggle("all");
      label.textContent = all ? "收起" : `还有 ${xs.length - 2} 条`;
      e.currentTarget.setAttribute("aria-expanded", String(all));
    } }, label, icon("chevron", "xs")));
  }
  return el;
}
function vpOriginal(o, conflicts = []) {
  // §337 需求 10：数从画面上读的标出来；说的和画面上写的不一样时在上面二选一，这里写现在按哪个
  const raw = o.raw;
  const head = [raw.days_per_week ? `每周 ${raw.days_per_week} 次` : "每周练几次：没说",
    raw.goal && raw.goal !== "没说" ? `目标：${raw.goal}` : null].filter(Boolean).join(" · ");
  return h("div", { class: "vp-body" }, h("p", { class: "muted" }, head),
    o.filled?.length ? h("p", { class: "caption" }, o.filled.join("；")) : null,
    ...(raw.sessions || []).filter((s) => (s.items || []).length).map((s, si) => h("div", { class: "vp-day" }, h("b", {}, s.name),
      ...(s.items || []).map((it, ii) => {
        const no = `${si + 1}.${ii + 1}`;
        const seen = Object.entries(it.src || {}).filter(([, v]) => v === "screen").map(([k]) => VP_FIELD[k] || k);
        const c = conflicts.find((x) => x.no === no);
        return h("div", { class: "vp-item" }, h("div", { class: "vp-row" }, vpBead(it.exercise),
          h("div", { class: "vp-rb" }, h("div", { class: "vp-move" }, it.exercise),
            h("div", { class: "vp-spec" }, h("span", {}, `${it.sets ?? "组数没说"}${it.sets ? " 组" : ""} × ${it.reps || "次数没说"}`),
              it.load ? h("em", {}, it.load) : null, it.rest ? h("em", {}, `休息 ${it.rest}`) : null,
              it.in_library === false ? h("span", { class: "chip" }, "库里没有") : null,
              seen.length ? h("span", { class: "chip" }, `${seen.join("、")}是画面上写的`) : null),
            it.how ? h("small", { class: "muted" }, `推算：${it.how}`) : null,
            c ? h("small", { class: "vp-diff" }, `${VP_FIELD[c.field] || "数"}按${(c.chosen || "said") === "screen" ? "画面上写的" : "说的"}，在上面改`) : null,
            h("p", { class: "vp-quote" }, h("time", {}, mmss(it.t || 0)), `「${it.quote || ""}」`))));
      }))),
    ...(raw.notes || []).map((n) => h("p", { class: "vp-quote" }, h("time", {}, mmss(n.t || 0)), `${n.text}「${n.quote || ""}」`)));
}
function vpAdapted(a, o, onRevert = null) {
  // §337 需求 6、7：改了哪里由代码比出来；改了的行挂"换""加"，点开写"原：… → 你的：…"、因为、原话；能换回的才有"这项用原版"
  const diffs = a.diffs || [], items = vpNumbered(o);
  const why = (d) => d.why ? h("p", { class: "vp-why" }, h("b", {}, "因为"), d.why) : h("p", { class: "vp-why" }, "（没写理由）");
  const panel = (d) => {
    const it = items.find((x) => x.no === d.no)?.it;
    return h("div", { class: "vp-panel" },
      h("p", { class: "vp-fromto" }, d.kind === "add" ? "博主没有，加的" : [`原：${d.from} → 你的：`, h("b", {}, d.to)]),
      why(d), it?.quote ? h("p", { class: "vp-quote" }, h("time", {}, mmss(it.t || 0)), `「${it.quote}」`) : null,
      onRevert && vpCanRevert(o, d) ? h("button", { class: "btn quiet small", type: "button", onclick: (e) => onRevert(d, e.currentTarget) }, "这项用原版") : null);
  };
  const row = (name, spec, note, d) => {
    const item = h("div", { class: "vp-item" });
    item.append(h("div", { class: "vp-row" }, vpBead(name),
      h("div", { class: "vp-rb" }, h("div", { class: "vp-move" }, name), h("div", { class: "vp-spec" }, ...spec), note ? h("small", { class: "muted" }, note) : null),
      d ? h("button", { type: "button", class: `vp-tag${d.kind === "add" ? " is-add" : ""}`, "aria-expanded": "false", onclick: (e) => {
        e.currentTarget.setAttribute("aria-expanded", String(item.classList.toggle("open")));
      } }, VP_KIND[d.kind] || "改", icon("chevron", "xs")) : null), d ? panel(d) : null);
    return item;
  };
  const stuck = diffs.filter((d) => d.kind !== "add" && !vpCanRevert(o, d));
  const removed = diffs.filter((d) => d.kind === "remove");
  return h("div", { class: "vp-body" },
    a.goal ? h("p", { class: "caption" }, `按你的目标「${a.goal}」和条件改`) : null,
    a.same ? h("p", { class: "vp-same" }, "按你的条件不用改，和原版一样") : null,
    a.why_this ? h("p", { class: "muted" }, a.why_this) : null,
    stuck.length ? h("p", { class: "vp-hint" }, icon("info", "xs"), stuck.length === items.length
      ? `博主原版 ${items.length} 个动作，动作库里都没有，不能单独换回；想照博主的练，存原版那份`
      : `换掉的原版动作有 ${stuck.length} 个动作库里没有，不能单独换回；想照博主的练，存原版那份`) : null,
    ...vpDays(a.plan.sessions).map((g) => h("div", { class: "vp-day" },
      h("b", {}, `${g.days.map(weekdayName).join("、")} · ${g.s.name}（约 ${g.s.minutes} 分钟）`),
      ...g.s.items.map((it, i) => row(it.exercise, [h("span", {}, `${it.sets} 组 × ${it.reps}`), it.load ? h("em", {}, it.load) : null],
        it.note, vpDiffAt(a, g.s.day, i))))),
    removed.length ? h("div", { class: "vp-day" }, h("b", {}, "删掉的"), ...removed.map((d) => row(String(d.from || "").split(" ")[0], [h("s", {}, d.from)], "", d))) : null);
}
async function videoPlanSheet(x, reload, tab = "orig") {
  openSheet(x.name, h("p", { class: "muted" }, "正在读…"));
  let d;
  try { [d] = await Promise.all([api(`/iron/api/video-text/${encodeURIComponent(x.id)}/plan`), exercises().catch(() => null)]); }  // 动作图要动作库
  catch (err) { openSheet(x.name, errLine(err)); return; }
  vpShow(x, d, tab);
}
function vpShow(x, d, tab) {
  const base = `/iron/api/video-text/${encodeURIComponent(x.id)}/plan`;
  const post = (path, body) => api(base + path, { method: "POST", body: JSON.stringify(body) });
  const msg = h("div", { role: "status" });
  const done = async (body, b) => {
    b.disabled = true;
    try {
      const r = await api(`/iron/api/video-text/${encodeURIComponent(x.id)}/plan/save`, { method: "POST", body: JSON.stringify(body) });
      closeSheet(); flash(r.saved.length ? `存进我的方案了${r.moves.length ? `，还加了 ${r.moves.length} 个我的动作` : ""}` : "好的，都不要了"); render();
    } catch (err) { msg.replaceChildren(errLine(err)); b.disabled = false; }
  };
  const drop = twoStep("都不要了", "确认都不要？", (b) => done({ original: [], adapted: false }, b), "btn quiet small");
  const poor = x.poor ? h("p", { class: "vp-warn" }, "声音不清楚，方案可能不全") : null;
  if (d.status === "not_plan") {  // §337 需求 5：讲的是别的、讲吃的，说清楚
    const lede = d.kind === "diet" ? "暂时只支持训练计划" : d.about ? `这个视频讲的是${d.about}，没有能照着练的计划` : "这个视频讲的不是训练计划";
    openSheet(x.name, h("p", { class: "lede" }, lede), d.kind === "diet" && d.about ? h("p", { class: "muted" }, d.about) : null, poor, msg, h("div", { class: "vt-actions" }, drop));
    return;
  }
  const from = d.adapted_from || 0, many = d.originals.length > 1;
  const keep = new Map([...d.originals.map((_, i) => [i, true]), ["adapted", true]]);  // 存哪份：切串、切套时不丢勾选
  let sel = tab === "mine" ? "mine" : "orig", oi = from;
  const restart = async (b, path, body, note) => {  // 重出：后台跑，好了会通知
    b.disabled = true; msg.replaceChildren();
    try { await post(path, body); closeSheet(); flash(note); render(); }
    catch (err) { msg.replaceChildren(errLine(err)); b.disabled = false; }
  };
  const onPick = async (k, use, b) => {
    b.disabled = true;
    try { vpShow(x, await post("/pick", { conflict: k, use }), "orig"); }
    catch (err) { msg.replaceChildren(errLine(err)); b.disabled = false; }
  };
  const onRevert = async (diff, b) => {
    b.disabled = true;
    try { vpShow(x, await post("/revert", { diff: diff.id }), "mine"); flash("这项换回原版了"); }
    catch (err) { b.replaceWith(errLine(err)); }  // 过不了计划检查：说原因，不换
  };
  const save = h("button", { class: "btn go", type: "button", onclick: () => {
    const chosen = [...keep].filter(([, on]) => on).map(([k]) => k);
    if (!chosen.length) { msg.textContent = "勾一份再存，或者点「都不要了」"; return; }
    done({ original: chosen.filter((v) => v !== "adapted"), adapted: chosen.includes("adapted") }, save);
  } }, "存好了");
  const a = d.adapted;
  // 改版那串下面的一条：原版的数改过了要重出 / 没改出来 / 不该练 / 改动较大
  const band = () => d.adapt_stale && a ? h("div", { class: "vp-band" }, h("span", {}, "原版的数改过了"),
      h("button", { class: "btn small", type: "button", onclick: (e) => restart(e.currentTarget, "/adapt", { which: from }, "正在按新的数重出，好了会告诉你") }, "按新的数重出"))
    : d.blocked ? h("div", { class: "vp-band plain" }, icon("alert", "xs"), h("span", {}, d.blocked))
    : !a ? h("div", { class: "vp-band plain" }, h("span", {}, "没改出合适的版本"),
      h("button", { class: "btn small", type: "button", onclick: (e) => restart(e.currentTarget, "", {}, "重新出了，好了会告诉你") }, "重新生成"))
    : a.big && sel === "mine" ? h("div", { class: "vp-band" }, h("span", {}, "改动较大：一半以上的动作换掉或删掉了，看看是不是还想练博主这套")) : null;
  const body = h("div", { class: "vp-sheet" });
  const draw = () => {
    const o = d.originals[oi];
    const sets = many ? h("div", { class: "vp-sets" }, d.originals.map((s, i) => h("button", {  // §337 需求 4：讲了几套都列出来，按你改按选中的那套出
      type: "button", class: `vp-set${i === oi ? " on" : ""}`, onclick: () => { oi = i; sel = "orig"; draw(); } }, `第 ${i + 1} 套`, i === from ? h("small", {}, "按这套改的") : null)),
      oi !== from ? h("button", { class: "btn quiet small", type: "button", onclick: (e) => restart(e.currentTarget, "/adapt", { which: oi }, `正在按第 ${oi + 1} 套改，好了会告诉你`) }, "按这套改") : null) : null;
    const reel = vpReel(d, o, oi === from ? a : null, { sel, onSel: (k) => { sel = k; if (k === "mine") oi = from; draw(); }, keep, band: oi === from ? band() : null, stale: !!d.adapt_stale });
    const legend = h("div", { class: "vp-legend" },
      (d.conflicts || []).some((c) => c.plan === oi) ? h("span", {}, h("i"), "说的和画面上不一样") : null,
      (d.unclear || []).length ? h("span", {}, h("i", { class: "gold" }), "听不清") : null);
    const list = sel === "mine" && a ? vpAdapted(a, d.originals[from], onRevert) : vpOriginal(o, (d.conflicts || []).filter((c) => c.plan === oi));
    body.replaceChildren(poor, d.screen === "failed" ? h("p", { class: "caption" }, "没读到画面，只按声音整理") : null,
      sets, reel, legend, ...vpPicks(d, oi, onPick), vpLook(d), list);
  };
  draw();
  openSheet(x.name, body,
    h("p", { class: "caption" }, "存进我的方案，点「用这套」才换计划；想改哪里，跟 IronM 说。"),
    msg, h("div", { class: "vt-actions" }, save, drop));
}

function myPlansBlock() {
  return mineBlock("plans", "我的方案",
    (p, load) => pressable(h("div", { class: `card plan-lib-card mine-plan${p.photo ? " pictured" : ""}` }, p.photo ? mineShot("plans", p) : null,
      h("b", {}, p.title), h("span", { class: "muted" }, planDaysLine(p))), () => myPlanSheet(p, load)),
    (load) => mineAdd("新建方案", "自己排一周练什么", () => myPlanEdit(null, load)),
    "自己排的计划、想留着以后再用的计划，存在这里，想用时点「用这套」。",
    (load) => h("button", { class: "btn ghost block", type: "button", onclick: async (e) => {
      e.currentTarget.disabled = true;
      try { await api("/iron/api/mine/plans/from-current", { method: "POST", body: "{}" }); flash("现在的计划存好了"); load(); }
      catch (err) { flash(err.message); if (e.currentTarget) e.currentTarget.disabled = false; }
    } }, "把现在的计划存一份"));
}
function myPlanSheet(p, reload) {
  const msg = h("p", { class: "muted", role: "status" });
  const use = h("button", { class: "btn block go", type: "button", onclick: async () => {
    use.disabled = true;
    try {
      const r = await api(`/iron/api/mine/plans/${encodeURIComponent(p.id)}/use`, { method: "POST", body: "{}" });
      msg.className = "muted";
      msg.replaceChildren("已经换成这套了。", h("button", { class: "link", type: "button", onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { await api(`/iron/api/drafts/${r.draft.id}/undo`, { method: "POST", body: "{}" }); msg.textContent = "撤销了，还是原来的计划。"; use.disabled = false; }
        catch (err) { msg.textContent = err.message; }
      } }, "撤销"), " ", h("a", { class: "link", href: "#plan" }, "去看计划", icon("chevron", "xs")));
    } catch (err) { msg.className = "error"; msg.textContent = err.message; use.disabled = false; }
  } }, "用这套");
  openSheet(p.title, p.photo ? mineShot("plans", p, "fm-big") : null,
    h("p", { class: "lede" }, planDaysLine(p)),
    ...p.sessions.map((s) => h("div", {}, h("h3", {}, `${weekdayName(s.day)} · ${s.name}`), h("ul", { class: "tips" }, s.items.map((it) => h("li", {}, `${it.exercise} ${it.sets} 组 × ${it.reps}`))))),
    use, msg,
    h("div", { class: "btn-row" },
      h("button", { class: "btn quiet small", type: "button", onclick: () => myPlanEdit(p, reload) }, icon("edit", "sm"), "改"),
      delBtn("plans", p.id, reload)),
    h("p", { class: "caption" }, "「用这套」会换掉现在的训练计划，换完能撤销一次；IronM 会按新计划重新看。"));
}
async function myPlanEdit(p, reload) {
  const [lib, mine] = await Promise.all([exercises().catch(() => ({ exercises: [] })), myMoves(true)]);
  const names = [...mine.map((x) => x.name), ...lib.exercises.map((x) => x.name)];
  const listId = `mv-names-${Date.now()}`;
  const datalist = h("datalist", { id: listId }, names.map((n) => h("option", { value: n })));
  const days = new Map((p?.sessions || []).map((s) => [s.day, { name: s.name, minutes: s.minutes, items: s.items.map((it) => ({ ...it })) }]));
  const title = h("input", { type: "text", maxlength: "24", placeholder: "方案名，比如我的三分化", value: p?.title || "", "aria-label": "方案名" });
  const body = h("div", { class: "sheet-stack" });
  const msg = h("p", { class: "muted", role: "status" });
  const pic = coverPick(h("span", { class: "fm-cover" }, "练"), p?.photo ? minePhotoUrl("plans", p.id) : null);  // 方案也能配一张图（§233）
  const draw = () => {
    body.replaceChildren(
      h("div", { class: "st-row" }, h("span", { class: "label" }, "哪几天练"),
        choice(WEEK.map((w, i) => [i + 1, `周${w}`]), (k) => days.has(k), (k) => {
          if (days.has(k)) days.delete(k); else days.set(k, { name: "", minutes: 45, items: [{ exercise: "", sets: 3, reps: "10" }] });
          draw();
        })),
      ...[...days.keys()].sort((a, b) => a - b).map((d) => {
        const s = days.get(d);
        const nm = h("input", { type: "text", maxlength: "16", placeholder: "这天叫什么，比如腿", value: s.name, "aria-label": `${weekdayName(d)}叫什么` });
        nm.addEventListener("input", () => { s.name = nm.value; });
        return h("div", { class: "card mp-day" }, h("div", { class: "mp-day-head" }, h("b", {}, weekdayName(d)), nm,
            h("small", { class: "muted" }, `${s.items.filter((it) => it.exercise).length} 个动作`)),
          ...s.items.map((it, i) => {
            const ex = h("input", { type: "text", list: listId, maxlength: "30", placeholder: "动作（库里的或我的）", value: it.exercise, "aria-label": `${weekdayName(d)}第 ${i + 1} 个动作` });
            const sets = numIn(it.sets, 1, 10, 1, "组数");
            const reps = h("input", { type: "text", maxlength: "20", placeholder: "10", value: it.reps, "aria-label": "每组次数或时长", class: "short" });
            ex.addEventListener("input", () => { it.exercise = ex.value.trim(); });
            ex.addEventListener("change", draw);  // 名字定了：换上这个动作的小图、更新这天几个动作
            sets.addEventListener("input", () => { it.sets = Number(sets.value) || 1; });
            reps.addEventListener("input", () => { it.reps = reps.value.trim(); });
            // 一个动作一行（§232）：小图、名字、组数 × 次数、删除
            return h("div", { class: "fm-row" }, thumb(lib, it.exercise, "fm-thumb"), ex,
              h("span", { class: "fm-sr" }, unitBox(sets, "组", "mini"), h("small", {}, "×"), unitBox(reps, "", "mini wide")),
              h("button", { class: "fm-x", type: "button", "aria-label": "删掉这个动作", onclick: () => { s.items.splice(i, 1); if (!s.items.length) days.delete(d); draw(); } }, icon("close", "xs")));
          }),
          s.items.length < 10 ? h("button", { class: "link", type: "button", onclick: () => { s.items.push({ exercise: "", sets: 3, reps: "10" }); draw(); } }, icon("plus", "xs"), "加动作") : null);
      }));
  };
  draw();
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    const bad = (t) => { msg.className = "error"; msg.textContent = t; };
    if (!title.value.trim()) return bad("给方案起个名字");
    if (!days.size) return bad("至少选一天");
    const sessions = [...days.entries()].sort((a, b) => a[0] - b[0]).map(([d, s]) => ({
      day: d, name: s.name.trim() || "训练", minutes: s.minutes || 45,
      items: s.items.filter((it) => it.exercise).map((it) => ({ exercise: it.exercise, sets: Math.min(10, Math.max(1, Math.round(it.sets) || 1)), reps: it.reps || "10" })) }));
    const empty = sessions.find((s) => !s.items.length);
    if (empty) return bad(`${weekdayName(empty.day)}还没有动作`);
    const plan = { title: title.value.trim(), days_per_week: sessions.length, sessions };
    go.disabled = true;
    try {
      const r = await api(p ? `/iron/api/mine/plans/${encodeURIComponent(p.id)}` : "/iron/api/mine/plans", { method: p ? "PUT" : "POST", body: JSON.stringify({ plan }) });
      const warn = await pic.sync("plans", r.item.id);
      closeSheet(); flash(warn || "存好了"); reload();
    }
    catch (err) { bad(err.message); go.disabled = false; }
  } }, "保存方案");
  openSheet(p ? "改我的方案" : "新建方案", fmPreview(pic.el, title, pic.off, pic.msg), datalist, body, go, msg,
    h("p", { class: "caption" }, "次数可以写「8–12」「30 秒」「20 分钟」"));
}

// 饮食的图（§119）：有配图用配图（公开的图，<img> 直接取）；没有的用"分类颜色色块 + 名字首字"
const FOOD_HUE = { 主食: 38, 肉蛋: 8, 水产: 355, 奶豆: 48, 蔬菜: 130, 水果: 330, 坚果油: 28, 饮品: 280, 零食: 300, 家常菜: 18, 外卖: 60, 早餐: 52 };  // 不用蓝、青（§121）
function foodTile(name, image, cat = "", size = "") {
  const box = h("span", { class: `food-tile${size ? ` ${size}` : ""}` });
  if (image?.url) box.append(h("img", { src: image.url, alt: "", loading: "lazy" }));
  else {
    // 没给分类的（一餐、食谱）按名字挑一个食物色调，同一个名字每次一样
    const warm = [18, 32, 45, 95, 130, 0, 280, 340];
    const hash = [...String(name || "")].reduce((a, ch) => (a * 31 + ch.codePointAt(0)) >>> 0, 7);
    box.style.setProperty("--hue", String(FOOD_HUE[cat] ?? warm[hash % warm.length]));
    box.append(h("b", { "aria-hidden": "true" }, String(name || "餐").replace(/^[（(].*?[)）]/, "").slice(0, 1)));
  }
  return box;
}
// 配图署名：作者 · 许可，点了去 Commons 的原图页
function imageCredit(image) {
  if (!image?.url) return null;
  return h("p", { class: "caption img-credit" }, "图：", image.page ? h("a", { href: image.page, target: "_blank", rel: "noopener" }, image.author || "Wikimedia Commons") : image.author,
    image.license ? ` · ${image.license}` : null);
}


// 按份记（§360）：论个的单位（和 meals.py 的 COUNTED 同一份）；按份、碗、盘的分小、一、大三档
const COUNTED = new Set(["个", "块", "根", "片", "只", "串", "条", "张", "颗", "瓣", "段", "杯", "盒", "罐", "瓶", "包", "小包", "勺", "把", "袋", "粒", "枚", "支", "听"]);
const TIER_K = [0.7, 1, 1.4];
const mealLine = (f) => ({ name: f.name, grams: Math.round(f.grams), oil: f.oil || "正常", food_id: f.food_id || null, est100: f.est100 || null,
  k100: f.grams ? (f.macros.kcal / f.grams) * 100 : 0, unit: f.unit || "", unit_g: f.unit_g || 0, how: f.how || "", box: f.box || null,
  m100: f.grams ? { p: (f.macros.protein_g / f.grams) * 100, c: (f.macros.carbs_g / f.grams) * 100, f: (f.macros.fat_g / f.grams) * 100 } : null });
const canPortion = (x) => x.unit_g > 0 && x.unit !== "克";
const inPortion = (x) => (x.how === "按份" || x.how === "自填") && canPortion(x);  // 自填（§555）：他自己写的一份多少千卡，没有克数
// 切回按份：落到最近一档，论个的落到最近的半个
function snapPortion(x) {
  const r = x.grams / x.unit_g;
  const n = COUNTED.has(x.unit) ? Math.min(20, Math.max(0.5, Math.round(r * 2) / 2))
    : TIER_K.reduce((a, k) => (Math.abs(k - r) < Math.abs(a - r) ? k : a));
  x.grams = Math.round(n * x.unit_g); x.how = "按份";
}

// 记一顿、替换（§533，照片当界面，取代 §248 的长表单）：上面照片、菜名贴在菜上，下面今天还能吃多少；点哪样改哪样。
// 选完照片就认；没照片的那顿一样一条；替换直接打开原来那顿，记下后替掉它（原来那条留底）
// st.hand（§555）：取景框下面点了「手动记」：写一句、搜食物库、自己填，都加进这一顿，后加的接在后面
function mealForm(getDay, redraw) {
  const st = { hand: false, photo: null, old: null, kind: mealKindNow(), lines: [], whole: null, est: null, replacing: null, sel: null, sure: new Set(), busy: false, panel: "", said: "" };
  let url = "", turn = 0, when = timePick();
  const file = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", class: "sr-only", "aria-label": "传一张照片" });
  const stage = h("div", { class: "mf-stage" });
  const slot = h("button", { class: "mf-when", type: "button", onclick: () => open("when") });
  const board = h("div", { class: "mf-board" });
  const list = h("div", { class: "mf-lines" });
  const panel = h("div", { class: "mf-panel" });
  const usual = h("div", { class: "mf-usual", hidden: true });
  const msg = h("div", { class: "muted mf-msg", role: "status" });
  const note = h("input", { type: "text", class: "mf-note", maxlength: "120", enterkeyhint: "go", placeholder: "一碗牛肉面，吃了一半", "aria-label": "说一句吃了什么" });
  const tell = (text, bad = false) => { msg.className = `${bad ? "error" : "muted"} mf-msg`; msg.textContent = text; };
  const kc = (x) => Math.round((x.k100 * x.grams) / 100);
  const on = () => st.lines.filter((x) => !x.off);
  const kcal = () => (st.whole ? st.whole.kcal : on().reduce((a, x) => a + (x.k100 * x.grams) / 100, 0));
  const has = () => !!(st.whole || st.lines.length);
  const guess = (x) => x.est100 && x.how !== "自填" && !st.sure.has(x);
  const amount = (x) => {
    if (x.off) return "没吃";
    if (!inPortion(x)) return `${x.grams} 克`;
    const r = x.grams / x.unit_g;
    if (COUNTED.has(x.unit)) return r === 0.5 ? `半${x.unit}` : `${+r.toFixed(1)} ${x.unit}`;
    const u = x.unit === "碗" || x.unit === "盘" ? x.unit : "份", i = TIER_K.findIndex((k) => Math.abs(k - r) < 0.05);
    return i >= 0 ? `${"小一大"[i]}${u}` : r === 0.5 ? `半${u}` : `${+r.toFixed(1)} ${u}`;
  };
  const reveal = () => list.querySelector(".mf-edit")?.scrollIntoView({ block: "nearest", behavior: "smooth" });  // 别让展开的那条压在"记下"底下
  const pick = (x) => { st.sel = st.sel === x ? null : x; st.panel = ""; draw(); reveal(); };
  const open = (p) => { st.panel = st.panel === p ? "" : p; st.sel = null; draw(); if (st.panel === "say") note.focus(); };

  // 改一样的分量（§360 的两种记法）：按份点选、按个加减、自己填克数
  const editor = (x) => {
    const byPortion = inPortion(x);
    const mode = canPortion(x) && x.how !== "自填" ? h("button", { class: "link mr-mode", type: "button",
      onclick: () => { if (byPortion) x.how = "称重"; else snapPortion(x); draw(); } }, byPortion ? "填克数" : "按份") : null;
    const kcalOf = (g) => Math.round((x.k100 * g) / 100);
    const step = (less, mid, more, a, b) => h("div", { class: "mf-step" },
      h("button", { type: "button", "aria-label": `${x.name}${a}`, onclick: less }, "−"), mid,
      h("button", { type: "button", "aria-label": `${x.name}${b}`, onclick: more }, "+"));
    let ctl;
    if (byPortion && COUNTED.has(x.unit)) {
      const n = x.grams / x.unit_g;
      const setN = (v) => { x.grams = Math.min(3000, Math.round(Math.min(20, Math.max(0.5, v)) * x.unit_g)); draw(); };
      ctl = step(() => setN(n > 1 ? n - 1 : 0.5), h("b", {}, amount(x)), () => setN(n < 1 ? 1 : n + 1), `少一${x.unit}`, `多一${x.unit}`);
    } else if (byPortion) {
      const r = x.grams / x.unit_g, u = x.unit === "碗" || x.unit === "盘" ? x.unit : "份";
      const tier = (label, g, sel) => h("button", { class: `mf-tier${sel ? " on" : ""}`, type: "button", "aria-pressed": String(sel), onclick: () => { x.grams = g; draw(); } },
        label, h("small", {}, `${kcalOf(g)} 千卡`));
      // 半份、两碗这类不在三档里的：记住它，多一个档，点了别的档也能点回来
      if (TIER_K.every((k) => Math.abs(r - k) >= 0.05)) x.offTier = x.grams;
      const ro = x.offTier ? x.offTier / x.unit_g : 0;
      const opts = TIER_K.map((k, j) => [k, tier(`${"小一大"[j]}${u}`, Math.round(k * x.unit_g), Math.abs(r - k) < 0.05)]);
      if (x.offTier) opts.push([ro, tier(ro === 0.5 ? `半${u}` : `${+ro.toFixed(1)} ${u}`, x.offTier, Math.abs(x.grams - x.offTier) < 1)]);
      ctl = h("div", { class: "mf-tiers", role: "group", "aria-label": `${x.name}吃了多少` }, ...opts.sort((a, b) => a[0] - b[0]).map((o) => o[1]));
    } else {
      const g = scrub(h("input", { type: "number", inputmode: "numeric", min: "1", max: "3000", step: "1", value: String(x.grams), "aria-label": `${x.name}多少克`, class: "mr-g" }), { step: 5 });
      const setG = (v) => { x.grams = Math.min(3000, Math.max(1, Math.round(v) || 1)); x.how = "称重"; g.value = String(x.grams); show(); };
      g.addEventListener("input", () => { const v = Number(g.value); if (v > 0) { x.grams = Math.min(3000, Math.round(v)); x.how = "称重"; show(); } });
      g.addEventListener("change", () => setG(Number(g.value)));
      ctl = step(() => setG(x.grams - 10), h("label", { class: "mr-gbox" }, g, h("small", {}, "克")), () => setG(x.grams + 10), "少 10 克", "多 10 克");
    }
    return h("div", { class: "mf-edit" },
      h("div", { class: "mf-edit-h" }, h("b", {}, x.name), x.off ? null : mode,
        h("button", { class: "link", type: "button", onclick: () => { x.off = !x.off; draw(); } }, x.off ? "加回来" : "没吃这个")),
      x.off ? null : ctl);
  };

  // 照片按格子裁满，菜的位置跟着换算；标签挤在一起时往下挪
  const place = () => {
    const pic = stage.querySelector(".mf-pic"), img = pic?.querySelector("img");
    if (!img?.naturalWidth || !pic.clientWidth) return;
    const W = pic.clientWidth, H = pic.clientHeight, k = Math.max(W / img.naturalWidth, H / img.naturalHeight), w = img.naturalWidth * k, t = img.naturalHeight * k;
    const boxes = st.lines.filter((x) => x.box).map((x) => x.box);
    const mid = (a, b) => (boxes.length ? (Math.min(...boxes.map((v) => v[a])) + Math.max(...boxes.map((v) => v[b]))) / 2000 : 0.5);
    const dx = Math.min(0, Math.max(W - w, W / 2 - mid(0, 2) * w)), dy = Math.min(0, Math.max(H - t, H / 2 - mid(1, 3) * t));
    img.style.cssText = `width:${w}px;height:${t}px;left:${dx}px;top:${dy}px`;
    const at = (v) => [v[0] / 1000 * w + dx, v[1] / 1000 * t + dy, v[2] / 1000 * w + dx, v[3] / 1000 * t + dy];
    const hole = pic.querySelector(".mf-hole");
    if (hole) {
      const [l, u, r, b] = at(st.sel.box).map((v, i) => Math.min((i % 2 ? H - 32 : W - 6), Math.max(6, v)));
      hole.style.cssText = `left:${l}px;top:${u}px;width:${Math.max(0, r - l)}px;height:${Math.max(0, b - u)}px`;
    }
    const strip = pic.querySelector(".mf-strip"), low = H - 36 - (strip ? strip.offsetHeight + 8 : 0), done = [];
    const tags = [...pic.querySelectorAll(".mf-tag[data-i]")].map((el) => {
      const [l, u, r, b] = at(st.lines[el.dataset.i].box), hw = el.offsetWidth / 2;
      return { el, hw, hh: el.offsetHeight / 2, x: Math.min(W - hw - 8, Math.max(hw + 8, (l + r) / 2)), y: (u + b) / 2 };
    }).sort((a, b) => a.y - b.y);
    for (const g of tags) {
      const top = 66 + g.hh, end = low - g.hh, clash = (y) => done.some((d) => Math.abs(d.x - g.x) < d.hw + g.hw + 4 && Math.abs(d.y - y) < d.hh + g.hh + 4);
      const y0 = Math.min(end, Math.max(top, g.y));
      g.y = y0;
      for (let d = 0; d <= H && clash(g.y); d += 4) g.y = y0 + d <= end && !clash(y0 + d) ? y0 + d : y0 - d >= top && !clash(y0 - d) ? y0 - d : g.y;
      done.push(g);
      g.el.style.left = `${g.x}px`; g.el.style.top = `${g.y}px`;
    }
  };
  const drawStage = () => {
    const bare = !url && (st.hand || has() || !!st.replacing);
    stage.classList.toggle("bare", bare);
    stage.classList.toggle("free", !url && !bare);
    if (bare) { stage.replaceChildren(); return; }
    if (!url) {
      stage.replaceChildren(h("button", { class: "mf-find", type: "button", onclick: () => file.click() }, h("i"), h("i"), h("i"), h("i"),
        h("span", { class: "mf-shut" }, icon("camera")), h("b", {}, "拍这一顿")));
      return;
    }
    const tag = (x, i) => h("button", { class: `mf-tag${st.sel === x ? " on" : ""}${x.off ? " off" : ""}`, type: "button", "aria-pressed": String(st.sel === x), "data-i": x.box ? String(i) : null,
      "aria-label": `${x.name}，${kc(x)} 千卡${guess(x) ? "，估的" : ""}，点一下改`, onclick: (e) => { e.stopPropagation(); pick(x); } },
      x.name, h("b", {}, String(kc(x))), guess(x) ? h("em", {}, "估") : null);
    const loose = st.busy ? [] : st.lines.filter((x) => !x.box);
    const same = stage.querySelector(`.mf-pic img[src="${url}"]`);
    const img = same || h("img", { src: url, alt: "这一顿的照片" });
    img.onload = place;
    stage.replaceChildren(h("div", { class: "mf-pic", onclick: () => { if (st.sel) pick(st.sel); } }, img,
      st.busy ? h("div", { class: "mf-scan" }) : null,
      !st.busy && st.sel?.box ? h("div", { class: "mf-hole" }) : null,
      ...(st.busy ? [] : st.lines.map((x, i) => (x.box ? tag(x, i) : null))),
      loose.length ? h("div", { class: "mf-strip" }, ...loose.map((x) => tag(x))) : null));
    place();
  };
  const drawBoard = () => {
    board.hidden = !has() || st.busy;
    if (board.hidden) return;
    const k = kcal(), d = getDay(), target = d?.target?.kcal || 0, was = st.replacing ? Math.round(st.replacing.macros.kcal) : null;
    const before = d ? d.totals.kcal - (st.replacing && d.meals.some((m) => m.id === st.replacing.id) ? st.replacing.macros.kcal : 0) : 0;
    const left = target ? Math.round(target - before - k) : null, now = Math.round(k);
    const g = (key, full) => (st.whole ? st.whole[full] || 0 : on().reduce((a, x) => a + ((x.m100?.[key] || 0) * x.grams) / 100, 0));
    const mac = [["蛋白质", g("p", "protein_g"), 4, "p"], ["碳水", g("c", "carbs_g"), 4, "c"], ["脂肪", g("f", "fat_g"), 9, "f"]];
    const big = [...on()].sort((a, b) => kc(b) - kc(a)).slice(0, 2).map((x) => x.name);
    const old = was != null && was !== now ? h("s", {}, String(was)) : null;
    board.replaceChildren(
      h("div", { class: "mf-head" },
        h("div", {}, h("small", {}, left == null ? "这顿" : left >= 0 ? "吃完这顿，今天还能吃" : "吃完这顿，今天多了"),
          h("b", { class: "mf-big" }, String(left == null ? now : Math.abs(left)))),
        left == null ? old : h("div", { class: "mf-now" }, h("small", {}, "这顿"), h("span", {}, old, h("b", {}, String(now)), " 千卡"))),
      target ? h("div", { class: "pr-day", role: "img", "aria-label": `今天目标 ${Math.round(target)} 千卡，之前吃了 ${Math.round(before)}，这顿 ${now}` },
        h("i", { style: `width:${Math.min(100, (before / target) * 100)}%` }), h("i", { style: `width:${Math.max(0, Math.min(100 - (before / target) * 100, (k / target) * 100))}%` })) : null,
      h("div", { class: "pr-bar", role: "img", "aria-label": mac.map(([n, v]) => `${n} ${Math.round(v)} 克`).join("，") },
        ...mac.map(([n, v, per, c]) => h("i", { class: `pr-${c}`, style: `flex-grow:${Math.max(0.01, v * per)}` }))),
      h("div", { class: "pr-leg" }, ...mac.map(([n, v, , c]) => h("span", {}, h("i", { class: `pr-${c}` }), `${n} `, h("b", {}, `${Math.round(v)} 克`)))),
      url && !st.sel && !st.panel && big.length ? h("p", { class: "mf-line" }, `这顿的大头是${big.join("和")}。${g("p") >= 25 ? "蛋白质够了。" : ""}`) : null);
  };
  const drawList = () => {
    const ask = st.busy || st.sel || st.panel ? null : on().find(guess);
    const asking = ask ? h("div", { class: "pr-ask" }, h("span", {}, `${ask.name}库里没有，按估算 ${kc(ask)} 千卡，分量对吗？`),
      h("button", { class: "pr-y", type: "button", onclick: () => { st.sure.add(ask); draw(); } }, "对"),
      h("button", { type: "button", onclick: () => { st.sure.add(ask); pick(ask); } }, "改")) : null;
    if (st.busy) { list.replaceChildren(); return; }
    if (url) { list.replaceChildren(...[st.sel ? editor(st.sel) : asking].filter(Boolean)); return; }
    list.replaceChildren(...[...st.lines.map((x) => h("div", { class: `mf-item${st.sel === x ? " on" : ""}${x.off ? " off" : ""}` },
      h("button", { class: "mf-row", type: "button", "aria-expanded": String(st.sel === x), "aria-label": `${x.name}，${amount(x)}，${kc(x)} 千卡，点一下改`, onclick: () => pick(x) },
        foodTile(x.name, null, "", "sm"), h("span", {}, h("b", {}, x.name), h("small", {}, amount(x))), h("strong", {}, String(kc(x)))),
      st.sel === x ? editor(x) : null)), asking].filter(Boolean));
  };

  // 加一样：在食物库和我的食物里搜（不认也能直接加着记）
  const q = h("input", { type: "search", class: "mf-note", placeholder: "加一样：搜米饭、鸡蛋…", "aria-label": "加一样" });
  const hits = h("div", { class: "fl-hits" });
  const addFood = (f) => {
    const p = f.per100;
    const x = { name: f.name, grams: Math.round(f.unit_g), oil: "正常", food_id: f.id, est100: null, k100: p.kcal, m100: { p: p.protein_g || 0, c: p.carbs_g || 0, f: p.fat_g || 0 },
      unit: f.unit || "", unit_g: f.unit_g || 0, how: f.unit === "克" ? "" : "按份", box: null };
    st.whole = null; st.lines.push(x);
    q.value = ""; hits.replaceChildren(); st.panel = st.hand ? st.panel : ""; st.sel = x; tell(""); draw(); reveal();
  };
  let timer = 0;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const s = q.value.trim();
      if (!s) { hits.replaceChildren(); return; }
      const r = await api(`/iron/api/foods?q=${encodeURIComponent(s)}`).catch(() => ({ foods: [] }));
      if (q.value.trim() !== s) return;
      hits.replaceChildren(...(r.foods.length ? r.foods.slice(0, 6).map((f) => h("button", { class: "fl-hit", type: "button", onclick: () => addFood(f) }, h("span", { class: "fh-text" }, h("span", {}, f.name, f.mine ? h("em", { class: "mine-tag" }, "我的") : null), h("small", { class: "muted" }, `${f.per100.kcal} 千卡 / 100 克`))))
        : [h("p", { class: "caption" }, st.hand ? "库里没找到，换个叫法，或者自己填" : "库里没找到，换个叫法试试")]));
    }, 200);
  });

  // 手动记里写的一句：认出来的接在已经加好的后面
  const look = async () => {
    const said = note.value.trim(), photo = st.photo || st.old;
    if (!said && !photo) { tell("说一句吃了什么，或者拍一张", true); return; }
    const mine = ++turn, form = new FormData();
    form.append("said", said); form.append("kind", st.kind);
    if (photo) form.append("photo", photo, "meal.jpg");
    st.busy = true; st.sel = null; st.panel = ""; draw();
    msg.className = "muted mf-msg";
    msg.replaceChildren(h("span", { class: "typing" }, h("i"), h("i"), h("i")), h("span", {}, " IronM 在认…"));
    try {
      const { meal: est } = await send("/iron/api/meals/estimate", form);
      if (mine !== turn) return;
      const got = (est.foods || []).map(mealLine), kept = st.hand ? st.lines : [];
      if (kept.length && !got.length) throw new Error("这句没分出一样样的，换个说法试试");
      st.est = kept.length ? null : est; st.lines = [...kept, ...got]; st.whole = st.lines.length ? null : est.macros;
      if (st.hand) { st.said = [st.said, said].filter(Boolean).join("，").slice(0, 120); note.value = ""; } else st.sure = new Set();
      tell("");
    } catch (err) {
      if (mine !== turn) return;
      msg.className = "mf-msg";
      msg.replaceChildren(errLine(err), err.noModel ? h("button", { class: "btn ghost small", type: "button", onclick: () => { tell(""); st.panel = ""; open("add"); q.focus(); } }, "从食物库选，不用模型") : "");  // §545
    }
    st.busy = false; draw();
  };
  const sayRow = h("form", { class: "mf-say", onsubmit: (e) => { e.preventDefault(); note.blur(); look(); } }, icon("edit", "sm"), note, h("button", { class: "mf-go", type: "submit" }, "认一下"));
  // 自己填（§555）：一份多少千卡，按他填的记；没填热量、填了三样营养的，按营养算
  const own = { name: h("input", { type: "text", class: "mf-own-name", maxlength: "20", placeholder: "吃的什么", "aria-label": "吃的什么" }),
    k: numIn("", 0, 5000, 1, "这一份多少千卡"), p: numIn("", 0, 400, 0.1, "蛋白质多少克"), c: numIn("", 0, 800, 0.1, "碳水多少克"), f: numIn("", 0, 400, 0.1, "脂肪多少克") };
  const ownForm = h("form", { class: "mf-own", onsubmit: (e) => {
    e.preventDefault();
    const v = (x) => Math.max(0, Number(x.value) || 0), m = { p: v(own.p), c: v(own.c), f: v(own.f) }, name = own.name.value.trim();
    const k = own.k.value !== "" ? v(own.k) : Math.round(m.p * 4 + m.c * 4 + m.f * 9);
    if (!name) { tell("写一下吃的什么", true); own.name.focus(); return; }
    if (!k) { tell("填一下这一份多少千卡", true); own.k.focus(); return; }
    if (k > 5000 || m.p > 400 || m.c > 800 || m.f > 400) { tell("数太大了，看看是不是多打了一位", true); return; }
    st.whole = null; st.panel = ""; st.sel = null; tell("");
    st.lines.push({ name, grams: 100, oil: "正常", food_id: null, est100: { kcal: k, protein_g: m.p, carbs_g: m.c, fat_g: m.f }, k100: k, m100: m, unit: "份", unit_g: 100, how: "自填", box: null });
    for (const x of Object.values(own)) x.value = "";
    draw();
  } }, own.name, h("div", {}, ...[["k", "千卡"], ["p", "蛋白质 克"], ["c", "碳水 克"], ["f", "脂肪 克"]].map(([k, w]) => h("label", {}, own[k], h("small", {}, w)))),
    h("p", { class: "muted" }, "三样营养不知道可以空着"), h("button", { class: "btn ghost block", type: "submit" }, "加进这一顿"));
  for (const x of [own.k, own.p, own.c, own.f]) x.placeholder = "0";
  const panes = { say: () => [sayRow], fill: () => [ownForm], add: () => [h("div", { class: "mf-say" }, icon("search", "sm"), q), hits],
    when: () => [pills(MEAL_KINDS, st.kind, (v) => { st.kind = v; draw(); }), when.el] };
  const drawPanel = () => {
    if (st.hand) {
      ways.replaceChildren(...[["add", "search", "搜食物库"], ["fill", "edit", "自己填"]].map(([k, i, w]) => h("button", { type: "button", "aria-pressed": String(st.panel === k),
        onclick: () => { open(k); if (st.panel === "add") q.focus(); if (st.panel === "fill") own.name.focus(); } }, icon(i, "sm"), w)),
        ...(has() ? [] : [h("button", { type: "button", onclick: () => file.click() }, icon("camera", "sm"), "改成拍照")]));
      sayRow.inert = ways.inert = st.busy;
      panel.replaceChildren(...(st.panel ? [h("div", { class: "mf-open" }, ...panes[st.panel]())] : []));
      return;
    }
    const first = !has() && !st.busy;  // 还没有菜：说一句一直在
    const acts = has() && !st.busy && !st.sel ? h("div", { class: "mf-acts" },
      h("button", { type: "button", onclick: () => file.click() }, icon("camera", "sm"), url ? "重拍" : "拍一张"),
      h("button", { type: "button", "aria-pressed": String(st.panel === "say"), onclick: () => open("say") }, icon("edit", "sm"), "补一句"),
      h("button", { type: "button", "aria-pressed": String(st.panel === "add"), onclick: () => open("add") }, icon("plus", "sm"), "加一样")) : null;
    const more = first && !url ? h("button", { class: "btn ghost block mf-hand", type: "button", onclick: () => setHand(true) }, icon("edit", "sm"), "手动记")
      : first ? h("div", { class: "mf-first" }, st.panel === "add" ? null : sayRow,
      h("div", {}, h("button", { class: "link", type: "button", onclick: () => file.click() }, "重拍"),
        h("button", { class: "link", type: "button", onclick: () => { tell(""); open("add"); } }, st.panel === "add" ? "改成说一句" : "从食物库里选"))) : null;
    const now = st.panel && !(first && st.panel === "say") ? h("div", { class: "mf-open" }, ...panes[st.panel]()) : null;
    panel.replaceChildren(...[now, more, acts].filter(Boolean));
  };
  const drawWhen = () => {
    slot.replaceChildren(h("span", {}, `${st.kind} ${when.el.querySelector("input").value || hhmm()}`), icon("chevron", "xs"));
    slot.setAttribute("aria-expanded", String(st.panel === "when")); slot.setAttribute("aria-label", "改哪一餐、几点");
  };
  // 只换数字，不重画正在填的那一格
  const show = () => { drawStage(); drawBoard(); save.disabled = !has() || (!st.whole && !on().length); };
  const drawUsual = () => { usual.hidden = !usual.childElementCount || !!url || has() || !!st.replacing || (st.hand && (st.busy || !!st.panel)); };
  const draw = () => {
    drawWhen(); show(); drawList(); drawPanel(); drawUsual();
    save.hidden = !has() || st.busy;
  };
  const setUrl = (blob) => { if (url) URL.revokeObjectURL(url); url = blob ? URL.createObjectURL(blob) : ""; };
  file.addEventListener("change", async () => {
    const f = file.files[0]; file.value = "";
    if (!f) return;
    if (!/^image\/(jpeg|png|webp)$/.test(f.type)) { tell("照片只支持 JPG、PNG、WebP", true); return; }
    const p = await shrinkPhoto(f);
    if (p.size > 5 * MB) { tell("照片太大了，换一张试试", true); return; }
    st.photo = p; st.lines.forEach((x) => { x.box = null; });  // 换了照片，原来的位置不算数
    if (st.hand) setHand(false);
    setUrl(p); look();
  });
  const save = h("button", { class: "btn block mf-save", type: "button", disabled: true, onclick: async () => {
    const lines = on();
    if (!st.whole && !lines.length) return;
    const at = when.read();
    if (!at) { tell("只能选今天、不晚于现在的时间", true); st.panel = "when"; st.sel = null; draw(); return; }
    const meal = { name: st.est?.name || "", confidence: st.est?.confidence || "", note: st.est?.note || "",
      foods: lines.map((x) => ({ name: x.name, grams: x.grams, oil: x.oil, food_id: x.food_id, est100: x.est100, how: x.how, unit: x.unit, unit_g: x.unit_g, box: x.box })),
      macros: st.whole };
    const form = new FormData();
    form.append("meal", JSON.stringify(meal)); form.append("kind", st.kind); form.append("said", st.said || note.value.trim()); form.append("at", at);
    if (st.replacing) form.append("replaces", st.replacing.id);
    if (st.photo) form.append("photo", st.photo, "meal.jpg");
    save.disabled = true; tell("正在记下…");
    try {
      const r = await send("/iron/api/meals/confirm", form);
      const was = st.replacing, id = r.meal?.id;
      setUrl(null); redraw(r);
      if (was) flash(`换好了：${was.kind} · ${r.meal?.name || ""}`);
      else flash(h("span", { class: "mf-undo" }, `记下了：${r.meal?.kind || ""} · ${r.meal?.name || ""}`, id ? h("button", { class: "link", type: "button", onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { await api(`/iron/api/meals/${id}`, { method: "DELETE" }); redraw(await api("/iron/api/meals")); flash("撤销了"); } catch (err) { flash(err.message); }
      } }, "撤销") : null), 6000);
    } catch (err) { msg.className = "mf-msg"; msg.replaceChildren(errLine(err)); save.disabled = false; }
  } }, "记下");
  // 点了替换：原来那顿的照片、菜、餐别、时间都带进来
  const load = (x) => {
    st.replacing = x; st.kind = x.kind; st.est = { name: x.name, confidence: x.confidence || "", note: x.note || "" };
    st.lines = (x.foods || []).map(mealLine); st.whole = st.lines.length ? null : x.macros;
    note.value = x.said || "";
    const t = mealTime(x); if (t) when.el.querySelector("input").value = t;
    save.textContent = "换上"; draw();
    if (x.has_photo) fetch(`/iron/api/meals/${x.id}/photo`, { headers: { Authorization: `Bearer ${store.get()}` } })
      .then((r) => (r.ok ? r.blob() : null)).then((b) => { if (b && !st.photo) { st.old = b; setUrl(b); draw(); } }).catch(() => {});
  };
  // 常吃的两处都有；我加的只在手动记里
  let often = [], mine = null;
  const fillUsual = () => {
    const added = st.hand ? mine || [] : [];
    usual.replaceChildren(...(often.length ? [h("h3", {}, "常吃的，点一下就记"), h("div", {}, ...often)] : []),
      ...(added.length ? [h("h3", {}, "我加的"), h("div", {}, ...added)] : []),
      ...(st.hand && mine && !often.length && !added.length ? [h("p", { class: "muted" }, "记过三次的会排在这里，点一下就能记")] : []));
    draw();
  };
  const find = h("div", { class: "mf-by-hand" }), ways = h("div", { class: "mf-acts" }), pane = h("div", { class: "mf-pane" });
  const setHand = (v) => {
    st.hand = v; st.panel = ""; st.sel = null; tell("");
    q.value = ""; hits.replaceChildren();
    find.replaceChildren(...(v ? [sayRow, ways] : []));
    pane.replaceChildren(...(v ? [find, panel, msg, board, list, usual, save] : [board, list, usual, msg, panel, save]));
    box.classList.toggle("hand", v);
    fillUsual();
    if (v && !mine) api("/iron/api/mine/foods").catch(() => ({})).then((m) => {
      mine = (m.items || []).map((f) => h("button", { type: "button", onclick: () => addFood(f) },
        foodTile(f.name, null, "", "sm"), h("span", {}, f.name), h("b", {}, String(Math.round((f.per100.kcal * f.unit_g) / 100)))));
      fillUsual();
    });
  };
  api("/iron/api/meals/usual").then((r) => {
    often = (r.usual || []).slice(0, 8).map((u) => h("button", { type: "button", onclick: async (e) => {  // 点一下按选好的这一餐记下
      const at = when.read();
      if (!at) { tell("只能选今天、不晚于现在的时间", true); return; }
      const btn = e.currentTarget; btn.disabled = true;
      try { redraw(await api("/iron/api/meals/usual", { method: "POST", body: JSON.stringify({ id: u.id, kind: st.kind, at }) })); flash(`记下了：${st.kind} · ${u.name}`); }
      catch (err) { tell(err.message, true); btn.disabled = false; }
    } }, foodTile(u.name, u.image, "", "sm"), h("span", {}, u.name), h("b", {}, String(Math.round(u.kcal)))));
    fillUsual();
  }).catch(() => {});
  when.el.addEventListener("input", drawWhen);
  const box = h("div", { class: "meal-form" }, file, stage, slot, pane);
  setHand(false);
  return { el: box, load, place, setKind: (k) => { st.kind = k; draw(); } };
}

// 记一顿整屏打开（§533）：替换时带着那一顿；"吃了别的"选好那一餐。先看到取景框，不自动弹选照片，手动记在它下面（§555）。记下后收起、页面刷新
function openMealForm(redraw, { replace = null, kind = null, day = () => null } = {}) {
  const form = mealForm(day, (d) => { closeSheet(); redraw(d); });
  openSheet(replace ? `替换${replace.kind}` : "记一顿", form.el);
  form.el.closest(".sheet").classList.add("mf-sheet");
  if (replace) form.load(replace);
  else if (kind) form.setKind(kind);
  const fit = () => (form.el.isConnected ? form.place() : removeEventListener("resize", fit));
  addEventListener("resize", fit);
}

// 拍完或点了"填"之后：选哪一餐、几点（§247），再记下；同一餐可以记多条
function logMealSheet(photo, day, redraw, kind0 = null) {
  let kind = kind0 || mealKindNow();
  const when = timePick();
  const said = h("textarea", { rows: photo ? "2" : "3", maxlength: "120",
    placeholder: photo ? "补一句更准（可不填）：比如吃了一半、少油" : "吃了什么、大概多少：比如一碗牛肉面，吃了一半" });
  const msg = h("div", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button" }, "记下，估算热量");
  go.addEventListener("click", async () => {
    if (!photo && !said.value.trim()) { msg.className = "error"; msg.textContent = "写一句吃了什么"; return; }
    const at = when.read();
    if (!at) { msg.className = "error"; msg.textContent = "只能选今天、不晚于现在的时间"; return; }
    const form = new FormData();
    form.append("said", said.value.trim()); form.append("kind", kind); form.append("at", at);
    if (photo) form.append("photo", photo, "meal.jpg");
    go.disabled = true; msg.className = "muted"; msg.textContent = "营养师在估算…";
    try { const r = await send("/iron/api/meals", form); closeSheet(); redraw(r); }
    catch (err) {
      msg.className = ""; go.disabled = false;
      msg.replaceChildren(errLine(err), err.noModel ? h("button", { class: "btn ghost small", type: "button", onclick: () => pickFoodsSheet(day, redraw, kind) }, "从食物库选，不用模型") : "");  // §545
    }
  });
  openSheet(photo ? "这是哪一餐？" : "填一餐",
    photo ? h("div", { class: "meal-photo" }, h("img", { src: URL.createObjectURL(photo), alt: "这一餐的照片" })) : null,
    photo ? null : said,
    h("div", { class: "kind-pick" }, h("span", { class: "caption" }, "哪一餐"), pills(MEAL_KINDS, kind, (v) => { kind = v; }), when.el),
    photo ? said : null, go, msg,
    h("p", { class: "caption" }, photo ? "照片估算通常偏低，油和酱最容易漏；记下后可以逐样改克数。照片会发给模型服务商识别。"
      : "营养师只认出吃了什么、多少克，热量按食物库算；记下后可以逐样改克数。"));
  if (!photo) setTimeout(() => said.focus(), 50);
}

// 今天吃的（§251，取代 §248 的按餐分组）：按时间排成一条竖线，左边几点、圆照片、卡片（哪一餐、名字、千卡、逐样克数、蛋白质）；
// 记过的每顿"替换""删除"一直在、往左滑也能删、点卡片看详情；"现在"一条红线，计划里还没吃的排在后面（按计划吃 / 吃了别的）
const MAIN_KINDS = ["早餐", "午餐", "晚餐", "加餐"];
const minutesOf = (t) => { const [a, b] = String(t || "").split(":").map(Number); return a * 60 + b; };
function todayPlan(d, redraw, plan, record) {
  const eaten = [...d.meals].sort((a, b) => minutesOf(mealTime(a)) - minutesOf(mealTime(b)));
  const todo = planTodo(d, plan);
  const chips = (foods) => (foods?.length ? h("div", { class: "dz-chips" }, foods.map((f) => h("span", { class: "num" }, `${f.name} ${f.how === "自填" && f.unit_g ? `${+(f.grams / f.unit_g).toFixed(1)} 份` : `${Math.round(f.grams)}g`}`))) : null);
  const plate = (x) => {
    const box = h("span", { class: "dz-plate" });
    if (x.has_photo) authedImg(`/iron/api/meals/${x.id}/photo`, box, "");
    else if (x.image?.url) box.append(h("img", { src: x.image.url, alt: "", loading: "lazy" }));
    else box.append(foodTile(x.name, null));
    return box;
  };
  const head = (kind, name, kcal) => h("div", { class: "dz-row1" }, h("span", { class: "dz-kind" }, kind), h("b", {}, name),
    h("span", { class: "dz-kc num" }, String(Math.round(kcal)), h("small", {}, " 千卡")));
  const remove = async (x) => { await api(`/iron/api/meals/${x.id}`, { method: "DELETE" }); redraw(await api("/iron/api/meals")); flash(`删掉了${x.name}`); };
  const rows = [];
  let last = null;
  for (const x of eaten) {
    const t = mealTime(x);
    if (last != null && minutesOf(t) - last >= 180) {
      const g = minutesOf(t) - last;
      rows.push(h("div", { class: "dz-gap past" }, h("span"), h("i"), h("small", {}, `隔了 ${Math.floor(g / 60)} 小时${g % 60 ? ` ${g % 60} 分` : ""}`)));
    }
    last = minutesOf(t);
    const card = h("div", { class: "dz-card" }, head(x.kind, x.name, x.macros.kcal), chips(x.foods),
      h("div", { class: "dz-meta" }, h("span", { class: "dz-pro" }, `蛋白 ${Math.round(x.macros.protein_g)}g`),
        h("span", { class: "dz-acts" },
          h("button", { class: "dz-btn", type: "button", "aria-label": `替换这一顿：${x.name}`, onclick: (e) => { e.stopPropagation(); record({ replace: x }); } }, "替换"),
          h("button", { class: "dz-btn del", type: "button", "aria-label": `删除这一顿：${x.name}`, onclick: async (e) => {
            e.stopPropagation(); e.currentTarget.disabled = true;
            try { await remove(x); } catch (err) { flash(err.message); e.currentTarget.disabled = false; }
          } }, "删除"))));
    rows.push(h("div", { class: "dz-row past" }, h("span", { class: "dz-time num" }, t), plate(x),
      swipeRow(pressable(card, () => mealSheet(x, redraw)), `删除${x.name}`, () => remove(x))));
  }
  rows.push(h("div", { class: "dz-now", role: "separator", "aria-label": `现在 ${hhmm()}` }, h("span", { class: "num" }, hhmm()), h("i"), h("small", {}, "现在")));
  for (const { kind, slot } of todo) {
    rows.push(h("div", { class: "dz-row todo" }, h("span", { class: "dz-time" }, "计划"), plate(slot),
      h("div", { class: "dz-card todo" }, head(kind, slot.name, slot.kcal), chips(slot.foods),
        h("div", { class: "dz-meta" }, h("span", {}, "还没吃"), h("span", { class: "dz-pro" }, `蛋白 ${Math.round(slot.protein_g)}g`)),
        h("div", { class: "dz-plan-acts" },
          h("button", { class: "btn small", type: "button", "aria-label": `${kind}按计划吃：${slot.name}`, onclick: async (e) => {
            e.currentTarget.disabled = true;
            try { redraw(await api("/iron/api/diet/plan/log", { method: "POST", body: JSON.stringify({ slot: kind }) })); flash(`按计划记下了${kind}`); } catch (err) { flash(err.message); e.currentTarget.disabled = false; }
          } }, "按计划吃"),
          h("button", { class: "link", type: "button", onclick: () => record({ kind }) }, "吃了别的")))));
  }
  const empty = !eaten.length && !todo.length ? h("p", { class: "muted dz-empty" }, "今天还没记，点下面“拍一顿”。") : null;
  // 今天删掉的（§247）：不算热量，留底能查
  const gone = d.deleted?.length ? h("details", { class: "tp-gone" }, h("summary", {}, `今天删掉的 ${d.deleted.length} 条`),
    h("ul", {}, d.deleted.map((x) => h("li", {}, h("span", {}, `${x.kind} · ${x.name}`),
      h("small", { class: "muted num" }, `${Math.round(x.macros.kcal)} 千卡 · 记于 ${mealTime(x)} · 删于 ${hhmm(new Date(x.deleted))}`))))) : null;
  return h("div", { class: "dz-day" }, empty, h("div", { class: "dz-line" }, rows), gone);
}

// 往左滑露出"删除"（§245）：滑过一半松手停在打开，不到一半弹回；滑开另一行时这一行收回。
// 手指和鼠标都能滑（§250：用鼠标的网页上原来滑不动）；只点不拖照旧打开详情
let swipeShut = null;
function swipeRow(face, label, onDelete) {
  const W = 84;
  const del = h("button", { class: "swipe-del", type: "button", "aria-label": label, tabindex: "-1" }, icon("trash", "sm"), "删除");
  const wrap = h("div", { class: "swipe" }, del, face);
  face.classList.add("swipe-face");
  let x0 = null, y0 = 0, dx = 0, base = 0, dragging = false;
  const move = (v, anim) => {
    face.style.transition = anim ? "transform .2s ease" : "none"; face.style.transform = v ? `translateX(${v}px)` : "";
    if (v) wrap.classList.add("show"); else setTimeout(() => { if (!face.style.transform) wrap.classList.remove("show"); }, anim ? 200 : 0);  // 收起时删除条藏起来，不透出边
  };
  const shut = () => { move(0, true); wrap.classList.remove("open"); del.tabIndex = -1; if (swipeShut === shut) swipeShut = null; };
  const open = () => { if (swipeShut && swipeShut !== shut) swipeShut(); move(-W, true); wrap.classList.add("open"); del.tabIndex = 0; swipeShut = shut; };
  face.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (e.target.closest?.("button, a, input, select, textarea")) return;  // 行里的按钮（替换图标）照常点
    x0 = e.clientX; y0 = e.clientY; dx = base = wrap.classList.contains("open") ? -W : 0; dragging = false;
  });
  face.addEventListener("pointermove", (e) => {
    if (x0 == null) return;
    const mx = e.clientX - x0, my = e.clientY - y0;
    if (!dragging) {
      if (Math.abs(mx) < 8) return;
      if (Math.abs(my) > Math.abs(mx)) { x0 = null; return; }  // 上下滑是在翻页
      dragging = true;
      try { face.setPointerCapture?.(e.pointerId); } catch { /* 合成的事件没有指针可抓 */ }
      window.getSelection?.()?.removeAllRanges();  // 鼠标拖时不选中文字
      if (swipeShut && swipeShut !== shut) swipeShut();
    }
    dx = Math.min(0, Math.max(-W * 1.3, base + mx));
    move(dx);
  });
  const end = () => {
    if (x0 == null) return;
    x0 = null;
    if (!dragging) return;
    (dx < -W / 2 ? open : shut)();
    setTimeout(() => { dragging = false; }, 0);
  };
  face.addEventListener("pointerup", end);
  face.addEventListener("pointercancel", end);
  face.addEventListener("click", (e) => {  // 刚滑过、或者开着时点这一行：只收回，不点开详情
    if (!dragging && !wrap.classList.contains("open")) return;
    e.stopPropagation(); e.preventDefault();
    if (!dragging) shut();
  }, true);
  del.addEventListener("click", async () => {
    del.disabled = true;
    try { await onDelete(); if (swipeShut === shut) swipeShut = null; } catch (err) { flash(err.message); del.disabled = false; shut(); }
  });
  return wrap;
}

// 几点（§247）：今天的 时:分，默认现在，不能选晚于现在
const hhmm = (d = new Date()) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
function timePick() {
  const now = hhmm();
  const el = h("input", { type: "time", class: "time-pick", value: now, max: now, "aria-label": "几点" });
  return { el: h("label", { class: "time-row" }, h("span", { class: "caption" }, "几点"), el),
    read() { const v = el.value || hhmm(); return v > hhmm() ? null : v; } };
}
const mealTime = (x) => x.at || (x.created ? hhmm(new Date(x.created)) : "");


// 今日余额（§251，取代 §125 的体力条）：还能吃（大字）、已吃和目标；热量条按顿分段（没吃的计划是虚线）；
// 蛋白质、碳水、脂肪各一条细条，颜色绿、琥珀、紫，不用黑色
function todayBudget(d, m, plan = null) {
  const t = d.target, tot = d.totals;
  if (!t) {
    return h("div", { class: "card" },
      h("div", { class: "empty" }, icon("info"), "在「我」里填好身高、出生日期、性别和目标，就能算出每天该吃多少。"),
      h("a", { class: "btn ghost small", href: "#me" }, "去填写"),
      tot.kcal ? h("p", { class: "muted" }, `今天已记：${macroLine(tot)}`) : null);
  }
  const kcal = m.kcal_target, protein = m.protein_target;
  const pt = protein?.display ? Number(String(protein.display).split("–")[0]) : t.protein_g;
  const left = Math.round(t.kcal - tot.kcal);
  const todo = planTodo(d, plan);
  const todoKcal = todo.reduce((a, x) => a + x.slot.kcal, 0), todoPro = todo.reduce((a, x) => a + x.slot.protein_g, 0);
  const eaten = [...d.meals].sort((a, b) => minutesOf(mealTime(a)) - minutesOf(mealTime(b)));
  const rest = Math.max(0, t.kcal - tot.kcal - todoKcal);
  const seg = h("div", { class: "dz-seg", role: "img", "aria-label": `已吃 ${Math.round(tot.kcal)} 千卡，目标 ${Math.round(t.kcal)} 千卡` },
    eaten.map((x, i) => h("span", { class: `s${i % 3}`, style: `flex:${Math.max(1, x.macros.kcal)}` })),
    todo.map((x) => h("span", { class: "plan", style: `flex:${Math.max(1, x.slot.kcal)}` })),
    rest ? h("span", { class: "rest", style: `flex:${rest}` }) : null);
  const bar = (have, target, color) => h("div", { class: "dz-mbar" }, target ? h("i", { style: `width:${Math.min(100, Math.round((have / target) * 100))}%;background:var(${color})` }) : null);
  const macro = (name, have, target, color, tip) => h("div", { class: "dz-mac" }, h("span", {}, name),
    h("b", { class: "num" }, String(Math.round(have)), h("small", {}, target ? ` / ${Math.round(target)} 克` : " 克")), bar(have, target, color), tip);
  return h("section", { class: "dz-bal" },
    h("div", { class: "dz-bal-top" },
      h("div", {}, h("span", { class: "label" }, left >= 0 ? "今天还能吃" : "今天多吃了"),
        h("div", { class: "dz-big num" }, String(Math.abs(left)), h("small", {}, "千卡"))),
      h("p", { class: "dz-of" }, "已吃 ", h("b", { class: "num" }, String(Math.round(tot.kcal))), h("br"), `目标 ${Math.round(t.kcal)}`)),
    seg,
    h("div", { class: "dz-seg-l" }, h("span", {}, eaten.length ? `吃了 ${eaten.length} 顿` : "还没记"),
      h("span", {}, todoKcal ? `虚线是还没吃的计划 ${Math.round(todoKcal)}` : left >= 0 ? `还剩 ${left}` : `超出 ${-left}`)),
    h("div", { class: "dz-macs" },
      macro("蛋白质", tot.protein_g, pt, "--dz-pro", todoPro ? h("p", { class: "dz-tip" }, `按计划吃完到 ${Math.round(tot.protein_g + todoPro)} 克`) : null),
      macro("碳水", tot.carbs_g, t.carbs_g, "--dz-carb"),
      macro("脂肪", tot.fat_g, t.fat_g, "--dz-fat")),
    h("button", { class: "link bg-how", type: "button", onclick: () => openSheet("今日目标怎么算的",
      ...[kcal, protein, m.bmr, m.tdee].filter((x) => x && x.value != null).map((x) => h("div", {}, h("h3", {}, x.name), h("dl", { class: "facts" },
        [["结论", x.text], ["怎么算的", x.how], ["依据", x.source]].filter(([, v]) => v).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))))),
      observedBox()) }, "目标怎么算的", icon("chevron", "xs")));
}

async function loadPhoto(id, box) {
  try {
    const res = await fetch(`/iron/api/meals/${id}/photo`, { headers: { Authorization: `Bearer ${store.get()}` } });
    if (!res.ok) return;
    box.replaceChildren(h("img", { src: URL.createObjectURL(await res.blob()), alt: "" }));
  } catch { /* 照片取不到就显示图标 */ }
}

function mealSheet(x, redraw) {
  const photo = h("div", { class: "meal-photo", hidden: !x.has_photo });
  if (x.has_photo) loadPhoto(x.id, photo);
  openSheet(`${x.kind} · ${x.name}`, photo,
    !x.has_photo && x.image ? foodTile(x.name, x.image, "", "hero") : null, !x.has_photo ? imageCredit(x.image) : null,
    h("div", { class: "macro-grid" }, [["热量", x.macros.kcal, "千卡"], ["蛋白质", x.macros.protein_g, "克"], ["碳水", x.macros.carbs_g, "克"], ["脂肪", x.macros.fat_g, "克"]]
      .map(([k, v, u]) => h("div", {}, h("b", {}, Math.round(v), h("small", {}, u)), h("span", {}, k)))),
    x.foods?.length ? editFoods(x, redraw)
      : x.items.length ? h("div", {}, h("h3", {}, "吃了什么"), h("ul", { class: "tips" }, x.items.map((t) => h("li", {}, t)))) : null,
    h("p", { class: "caption" }, [x.foods?.length ? "营养按食物库算" : "营养是估算的", x.confidence ? `把握：${x.confidence}` : "", x.note].filter(Boolean).join("；")),
    h("button", { class: "btn danger block", type: "button", onclick: async () => {
      try { const r = await api(`/iron/api/meals/${x.id}`, { method: "DELETE" }); closeSheet(); redraw(await api("/iron/api/meals")); }
      catch (err) { flash(err.message); }
    } }, "删除这条"), h("p", { class: "caption" }, "删掉的不算热量，留底能查"));
}

// ---- 饮食（spec [2026-10-23] §118）：逐样食物按食物库算，改份量、从库里选、常吃的、食谱、饮食计划都不调用模型 ----
const OILS = ["少油", "正常", "多油"];
const OIL_K = { 少油: 0.5, 正常: 1, 多油: 1.5 };
const kcalOf = (f, grams, oil = "正常") => {  // 和服务端同一个算法：菜品的油按少油 ×0.5、多油 ×1.5
  if (!f?.per100) return null;
  const extra = f.dish && f.unit_g ? ((OIL_K[oil] ?? 1) - 1) * f.oil_g * 8.84 * grams / f.unit_g : 0;
  return Math.round(f.per100.kcal * grams / 100 + extra);
};

// 选哪一餐（常吃的、食谱、从库里选、连锁店都先选餐次）；同一餐可以记多条（§247），几点按记下的时候
function kindSheet(title, day, onPick, extra = null, kind0 = null) {
  let kind = kind0 || mealKindNow();
  const msg = h("p", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    go.disabled = true;
    try { await onPick(kind); closeSheet(); } catch (err) { msg.className = "error"; msg.textContent = err.message; go.disabled = false; }
  } }, "记下");
  openSheet(title, extra, h("div", { class: "kind-pick" }, h("span", { class: "caption" }, "哪一餐"), pills(MEAL_KINDS, kind, (v) => { kind = v; })), go, msg);
}

// 逐样食物：克数、油量（菜品）、删一样、从库里加一样；read() 给接口用
function foodLines(initial, { oil = true } = {}) {
  const rows = initial.map((x) => ({ ...x }));
  const list = h("div", { class: "fl-list" });
  const total = h("p", { class: "fl-total muted" });
  const draw = () => {
    list.replaceChildren(...rows.map((r, i) => {
      const g = scrub(h("input", { type: "number", inputmode: "decimal", min: "1", max: "3000", step: "1", value: String(r.grams), "aria-label": `${r.name}的克数` }), { step: 5 });
      g.addEventListener("input", () => { r.grams = Number(g.value) || 0; sum(); });
      return h("div", { class: "fl-row" },
        h("div", { class: "fl-name" }, h("b", {}, r.name), r.food_id ? null : h("small", { class: "muted" }, "库里没有，按估算")),
        oil && r.dish ? h("select", { "aria-label": `${r.name}的油量`, onchange: (e) => { r.oil = e.target.value; sum(); } },
          OILS.map((o) => h("option", { value: o, selected: (r.oil || "正常") === o ? true : null }, o))) : null,
        h("label", { class: "fl-g" }, g, h("span", {}, "克")),
        h("button", { class: "icon-btn", type: "button", "aria-label": `删掉${r.name}`, onclick: () => { rows.splice(i, 1); draw(); } }, icon("close", "xs")));
    }));
    sum();
  };
  const sum = () => {
    const known = rows.map((r) => r.f ? kcalOf(r.f, r.grams, r.oil) : r.kcal0 != null && r.grams0 ? Math.round(r.kcal0 * r.grams / r.grams0) : null);
    total.textContent = rows.length ? `大约 ${known.reduce((a, k) => a + (k || 0), 0)} 千卡（保存后按食物库算准）` : "还没有食物";
  };
  const q = h("input", { type: "search", placeholder: "加一样：搜米饭、鸡胸肉、番茄炒蛋…", "aria-label": "在食物库里搜" });
  const hits = h("div", { class: "fl-hits" });
  let timer = 0;
  q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const s = q.value.trim();
      if (!s) { hits.replaceChildren(); return; }
      const r = await api(`/iron/api/foods?q=${encodeURIComponent(s)}`).catch(() => ({ foods: [] }));
      hits.replaceChildren(...(r.foods.length ? r.foods.slice(0, 8).map((f) => h("button", { class: "fl-hit", type: "button", onclick: () => {
        rows.push({ name: f.name, food_id: f.id, grams: f.unit_g, oil: "正常", dish: f.dish, f });
        q.value = ""; hits.replaceChildren(); draw();
      } }, foodTile(f.name, f.image, f.cat, "sm"), h("span", { class: "fh-text" }, h("span", {}, f.name, f.mine ? h("em", { class: "mine-tag" }, "我的") : null),
        h("small", { class: "muted" }, `一${f.unit}约 ${Math.round(f.unit_g)} 克 · 每 100 克 ${f.per100.kcal} 千卡`))))
        : [h("p", { class: "caption" }, "库里没找到，换个叫法试试")]));
    }, 200);
  });
  draw();
  // 记下过的那几样：取回食物库的数，改克数和油量时预估才准；库里没有的按原来的估值比例算
  for (const r of rows.filter((x) => x.food_id && !x.f)) {
    api(`/iron/api/foods?q=${encodeURIComponent(r.name)}`).then((res) => { r.f = res.foods.find((f) => f.id === r.food_id); sum(); }).catch(() => {});
  }
  const read = () => rows.filter((r) => r.grams > 0).map((r) => ({ name: r.name, grams: r.grams, oil: r.oil || "正常", ...(r.food_id ? { food_id: r.food_id } : {}) }));
  return { el: h("div", { class: "food-lines" }, list, total, q, hits), read, count: () => rows.length };
}

// 记下的一餐：逐样改份量，按库重算，不调用模型
function editFoods(x, redraw) {
  const lines = foodLines(x.foods.map(foodRow));
  const msg = h("p", { class: "muted", role: "status" });
  const save = h("button", { class: "btn small", type: "button", onclick: async () => {
    const foods = lines.read();
    if (!foods.length) { msg.className = "error"; msg.textContent = "至少留一样；整条不要了就点下面的删除"; return; }
    save.disabled = true;
    try { const got = await api(`/iron/api/meals/${x.id}`, { method: "PUT", body: JSON.stringify({ day: x.day, foods }) }); closeSheet(); redraw(await api("/iron/api/meals"), got); flash("改好了"); }
    catch (err) { msg.className = "error"; msg.textContent = err.message; save.disabled = false; }
  } }, "保存份量");
  return h("div", { class: "edit-foods" }, h("h3", {}, "吃了什么（可以改克数）"), lines.el, h("div", { class: "btn-row" }, save), msg);
}

// 按记的吃和体重变化估的实际消耗（§118 需求 7）：和公式算的并排；条件不够时说还差什么。只给事实（§163 需求 6）
function observedBox() {
  const box = h("div", {}, h("h3", {}, "按你记的估的实际消耗"), h("p", { class: "muted" }, "正在算…"));
  api("/iron/api/diet/review").then((r) => {
    const o = r.observed;
    box.replaceChildren(h("h3", {}, "按你记的估的实际消耗"), o
      ? h("dl", { class: "facts" }, [
        ["结论", `每天约 ${o.tdee} 千卡${o.formula ? `（公式算的是 ${o.formula} 千卡）` : ""}`],
        ["用了哪些数据", `最近 ${o.days} 天平均每天吃 ${o.intake} 千卡；体重每周 ${o.kg_per_week > 0 ? "+" : ""}${o.kg_per_week} 公斤（称了 ${o.weighins} 次）`],
        ["怎么算的", o.how]].map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))))
      : h("p", { class: "muted" }, `还算不出来：${r.observed_lack || "饮食和体重记录不够"}。`),
      r.intake || r.weight_trend ? h("dl", { class: "facts" }, [
        r.intake ? ["平均每天吃", `${r.intake.kcal} 千卡（最近 ${r.intake.of} 天里记了 2 餐以上的 ${r.intake.days} 天）`] : null,
        r.weight_trend ? ["体重趋势", r.weight_trend] : null].filter(Boolean).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))) : null);
  }).catch(() => box.replaceChildren(h("p", { class: "muted" }, "这次没算出来。")));
  return box;
}

// 不拍不写，直接从食物库挑着记一餐
function pickFoodsSheet(day, redraw, kind0 = null, initial = []) {
  const lines = foodLines(initial);
  kindSheet("从食物库选", day, async (kind) => {
    const foods = lines.read().filter((f) => f.food_id);
    if (!foods.length) throw new Error("先在上面加一样吃的");
    redraw(await api("/iron/api/meals/foods", { method: "POST", body: JSON.stringify({ kind, foods }) }));
  }, h("div", {}, lines.el, h("p", { class: "caption" }, "营养按食物库算（内容待审定），不调用模型。")), kind0);
}

// 食谱（§119）：一排筛选，下面横向滑动的图片卡，最后一张是新建；点开看原料、做法、每份营养，按份数记成一餐
const recipeState = { tag: "推荐" };
// 图鉴·食谱（§125，从干饭页挪过来）：两列卡片，点开能记一餐
async function recipesPage(view) {
  let day = await api("/iron/api/meals").catch(() => null);
  if (!day) { view.append(notLoaded("食谱", "今天的饮食")); return; }
  view.append(swRecipes(() => day, (d) => { day = d; flash("记下了"); }));
}
// 图鉴食谱（§282 需求 4）：标签带个数，一行一个（图照现有用 recipe 的 image，没有才首字块；每份千卡、几样原料、标签、色条）
const SW_FIRST = 12;  // 食谱先露几道
function swRecipes(today, redraw) {
  const box = h("div", { class: "sw-recipes" }, h("p", { class: "muted" }, "正在读食谱…"));
  const load = async () => {
    const r = await api("/iron/api/recipes").catch(() => null);
    if (!r) { box.replaceChildren(h("p", { class: "muted" }, "食谱这次没读到，稍后再试。")); return; }
    const count = (k) => (k === "推荐" ? r.recommended.length : k === "我的" ? r.mine.length : r.recommended.filter((x) => x.tags.includes(k)).length);
    const draw = () => {
      const tag = recipeState.tag;
      const list = tag === "我的" ? r.mine : r.recommended.filter((x) => tag === "推荐" || x.tags.includes(tag));
      box.replaceChildren(
        h("div", { class: "hscroll tag-row" }, ["推荐", ...r.tags, "我的"].map((k) => h("button", { class: `pill${tag === k ? " on" : ""}`, type: "button", "aria-pressed": String(tag === k),
          onclick: () => { recipeState.tag = k; draw(); } }, k, count(k) ? h("small", { class: "sw-n" }, ` ${count(k)}`) : null))),
        swLegend(),
        list.length ? h("div", { class: "sw-box" }, (recipeState.all === tag ? list : list.slice(0, SW_FIRST)).map((x) => swRow(foodTile(x.name, x.image, "", "md"), x.name,
          ["每份", `${x.parts.length} 样原料`, ...x.tags.slice(0, 3)].join(" · "), Math.round(x.per_serving.kcal), x.per_serving,
          () => recipeSheet(x, today(), redraw, load)))) : null,
        list.length > SW_FIRST ? h("button", { class: "av-more", type: "button", onclick: () => { recipeState.all = recipeState.all === tag ? "" : tag; draw(); } },
          recipeState.all === tag ? "收起" : `看全部 ${list.length} 道`) : null,
        h("button", { class: "sw-new", type: "button", onclick: () => recipeEditSheet(null, load) }, h("span", { class: "food-tile sm add" }, icon("plus")),
          h("span", {}, h("b", {}, "新建食谱"), h("small", {}, "常做的菜存起来，一点就能记"))),
        tag === "我的" && !r.mine.length ? h("p", { class: "caption" }, "常做的菜存成食谱，以后一点就能记。") : null,
        h("p", { class: "caption" }, r.note));
    };
    draw();
  };
  load();
  return box;
}
// 连锁店（§203）：品牌官网公开的每份营养，按类列；点开看各份量、记一餐。数值照官网，按一份记
// §282 需求 4：品牌行（几类几样、官网更新日期）、分类胶囊、一行一个（份量、千卡、蛋白质、色条）
let chainCat = "";
async function chainsPage(view) {
  const r = await api("/iron/api/chains").catch(() => null);
  if (!r) { view.append(h("p", { class: "muted" }, "连锁店这次没读到，稍后再试。")); return; }
  for (const b of r.brands) {
    const cats = b.cats.map((c) => c.name);
    if (!cats.includes(chainCat)) chainCat = cats[0];
    const total = b.cats.reduce((a, c) => a + c.items.length, 0);
    const grid = h("div", { class: "sw-box" });
    const pills = h("div", { class: "hscroll tag-row" });
    const draw = () => {
      pills.replaceChildren(...b.cats.map((c) => h("button", { class: `pill${c.name === chainCat ? " on" : ""}`, type: "button", "aria-pressed": String(c.name === chainCat), onclick: () => { chainCat = c.name; draw(); } },
        c.name, h("small", { class: "sw-n" }, ` ${c.items.length}`))));
      const items = b.cats.find((c) => c.name === chainCat)?.items || [];
      grid.replaceChildren(...items.map((x) => { const one = x.sizes[x.default];
        const sizes = x.sizes.length > 1 ? `${x.sizes.map((s) => s.size).join(" / ")} · 按${one.size} ${one.g} 克` : `${one.size} · ${one.g} 克`;
        return swRow(foodTile(x.name, null, "", "md"), x.name, `${sizes} · 蛋白质 ${one.protein_g} 克`, one.kcal, one, () => chainSheet(x, x.default)); }));
    };
    draw();
    view.append(h("section", { class: "chain-brand" },
      h("div", { class: "sw-brand" }, foodTile(b.name, null, "", "sm"), h("span", {}, h("b", {}, b.name, h("small", {}, ` ${cats.length} 类 · ${total} 样`)), h("small", {}, `官网公开的数据，${b.official_updated}更新`))),
      pills, swLegend(), grid));
  }
}
// 连锁店详情（§282 需求 5）：份量按钮写份量名、千卡、克数；切份量色条和数一起变；钠、钙各一格；吃了几份、合计、记进哪一餐
function chainSheet(x, i0 = 0) {
  let i = i0, servings = 1;
  const body = h("div", { class: "sheet-stack" });
  const draw = () => {
    const s = x.sizes[i];
    const k = (v) => Math.round(v * servings * 10) / 10;
    body.replaceChildren(
      x.sizes.length > 1 ? h("div", { class: "sw-sizes", role: "tablist", style: `grid-template-columns:repeat(${x.sizes.length},minmax(0,1fr))` },
        x.sizes.map((z, j) => h("button", { type: "button", class: j === i ? "on" : "", "aria-selected": String(j === i), onclick: () => { i = j; draw(); } },
          h("b", {}, z.size), h("span", {}, String(z.kcal), h("small", {}, "千卡")), h("small", {}, `${z.g} 克`)))) : null,
      h("div", { class: "sw-card" }, h("div", { class: "sw-head" }, h("b", {}, String(s.kcal), h("small", {}, "千卡")), h("small", {}, `${s.size} · ${s.g} 克`)),
        h("p", { class: "sw-why" }, "热量从哪来 · 按三大营养素折算的比例"), swBar(s, true), swGrid(s),
        h("div", { class: "sw-minor" }, h("span", {}, "钠", h("b", {}, String(s.sodium_mg), h("small", {}, "毫克"))), h("span", {}, "钙", h("b", {}, String(s.calcium_mg), h("small", {}, "毫克"))))),
      h("div", { class: "qa-row" }, h("span", { class: "label" }, "吃了几份"),
        h("button", { class: "icon-btn", type: "button", "aria-label": "少一份", onclick: () => { servings = Math.max(1, servings - 1); draw(); } }, "−"),
        h("b", { class: "sw-g" }, String(servings), h("small", {}, "份")),
        h("button", { class: "icon-btn", type: "button", "aria-label": "多一份", onclick: () => { servings = Math.min(5, servings + 1); draw(); } }, "+")),
      h("div", { class: "sw-tot" }, h("small", {}, `吃 ${servings} 份一共`), h("div", {},
        [["千卡", Math.round(s.kcal * servings)], ["蛋白质", k(s.protein_g)], ["碳水", k(s.carbs_g)], ["脂肪", k(s.fat_g)]].map(([t, v], n) =>
          h("span", { class: n ? `sw-t-${SW_KEYS[n - 1][0]}` : "" }, h("b", {}, String(v), n ? h("small", {}, "克") : null), h("small", {}, t))))),
      h("p", { class: "caption" }, `${x.brand}官网营养计算器，${x.official_updated}更新`));
  };
  draw();
  (async () => {
    const day = await api("/iron/api/meals").catch(() => null);
    if (!day) { openSheet(x.name, body, h("p", { class: "muted" }, "今天的饮食这次没读到，只能看不能记。")); return; }
    kindSheet(`${x.brand}${x.name}`, day, async (kind) => {
      const s = x.sizes[i];
      await api("/iron/api/meals/foods", { method: "POST", body: JSON.stringify({ kind, foods: [{ name: s.food_name, food_id: s.food_id, grams: s.g * servings, oil: "正常" }] }) });
      flash(`记下了：${s.food_name}${servings > 1 ? ` × ${servings}` : ""}`);
    }, body);
  })();
}

function recipesCard(today, redraw, grid = false) {
  const box = h("div", { class: "recipes" }, h("p", { class: "muted" }, "正在读食谱…"));
  const load = async () => {
    const r = await api("/iron/api/recipes").catch(() => null);
    if (!r) { box.replaceChildren(h("p", { class: "muted" }, "食谱这次没读到，稍后再试。")); return; }
    const draw = () => {
      const tag = recipeState.tag;
      const list = tag === "我的" ? r.mine : r.recommended.filter((x) => tag === "推荐" || x.tags.includes(tag));
      box.replaceChildren(
        h("div", { class: "hscroll tag-row" }, ["推荐", ...r.tags, "我的"].map((k) => h("button", { class: `pill${tag === k ? " on" : ""}`, type: "button", "aria-pressed": String(tag === k),
          onclick: () => { recipeState.tag = k; draw(); } }, k === "我的" && r.mine.length ? `我的 ${r.mine.length}` : k))),
        h("div", { class: grid ? "recipe-grid" : "hscroll recipe-row" },
          ...list.map((x) => h("button", { class: "recipe-card", type: "button", onclick: () => recipeSheet(x, today(), redraw, load) },
            foodTile(x.name, x.image, "", "cover"),
            h("span", { class: "rc-text" }, h("b", {}, x.name), h("small", {}, `${Math.round(x.per_serving.kcal)} 千卡 · ${Math.round(x.per_serving.protein_g)} 克蛋白`)))),
          h("button", { class: "recipe-card new", type: "button", onclick: () => recipeEditSheet(null, load) },
            h("span", { class: "food-tile cover add" }, icon("plus")), h("span", { class: "rc-text" }, h("b", {}, "新建食谱"), h("small", {}, "常做的菜存起来")))),
        tag === "我的" && !r.mine.length ? h("p", { class: "caption" }, "常做的菜存成食谱，以后一点就能记。") : null,
        h("p", { class: "caption" }, r.note));
    };
    draw();
  };
  load();
  return box;
}

function recipeSheet(x, day, redraw, reload) {
  let servings = 1;
  const shown = h("b", { class: "num" }, "1");
  const per = h("p", { class: "muted" });
  const upd = () => { shown.textContent = String(servings); per.textContent = `吃 ${servings} 份：约 ${Math.round(x.per_serving.kcal * servings)} 千卡、蛋白质 ${Math.round(x.per_serving.protein_g * servings)} 克`; };
  upd();
  const step = (d) => () => { servings = Math.min(3, Math.max(0.5, servings + d)); upd(); };
  kindSheet(x.name, day, async (kind) => redraw(await api(`/iron/api/recipes/${x.id}/log`, { method: "POST", body: JSON.stringify({ kind, servings }) })),
    h("div", { class: "sheet-stack" },
      foodTile(x.name, x.image, "", "hero"), imageCredit(x.image),
      x.tags?.length ? h("div", { class: "tags" }, x.tags.map((t) => chip(t))) : null,
      // §282 需求 5：每份千卡（数据标的数）、满宽色条、三格克数和占比
      h("div", { class: "sw-card" }, h("div", { class: "sw-head" }, h("b", {}, String(Math.round(x.per_serving.kcal)), h("small", {}, "千卡")), h("small", {}, "每份")),
        h("p", { class: "sw-why" }, "热量从哪来 · 按三大营养素折算的比例"), swBar(x.per_serving, true), swGrid(x.per_serving)),
      h("div", {}, h("h3", {}, `原料（${x.servings} 份的量）`), h("ul", { class: "tips" }, [...x.parts.map((p) => h("li", {}, `${p.name} ${p.grams} 克`)), x.oil ? h("li", {}, `食用油 ${x.oil} 克`) : null])),
      x.steps.length ? h("div", {}, h("h3", {}, "做法"), h("ol", { class: "tips" }, x.steps.map((s) => h("li", {}, s)))) : null,
      h("div", { class: "qa-row" }, h("span", { class: "label" }, "吃了几份"),
        h("button", { class: "icon-btn", type: "button", "aria-label": "少半份", onclick: step(-0.5) }, "−"), shown,
        h("button", { class: "icon-btn", type: "button", "aria-label": "多半份", onclick: step(0.5) }, "+")), per,
      x.mine ? h("div", { class: "btn-row" },
        h("button", { class: "btn quiet small", type: "button", onclick: () => recipeEditSheet(x, reload) }, icon("edit", "sm"), "改"),
        h("button", { class: "link", type: "button", onclick: async (e) => {
          const b = e.currentTarget;
          if (b.dataset.sure !== "1") { b.dataset.sure = "1"; b.textContent = "确定删除？"; return; }
          try { await api(`/iron/api/recipes/${x.id}`, { method: "DELETE" }); closeSheet(); flash("删掉了"); reload(); } catch (err) { flash(err.message); }
        } }, "删除")) : null));
}

function recipeEditSheet(x, reload) {
  const name = h("input", { type: "text", maxlength: "20", placeholder: "名字，比如我的增肌早餐", value: x?.name || "", "aria-label": "食谱名字" });
  let servings = x?.servings || 1;
  const sv = h("b", { class: "num" }, String(servings));
  const tags = new Set(x?.tags || []);
  const lines = foodLines((x?.parts || []).map((p) => ({ name: p.name, food_id: p.food_id, grams: p.grams })), { oil: false });
  const oil = scrub(h("input", { type: "number", inputmode: "numeric", min: "0", max: "200", step: "1", value: String(x?.oil ?? 0), "aria-label": "油（克）" }));
  const steps = h("textarea", { rows: "3", maxlength: "360", placeholder: "做法，一行一步（可不填）" });
  steps.value = (x?.steps || []).join("\n");
  const msg = h("p", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button", onclick: async () => {
    const parts = lines.read().filter((p) => p.food_id).map((p) => ({ food_id: p.food_id, grams: p.grams }));
    if (!name.value.trim()) { msg.className = "error"; msg.textContent = "起个名字"; return; }
    if (!parts.length) { msg.className = "error"; msg.textContent = "至少加一样原料"; return; }
    const body = { name: name.value.trim(), servings, tags: [...tags], parts, oil: Number(oil.value) || 0, steps: steps.value.split("\n").map((s) => s.trim()).filter(Boolean).slice(0, 6) };
    go.disabled = true;
    try { await api(x ? `/iron/api/recipes/${x.id}` : "/iron/api/recipes", { method: x ? "PUT" : "POST", body: JSON.stringify(body) }); closeSheet(); flash("存好了"); recipeState.tag = "我的"; reload(); }
    catch (err) { msg.className = "error"; msg.textContent = err.message; go.disabled = false; }
  } }, "保存食谱");
  openSheet(x ? "改食谱" : "新建食谱", name,
    h("div", { class: "qa-row" }, h("span", { class: "label" }, "一共几份"),
      h("button", { class: "icon-btn", type: "button", "aria-label": "少一份", onclick: () => { servings = Math.max(1, servings - 1); sv.textContent = String(servings); } }, "−"), sv,
      h("button", { class: "icon-btn", type: "button", "aria-label": "多一份", onclick: () => { servings = Math.min(10, servings + 1); sv.textContent = String(servings); } }, "+")),
    h("div", { class: "pills", role: "group" }, ["减脂", "增肌", "早餐", "带饭", "外卖"].map((tg) => h("button", { class: `pill${tags.has(tg) ? " on" : ""}`, type: "button", "aria-pressed": String(tags.has(tg)),
      onclick: (e) => { if (!tags.delete(tg)) tags.add(tg); e.currentTarget.classList.toggle("on"); e.currentTarget.setAttribute("aria-pressed", String(tags.has(tg))); } }, tg))),
    h("h3", { class: "pm-title" }, "原料（全部份数的量，生重）"), lines.el,
    h("label", { class: "pm-row" }, h("span", {}, h("b", {}, "油"), h("small", { class: "muted" }, "整锅用了多少克，一勺约 10 克")), oil),
    steps, go, msg, h("p", { class: "caption" }, "只有你自己能看到；营养按食物库算。"));
}

// 饮食计划一顿能换成什么：常吃的、食谱、减脂餐（饮食计划页和对话里共用，§516）
async function dietPicks() {
  const [rec, usual, pre] = await Promise.all([api("/iron/api/recipes").catch(() => ({ recommended: [], mine: [] })),
    api("/iron/api/meals/usual").catch(() => ({ usual: [] })), api("/iron/api/meals/presets").catch(() => ({ presets: [] }))]);
  return [
    ...usual.usual.map((u) => ({ group: "常吃的", ref: { type: "meal", id: u.id }, name: u.name, kcal: u.kcal, protein_g: u.protein_g, image: u.image })),
    ...rec.mine.map((r) => ({ group: "我的食谱", ref: { type: "mine", id: r.id }, name: r.name, kcal: r.per_serving.kcal, protein_g: r.per_serving.protein_g, image: r.image })),
    ...rec.recommended.map((r) => ({ group: "推荐食谱", ref: { type: "recipe", id: r.id }, name: r.name, kcal: r.per_serving.kcal, protein_g: r.per_serving.protein_g, image: r.image })),
    ...pre.presets.map((x) => ({ group: "减脂餐", ref: { type: "preset", id: x.id }, name: x.name, kcal: x.kcal, protein_g: x.protein_g, image: x.image })),
  ];
}

// 饮食计划（§251，取代原来每顿一个下拉框的弹层）：工作日 / 周末各一套；上面合计对目标，下面四顿各一张卡（替换、清空，
// 空的"选一样"）；替换从底下拉出，能搜、分四类、写换了以后多几千卡；最下面换一整套去方案库
async function dietPlanPage(view) {
  let p = await api("/iron/api/diet/plan");
  let set = p.today_set;
  const options = await dietPicks();
  const body = h("div", { class: "dz-plan" });
  const put = async (slot, ref, done) => {
    try { p = await api("/iron/api/diet/plan", { method: "PUT", body: JSON.stringify({ set, slot, ref }) }); draw(); flash(done); } catch (err) { flash(err.message); }
  };
  const draw = () => {
    const slots = p.sets[set] || {}, tot = p.totals[set], want = p.target;
    const diff = want ? tot.kcal - want.kcal : 0;
    const far = want && Math.abs(diff) / want.kcal > 0.15;
    const scale = want ? Math.max(tot.kcal, want.kcal * 1.18) : Math.max(1, tot.kcal);
    const sum = h("div", { class: "dz-sum" },
      h("div", { class: "dz-sum-r" }, h("span", {}, "这一套"), want ? h("span", {}, `每天目标 ${want.kcal} 千卡`) : null),
      h("div", { class: "dz-sum-r" }, h("b", { class: "num" }, String(tot.kcal), h("small", {}, "千卡")),
        want ? h("span", {}, diff === 0 ? "正好" : diff < 0 ? `比目标少 ${-diff}` : `比目标多 ${diff}`) : null),
      h("div", { class: "dz-tbar", role: "img", "aria-label": `这一套 ${tot.kcal} 千卡${want ? `，目标 ${want.kcal}` : ""}` },
        h("i", { style: `width:${Math.min(100, (tot.kcal / scale) * 100)}%` }), want ? h("u", { style: `left:${(want.kcal / scale) * 100}%` }) : null),
      h("div", { class: "dz-sum-r small" }, h("span", {}, "蛋白质 ", h("b", { class: "dz-pro" }, String(tot.protein_g)), want ? ` / ${want.protein_g} 克` : " 克"),
        want ? h("span", {}, "竖线是目标") : null),
      far && tot.kcal > 0 ? h("p", { class: "dz-warn" }, diff < 0 ? "比目标少了不少：可以把哪一顿换大一点，或者换一整套方案。" : "比目标多了不少：可以把哪一顿换小一点，或者换一整套方案。") : null);
    const card = (k) => {
      const x = slots[k];
      if (!x) return h("div", { class: "dz-slot empty" }, h("span", { class: "dz-th" }, icon("plus")),
        h("div", { class: "dz-tx" }, h("small", {}, k), h("b", {}, "空着")),
        h("div", { class: "dz-sacts" }, h("button", { class: "dz-btn go", type: "button", onclick: () => planPickSheet(k, null, options, (o) => put(k, o.ref, `${k}选了${o.name}`)) }, "选一样")));
      return h("div", { class: "dz-slot" }, h("span", { class: "dz-th" }, foodTile(x.name, x.image, "", "md")),
        h("div", { class: "dz-tx" }, h("small", {}, k), h("b", {}, x.name),
          x.missing ? h("span", { class: "error" }, "原来选的已经没有了") : h("span", { class: "num" }, `${Math.round(x.kcal)} 千卡 · `, h("em", {}, `蛋白 ${Math.round(x.protein_g)}g`))),
        h("div", { class: "dz-sacts" },
          h("button", { class: "dz-btn", type: "button", "aria-label": `替换${k}：${x.name}`, onclick: () => planPickSheet(k, x, options, (o) => put(k, o.ref, `${k}换成了${o.name}`)) }, "替换"),
          h("button", { class: "dz-btn del", type: "button", "aria-label": `清空${k}`, onclick: () => put(k, null, `清空了${k}`) }, "清空")));
    };
    body.replaceChildren(
      h("div", { class: "seg seg-2 dz-sets", role: "tablist" }, [["weekday", "工作日"], ["weekend", "周末"]].map(([k, n]) => h("a", { href: "#home/eat-plan", role: "tab", class: set === k ? "on" : "", "aria-selected": String(set === k), onclick: (e) => { e.preventDefault(); set = k; draw(); } }, n))),
      sum, ...p.slots.map(card),
      h("a", { class: "dz-lib", href: "#atlas/plans/diet" }, h("span", {}, h("b", {}, "换一整套"), h("small", {}, "去饮食方案库挑，换了能撤销")), icon("chevron", "sm")),
      h("p", { class: "caption" }, "食谱按 1 份算，只有你自己看得到。"));
  };
  draw();
  view.append(body);
}

// 换一样（§251）：能搜；常吃的、我的食谱、推荐食谱、减脂餐四类；右边写换了以后这一顿多几千卡；现在用的标"现在的"
function planPickSheet(slot, current, options, onPick) {
  const groups = ["常吃的", "我的食谱", "推荐食谱", "减脂餐"].filter((g) => options.some((o) => o.group === g));
  const same = (o) => current && o.ref.type === current.type && o.ref.id === current.id;
  let cat = options.find(same)?.group || (groups.includes("推荐食谱") ? "推荐食谱" : groups[0]);
  const q = h("input", { type: "search", placeholder: "搜食谱：三文鱼、牛肉…", "aria-label": "搜" });
  const cats = h("div", { class: "pills dz-cats" });
  const list = h("div", { class: "dz-opts" });
  const draw = () => {
    const word = q.value.trim();
    cats.hidden = !!word;
    cats.replaceChildren(...groups.map((g) => h("button", { class: `pill${g === cat ? " on" : ""}`, type: "button", "aria-pressed": String(g === cat), onclick: () => { cat = g; draw(); } }, g)));
    const shown = options.filter((o) => (word ? o.name.includes(word) : o.group === cat));
    list.replaceChildren(...(shown.length ? shown.map((o) => {
      const d = current ? Math.round(o.kcal - current.kcal) : null;
      return h("button", { class: `dz-opt${same(o) ? " cur" : ""}`, type: "button", onclick: () => { if (same(o)) { closeSheet(); return; } closeSheet(); onPick(o); } },
        foodTile(o.name, o.image, "", "md"),
        h("span", { class: "dz-tx" }, h("b", {}, o.name), h("span", { class: "num" }, `${Math.round(o.kcal)} 千卡 · `, h("em", {}, `蛋白 ${Math.round(o.protein_g || 0)}g`))),
        h("span", { class: `dz-d num${d > 0 ? " up" : d < 0 ? " dn" : ""}` }, same(o) ? "现在的" : d == null ? "" : d > 0 ? `+${d}` : d < 0 ? `−${-d}` : "一样"));
    }) : [h("p", { class: "muted" }, word ? "没找到，换个叫法试试" : "这一类还没有")]));
  };
  q.addEventListener("input", draw);
  draw();
  openSheet(current ? `换${slot}` : `${slot}选一样`, q, cats, list);
}

// 推荐这一餐、减脂餐：暂时不在页面上（spec [2026-10-23] §35），接口保留，以后要用时放回饮食页
function recommendBox(redraw) {
  const out = h("div");
  const go = h("button", { class: "btn block", type: "button" }, icon("food", "sm"), "推荐这一餐");
  go.addEventListener("click", async () => {
    go.disabled = true; out.replaceChildren(h("p", { class: "muted" }, "营养师在按你的目标、今天还差多少、天气和状态挑…"));
    try {
      const r = await api("/iron/api/meals/recommend", { method: "POST", body: JSON.stringify({ kind: foodState.kind || mealKindNow(), appetite: foodState.appetite }) });
      out.replaceChildren(recCard(r, redraw));
    } catch (err) { out.replaceChildren(errLine(err)); }
    go.disabled = false;
  });
  return h("div", { class: "card" },
    h("div", { class: "muted" }, "胃口"), pills(APPETITES, foodState.appetite, (v) => { foodState.appetite = v; }),
    go, out);
}

function recCard(r, redraw) {
  const rec = r.recommendation, tot = r.total;
  const save = h("button", { class: "btn ghost block", type: "button" }, icon("check", "sm"), "就吃这个，记下来");
  save.addEventListener("click", async () => {
    save.disabled = true;
    try {
      const d = await api("/iron/api/meals/record", { method: "POST", body: JSON.stringify({
        kind: foodState.kind || mealKindNow(), name: rec.title, items: rec.dishes.map((x) => `${x.name}${x.amount ? ` ${x.amount}` : ""}`), macros: tot }) });
      save.textContent = "已记下"; redraw(d);
    } catch (err) { save.disabled = false; flash(err.message); }
  });
  return h("div", { class: "rec" },
    h("h3", {}, rec.title),
    rec.why ? h("p", { class: "lede" }, rec.why) : null,
    h("div", { class: "tags" }, r.considered.map((x) => chip(x))),
    h("div", { class: "rows" }, rec.dishes.map((x) => h("div", { class: "row-item" },
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.name), h("span", { class: "row-sub" }, [x.amount, `蛋白质 ${Math.round(x.protein_g)} 克`].filter(Boolean).join(" · "))),
      h("span", { class: "row-end" }, `${Math.round(x.kcal)} 千卡`)))),
    h("div", { class: "macro-grid" }, [["热量", tot.kcal, "千卡"], ["蛋白质", tot.protein_g, "克"], ["碳水", tot.carbs_g, "克"], ["脂肪", tot.fat_g, "克"]]
      .map(([k, v, u]) => h("div", {}, h("b", {}, Math.round(v), h("small", {}, u)), h("span", {}, k)))),
    r.remaining ? h("p", { class: "caption" }, `今天还剩约 ${Math.round(r.remaining.kcal)} 千卡、蛋白质约 ${Math.round(r.remaining.protein_g)} 克`) : null,
    r.warning ? h("div", { class: "notice-line" }, icon("alert", "xs"), r.warning) : null,
    rec.tips ? h("p", { class: "muted" }, rec.tips) : null,
    save, h("p", { class: "caption" }, "营养是估算的。"));
}

async function presetsBox(redraw) {
  const data = await api("/iron/api/meals/presets").catch(() => ({ presets: [], note: "" }));
  const grid = h("div", { class: "rows" });
  const draw = () => grid.replaceChildren(...data.presets.filter((p) => foodState.scene === "全部" || p.scene === foodState.scene).map((p) =>
    h("div", { class: "row-item preset" },
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, p.name, h("span", { class: "scene" }, p.scene)),
        h("span", { class: "row-sub" }, `${p.kcal} 千卡 · 蛋白质 ${p.protein_g} 克 · 碳水 ${p.carbs_g} 克 · 脂肪 ${p.fat_g} 克`),
        p.tip ? h("span", { class: "row-sub" }, p.tip) : null),
      h("button", { class: "btn small ghost", type: "button", onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { redraw(await api("/iron/api/meals/preset", { method: "POST", body: JSON.stringify({ preset: p.id, kind: foodState.kind || mealKindNow() }) })); e.target.textContent = "已记"; }
        catch (err) { flash(err.message); }
      } }, "记一餐"))));
  draw();
  return h("div", { class: "card" }, pills(SCENES, foodState.scene, (v) => { foodState.scene = v; draw(); }), grid,
    h("p", { class: "caption" }, data.note));
}

// ---- 数据：人体图 → 常看指标 → 每周复盘 → 其余指标 → 导入数据（spec [2026-10-23] §13）-------------------
// 数据页（spec [2026-10-23] §26）：重要指标在前；目标与计算一组；其余放在更多指标里，有数据才显示
const IMPORTANT = ["weight", "body_fat", "waist", "resting_hr", "hrv", "sleep", "steps", "active_kcal"];  // 常记的：缺了提示补记录
const METRIC_ORDER = ["weight", "weight_trend", "body_fat", "waist", "lean_mass", "bmi",
  "resting_hr", "hrv", "blood_pressure", "vo2max",
  "steps", "active_kcal", "exercise_min", "sleep", "bmr", "tdee", "kcal_target", "protein_target"];
const IMPORTANT_NAMES = { weight: "体重", body_fat: "体脂率", waist: "腰围", resting_hr: "静息心率", hrv: "心率变异性", sleep: "睡眠时长", steps: "步数", active_kcal: "活动消耗" };
// 能自己记的（指标 → 记录的种类）；血压要记收缩压和舒张压两个数
const MANUAL = { weight: ["weight"], body_fat: ["body_fat"], waist: ["waist"], resting_hr: ["resting_hr"], sleep: ["sleep"], blood_pressure: ["systolic", "diastolic"] };
// 计算出来的指标不能直接改：写明由什么算出、去哪里改
const CALC_FROM = {
  bmi: ["由体重和身高算出。", "体重和身高都在「我」里改。"],
  bmr: ["由体重、身高、年龄、性别算出。", "身高、出生日期、性别、体重都在「我」里改。"],
  tdee: ["基础代谢乘以日常活动水平。", "活动水平在「我」里改。"],
  kcal_target: ["每日总消耗按目标加减，再加上 IronM 复盘里调的调整量。", "目标在「我」里改；调整量在饮食页能撤销。"],
  protein_target: ["按体重和目标算出。", "目标和体重都在「我」里改。"],
};

// 身体数据（§146）：上面只放体重（带每周变化）、BMI、体脂率；其余收进两块，点开再看：
// "全部指标"（其余指标和还没记的合成一列，最下面是原始记录）、"这周训练"（每周复盘和肌肉恢复）
const TOP3 = ["weight", "weight_trend", "bmi", "body_fat"];
function fold(title, sub, ...body) {
  return h("details", { class: "me-more body-fold" },
    h("summary", {}, h("span", { class: "row-main" }, h("span", { class: "row-title" }, title), sub ? h("span", { class: "row-sub" }, sub) : null), icon("chevron", "xs")),
    h("div", { class: "me-more-body" }, ...body));
}
async function dataPart(view) {
  const [list, muscles, brief, mine, pz] = await Promise.all([
    metrics(), api("/iron/api/muscles").catch(() => null), api("/iron/api/brief").catch(() => null), profile().catch(() => null),
    api("/iron/api/posture").catch(() => null)]);
  const m = byKey(list);
  const weight = m.weight || { key: "weight", name: "体重", unit: "公斤" };
  const fat = m.body_fat || { key: "body_fat", name: "体脂率", unit: "%" };
  const trend = m.weight_trend;
  const weightTile = tile(weight, { wide: true });
  if (trend && trend.value != null) {
    weightTile.querySelector(".tile-head").after(h("div", { class: "tile-sub" }, `每周 ${valueText(trend)} ${String(trend.unit || "").replace("/周", "")}${trend.brief ? ` · ${trend.brief}` : ""}`));
  }
  view.append(h("div", { class: "fresh" }, icon("info", "xs"),
    list.as_of ? `数据截至 ${md(list.as_of)}${list.stale_days > 1 ? `（${list.stale_days} 天前）` : ""} · 点开看怎么算的、自己记一条` : "还没有同步到健康数据，可以先自己记一条"));
  view.append(h("div", { class: "tiles body-three" },
    weightTile,
    m.bmi ? tile(m.bmi) : tile({ key: "bmi", name: "BMI" }, { brief: "要先填身高体重", tone: "" }),
    fat.value != null ? tile(fat) : tile({ ...fat, unit: "" }, { brief: "", tone: "", empty: "点这里记" })));
  view.append(postureCard(pz));  // 体态分析（§421）

  // 全部指标：有数的按原来的顺序，常记的还没记的接在后面（原来的"还缺 N 项"）
  const have = METRIC_ORDER.filter((k) => !TOP3.includes(k) && m[k] && m[k].value != null);
  const lack = IMPORTANT.filter((k) => !TOP3.includes(k) && !(m[k] && m[k].value != null));
  const metricRow = (x) => h("button", { class: "row-item", type: "button", onclick: () => metricSheet(x) },
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.name), x.brief ? h("span", { class: "row-sub" }, x.brief) : null),
    h("span", { class: "row-end" }, h("b", { style: "color:var(--ink)" }, valueText(x)), x.unit || "", icon("chevron", "sm")));
  const lackRow = (k) => h("button", { class: "row-item", type: "button", onclick: () => (MANUAL[k] ? recordSheet(IMPORTANT_NAMES[k], MANUAL[k]) : appleSheet()) },
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, IMPORTANT_NAMES[k]), h("span", { class: "row-sub" }, MANUAL[k] ? "还没记录" : "还没记录，要手表或苹果健康")),
    h("span", { class: "row-end" }, MANUAL[k] ? "记一条" : "导入", icon("chevron", "sm")));
  const raw = h("details", { class: "raw-fold" }, h("summary", {}, "看原始记录", icon("chevron", "xs")));
  raw.addEventListener("toggle", async () => {
    if (!raw.open || raw.dataset.loaded) return;
    raw.dataset.loaded = "1";
    raw.append(await catalogSection());
  });
  view.append(fold("全部指标", `${have.length} 项${lack.length ? ` · 还有 ${lack.length} 项没记` : ""}`,
    h("div", { class: "card" }, h("div", { class: "rows" }, have.map((k) => metricRow(m[k])), lack.map(lackRow))),
    raw));

  // 这周训练：每周复盘在上，肌肉恢复在下
  const tired = (muscles?.muscles || []).filter((x) => x.tier !== "ready" || x.state === "sore").length;
  const weekSub = [brief?.week?.planned ? `完成 ${brief.week.done} / ${brief.week.planned} 次` : "",
    muscles?.sessions ? `${tired} 块肌肉恢复中` : ""].filter(Boolean).join(" · ");
  view.append(fold("这周训练", weekSub,
    brief ? weekCard(brief.week) : null,
    muscles ? bodyMap(muscles, mine?.sex) : failed(new Error("肌肉恢复暂时算不出来"), () => render())));
}

// ---- 打卡照片（spec [2026-10-23] §117）：挂在那次打卡记录上，在轨迹里看；只有本人能取，不交给模型 ----
// 带登录凭证取图（<img src> 带不上凭证）；取不到就留空
async function authedImg(url, box, alt = "") {
  try {
    const res = await fetch(url, { headers: { Authorization: `Bearer ${store.get()}` } });
    if (!res.ok) return;
    box.replaceChildren(h("img", { src: URL.createObjectURL(await res.blob()), alt }));
  } catch { /* 取不到就留空 */ }
}

// 选一张照片：先缩小再留着，打卡记下以后再传
function photoSlot(label, hint) {
  const slot = { blob: null };
  const input = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", class: "sr-only" });
  const view = h("span", { class: "ps-view" }, icon("camera", "sm"));
  const msg = h("small", { class: "ps-msg" }, hint);
  input.addEventListener("change", async () => {
    const f = input.files[0]; input.value = "";
    if (!f) return;
    if (!/^image\/(jpeg|png|webp)$/.test(f.type)) { msg.className = "ps-msg error"; msg.textContent = "照片只支持 JPG、PNG、WebP"; return; }
    const b = await shrinkPhoto(f);
    if (b.size > 5 * MB) { msg.className = "ps-msg error"; msg.textContent = "照片太大了，换一张试试"; return; }
    slot.blob = b; msg.className = "ps-msg"; msg.textContent = "换一张";
    view.replaceChildren(h("img", { src: URL.createObjectURL(b), alt: label }));
  });
  slot.el = h("label", { class: "photo-slot" }, input, view, h("b", {}, label), msg);
  return slot;
}

// 轨迹里的打卡照片：小图，点开看大图
function checkinThumb(x) {
  const box = h("span", { class: "log-thumb" });
  authedImg(`/iron/api/workouts/${x.id}/photo`, box, "打卡照片");
  return h("button", { class: "log-photo", type: "button", "aria-label": `${md(x.day)}的打卡照片`, onclick: () => {
    const big = h("div", { class: "meal-photo" });
    authedImg(`/iron/api/workouts/${x.id}/photo`, big, "打卡照片");
    openSheet(`${md(x.day)} 打卡照片`, big);
  } }, box);
}

// 还缺的重要指标：一张清单，能自己记的记一条，靠设备的导入（spec [2026-10-23] §29）
function lackSheet(keys, m) {
  openSheet("补记录", h("div", { class: "rows" }, keys.map((k) => {
    const name = IMPORTANT_NAMES[k], manual = MANUAL[k];
    return h("div", { class: "row-item" },
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, name), h("span", { class: "row-sub" }, manual ? "可以自己记" : "要连接手表或导入苹果健康")),
      manual ? h("button", { class: "btn small", type: "button", onclick: () => recordSheet(name, manual) }, icon("plus", "sm"), "记一条")
        : h("button", { class: "btn ghost small", type: "button", onclick: appleSheet }, "导入"));
  })));
}

// 自己记一条、改值、删一条：写进同一份健康记录，来源"手动记录"；改和删保留原记录（mirobody 的更正与撤回）
function recordSheet(title, kinds) {
  openSheet(`记录${title}`, recordBox(kinds));
}
// 身体记录拨尺子（§467）：每格多少、长刻度隔多少、没记过时先放在哪
const REC_STEP = { weight: 0.1, body_fat: 0.1, sleep: 0.5, resting_hr: 1, systolic: 1, diastolic: 1 };  // 围度 0.5
const REC_MARK = { weight: 1, body_fat: 1, sleep: 1 };  // 其余每 10 格一个长刻度
const REC_USUAL = { weight: 65, body_fat: 20, waist: 80, hip: 95, chest: 95, arm: 30, thigh: 55, resting_hr: 65, sleep: 7, systolic: 120, diastolic: 80 };
const snap = (v, s) => +(Math.round(v / s) * s).toFixed(s < 1 ? 1 : 0);
// 左右拨的刻度尺：带子跟着手指走、中间一根针；键盘左右键一格
function tapeRuler({ min, max, step, mark, label, get, set }) {
  const W = 12, x = (v) => ((v - min) / step) * W, first = Math.ceil(min / mark - 1e-9) * mark;
  const labels = [];
  for (let v = first; v <= max + 1e-9; v += mark) labels.push(h("span", { style: `left:${x(v)}px` }, String(+v.toFixed(1))));
  const tape = h("div", { class: "tp-tape", style: `width:${x(max)}px;--tp-w:${W}px;--tp-m:${(mark / step) * W}px;--tp-o:${x(first)}px` }, ...labels);
  const el = h("div", { class: "tp", role: "slider", tabindex: "0", "aria-label": label, "aria-valuemin": String(min), "aria-valuemax": String(max) },
    tape, h("i", { class: "tp-needle", "aria-hidden": "true" }));
  const put = (v) => set(Math.min(max, Math.max(min, snap(v, step))));
  el.draw = (on) => {
    tape.style.transform = `translateX(${(el.clientWidth || 360) / 2 - x(get())}px)`;
    el.setAttribute("aria-valuenow", String(get())); el.classList.toggle("on", on);
  };
  let x0 = null, v0 = 0;
  el.addEventListener("pointerdown", (e) => { el.setPointerCapture(e.pointerId); x0 = e.clientX; v0 = get(); });
  el.addEventListener("pointermove", (e) => {
    if (x0 == null) return;
    const v = Math.min(max, Math.max(min, snap(v0 - Math.round((e.clientX - x0) / W) * step, step)));
    if (v !== get()) { put(v); buzz(4); }
  });
  el.addEventListener("pointerup", () => { x0 = null; });
  el.addEventListener("pointercancel", () => { x0 = null; });
  el.addEventListener("keydown", (e) => {
    const d = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
    if (d) { e.preventDefault(); put(get() + d * step); }
  });
  return el;
}
function recordBox(kinds) {
  const box = h("div", { class: "record-box" });
  const msg = h("p", { class: "muted", role: "status" });
  const list = h("div", { class: "rows" });
  const inputs = {}, st = {};  // st[kind] = { r, v, touched, step }
  const today = isoDay(new Date());
  const ago = (n) => isoDay(new Date(Date.now() - n * 864e5));
  const day = h("input", { type: "date", id: `rec-day-${kinds.join("-")}`, value: today, max: today, hidden: true, "aria-label": "哪天" });
  const dayBtns = ["今天", "昨天", "前天", "更早…"].map((t, i) => h("button", { type: "button", class: i ? "" : "on", "aria-pressed": String(!i), onclick: () => {
    dayBtns.forEach((b, j) => { b.classList.toggle("on", i === j); b.setAttribute("aria-pressed", String(i === j)); });
    day.hidden = i < 3; if (i < 3) day.value = ago(i); else day.showPicker?.();
    drawAll();
  } }, t));
  const refresh = async () => {
    const all = await Promise.all(kinds.map((k) => api(`/iron/api/readings?kind=${k}`)));
    list.replaceChildren(...all.flatMap((r) => r.rows.slice(0, 6).map((row) => readingRow(r, row, refresh, msg))));
    if (!list.childElementCount) list.append(h("p", { class: "muted" }, "还没有记录。"));
    for (const r of all) if (st[r.kind]) st[r.kind].r = r;
    return all;
  };
  const save = h("button", { class: "btn", type: "button" }, icon("check", "sm"), "记下");
  save.addEventListener("click", async () => {
    save.disabled = true; msg.className = "muted"; msg.textContent = "正在记下…";
    try {
      const filled = kinds.filter((k) => st[k]?.touched);  // 几项一起记时，拨过哪项记哪项（§196、§467）
      if (!filled.length) throw new Error("先拨一下尺子，或点数字直接填");
      for (const k of filled) {
        await api("/iron/api/readings", { method: "POST", body: JSON.stringify({ kind: k, value: st[k].v, day: day.value }) });
      }
      msg.textContent = "已记下，指标会按新数据重新算。";
      for (const k of filled) st[k].touched = false;
      cache.metrics = null; await refresh(); render(); drawAll();
    } catch (err) { msg.className = "error"; msg.textContent = err.message; }
    save.disabled = false;
  });
  // 跟上次比一句；第一次记不说
  const said = (s) => {
    const last = s.r.rows[0]?.value;
    if (!s.touched) return last == null ? "左右拨，先放在常见的数" : "左右拨，先放在你上次记的数";
    if (last == null) return "";
    const d = snap(s.v - last, s.step);
    return d === 0 ? "跟上次一样" : `比上次${d > 0 ? "多" : "少"} ${snap(Math.abs(d), s.step)} ${s.r.unit}`;
  };
  let pick = kinds[0];
  const parts = {};
  const drawAll = () => { for (const k of kinds) parts[k]?.draw(); };
  refresh().then((all) => {
    const many = all.length > 2;  // 围度和体脂：上面一排项目，下面一把尺子
    const chips = h("div", { class: "rec-chips" });
    const blocks = all.map((r) => {
      const k = r.kind, step = REC_STEP[k] ?? 0.5;
      const s = st[k] = { r, step, touched: false, v: snap(r.rows[0]?.value ?? Math.min(r.high, Math.max(r.low, REC_USUAL[k] ?? (r.low + r.high) / 2)), step) };
      const num = inputs[k] = scrub(h("input", { class: "rec-num num", type: "number", inputmode: "decimal", step: String(step), min: String(r.low), max: String(r.high),
        id: `rec-${k}`, "aria-label": `${r.title}（${r.unit}）` }), { step });
      const line = h("p", { class: "rec-say" });
      const ruler = tapeRuler({ min: r.low, max: r.high, step, mark: REC_MARK[k] ?? step * 10, label: `拨${r.title}`,
        get: () => s.v, set: (v) => { s.v = v; s.touched = true; drawAll(); } });  // 血压两项共用一块表，拨一个要重画另一个
      num.addEventListener("input", () => {
        const v = Number(num.value);
        if (num.value !== "" && v >= r.low && v <= r.high) { s.v = v; s.touched = true; drawAll(); }
      });
      const week = many ? {} : weekBars(r, s, day);
      const chip = many ? h("button", { type: "button", class: "rec-chip", onclick: () => { pick = k; for (const x of kinds) parts[x].show(); } }) : null;
      if (chip) { chip.draw = () => { chip.replaceChildren(h("small", {}, r.title), h("b", { class: "num" }, s.touched ? String(s.v) : (r.rows[0] ? String(r.rows[0].value) : "—"))); chip.classList.toggle("on", pick === k); chip.classList.toggle("done", s.touched); }; chips.append(chip); }
      const heart = RECORD_SCENES[k]?.(() => s.v, st, r) ?? null;  // 心率心跳（§469）、睡眠卧室、体重秤（§470）、血压表、体脂人、围度软尺（§471）
      const el = h("div", { class: "rec-item" },
        all.length > 1 && !many ? h("p", { class: "rec-label" }, r.title) : null, heart?.el || null,
        h("div", { class: "rec-big" }, num, h("span", {}, r.unit)), line, heart?.zone || null, ruler, week.el || null);
      parts[k] = {
        draw: () => { if (document.activeElement !== num) num.value = String(s.v); num.style.width = `${String(s.v).length * 0.55 + 0.1}em`; num.classList.toggle("pre", !s.touched); line.textContent = said(s); ruler.draw(s.touched); week.draw?.(); chip?.draw(); heart?.draw(); const w = heart?.words?.(); if (w) line.textContent = w + (s.touched && said(s) ? `，${said(s)}` : ""); },
        show: () => { el.hidden = many && pick !== k; chip?.draw(); },
      };
      parts[k].show();
      return el;
    });
    box.replaceChildren(
      h("div", { class: "rec-days" }, ...dayBtns), day,
      many ? chips : null, ...blocks, save, msg,
      h("h3", {}, "最近的记录"), list,
      h("p", { class: "caption" }, "改和删都会保留原来那条，可以追溯。手表、报告导入的数也能改。"));
    drawAll();
  }).catch((err) => box.replaceChildren(h("p", { class: "error" }, err.message)));
  box.append(...skeleton(120));
  return box;
}
// 静息心率的心脏（§469）：按当前心率"扑通、扑通"地跳，背后心电图从右往左走；记录表关了就停
function heartHero(bpm) {
  const cv = h("canvas", { "aria-hidden": "true" });
  const el = h("div", { class: "hbt" }, cv, h("i", { class: "hb-glow" }), h("i", { class: "hb-heart", style: "background-image: url(/iron/heart-v1.webp)", role: "img", "aria-label": "心脏按你拨的心率跳动" }));
  const zone = h("div", { class: "hb-zone" }, ...["偏慢 <50", "安静时常见 50–90", "偏快 >90"].map((t) => h("span", {}, t)));
  const draw = () => { const v = bpm(), z = v < 50 ? 0 : v > 90 ? 2 : 1; [...zone.children].forEach((x, i) => x.classList.toggle("on", i === z)); };
  if (calm()) return { el, zone, draw };
  const beats = [], cx = cv.getContext("2d"), SPEED = 0.11;  // 心电图每毫秒走多少像素
  let seen = false;
  const alive = () => (el.isConnected ? (seen = true) : !seen);  // 还没挂上页面时先等着；挂过又拿掉了就停
  const beat = () => {
    if (!alive()) return;
    const period = 60000 / bpm();
    el.style.setProperty("--d", `${Math.min(700, period * 0.75)}ms`);
    el.classList.remove("beat"); void el.offsetWidth; el.classList.add("beat");
    beats.push(performance.now()); if (beats.length > 40) beats.shift();
    setTimeout(beat, period);
  };
  const wave = (ms) => {  // P、QRS、T 三段，向上为正
    const g = (c, w, a) => a * Math.exp(-(((ms - c) / w) ** 2));
    return g(-120, 30, 6) + g(-14, 7, -7) + g(0, 9, 52) + g(16, 8, -16) + g(170, 45, 11);
  };
  const frame = (now) => {
    if (!alive()) return;
    const dpr = devicePixelRatio || 1, w = cv.clientWidth, ht = cv.clientHeight;
    if (w && cv.width !== Math.round(w * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(ht * dpr); }
    cx.setTransform(dpr, 0, 0, dpr, 0, 0); cx.clearRect(0, 0, w, ht);
    const base = ht * 0.6; cx.beginPath();
    for (let x = 0; x <= w; x += 2) {
      const t = now - (w - x) / SPEED; let y = 0;
      for (const b of beats) { const d = t - b; if (d > -200 && d < 300) y += wave(d); }
      if (x) cx.lineTo(x, base - y); else cx.moveTo(x, base - y);
    }
    const fade = cx.createLinearGradient(0, 0, w, 0);
    fade.addColorStop(0, "rgba(230, 40, 50, 0)"); fade.addColorStop(0.75, "rgba(230, 40, 50, 0.55)"); fade.addColorStop(1, "rgba(255, 90, 90, 0.95)");
    cx.strokeStyle = fade; cx.lineWidth = 2; cx.lineJoin = "round"; cx.stroke();
    requestAnimationFrame(frame);
  };
  beat(); requestAnimationFrame(frame);
  return { el, zone, draw };
}
// 睡眠的卧室（§470）：同一个房间夜里、天亮两张，睡得越久窗外越亮；没天亮时头上飘 z
function sleepScene(hours) {
  const dawn = h("img", { class: "sl-dawn", src: "/iron/sleep-dawn-v1.webp", alt: "" });
  const el = h("div", { class: "sl", "aria-hidden": "true" }, h("img", { src: "/iron/sleep-night-v1.webp", alt: "" }), dawn,
    ...["z", "z", "Z"].map((t) => h("b", { class: "sl-z" }, t)));
  const draw = () => {
    const light = Math.min(1, Math.max(0, (hours() - 4.5) / 3.5));  // 4.5 小时还全黑，8 小时太阳出来
    dawn.style.opacity = String(light); el.classList.toggle("up", light >= 1);
  };
  const words = () => { const v = hours(); return v < 5 ? "天还黑着就醒了" : v < 7 ? "天刚蒙蒙亮" : v < 8 ? "快睡到天亮了" : "睡到太阳出来了"; };
  return { el, draw, words };
}
// 体重的指针秤（§470）：一公斤转 13 度，只画看得见的那段刻度；转到位晃一下
function scaleDial(kg) {
  const NS = "http://www.w3.org/2000/svg", DEG = 13, CX = 165, CY = 250, R = 210;
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 330 250"); svg.setAttribute("class", "sc"); svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<defs><clipPath id="sc-win"><rect x="72" y="30" width="186" height="80" rx="18"/></clipPath>
    <linearGradient id="sc-deck" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="rgb(42 42 47)"/><stop offset="1" stop-color="rgb(20 20 23)"/></linearGradient>
    <linearGradient id="sc-edge" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-opacity=".85"/><stop offset=".22" stop-opacity="0"/><stop offset=".78" stop-opacity="0"/><stop offset="1" stop-opacity=".85"/></linearGradient>
    <pattern id="sc-rib" width="8" height="8" patternUnits="userSpaceOnUse"><rect width="8" height="8" fill="rgb(29 29 33)"/><rect width="8" height="3" fill="rgb(38 38 43)"/></pattern></defs>
    <rect x="14" y="10" width="302" height="232" rx="44" fill="url(#sc-deck)" stroke="rgb(255 255 255 / 12%)"/>
    <rect x="72" y="30" width="186" height="80" rx="18" fill="rgb(239 238 233)"/>
    <g clip-path="url(#sc-win)"><g class="sc-ring"></g></g>
    <rect x="72" y="30" width="186" height="80" rx="18" fill="url(#sc-edge)"/>
    <rect x="72" y="30" width="186" height="80" rx="18" fill="none" stroke="rgb(11 11 13)" stroke-width="3"/>
    <path d="M165 30h-3v68l3 8 3-8V30z" fill="rgb(210 58 46)"/>
    <rect x="52" y="128" width="96" height="96" rx="26" fill="url(#sc-rib)"/><rect x="182" y="128" width="96" height="96" rx="26" fill="url(#sc-rib)"/>`;
  const ring = svg.querySelector(".sc-ring");
  ring.style.transformOrigin = `${CX}px ${CY}px`;
  const draw = () => {
    const v0 = kg(); let out = "";
    for (let t = Math.floor(v0 - 6) * 2; t <= Math.ceil(v0 + 6) * 2; t++) {
      const v = t / 2, a = ((v * DEG - 90) * Math.PI) / 180, L = t % 2 === 0, r1 = R - (L ? 20 : 11), c = Math.cos(a), sn = Math.sin(a);
      out += `<line x1="${CX + R * c}" y1="${CY + R * sn}" x2="${CX + r1 * c}" y2="${CY + r1 * sn}" stroke="rgb(26 26 28)" stroke-width="${L ? 2.4 : 1.4}"/>`;
      if (L) { const x = CX + (R - 34) * c, y = CY + (R - 34) * sn;
        out += `<text x="${x}" y="${y + 6}" font-weight="700" font-size="${v % 5 ? 17 : 21}" fill="rgb(26 26 28)" text-anchor="middle" transform="rotate(${v * DEG} ${x} ${y})">${v}</text>`; }
    }
    ring.innerHTML = out; ring.style.transform = `rotate(${-v0 * DEG}deg)`;
  };
  return { el: h("div", { class: "sc-wrap" }, svg), draw };
}
// 血压表（§471）：黑针高压、灰针低压，0–300 占 270 度；只挂在高压那一项上，两项都拨过才下结论
function bpGauge(_, st) {
  const NS = "http://www.w3.org/2000/svg", ang = (v) => -135 + (v / 300) * 270;
  const P = (v, r) => { const a = ((ang(v) - 90) * Math.PI) / 180; return [150 + r * Math.cos(a), 150 + r * Math.sin(a)]; };
  let t = "";
  for (let v = 0; v <= 300; v += 2) { const L = v % 20 === 0, M = v % 10 === 0, [x1, y1] = P(v, 118), [x2, y2] = P(v, L ? 102 : M ? 108 : 112);
    t += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="rgb(42 41 37)" stroke-width="${L ? 2.2 : 1}"/>`;
    if (L) { const [x, y] = P(v, 88); t += `<text x="${x}" y="${y + 4}" text-anchor="middle" font-size="${v % 40 ? 11 : 13}" font-weight="700" fill="rgb(42 41 37)">${v}</text>`; } }
  const [a1, b1] = P(140, 120), [a2, b2] = P(300, 120);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 300 292"); svg.setAttribute("class", "bp"); svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<defs><radialGradient id="bp-face" cx="50%" cy="45%" r="60%"><stop offset="0" stop-color="rgb(244 243 238)"/><stop offset="1" stop-color="rgb(217 215 207)"/></radialGradient></defs>
    <circle cx="150" cy="150" r="138" fill="rgb(17 17 20)" stroke="rgb(255 255 255 / 14%)" stroke-width="2"/><circle cx="150" cy="150" r="122" fill="url(#bp-face)"/>
    <path d="M${a1} ${b1} A120 120 0 0 1 ${a2} ${b2}" stroke="rgb(210 58 46 / 55%)" stroke-width="5" fill="none"/>${t}
    <text x="150" y="208" text-anchor="middle" font-size="12" fill="rgb(85 83 76)" font-weight="600">mmHg</text>
    <g class="bp-nd lo"><path d="M148 150 L150 62 L152 150 Z" fill="rgb(107 105 98)"/></g><g class="bp-nd hi"><path d="M147 150 L150 40 L153 150 Z" fill="rgb(17 17 17)"/></g>
    <circle cx="150" cy="150" r="9" fill="rgb(17 17 17)"/><circle cx="150" cy="150" r="3" fill="rgb(210 58 46)"/>`;
  const hi = () => st.systolic, lo = () => st.diastolic;
  const draw = () => { if (hi()) svg.querySelector(".hi").style.transform = `rotate(${ang(hi().v)}deg)`; if (lo()) svg.querySelector(".lo").style.transform = `rotate(${ang(lo().v)}deg)`; };
  const words = () => {
    if (!hi()?.touched && !lo()?.touched) return "";
    if (!hi()?.touched || !lo()?.touched) return `再拨一下${hi()?.touched ? "低压" : "高压"}`;
    const H = hi().v, L = lo().v;
    return H >= 140 || L >= 90 ? "偏高，坐着歇 5 分钟再量一次" : H < 90 || L < 60 ? "偏低，有头晕就歇一会儿" : "在常见范围里";
  };
  return { el: h("div", { class: "bp-wrap" }, svg), draw, words };
}
// 体脂（§471）：同一个人瘦、胖两张叠着，10% 全瘦、28% 全胖
function bodyFatFigure(pct) {
  const soft = h("img", { class: "bf-soft", src: "/iron/body-soft-v1.webp", alt: "" });
  const el = h("div", { class: "bf", "aria-hidden": "true" }, h("img", { src: "/iron/body-lean-v1.webp", alt: "" }), soft);
  const zone = h("div", { class: "hb-zone" }, ...["能看到腹肌 <12", "男性常见 12–25", "偏高 >25"].map((t) => h("span", {}, t)));
  const draw = () => { const v = pct(), z = v < 12 ? 0 : v > 25 ? 2 : 1;
    soft.style.opacity = String(Math.min(1, Math.max(0, (v - 10) / 18))); [...zone.children].forEach((x, i) => x.classList.toggle("on", i === z)); };
  return { el, zone, draw };
}
// 围度（§471）：画面推到那个部位、软尺绕上去；位置是按 body-lean 这张图量的（原图 1024×1536）
// shortcut: 软尺是一个椭圆，不贴身体曲线；换人物图要重新量
const GIRTH = { waist: [560, 513, 122, "肚脐那一圈，自然呼气时量"], hip: [700, 513, 168, "屁股最翘的地方水平绕一圈"], chest: [405, 515, 178, "过乳头水平一圈，手臂放下"],
  arm: [470, 692, 40, "上臂最粗处，放松不用力"], thigh: [930, 600, 74, "臀下横纹往下一点，最粗处"] };
function girthTape(cm, _, r) {
  const [y, cx, rx0, how] = GIRTH[r.kind], base = Number(r.rows[0]?.value) || REC_USUAL[r.kind];
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 1024 1536");
  const near = r.kind === "arm" || r.kind === "thigh" ? 1.5 : 1.15, k = 600 / 1536;
  const cam = h("div", { class: "gt-cam", style: `transform: translate(${(512 - cx) * k * near}px, ${130 - y * k * near}px) scale(${near})` },
    h("img", { src: "/iron/body-lean-v1.webp", alt: "" }), svg);
  const el = h("div", { class: "gt", "aria-hidden": "true" }, cam, h("p", {}, how));
  const draw = () => {
    const rx = rx0 * Math.min(1.25, Math.max(0.8, cm() / base)), ry = Math.max(10, rx * 0.2);
    const back = `M${cx - rx} ${y} A${rx} ${ry} 0 0 1 ${cx + rx} ${y}`, front = `M${cx - rx} ${y} A${rx} ${ry} 0 0 0 ${cx + rx} ${y}`;
    svg.innerHTML = `<path d="${back}" fill="none" stroke="rgb(255 214 120 / 35%)" stroke-width="10" stroke-dasharray="3 9"/>
      <path d="${front}" fill="none" stroke="rgb(242 207 114)" stroke-width="16" stroke-linecap="round"/>
      <path d="${front}" fill="none" stroke="rgb(58 47 18 / 70%)" stroke-width="16" stroke-dasharray="1.5 12"/>`;
  };
  return { el, draw };
}
const RECORD_SCENES = { resting_hr: heartHero, sleep: sleepScene, weight: scaleDial, systolic: bpGauge, body_fat: bodyFatFigure,
  waist: girthTape, hip: girthTape, chest: girthTape, arm: girthTape, thigh: girthTape };
// 最近 7 天的柱子：选的那天跟着拨的数变（§467）
function weekBars(r, s, day) {
  const el = h("div", { class: "rec-week", "aria-hidden": "true" });
  const draw = () => {
    const end = new Date(`${day.value}T12:00:00`);
    const days = [...Array(7)].map((_, i) => isoDay(new Date(end.getTime() - (6 - i) * 864e5)));
    const by = Object.fromEntries(r.rows.map((x) => [x.day, x.value]));
    const vals = days.map((d, i) => (i === 6 && s.touched ? s.v : by[d] ?? null));
    const got = vals.filter((v) => v != null);
    el.hidden = !got.length;
    if (!got.length) return;
    const lo = Math.min(...got), hi = Math.max(...got), span = hi - lo || 1;
    el.replaceChildren(...vals.map((v, i) => h("div", { class: i === 6 ? "now" : "" },
      h("i", { class: v == null ? "gap" : "", style: v == null ? "" : `height:${14 + ((v - lo) / span) * 46}px` }),
      h("span", {}, i === 6 ? (day.value === isoDay(new Date()) ? "今天" : "这天") : "一二三四五六日"[(new Date(`${days[i]}T12:00:00`).getDay() + 6) % 7]))));
  };
  return { el, draw };
}
function readingRow(r, row, refresh, msg) {
  const el = h("div", { class: "row-item reading" });
  const show = () => {
    el.replaceChildren(
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, `${row.value} ${r.unit}`), h("span", { class: "row-sub" }, `${row.day} · ${r.title} · ${row.manual ? "手动记录" : "设备或报告"}`)),
      h("button", { class: "link", type: "button", onclick: edit }, "改"),
      h("button", { class: "link danger-link", type: "button", onclick: remove }, "删"));
  };
  const edit = () => {
    const input = scrub(h("input", { type: "number", inputmode: "decimal", step: "0.1", min: String(r.low ?? 0), max: String(r.high ?? 1000), value: String(row.value), id: `fix-${row.id}`, "aria-label": "改成" }));
    const ok = h("button", { class: "btn small", type: "button" }, "保存");
    ok.addEventListener("click", async () => {
      try { await api(`/iron/api/readings/${r.kind}/${row.id}`, { method: "POST", body: JSON.stringify({ value: Number(input.value) }) }); cache.metrics = null; await refresh(); render(); }
      catch (err) { msg.className = "error"; msg.textContent = err.message; }
    });
    el.replaceChildren(h("div", { class: "row-main" }, input), ok, h("button", { class: "btn ghost small", type: "button", onclick: show }, "取消"));
    input.focus();
  };
  const remove = async () => {
    try { await api(`/iron/api/readings/${r.kind}/${row.id}`, { method: "DELETE" }); cache.metrics = null; await refresh(); render(); }
    catch (err) { msg.className = "error"; msg.textContent = err.message; }
  };
  show();
  return el;
}

// 人体图（spec [2026-10-23] §57）：openGym 那种平面图（MuscleMap 原图，MIT），正面、背面并排；
// 图没加载出来时退回按部位分组的列表
let flatShapes = null;
const loadFlat = () => (flatShapes ||= fetch("/iron/musclemap-v1.json").then((r) => { if (!r.ok) throw new Error("图没加载出来"); return r.json(); }));
const NOT_MUSCLE = new Set(["head", "hair", "hands", "feet", "ankles", "knees"]);

// 人体图的五种状态（§94）：颜色和说法都从这里取，图上、选中、列表一致；百分数只在详情里写
const muscleTone = (m) => (m.state === "sore" ? "sore" : m.tier === "ready" ? (m.last ? "t-ready" : "t-none") : `t-${m.tier}`);
const muscleWord = (m) => (m.state === "sore" ? "自述酸痛" : m.tier === "high" ? "刚练过" : m.tier === "ready" ? (m.last ? "可以练" : "最近没练") : "恢复中");
const muscleRow = (m, onPick) => pressable(h("div", { class: "muscle-row" },
  h("span", { class: "mr-name" }, m.name, m.state === "sore" ? h("em", {}, "酸痛") : null),
  h("span", { class: "mr-bar" }, h("i", { class: muscleTone(m), style: `width:${m.recovery}%` })),
  h("span", { class: `mr-sets ${muscleTone(m)}` }, muscleWord(m))), onPick);

function flatBody(mm, pick, sex) {
  const wrap = h("div", { class: "flat-body" }, h("p", { class: "muted" }, "人体图加载中…"));
  const byRegion = {};
  for (const m of mm.muscles) for (const r of m.flat || []) (byRegion[r] ||= []).push(m);
  // 两块肌肉共用一块图（臀、小腿）：先选是哪一块
  const choose = (ms) => {
    if (ms.length === 1) return pick(ms[0]);
    openSheet("是哪一块？", h("div", { class: "muscle-rows" }, ms.map((m) => muscleRow(m, () => { closeSheet(); pick(m); }))));
  };
  // 点一下选中（描轮廓、图下出名字），再点同一块或点"查看"才打开（§70）
  const bar = h("div", { class: "mm-pick", hidden: true });
  let chosen = null;
  const select = (key, ms, ev) => {
    if (chosen === key) { choose(ms); return; }
    chosen = key;
    for (const el of wrap.querySelectorAll(".mm.sel")) el.classList.remove("sel");
    for (const el of wrap.querySelectorAll(`.mm[data-key="${key}"]`)) el.classList.add("sel");
    wrap.classList.add("picking");
    const said = ms.map(muscleWord).join(" / ");
    bar.replaceChildren(h("span", {}, h("b", {}, ms.map((m) => m.name).join(" / ")), h("small", {}, said)),
      h("button", { class: "link", type: "button", onclick: () => choose(ms) }, "查看", icon("chevron", "xs")));
    bar.hidden = false;
    // 点的时候气泡出在手指旁边（§94），不出图的边；键盘选中时留在图下面
    if (ev && ev.clientX) {
      const r = wrap.getBoundingClientRect();
      const half = Math.min(110, r.width / 2);
      bar.classList.add("bubble");
      bar.style.left = `${Math.max(half, Math.min(r.width - half, ev.clientX - r.left))}px`;
      bar.style.top = `${Math.max(56, ev.clientY - r.top)}px`;
    } else { bar.classList.remove("bubble"); bar.style.left = bar.style.top = ""; }
  };
  const figure = (fig, side) => {
    const [x, y, w, hgt] = fig.viewBox;
    const svg = s("svg", { viewBox: `${x} ${y} ${w} ${hgt}`, class: "flat-svg", role: "img", "aria-label": side === "front" ? "正面" : "背面" });
    // 晕开的一层（§324）：刚练过、恢复中、快好了、可以练、酸痛的肌肉各按自己的颜色垫一层；最近没练的不晕
    const blur = heatDefs(svg), glows = s("g", { class: "heat-glows" });
    svg.append(glows);
    for (const part of fig.parts) {
      const ms = byRegion[`${side}:${part.slug}`] || [];
      if (!ms.length) continue;
      const low = ms.reduce((a, m) => (m.recovery < a.recovery ? m : a));
      const tone = ms.some((m) => m.state === "sore") ? "sore" : muscleTone(low);
      if (tone !== "t-none") glows.append(heatGlow(blur, part.d, tone));
    }
    for (const part of fig.parts) {
      const ms = byRegion[`${side}:${part.slug}`] || [];
      const g = s("g", {});
      if (ms.length) {
        const low = ms.reduce((a, m) => (m.recovery < a.recovery ? m : a));  // 共用一块图的按恢复得少的那块
        const tone = ms.some((m) => m.state === "sore") ? "sore" : muscleTone(low);
        const label = ms.map((m) => `${m.name}：${muscleWord(m)}`).join("；");
        const key = ms.map((m) => m.code).join("+");
        g.setAttribute("class", `mm ${tone}`);
        g.dataset.key = key;
        g.setAttribute("tabindex", "0");
        g.setAttribute("role", "button");
        g.setAttribute("aria-label", label);
        const tip = s("title", {}); tip.textContent = label; g.append(tip);
        g.addEventListener("click", (ev) => select(key, ms, ev));
        // 只有键盘移过来时才在获得焦点时选中；手指、鼠标点的时候焦点先到，不能把这一下算成"再点一次"（§94）
        g.addEventListener("focus", () => { if (chosen !== key && g.matches(":focus-visible")) select(key, ms); });
        g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(ms); } });
      } else {
        g.setAttribute("class", part.slug === "hair" ? "mm-hair" : NOT_MUSCLE.has(part.slug) ? "mm-base" : "mm-base mm-other");
      }
      for (const d of part.d) g.append(s("path", { d }));
      svg.append(g);
    }
    return h("figure", {}, svg, h("figcaption", {}, side === "front" ? "正面" : "背面"));
  };
  loadFlat().then((data) => {
    const fig = data.figures[sex === "female" ? "female" : "male"];
    wrap.replaceChildren(h("p", { class: "mm-hint" }, icon("info", "xs"), "点一块肌肉看详情"), figure(fig.front, "front"), figure(fig.back, "back"), bar);
  }).catch(() => wrap.replaceChildren(h("p", { class: "muted" }, "人体图没加载出来，按部位列出："), partList(mm, pick)));
  return wrap;
}

function partList(mm, pick) {
  const parts = [];
  for (const m of mm.muscles) {
    let p = parts.find((x) => x.name === m.part);
    if (!p) parts.push((p = { name: m.part, items: [] }));
    p.items.push(m);
  }
  return h("div", { class: "part-list" }, parts.map((p) => h("div", { class: "part-group" },
    h("h3", {}, p.name),
    p.items.map((m) => muscleRow(m, () => pick(m))))));
}

// ---- 夯榜（spec [2026-10-23] §72）：搜索热点、一次滑一个榜、前 10、榜单页、条目详情和评论 ---------------
// 地址：#tier 首页；#tier/<榜> 榜单（动作榜 #tier/move/p:<部位>）；#tier/<榜>/i:<条目> 详情
const MOVE_PARTS = ["胸", "背", "肩", "手臂", "核心", "腿臀"];
const tierHref = (board, part = "") => `#rank/${encodeURIComponent(board)}${part ? `/p:${encodeURIComponent(part)}` : ""}`;
const itemHref = (board, key) => `#rank/${encodeURIComponent(board)}/i:${encodeURIComponent(key)}`;
let rankTimer = null; // 首页转盘自动换榜；离开页面时停掉
const rankTiers = (b) => Object.fromEntries((b.tiers || []).map((t) => [t.key, t.name]));
const tierTag = (b, x) => (x.tier ? h("span", { class: `rk-tag t-${x.tier}` }, rankTiers(b)[x.tier]) : null);
const trendCls = (t) => (t.startsWith("↑") ? "up" : t.startsWith("↓") ? "down" : t === "新" ? "new" : "");
const scoreText = (x) => (x.mean != null ? x.mean.toFixed(1) : "—");

async function tierPage(view, sub, extra) {
  let board = decodeURIComponent(sub || "");
  let rest = extra || "";
  // §66 的旧地址：#tier/move:胸、#tier/food、#tier/supplement
  if (board.startsWith("move:")) { rest = `p:${board.slice(5)}`; board = "move"; }
  if (board === "food") board = "";
  if (!board) return rankHome(view);
  if (rest.startsWith("i:")) return rankItem(view, board, rest.slice(2));
  return rankBoard(view, board, rest.startsWith("p:") ? rest.slice(2) : "");
}

// 首页：搜索和热搜、评论瀑布流（§275，取代 §72 的转盘和 §80 的首页前 5）。两列不等高的卡片，一张卡一个条目，评论当标题
const FEED_FIRST = 16;  // "全部"先露几张
const RANK_LINE_ICON = { move: "barbell", plan: "note", meal: "food", supplement: "dna", protein: "biceps", gear: "kettlebell" };  // 没图时放这个榜的线条图标
let rankChip = "", rankMine = false, rankFrom = "";  // 停在哪个榜、是不是只看我评过的、条目详情是从哪进的
async function rankHome(view) {
  const d = await api("/iron/api/rank/feed");
  rankFrom = "";
  const names = rankTiers(d), keys = (d.tiers || []).map((t) => t.key);
  const byBoard = Object.fromEntries(d.boards.map((b) => [b.board, b]));
  if (rankChip && !byBoard[rankChip]) rankChip = "";
  const mineN = d.items.filter((x) => x.mine).length;
  if (!mineN) rankMine = false;
  const input = h("input", { type: "search", placeholder: "搜动作、训练计划、健身餐、补剂、器材…", autocomplete: "off", "aria-label": "搜榜单里的条目" });
  const results = h("div", { class: "rk-results", hidden: true });
  const feed = h("div", { class: "rkf" });
  let seq = 0;
  const search = async (q, record) => {
    const text = q.trim();
    const mine = ++seq;
    results.hidden = !text; feed.hidden = Boolean(text);
    if (!text) { results.replaceChildren(); return; }
    let got;
    try { got = await api(`/iron/api/rank/search?q=${encodeURIComponent(text)}&record=${record}`); }
    catch (err) { if (mine === seq) results.replaceChildren(h("p", { class: "rk-none" }, err.message)); return; }
    if (mine !== seq) return;
    results.replaceChildren(...(got.items.length ? got.items.map((x) => h("a", { class: "rk-hit", href: itemHref(x.board, x.key), onclick: () => { rankFrom = "home"; } },
      h("span", { class: "rk-hit-name" }, x.name), tierTag(d, x), h("small", {}, x.board_name)))
      : [h("p", { class: "rk-none" }, `没有找到「${text}」。可以进对应的榜单，点右上角「添加」。`)]));
  };
  let typing = 0;
  input.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => search(input.value, false), 250); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); clearTimeout(typing); search(input.value, true); } });
  const hot = d.hot.length ? h("div", { class: "rk-hot rkf-hot" }, h("span", { class: "rk-hot-label" }, "热搜"),
    d.hot.map((x, i) => h("button", { class: "rk-chip", type: "button", onclick: () => { input.value = x.term; search(x.term, true); } },
      h("b", { class: i < 4 ? "hi" : "" }, String(i + 1)), x.term, x.flag ? h("em", { class: `rk-flag f-${{ 热: "hot", 新: "new", 升: "up" }[x.flag]}` }, x.flag) : null))) : null;
  // 一张卡：图和角标、评论当标题、五段分布条和几人评、条目名、我投的、评论人
  const card = (x) => {
    const c = x.top_comment, kind = x.image ? (/\.png(\?|$)|-ironm(-\d)?\.webp(\?|$)/.test(x.image) ? "line" : "photo") : "none";  // 线稿、IronM 动作图封面白底整张放（§387）
    const where = rankChip ? (x.rank ? `第 ${x.rank} 名` : "") : `${x.board_name}${x.rank ? ` 第 ${x.rank} 名` : ""}`;
    const people = x.rank ? `${x.votes} 人评` : x.votes ? `${x.votes} 人评，还差 ${Math.max(1, d.min_votes - x.votes)} 人上榜` : "还没人评";
    return h("a", { class: "rkf-card", href: itemHref(x.board, x.key), onclick: () => { rankFrom = "home"; },
      "aria-label": `${x.board_name}${x.rank ? `第 ${x.rank} 名` : "待评"}，${x.name}，${people}` },
      h("div", { class: `rkf-pic ${kind}`, style: kind === "photo" ? `height:${picTall(x)}px` : null }, x.image ? h("img", { src: x.image, alt: "", loading: "lazy" }) : icon(RANK_LINE_ICON[x.board] || "trophy"),
        h("span", { class: "rkf-badge" }, x.rank ? h("i", { class: `t-${x.tier}` }, names[x.tier]) : h("i", { class: "t-wait" }, "待评"), where ? h("span", {}, where) : null)),
      h("div", { class: "rkf-body" },
        c ? h("p", { class: "rkf-quote" }, h("i", {}, "“"), c.text, h("i", {}, "”")) : h("p", { class: "rkf-quote none" }, x.desc || x.name),
        h("div", { class: "rkf-meta" }, x.votes ? h("span", { class: "rkf-dist", "aria-hidden": "true" }, keys.filter((k) => x.counts[k]).map((k) => h("i", { class: `t-${k}`, style: `flex:${x.counts[k]}` }))) : null,
          h("span", {}, people)),
        h("b", { class: "rkf-name" }, x.name),
        x.mine ? h("span", { class: "rkf-my" }, "我投了", h("i", { class: `t-${x.mine}` }, names[x.mine])) : null,
        h("div", { class: "rkf-by" }, c ? [icon("user", "xs"), h("span", { class: "rkf-nick" }, c.nick), x.comments > 1 ? h("span", { class: "rkf-count" }, `${x.comments} 条评论`) : null]
          : h("span", { class: "rkf-nocm" }, "还没人评论"))));
  };
  // 照片的高度按条目定死三档（不等图载入就知道多高，卡片不会跳）；线稿、没图的各一个高度
  const picTall = (x) => [132, 160, 188][[...x.key].reduce((a, ch) => a + ch.charCodeAt(0), 0) % 3];
  // 估一张卡多高，好把它放进矮的那一列（两列各自往下排，不对齐）
  const tall = (x) => (x.image ? (/\.png(\?|$)/.test(x.image) ? 112 : picTall(x)) : 84) + 96 + Math.min(3, Math.ceil(((x.top_comment?.text || x.desc || x.name).length + 2) / 9)) * 22 + (x.mine ? 28 : 0);
  let more = false;
  const chips = h("div", { class: "rkf-chips", role: "tablist", "aria-label": "看哪个榜" });
  const mineBtn = mineN ? h("button", { class: "rkf-mine", type: "button", onclick: () => { rankMine = !rankMine; draw(); } }, "我评过 ", h("b", {}, String(mineN)), " 个") : null;
  const draw = () => {
    chips.replaceChildren(...[["", "全部"], ...d.boards.map((b) => [b.board, b.name.replace(/榜$/, "")])].map(([k, t]) =>
      h("button", { type: "button", role: "tab", class: k === rankChip ? "on" : "", "aria-selected": String(k === rankChip), onclick: () => { rankChip = k; more = false; draw(); } }, t)));
    if (mineBtn) { mineBtn.classList.toggle("on", rankMine); mineBtn.setAttribute("aria-pressed", String(rankMine)); }
    const list = d.items.filter((x) => (!rankChip || x.board === rankChip) && (!rankMine || x.mine))
      .sort(rankChip ? (a, b) => (a.rank || 1e9) - (b.rank || 1e9) || b.votes - a.votes : (a, b) => b.votes - a.votes || (b.mean || 0) - (a.mean || 0));
    const b = byBoard[rankChip], fold = !rankChip && !rankMine && list.length > FEED_FIRST;
    const head = rankMine ? h("div", { class: "rkf-head" }, h("b", {}, b ? `我评过的 · ${b.name}` : "我评过的"), h("small", {}, `${list.length} 个`))
      : b ? h("div", { class: "rkf-head" }, h("b", {}, b.name), h("small", {}, [b.people ? `这周 ${b.people} 人参与` : "还没人评", b.waiting ? `还有 ${b.waiting} 个待评` : ""].filter(Boolean).join(" · ")),
        h("a", { href: tierHref(b.board), onclick: () => { rankFrom = "board"; } }, `全部 ${b.total} 个`, icon("chevron", "xs")))
      : h("div", { class: "rkf-head" }, h("b", {}, "大家怎么说"), h("small", {}, list.some((x) => x.votes) ? "评的人多的在前" : "还没人评过，点一个进去投第一票"));
    const cols = [h("div", { class: "rkf-col" }), h("div", { class: "rkf-col" })], hgt = [0, 0], els = [];
    for (const x of fold && !more ? list.slice(0, FEED_FIRST) : list) { const k = hgt[1] < hgt[0] ? 1 : 0, el = card(x); els.push(el); cols[k].append(el); hgt[k] += tall(x) + 10; }
    // 画出来后照真实高度再分一次列（字数估的会偏）；顺序不变，还是评的人多的、名次靠前的在上面
    let timer = 0;
    const settle = () => { clearTimeout(timer); timer = setTimeout(() => {
      if (!els[0]?.isConnected) return;
      const real = els.map((el) => el.offsetHeight), sum = [0, 0];
      els.forEach((el, i) => { const k = sum[1] < sum[0] ? 1 : 0; cols[k].append(el); sum[k] += real[i] + 10; });
    }, 60); };
    settle();
    feed.replaceChildren(head,
      list.length ? h("div", { class: "rkf-cols" }, cols) : h("p", { class: "rk-none" }, rankMine ? "这个榜里你还没评过。" : "还没有条目。"),
      fold ? h("button", { class: "rkf-more", type: "button", onclick: () => { more = !more; draw(); } }, more ? "收起" : `再看 ${list.length - FEED_FIRST} 个`) : null);
  };
  draw();
  view.append(rankBar("#atlas", "", mineBtn), h("div", { class: "rk-search" }, icon("search", "sm"), input), hot, results, chips, feed);
}

// 两步确认（页面里不弹框）：第一次点按钮变成"确认…"，3 秒内再点才执行
function twoStep(label, sure, action, cls = "rk-act") {
  let armed = 0;
  const b = h("button", { class: cls, type: "button" }, label);
  b.addEventListener("click", () => {
    if (Date.now() - armed > 3000) { armed = Date.now(); b.textContent = sure; setTimeout(() => { if (b.isConnected) b.textContent = label; }, 3000); return; }
    armed = 0; action(b);
  });
  return b;
}
const rankBar = (back, title, ...right) => h("div", { class: "rk-bar" },
  h("a", { class: "icon-btn", href: back, "aria-label": "返回" }, icon("back", "sm")), h("h2", {}, title), ...right);

// 榜单页：完整排名、动作榜按部位筛、三种排法、待评、添加
let rankParts = null;
const RANK_SORTS = { 综合: null, 评论多: (a, b) => b.comments - a.comments || (b.score || 0) - (a.score || 0), 新上榜: (a, b) => b.added.localeCompare(a.added) };
async function rankBoard(view, board, part) {
  rankFrom = "board";
  const d = await api(`/iron/api/rank/board?board=${encodeURIComponent(board)}${part ? `&part=${encodeURIComponent(part)}` : ""}`);
  if (d.parts.length) rankParts = d.parts;
  const ranked = d.items.filter((x) => x.rank);
  const waiting = d.items.filter((x) => !x.rank).sort((a, b) => b.votes - a.votes);
  const names = rankTiers(d);
  const body = h("div", { class: "rb-body" });
  let sort = "综合", more = false;
  const seg = h("div", { class: "rb-seg", role: "tablist", "aria-label": "排法" });
  const draw = () => {
    const by = RANK_SORTS[sort];
    seg.replaceChildren(...Object.keys(RANK_SORTS).filter((k) => d.can_add || k !== "新上榜").map((k) =>
      h("button", { type: "button", role: "tab", class: k === sort ? "on" : "", "aria-selected": String(k === sort), onclick: () => { sort = k; draw(); } }, k)));
    const rows = sort === "新上榜" ? d.items.filter((x) => x.added).sort(by) : by ? [...ranked].sort(by) : ranked;
    const none = !rows.length && d.people ? h("p", { class: "rk-none" }, sort === "新上榜" ? "还没有用户添加的条目。" : "还没有上榜的（要 3 个人评过）。下面待评的点进去投一票。") : null;
    // 综合：前三名评论大卡，第 4 名起一行一个；评论多、新上榜：都一行一个
    const podium = sort === "综合" && rows.length;
    const left = podium ? rows.slice(3) : rows;
    const shown = more ? waiting : waiting.slice(0, RB_WAIT_FIRST);
    body.replaceChildren(none,
      podium ? rbTop1(d, names, rows[0]) : null,
      podium && rows.length > 1 ? h("div", { class: "rb-duo" }, rows.slice(1, 3).map((x) => rbTop2(d, names, x))) : null,
      left.length ? [podium ? h("div", { class: "rb-sec" }, h("b", {}, "第 4 名起"), h("span", {}, `上榜的一共 ${rows.length} 个`)) : null,
        h("div", { class: "rb-rows" }, left.map((x) => rankLine(d, x)))] : null,
      waiting.length ? [h("div", { class: "rb-sec" }, h("b", {}, "还差几个人就上榜"), h("span", {}, `${waiting.length} 个在等`)),
        h("div", { class: "rb-wait" }, shown.map((x) => rbWaitCard(d, x))),
        waiting.length > RB_WAIT_FIRST ? h("button", { class: "rb-more", type: "button", "aria-expanded": String(more), onclick: () => { more = !more; draw(); } },
          more ? "收起" : `再看 ${waiting.length - RB_WAIT_FIRST} 个`, icon(more ? "arrowUp" : "arrowDown", "sm")) : null] : null);
  };
  draw();
  const adder = rankAdd(d);
  adder.hidden = true;
  const addBtn = h("button", { class: "rb-add", type: "button", "aria-expanded": "false", onclick: () => {
    adder.hidden = !adder.hidden; addBtn.setAttribute("aria-expanded", String(!adder.hidden)); if (!adder.hidden) adder.querySelector("input").focus(); } }, icon("plus", "sm"), "加一个");
  const partHref = (p) => tierHref("move", p);
  // 没人评时不写"0 人参与""待评 N 个""没人评"（§161）
  const sub = d.people ? `${d.people} 人参与 · 够 ${d.min_votes} 人评才上榜` : "还没人评过，点进去打第一个分。";
  view.append(h("div", { class: "rb-page" },
    h("div", { class: "rb-top" },
      h("a", { class: "rb-back", href: "#rank", "aria-label": "返回" }, icon("back")),
      h("div", { class: "rb-title" }, h("b", {}, icon(RANK_LINE_ICON[board] || "trophy", "sm"), h("span", {}, d.name)), h("span", {}, sub)),
      d.can_add ? addBtn : null),
    d.can_add ? adder : null,
    board === "move" ? h("div", { class: "rb-parts" }, h("a", { class: part ? "" : "on", href: partHref(""), "aria-current": part ? null : "true" }, "全部"),
      (rankParts || MOVE_PARTS).map((p) => h("a", { class: p === part ? "on" : "", href: partHref(p), "aria-current": p === part ? "true" : null }, p))) : null,
    part ? h("p", { class: "rb-note" }, "按部位看时名次是这个部位里的，不显示名次变化。") : null,
    d.people ? h("div", { class: "rb-sortbar" }, seg, h("span", {}, `上榜 ${ranked.length} 个`)) : null,
    body));
}
const RB_WAIT_FIRST = 4;  // 待评先露几个（§279 需求 4）
// 图：线稿（.png）白底留边，照片铺满；没图用名字首字压在档位浅底上
const rbFirst = (s) => [...String(s || "？")][0];
const rbKind = (src) => (/\.png(\?|$)|\/exercise-images\//.test(src) ? "rb-line" : "rb-photo");  // 动作图白底留边，餐、补剂、器材的照片铺满
const rbPic = (x) => (x.image ? h("img", { class: rbKind(x.image), src: x.image, alt: "", loading: "lazy" })
  : h("span", { class: `rb-glyph rb-s-${x.tier || "none"}`, "aria-hidden": "true" }, rbFirst(x.name)));
const rbTier = (names, t) => (t ? h("span", { class: `rb-tier t-${t}` }, names[t]) : null);
// 评论人的头像圈：昵称第一个字，颜色按昵称固定
const rbFace = (nick) => h("span", { class: `rb-face f${[...String(nick)].reduce((a, ch) => a + ch.codePointAt(0), 0) % 4}`, "aria-hidden": "true" }, rbFirst(nick));
const rbSay = (x) => (x.top_comment ? h("p", { class: "rb-say" }, h("i", {}, "“"), x.top_comment.text, h("i", {}, "”")) : h("p", { class: "rb-say none" }, x.desc || x.name));
const rbBy = (x, count) => (x.top_comment ? h("div", { class: "rb-by" }, rbFace(x.top_comment.nick), h("span", { class: "rb-nick" }, x.top_comment.nick),
  count && x.comments > 1 ? h("span", { class: "rb-cnt" }, `共 ${x.comments} 条评论`) : null) : null);
const rbFlag = (names, x) => h("span", { class: "rb-flag" }, h("span", { class: "rb-rank" }, `第 ${x.rank} 名`), rbTier(names, x.tier));
const rbMeta = (x) => h("div", { class: "rb-meta" }, h("strong", {}, scoreText(x)), `分 · ${x.votes} 人评`, x.trend ? h("em", { class: `rb-tr ${trendCls(x.trend)}` }, x.trend) : null);
const rbMine = (names, x) => (x.mine ? h("span", { class: "rb-mine" }, "我投了", rbTier(names, x.mine)) : null);
const rbName = (x) => h("b", { class: "rb-name" }, h("span", {}, x.name), x.tag ? h("em", { class: "rk-kind" }, x.tag) : null);
// 第 1 名：通栏大卡；有图图在上，没图评论占住图的位置（档位浅底）
function rbTop1(d, names, x) {
  const keys = (d.tiers || []).map((t) => t.key);
  return h("a", { class: "rb-top1", href: itemHref(d.board, x.key), "aria-label": `第 ${x.rank} 名，${x.name}` },
    x.image ? [h("div", { class: "rb-media" }, rbPic(x), rbFlag(names, x)), h("div", { class: "rb-saybody" }, rbSay(x), rbBy(x, true))]
      : h("div", { class: `rb-sayblock rb-s-${x.tier || "none"}` }, rbFlag(names, x), rbSay(x), rbBy(x, true)),
    h("div", { class: "rb-who" }, x.image ? null : rbPic(x), h("div", { class: "rb-wtxt" }, rbName(x), rbMeta(x)), rbMine(names, x)),
    x.votes ? h("span", { class: "rb-dist", "aria-hidden": "true" }, keys.filter((k) => x.counts[k]).map((k) => h("i", { class: `t-${k}`, style: `flex:${x.counts[k]}` }))) : null);
}
// 第 2、3 名：并排两张，也是评论为主
function rbTop2(d, names, x) {
  return h("a", { class: "rb-top2", href: itemHref(d.board, x.key), "aria-label": `第 ${x.rank} 名，${x.name}` },
    h("div", { class: "rb-media" }, rbPic(x), rbFlag(names, x)),
    h("div", { class: "rb-saybody" }, rbSay(x), rbBy(x, false),
      h("div", { class: "rb-foot" }, rbName(x), rbMeta(x), h("div", { class: `rb-myline${x.mine ? "" : " empty"}` }, rbMine(names, x)))));  // 没投也占住这一行，两张卡的名字才对得齐
}
// 第 4 名起（和评论多、新上榜）：一行一个
function rankLine(d, x) {
  const c = x.top_comment;
  return h("a", { class: "rb-row", href: itemHref(d.board, x.key) },
    h("span", { class: "rb-thumb" }, rbPic(x), x.rank ? h("em", {}, String(x.rank)) : null),
    h("span", { class: "rb-rtxt" },
      h("span", { class: "rb-rhead" }, rbName(x), rbTier(rankTiers(d), x.tier), h("strong", {}, scoreText(x)), x.trend ? h("em", { class: `rb-tr ${trendCls(x.trend)}` }, x.trend) : null),
      c ? rbSay(x) : x.desc ? h("p", { class: "rb-say none" }, x.desc) : null,
      h("span", { class: "rb-rmeta" }, h("span", {}, `${x.votes} 人评 · ${x.comments} 条评论${c ? ` · ${c.nick}` : ""}`),
        x.mine ? h("span", { class: "rb-rmine" }, `我投了${rankTiers(d)[x.mine]}`) : null)));
}
// 待评的一张：几个空位圈、还差几人、我来评
function rbWaitCard(d, x) {
  const need = Math.max(1, d.min_votes - x.votes);
  return h("a", { class: "rb-wcard", href: itemHref(d.board, x.key) },
    h("span", { class: "rb-wpic" }, rbPic(x)), rbName(x),
    h("span", { class: "rb-need" }, Array.from({ length: d.min_votes }, (_, k) => h("i", { class: k < x.votes ? "full" : "" })), h("span", {}, `还差 ${need} 人`)),
    h("span", { class: "rb-wbtn" }, x.mine ? "我投过了" : "我来评"));
}

// 添加：同名的直接用已有的；有相似的先问"是不是这个"，都不是再新建；加好后进详情投票
function rankAdd(d) {
  const input = h("input", { type: "text", maxlength: "30", placeholder: `加到${d.name}，写通用名字，不写品牌`, "aria-label": "添加条目" });
  const msg = h("p", { class: "error" });
  const ask = h("div", { class: "tier-similar" });
  const add = async (name, force = false) => {
    msg.textContent = ""; ask.replaceChildren();
    try {
      const r = await api("/iron/api/rank/items", { method: "POST", body: JSON.stringify({ board: d.board, name, force }) });
      if (r.key) { location.hash = itemHref(d.board, r.key); return; }
      ask.replaceChildren(h("p", { class: "caption" }, "榜上已经有相似的，是不是这个？"),
        h("div", { class: "asks" }, r.similar.map((x) => h("a", { class: "ask-chip", href: itemHref(d.board, x.key) }, x.name))),
        h("button", { class: "btn ghost small", type: "button", onclick: () => add(name, true) }, `都不是，新建「${name.trim()}」`));
    } catch (err) { msg.textContent = err.message; }
  };
  const form = h("form", { class: "tier-add" }, input, h("button", { class: "btn small", type: "submit" }, "添加"));
  form.addEventListener("submit", (e) => { e.preventDefault(); add(input.value); });
  return h("div", { class: "card tier-add-card" }, form, h("p", { class: "caption" }, "每人每天最多加 10 个。"), msg, ask);
}

// 条目详情：平均分、档位、几人评过、名次变化；五档各几票；我的一票；评论
async function rankItem(view, board, key) {
  if (rankFrom === "home") rankChip = board;  // 回瀑布时停在这个条目所在的榜
  const d = await api(`/iron/api/rank/item?board=${encodeURIComponent(board)}&key=${encodeURIComponent(key)}`);
  const box = h("div", { class: "rb-page rb-item" });
  let cmSort = "热门";
  const send = async (path, opts) => {
    const r = await api(path, opts);
    if (r && r.item) Object.assign(d, r);
    else Object.assign(d, await api(`/iron/api/rank/item?board=${encodeURIComponent(board)}&key=${encodeURIComponent(key)}`));
    draw();
  };
  const draw = () => {
    const x = d.item, names = rankTiers(d);
    const top = Math.max(1, ...Object.values(x.counts));
    const msg = h("p", { class: "error" });
    const vote = (tier) => send("/iron/api/rank/vote", { method: "PUT", body: JSON.stringify({ board, key, tier }) }).catch((err) => { msg.textContent = err.message; });
    const home = rankFrom === "home";  // 从瀑布进来的回瀑布（§275 需求 6）
    const kind = x.image ? rbKind(x.image) : "";
    box.replaceChildren(
      h("div", { class: "rb-top" },
        h("a", { class: "rb-back", href: home ? "#rank" : tierHref(board), "aria-label": "返回" }, icon("back")),
        h("div", { class: "rb-title" }, h("b", {}, icon(RANK_LINE_ICON[board] || "trophy", "sm"), h("span", {}, home ? "排行榜" : d.name)))),
      // 大图（没图时名字大字压在档位浅底上），分数、档位、名次压在图的下沿
      h("div", { class: `rb-hero${x.image ? "" : ` rb-s-${x.tier || "none"}`}` },
        x.image ? h("img", { class: kind, src: x.image, alt: x.name }) : h("div", { class: "rb-hname" }, x.name)),
      h("div", { class: "rb-plate" },
        h("b", { class: "rb-big" }, scoreText(x)), rbTier(names, x.tier),
        h("div", { class: "rb-place" }, h("b", {}, x.rank ? `第 ${x.rank} 名` : "待评"),
          h("span", {}, x.votes >= d.min_votes ? `${x.votes} 人评${x.trend ? ` · 本周 ${x.trend}` : ""}` : x.votes ? `${x.votes} 人评，还差 ${d.min_votes - x.votes} 票上榜` : "还没人评过，来投第一票"))),
      x.image ? h("h1", { class: "rb-dname" }, x.name, x.tag ? h("em", { class: "rk-kind" }, x.tag) : null)
        : x.tag ? h("p", { class: "rb-dtag" }, h("em", { class: "rk-kind" }, x.tag)) : null,
      x.desc ? h("p", { class: "rb-ddesc" }, x.desc) : null,
      x.credit ? h("p", { class: "rb-credit" }, "图：", x.credit.page ? h("a", { href: x.credit.page, target: "_blank", rel: "noopener" }, x.credit.author || "Wikimedia Commons") : (x.credit.author || "Wikimedia Commons"),
        x.credit.license ? ` · ${x.credit.license}` : null) : null,
      // 我的一票：五档各多少票的竖条（0 票也有底槽），下面是五个档位按钮；投过的亮着，点别的档改投
      h("section", { class: "rb-vote" },
        h("div", { class: "rb-vhead" }, h("b", {}, "我的一票", rbTier(names, x.mine)),
          h("span", {}, x.mine ? "点别的档可以改" : "夯 5 分 … 拉 1 分")),
        h("div", { class: "rb-vcols" }, d.tiers.map((t) => {
          const n = x.counts[t.key] || 0, on = x.mine === t.key;
          return h("div", { class: "rb-vcol" },
            h("span", { class: "rb-vn" }, `${n} 票`),
            h("span", { class: "rb-vtrack", "aria-hidden": "true" }, n ? h("i", { class: `t-${t.key}`, style: `height:${Math.max(12, Math.round((n / top) * 100))}%` }) : null),
            h("button", { class: `rb-vbtn t-${t.key}${on ? " on" : ""}`, type: "button", "aria-pressed": String(on), onclick: () => vote(t.key) }, t.name),
            x.mine ? h("span", { class: "rb-vmark" }, on ? "我投的" : "") : null);
        })),
        x.mine ? h("div", { class: "rb-vfoot" }, h("button", { class: "rk-act", type: "button", onclick: () => vote("") }, "撤回我的一票")) : null,
        msg),
      d.plan ? rankPlan(d.plan) : null,
      rankComments(d, board, key, send, cmSort, (s) => { cmSort = s; draw(); }),
      x.custom ? h("div", { class: "rb-foot-act" }, twoStep("举报这个条目", "确认举报？3 个人举报后先隐藏", (b) => api("/iron/api/rank/report", { method: "POST", body: JSON.stringify({ board, key }) })
        .then(() => { b.textContent = "已举报"; b.disabled = true; }).catch((err) => { b.textContent = err.message; }))) : null,
      d.disclaimer ? h("p", { class: "rb-disc" }, icon("info", "xs"), d.disclaimer) : null);
  };
  draw();
  view.append(box);
}

// 训练计划榜的条目（§80）：每周怎么练（健身房版）、为什么、进阶、减量、来源；按我的情况用 → 进对话由管家改
function rankPlan(p) {
  const days = p.days.length > 1 ? `有每周 ${p.days.join("、")} 天几个版本，这里是每周 ${p.sessions.length} 天的健身房版。` : "这里是健身房版。";
  return h("section", { class: "card rk-plan" },
    h("h3", {}, "每周怎么练"), h("p", { class: "caption" }, `${days}在家、伤病、时间不够时，IronM 会按你的情况换动作。`),
    p.sessions.map((s) => h("div", { class: "rk-plan-day" }, h("b", {}, `${weekdayName(s.day)} · ${s.name}`), h("small", { class: "muted" }, ` 约 ${s.minutes} 分钟`),
      h("ul", {}, s.items.map((t) => h("li", {}, t))))),
    h("h3", {}, "为什么这样排"), h("p", {}, p.why),
    h("h3", {}, "强度和进阶"), h("p", {}, p.intensity), h("p", {}, p.progress), h("p", {}, p.deload),
    p.differs.length ? [h("h3", {}, "要注意"), h("ul", {}, p.differs.map((t) => h("li", {}, t)))] : null,
    p.source ? h("p", { class: "caption" }, `参考${p.source.authors.join("、")}的公开计划（`,
      h("a", { href: p.source.url, target: "_blank", rel: "noopener" }, p.source.secondhand ? "第三方整理" : "原发"),
      `，${p.source.seen} 查看），不是官方计划。`) : null,
    h("button", { class: "btn", type: "button", onclick: () => askCoach(p.ask, "plan") }, "按我的情况用这个计划"));
}

// 评论：热门 / 最新；写评论（200 字内）；点赞、举报、删自己的；昵称可改
function rankComments(d, board, key, send, sort, setSort) {
  const list = [...d.comments];
  if (sort === "最新") list.sort((a, b) => b.at.localeCompare(a.at));
  const text = h("textarea", { maxlength: String(d.comment_max), rows: "1", placeholder: d.no_claims ? "说说用着怎么样（不写疗效）" : "说说你的看法", "aria-label": "写评论" });
  const count = h("span", { class: "rb-count" }, `0/${d.comment_max}`);
  const msg = h("p", { class: "error" });
  text.addEventListener("input", () => {
    count.textContent = `${[...text.value].length}/${d.comment_max}`;
    text.style.height = "auto"; text.style.height = `${Math.min(text.scrollHeight + 2, 140)}px`;  // 写长了往下长
  });
  const form = h("form", { class: "rb-write" }, d.nick ? rbFace(d.nick) : null, text, h("button", { class: "rb-send", type: "submit" }, "发送"));
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!text.value.trim()) return;
    msg.textContent = "";
    send("/iron/api/rank/comments", { method: "POST", body: JSON.stringify({ board, key, text: text.value }) }).catch((err) => { msg.textContent = err.message; });
  });
  const nick = h("button", { class: "rk-act", type: "button", onclick: () => rankNick(nick) }, d.nick ? `我的昵称：${d.nick}` : "发第一条评论时给你一个随机昵称");
  return h("section", { class: "rb-talk" },
    h("div", { class: "rb-chead" }, h("h3", {}, "大家怎么说", h("small", {}, `${d.comments.length} 条`)),
      ["热门", "最新"].map((k) => h("button", { class: `rb-csort${k === sort ? " on" : ""}`, type: "button", "aria-pressed": String(k === sort), onclick: () => setSort(k) }, k))),
    form, h("div", { class: `rb-whint${d.nick ? " has-face" : ""}` }, nick, count), msg,
    list.length ? h("div", { class: "rb-msgs" }, list.map((c) => h("div", { class: "rb-msg" }, rbFace(c.nick),
      h("div", { class: "rb-mbody" },
        h("div", { class: "rb-mnick" }, h("span", {}, c.nick), c.mine ? h("em", {}, "我") : null),
        h("p", { class: "rb-bubble" }, c.text),
        h("div", { class: "rb-macts" }, h("time", { datetime: c.at }, rbWhen(c.at)),
          h("button", { class: `rb-like${c.liked ? " on" : ""}`, type: "button", "aria-pressed": String(c.liked), "aria-label": `点赞，${c.likes} 个`,
            onclick: () => send(`/iron/api/rank/comments/${c.id}/like`, { method: "POST", body: JSON.stringify({ on: !c.liked }) }).catch((err) => { msg.textContent = err.message; }) }, icon("up", "xs"), String(c.likes)),
          c.mine ? rbTwoStep("trash", "删除", "确认删除？", () => send(`/iron/api/rank/comments/${c.id}`, { method: "DELETE" }).catch((err) => { msg.textContent = err.message; }))
            : rbTwoStep("flag", "举报", "确认举报？", (b) => api(`/iron/api/rank/comments/${c.id}/report`, { method: "POST" }).then(() => { b.replaceChildren(icon("flag", "xs"), "已举报"); b.disabled = true; }).catch((err) => { msg.textContent = err.message; })))))))
      : h("p", { class: "rk-none" }, "还没有评论，说说你的看法。"),
    list.length && list.length < 3 ? h("p", { class: "rb-invite" }, `评论还不多，说说你${{ move: "练", plan: "练", gear: "用" }[board] || "吃"}下来的感觉`) : null);
}
// 评论时间："2026-11-25T10:40:14+08:00" → "11月25日 10:40"
function rbWhen(at) {
  const m = /^\d{4}-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(at || "");
  return m ? `${Number(m[1])}月${Number(m[2])}日 ${m[3]}:${m[4]}` : md(at);
}
// 带线条图标的两步确认（twoStep 的样子，换字时图标不丢）
function rbTwoStep(ic, label, sure, action) {
  let armed = 0;
  const b = h("button", { class: "rb-act", type: "button" }, icon(ic, "xs"), label);
  b.addEventListener("click", () => {
    if (Date.now() - armed > 3000) { armed = Date.now(); b.replaceChildren(icon(ic, "xs"), sure); setTimeout(() => { if (b.isConnected && !b.disabled) b.replaceChildren(icon(ic, "xs"), label); }, 3000); return; }
    armed = 0; action(b);
  });
  return b;
}
function rankNick(btn) {
  const input = h("input", { type: "text", maxlength: "12", placeholder: "2–12 个字", "aria-label": "新昵称" });
  const msg = h("p", { class: "error" });
  const form = h("form", { class: "tier-add" }, input, h("button", { class: "btn small", type: "submit" }, "保存"));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try { const r = await api("/iron/api/rank/nick", { method: "PUT", body: JSON.stringify({ nick: input.value }) }); btn.textContent = `我的昵称：${r.nick}`; closeSheet(); }
    catch (err) { msg.textContent = err.message; }
  });
  openSheet("改昵称", h("p", { class: "caption" }, "评论区只显示昵称，不显示账号。"), form, msg);
  input.focus();
}

function bodyMap(mm, sex) {
  const tell = async (m, feel, btns) => {
    for (const b of btns) b.disabled = true;
    try {
      await api("/iron/api/muscles/feel", { method: "POST", body: JSON.stringify({ muscle: m.code, feel }) });
      closeSheet(); render();
    } catch (err) {
      for (const b of btns) b.disabled = false;
      btns.find((b) => b.isConnected)?.parentElement?.after(h("p", { class: "error" }, err.message));
    }
  };
  const pick = (m) => {
    if (!m) return;
    const sore = h("button", { class: "btn ghost small", type: "button" }, "仍有酸痛");
    const fine = h("button", { class: "btn ghost small", type: "button" }, "酸痛已缓解");
    const btns = [sore, fine];
    sore.addEventListener("click", () => tell(m, "sore", btns));
    fine.addEventListener("click", () => tell(m, "fine", btns));
    const aka = [m.formal && `正式名：${m.formal}`, m.says?.length && `也叫：${m.says.join("、")}`].filter(Boolean).join("　");
    openSheet(m.name,
      aka ? h("p", { class: "caption" }, aka) : null,
      h("div", { class: "sheet-big" }, h("span", { class: `v ${muscleTone(m)}` }, muscleWord(m)), m.tier !== "ready" ? h("small", {}, `估算恢复 ${m.recovery}%`) : null),
      h("div", { class: `recover-box ${m.state === "sore" ? "sore" : "ready"}` },
        h("b", {}, m.state === "sore" ? "自述酸痛：建议酸痛缓解后再训练这块肌肉" : m.tier === "ready" ? "已恢复，可以练" : `${muscleWord(m)}，估算恢复 ${m.recovery}%`),
        h("p", { class: "muted" }, "恢复度是估算，你的感受优先。"),
        h("div", { class: "btn-row" }, m.state === "sore" ? fine : sore)),
      h("div", { class: "kv" }, h("span", {}, "近 7 天"), h("span", {}, `${m.sets_7d} 组`)),
      m.sore_too_long ? h("div", { class: "notice-line" }, icon("alert", "xs"), "酸痛已超过一周，可能不是训练后的延迟性肌肉酸痛，建议咨询康复恢复师。") : null,
      h("div", { class: "kv" }, h("span", {}, "最近一次"), h("span", {}, m.last ? md(m.last) : "最近 28 天没练")),
      m.history.length ? h("div", {}, h("h3", {}, "最近练过"), h("ul", { class: "tips" }, m.history.map((x) => h("li", {}, x)))) : null,
      h("p", { class: "caption" }, "组数：主要练到的每组记 1 组，辅助练到的按半组；增肌通常每块肌肉每周 10 组以上效果更好。"),
      h("button", { class: "btn ghost block", type: "button", onclick: () => askCoach(m.sore_too_long ? `我的${m.name}酸了一周多还没好，怎么回事？` : m.level === "none" ? `我的${m.name}一周没练了，怎么补上？` : `我的${m.name}这周练了 ${m.sets_7d} 组，够吗？`) }, icon("coach", "sm"), "问问教练"));
  };
  const top = [...mm.muscles].filter((m) => m.tier !== "ready" || m.state === "sore").sort((a, b) => a.recovery - b.recovery);
  const untrained = mm.untrained || [];
  return h("div", { class: "card body-card" },
    flatBody(mm, pick, sex),
    h("div", { class: "legend" }, ...[["t-high", "刚练过"], ["t-mid", "恢复中"], ["t-ready", "可以练"], ["t-none", "最近没练"], ["mm-sore", "自述酸痛"]].map(([c, t]) => h("span", {}, h("i", { class: c }), t))),
    mm.sessions === 0 ? h("p", { class: "muted" }, "最近还没有训练记录：在首页打卡，或在对话里说“今天练了……”就会记下来。") : h("div", { class: "muscle-rows" },
      top.length ? top.slice(0, 6).map((m) => muscleRow(m, () => pick(m)))
        : h("p", { class: "muted" }, "全部肌肉都已恢复，可以练。")),
    untrained.length && mm.sessions ? h("div", { class: "notice-line" }, icon("info", "xs"), `近 7 天没练：${untrained.join("、")}`) : null,
    untrained.length && mm.sessions ? h("button", { class: "btn ghost block", type: "button", onclick: () => askCoach(`我最近${untrained.join("、")}没怎么练，下次训练怎么补上？`) }, icon("coach", "sm"), "让教练帮我补上") : null,
    h("details", { class: "all-muscles" }, h("summary", {}, `全部 ${mm.muscles.length} 块肌肉`), partList(mm, pick)),
    h("p", { class: "caption" }, mm.note));
}

// ---- 添加数据：上传报告、随手记一条、导入苹果健康、基因数据、连接设备 ----------------------------
const MB = 1024 * 1024;
const REPORT_EXT = [".pdf", ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".heif", ".tif", ".tiff",
  ".xlsx", ".xlsm", ".csv", ".docx", ".pptx", ".txt", ".md", ".markdown", ".json", ".xml", ".html", ".htm", ".log"];
const GENE_EXT = [".txt", ".csv", ".vcf", ".gz", ".bgz", ".bgzf", ".zip"];
const ADD = [
  ["upload", "上传报告", "体检报告、化验单，自动识别指标", () => uploadSheet()],
  ["note", "随手记一条", "症状、血压、用药，一句话就行", () => journalSheet()],
  ["phone", "导入苹果健康", "睡眠、心率、步数一次导入", () => appleSheet()],
  ["dumbbell", "导入训练记录", "Hevy、Strong 导出的文件", () => logImportSheet()],
  ["dna", "基因数据", "WeGene、23andMe 等原始数据", () => geneSheet()],
  ["watch", "连接设备", "Garmin、Oura、Whoop", () => devicesSheet()],
];
function addGrid() {
  return h("div", { class: "adds" }, ADD.map(([ic, title, sub, go]) => pressable(h("div", { class: "add" },
    h("span", { class: "add-icon" }, icon(ic)), h("span", { class: "add-text" }, h("b", {}, title), h("span", {}, sub))), go)));
}
function addRow() {
  const items = [...ADD.slice(0, 3), ["more", "更多", "", () => { location.hash = "#me"; }]];
  return h("div", { class: "add-row" }, items.map(([ic, title, , go]) => h("button", { class: "add-mini", type: "button", onclick: go },
    h("span", { class: "add-icon" }, icon(ic)), title)));
}
const extOf = (name) => { const m = String(name).toLowerCase().match(/\.[a-z0-9]+$/); return m ? m[0] : ""; };
function sizeText(n) { return n >= MB ? `${(n / MB).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`; }
function progressBar() {
  const fill = h("span"); const box = h("div", { class: "progress", hidden: true }, fill);
  return { el: box, set(p) { box.hidden = false; fill.style.width = `${Math.round(Math.min(1, Math.max(0, p)) * 100)}%`; }, hide() { box.hidden = true; } };
}
// 上传用 XHR：要看得到上传进度（fetch 拿不到）
function send(url, form, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.setRequestHeader("Authorization", `Bearer ${store.get()}`);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress?.(e.loaded / e.total); };
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText || "{}"); } catch { /* 不是 JSON */ }
      if (xhr.status === 401 || xhr.status === 403) { signOut(); reject(new Error("登录已失效，请重新登录")); return; }
      if (xhr.status === 428) { reject(noModelError(body)); return; }
      if (xhr.status >= 300) { reject(new Error(body.detail || body.msg || `上传失败（${xhr.status}）`)); return; }
      resolve(body);
    };
    xhr.onerror = () => reject(new Error("上传失败，请检查网络后再试"));
    xhr.send(form);
  });
}
// 选文件：点选或拖进来；不支持的类型、太大的文件当场提示，不上传
function picker({ accept, maxBytes, multiple = true, hint, onPick }) {
  const input = h("input", { type: "file", accept: accept.join(","), multiple, class: "sr-only" });
  const zone = h("label", { class: "drop" }, input, icon("upload"), h("b", {}, "选择文件，或拖到这里"), h("span", {}, hint));
  const take = (files) => {
    const ok = [], bad = [];
    for (const f of files) {
      if (!accept.includes(extOf(f.name))) bad.push(`${f.name}：不支持这种文件`);
      else if (f.size > maxBytes) bad.push(`${f.name}：超过 ${sizeText(maxBytes)}`);
      else if (!f.size) bad.push(`${f.name}：文件是空的`);
      else ok.push(f);
    }
    onPick(multiple ? ok : ok.slice(0, 1), bad);
  };
  input.addEventListener("change", () => { take([...input.files]); input.value = ""; });
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); take([...e.dataTransfer.files]); });
  return zone;
}

// 导入 Hevy、Strong 的训练记录（§518）：先预览，确认了才存；同一份文件交两次（预览、确认），服务器不留
const LOG_APPS = { hevy: "Hevy", strong: "Strong" };
async function logImportSheet() {
  const box = h("div", { class: "imp", role: "status" }), past = h("div", {}), bar = progressBar();
  const fail = (text) => box.replaceChildren(h("p", { class: "error" }, text));
  const days = (a, b) => (a === b ? a : `${a} 到 ${b}`);
  const history = async () => {
    let rows = [];
    try { rows = (await api("/iron/api/import/workouts")).imports; } catch { /* 读不到就不列，不挡导入 */ }
    past.replaceChildren(...(rows.length ? [h("h3", {}, "导过的"), ...rows.map((x) => {
      const undo = h("button", { class: "link", type: "button" }, "撤销");
      let armed = false;
      undo.addEventListener("click", async () => {
        if (!armed) { armed = true; undo.textContent = `确定删掉这 ${x.workouts} 次`; return; }
        undo.disabled = true;
        try { await api(`/iron/api/import/workouts/${encodeURIComponent(x.id)}`, { method: "DELETE" }); box.replaceChildren(h("p", { class: "muted" }, "撤销了，你自己记的都在。")); history(); }
        catch (err) { fail(err.message); undo.disabled = false; }
      });
      return h("div", { class: "row-item" }, h("div", { class: "row-main" }, h("span", { class: "row-title" }, `${LOG_APPS[x.source]}，${x.workouts} 次`), h("span", { class: "row-sub" }, days(x.from, x.to))), undo);
    })] : []));
  };
  const post = (url, file, opts) => {
    const form = new FormData();
    form.append("file", file);
    if (opts) form.append("opts", JSON.stringify(opts));
    return send(url, form, (p) => bar.set(p)).finally(() => bar.hide());
  };
  const show = (file, p, names) => {
    let unit = null;
    const tick = new Set(), err = h("p", { class: "error", role: "alert" });
    const inputs = p.moves.map((m) => [m, h("input", { list: "imp-moves", value: m.to, placeholder: "照原名存", "aria-label": `${m.name} 对到哪个动作` })]);
    const line = ([m, input]) => h("label", { class: "imp-move" }, h("span", {}, m.name, h("small", {}, `${m.sets} 组`)), input);
    const lost = inputs.filter(([m]) => !m.to), known = inputs.filter(([m]) => m.to);
    const go = h("button", { class: "btn block", type: "button", disabled: p.needs_unit }, "导入");
    const units = p.needs_unit ? h("div", { class: "imp-unit", role: "radiogroup", "aria-label": "重量单位" }, [["kg", "公斤"], ["lb", "磅"]].map(([k, w]) => {
      const b = h("button", { class: "pill", type: "button", role: "radio", "aria-checked": "false" }, w);
      b.addEventListener("click", () => { unit = k; go.disabled = false; [...units.children].forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-checked", String(x === b)); }); });
      return b;
    })) : null;
    go.addEventListener("click", async () => {
      const wrong = inputs.find(([, i]) => i.value.trim() && !names.has(i.value.trim()));
      if (wrong) { err.textContent = `动作库里没有「${wrong[1].value.trim()}」，从列表里选，或者清空照原名存。`; wrong[1].focus(); return; }
      go.disabled = true; err.textContent = "";
      const moves = Object.fromEntries(inputs.filter(([m, i]) => i.value.trim() !== m.to).map(([m, i]) => [m.name, i.value.trim()]));
      try {
        const r = await post("/iron/api/import/workouts", file, { unit, moves, days: [...tick] });
        box.replaceChildren(h("p", {}, r.added ? `导入了 ${r.added} 次训练。` : "没有新的训练要导入。"), r.skipped ? h("p", { class: "muted" }, `${r.skipped} 次那天已经有记录，没导。`) : null);
        history();
      } catch (e) { err.textContent = e.message; go.disabled = false; }
    });
    box.replaceChildren(
      h("h3", {}, `${LOG_APPS[p.source]}，${p.workouts} 次训练`),
      h("p", { class: "muted" }, days(p.from, p.to), p.unit ? `，重量是${p.unit === "lb" ? "磅，会换成公斤" : "公斤"}` : ""),
      p.already ? h("p", { class: "muted" }, `${p.already} 次以前导过，只加新的。`) : null,
      p.bad_rows ? h("p", { class: "error" }, `有 ${p.bad_rows} 行读不懂，没算进来。`) : null,
      units ? h("p", {}, "文件里没写单位，重量是：") : null, units,
      p.taken.length ? h("details", { class: "imp-more", open: p.taken.length < 6 }, h("summary", {}, `${p.taken.length} 天已经有记录，要导就勾上`), p.taken.map((d) => {
        const c = h("input", { type: "checkbox" });
        c.addEventListener("change", () => (c.checked ? tick.add(d) : tick.delete(d)));
        return h("label", { class: "imp-day" }, c, d);
      })) : null,
      lost.length ? h("div", {}, h("h3", {}, `${lost.length} 个动作没认出来`), h("p", { class: "muted" }, "选一个，或者空着照原名存。"), lost.map(line)) : null,
      known.length ? h("details", { class: "imp-more" }, h("summary", {}, `${known.length} 个认出来了，点开核对`), known.map(line)) : null,
      h("datalist", { id: "imp-moves" }, [...names].map((n) => h("option", { value: n }))),
      err, go);
  };
  const zone = picker({ accept: [".csv"], maxBytes: 10 * MB, multiple: false, hint: "Hevy 或 Strong 导出的 .csv，最大 10MB",
    onPick: async (ok, bad) => {
      if (bad.length) { fail(bad.join("；")); return; }
      if (!ok.length) return;
      box.replaceChildren(h("p", { class: "muted" }, "正在读…"));
      try {
        const [p, lib] = await Promise.all([post("/iron/api/import/workouts/preview", ok[0]), exercises()]);
        show(ok[0], p, new Set(lib.exercises.map((x) => x.name)));
      } catch (err) { fail(err.message); }
    } });
  openSheet("导入训练记录", h("p", { class: "caption" }, "在 Hevy 或 Strong 的设置里导出训练数据，再到这里选文件。"), zone, bar.el, box, past);
  history();
}

function uploadSheet() {
  let picked = [];
  const list = h("div", { class: "rows" });
  const bar = progressBar();
  const msg = h("div", { class: "muted", role: "status" });
  const go = h("button", { class: "btn block", type: "button", disabled: true }, "上传并识别");
  const zone = picker({ accept: REPORT_EXT, maxBytes: 20 * MB, hint: "PDF、图片、Excel/CSV、Word、文本，单个不超过 20MB，可以一次选多个",
    onPick: (ok, bad) => {
      picked = ok;
      list.replaceChildren(...ok.map((f) => h("div", { class: "row-item" }, icon("file", "sm"), h("div", { class: "row-main" }, h("span", { class: "row-title" }, f.name)), h("span", { class: "row-end" }, sizeText(f.size)))));
      msg.textContent = bad.join("；"); msg.className = bad.length ? "error" : "muted";
      go.disabled = !ok.length;
    } });
  go.addEventListener("click", async () => {
    const form = new FormData();
    for (const f of picked) form.append("files", f);
    go.disabled = true; msg.className = "muted"; msg.textContent = "上传中…";
    try {
      const r = await send("/files/upload?file=true", form, (p) => bar.set(p));
      const n = (r.data || []).length;
      msg.textContent = r.code === 0 ? `已上传 ${n} 个文件，正在识别，结果会出现在「我」里的「我的文件」和「原始记录」里。` : `有的文件没有上传成功：${r.msg || ""}`;
      picked = []; list.replaceChildren();
      cache.files = null; watchFiles();
    } catch (err) { msg.className = "error"; msg.textContent = err.message; go.disabled = false; }
  });
  openSheet("上传报告", zone, list, bar.el, msg, go,
    h("p", { class: "caption" }, "上传后自动识别报告里的指标，一般几十秒到几分钟。只进你自己的记录。"));
}

// ---- 随手记一条 ----
const KIND_NAMES = { symptom: "症状", condition: "病情", note: "笔记", measurement: "读数", medication: "用药" };
function journalError(err) {
  const text = String(err.message || err);
  if (/text model/i.test(text)) return "服务器还没有配置文字模型，暂时不能按句子记录。";
  if (/could not be read/i.test(text)) return "这句话没读懂，换个说法再试试。";
  return text;
}
async function journalSheet() {
  const box = h("textarea", { rows: "3", placeholder: "比如：今天有点头疼；早上血压 128/82；开始吃维生素 D", "aria-label": "记一条" });
  const go = h("button", { class: "btn block", type: "button" }, "记下");
  const out = h("div", { class: "section" });
  const recent = h("div", { class: "card" }, h("div", { class: "muted" }, "正在读取…"));
  async function loadRecent() {
    try {
      const r = await apiData("/api/v1/journal");
      const days = r.days || [];
      recent.replaceChildren(days.length ? h("div", { class: "rows" }, days.flatMap((d) => d.entries.map((x) => h("div", { class: "row-item" },
        h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.text), h("span", { class: "row-sub" }, `${md(d.date)} · ${KIND_NAMES[x.kind] || x.kind}${x.display && x.display !== x.text ? ` · ${x.display}` : ""}`)),
        x.kind === "medication" ? null : h("button", { class: "icon-btn", type: "button", "aria-label": "删除这条", onclick: async (e) => {
          e.currentTarget.disabled = true;
          try { await apiData(`/api/v1/journal/${x.id}`, { method: "DELETE" }); loadRecent(); } catch (err) { out.replaceChildren(h("div", { class: "error" }, err.message)); }
        } }, icon("x", "sm"))))))
        : h("div", { class: "empty" }, icon("note"), "最近 30 天还没有记录。"));
    } catch (err) { recent.replaceChildren(h("div", { class: "error" }, err.message)); }
  }
  go.addEventListener("click", async () => {
    const text = box.value.trim();
    if (!text) return;
    go.disabled = true; out.replaceChildren(h("div", { class: "muted" }, "正在记…"));
    try {
      const r = await apiData("/api/v1/journal/sentence", { method: "POST", body: JSON.stringify({ text, tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "" }) });
      const lines = [
        ...(r.written || []).map((x) => ["记下了", `${x.text}${x.value ? ` ${x.value}${x.unit || ""}` : ""}（${KIND_NAMES[x.kind] || x.kind}）`]),
        ...(r.medications || []).map((x) => ["用药", `${x.text}${x.reason ? `：${x.reason}` : ""}`]),
        ...(r.skipped || []).map((x) => ["没有记", `${x.text || x.quote || ""}${x.reason ? `：${x.reason}` : ""}`]),
      ];
      out.replaceChildren(h("div", { class: "card" }, lines.length ? lines.map(([k, v]) => h("div", { class: "kv" }, h("span", {}, k), h("span", {}, v))) : h("div", { class: "muted" }, r.already_logged ? "这条已经记过了。" : "没有可记的内容。")));
      box.value = ""; cache.metrics = null; loadRecent();
    } catch (err) { out.replaceChildren(h("div", { class: "error" }, journalError(err))); }
    go.disabled = false;
  });
  openSheet("随手记一条", h("p", { class: "lede" }, "用自己的话写，一句话里写几件也行。症状、病情会对上标准名称，提到的用药会加进用药清单，其他的记为笔记。"),
    box, go, out, h("div", {}, h("h3", {}, "最近 30 天"), recent));
  loadRecent();
}

// ---- 导入苹果健康 ----
let appleTimer = null;
async function appleSheet() {
  const bar = progressBar();
  const status = h("div", { class: "section" });
  function show(job) {
    if (!job) { status.replaceChildren(); return; }
    if (job.state === "running") {
      status.replaceChildren(h("div", { class: "card" }, h("div", { class: "prog-head" }, h("span", { class: "spin" }), `${job.stage}…`),
        job.written ? h("p", { class: "caption" }, `已写入 ${job.written.toLocaleString("zh-CN")} 条读数`) : null));
    } else if (job.state === "done") {
      status.replaceChildren(h("div", { class: "card" },
        h("div", { class: "prog-head" }, h("span", { class: "ok-dot" }, icon("check")), job.error || "导入完成"),
        h("div", { class: "kv" }, h("span", {}, "读到的记录"), h("span", {}, `${job.records.toLocaleString("zh-CN")} 条`)),
        h("div", { class: "kv" }, h("span", {}, "新增读数"), h("span", {}, `${job.added.toLocaleString("zh-CN")} 条${job.added ? "" : "（之前导入过）"}`)),
        job.first ? h("div", { class: "kv" }, h("span", {}, "覆盖日期"), h("span", {}, `${job.first} 至 ${job.last}`)) : null,
        h("a", { class: "btn ghost block", href: "#me", onclick: () => { cache.metrics = null; closeSheet(); render(); } }, "去看数据")));
    } else {
      status.replaceChildren(h("div", { class: "error" }, job.error || "导入没有成功"));
    }
  }
  async function poll() {
    clearTimeout(appleTimer);
    try {
      const { job } = await api("/iron/api/import/apple");
      show(job);
      if (job?.state === "running") appleTimer = setTimeout(poll, 2000);
      else if (job?.state === "done") cache.metrics = null;
    } catch (err) { status.replaceChildren(h("div", { class: "error" }, err.message)); }
  }
  const zone = picker({ accept: [".zip", ".xml"], maxBytes: 2048 * MB, multiple: false, hint: "健康 App 导出的「导出.zip」（export.zip），最大 2GB",
    onPick: async (ok, bad) => {
      if (bad.length) { status.replaceChildren(h("div", { class: "error" }, bad.join("；"))); return; }
      if (!ok.length) return;
      const form = new FormData();
      form.append("file", ok[0]);
      form.append("tz", Intl.DateTimeFormat().resolvedOptions().timeZone || "");
      status.replaceChildren(h("div", { class: "muted" }, `正在上传 ${ok[0].name}（${sizeText(ok[0].size)}）…`));
      try { await send("/iron/api/import/apple", form, (p) => bar.set(p)); bar.hide(); poll(); }
      catch (err) { bar.hide(); status.replaceChildren(h("div", { class: "error" }, err.message)); }
    } });
  openSheet("导入苹果健康",
    h("ol", { class: "steps-ol" },
      h("li", {}, "在 iPhone 上打开「健康」App，点右上角的头像"),
      h("li", {}, "选「导出所有健康数据」，等它生成「导出.zip」"),
      h("li", {}, "把压缩包存到「文件」，或用隔空投送发到电脑"),
      h("li", {}, "在这里选择这个压缩包上传，后台会自动导入")),
    zone, bar.el, status,
    h("p", { class: "caption" }, "会导入睡眠、心率、心率变异性、步数、体重等能识别的数据；同一个包再导入不会重复计数。只进你自己的记录。"));
  poll();
}

// ---- 基因数据 ----
async function geneSheet() {
  const bar = progressBar();
  const msg = h("div", { class: "muted", role: "status" });
  const current = h("div", { class: "card" }, h("div", { class: "muted" }, "正在读取…"));
  async function load() {
    try {
      const { active_set: a } = await apiData("/api/v1/genomics/active-set");
      current.replaceChildren(...(a ? [
        h("div", { class: "kv" }, h("span", {}, "来源"), h("span", {}, a.vendor || a.format_id || "—")),
        h("div", { class: "kv" }, h("span", {}, "位点数"), h("span", {}, `${num(a.n_rows)}（已检出 ${num(a.n_called)}）`)),
        h("div", { class: "kv" }, h("span", {}, "参考基因组"), h("span", {}, a.build_detected || a.build_declared || "—")),
        a.activated_at ? h("div", { class: "kv" }, h("span", {}, "生效时间"), h("span", {}, md(a.activated_at))) : null,
      ] : [h("div", { class: "empty" }, icon("dna"), "还没有生效的基因数据。")]));
    } catch (err) { current.replaceChildren(h("div", { class: "error" }, err.message)); }
  }
  const zone = picker({ accept: GENE_EXT, maxBytes: 200 * MB, multiple: false, hint: "WeGene、23andMe、AncestryDNA、MyHeritage、FTDNA 的原始数据，或 VCF；可以是压缩包",
    onPick: async (ok, bad) => {
      if (bad.length) { msg.className = "error"; msg.textContent = bad.join("；"); return; }
      if (!ok.length) return;
      const form = new FormData(); form.append("files", ok[0]);
      msg.className = "muted"; msg.textContent = "上传中…";
      try {
        const r = await send("/files/upload?file=true", form, (p) => bar.set(p));
        msg.textContent = r.code === 0 ? "已上传，正在处理；处理完成后会替换当前的基因数据。" : `没有上传成功：${r.msg || ""}`;
        setTimeout(load, 5000);
      } catch (err) { msg.className = "error"; msg.textContent = err.message; }
    } });
  openSheet("基因数据", h("div", {}, h("h3", {}, "当前生效的集合"), current), zone, bar.el, msg,
    h("p", { class: "caption" }, "每人只有一份生效的基因数据，新文件处理成功后替换当前的。这里只显示概况，不显示具体基因型。"));
  load();
}

// ---- 连接设备 ----
async function devicesSheet() {
  const body = h("div", { class: "section" }, h("div", { class: "muted" }, "正在读取…"));
  async function load() {
    try {
      const { providers = [] } = await apiData("/api/v1/pulse/providers");
      if (!providers.length) {
        body.replaceChildren(h("div", { class: "card" },
          h("div", { class: "empty" }, icon("watch"), "这台服务器还没有配置可以连接的设备。连接 Garmin、Oura、Whoop 需要先在服务端配置各家的开发者凭证。"),
          h("p", { class: "caption" }, "现在可以先导入苹果健康数据，或上传报告。"),
          h("div", { class: "form-actions" },
            h("button", { class: "btn ghost", type: "button", onclick: appleSheet }, "导入苹果健康"),
            h("button", { class: "btn ghost", type: "button", onclick: uploadSheet }, "上传报告"))));
        return;
      }
      body.replaceChildren(h("div", { class: "card" }, h("div", { class: "rows" }, providers.map((p) => {
        const on = p.status === "connected";
        return h("div", { class: "row-item" },
          h("div", { class: "row-main" }, h("span", { class: "row-title" }, p.name || p.slug), h("span", { class: "row-sub" }, p.description || (on ? "已连接" : "未连接"))),
          h("button", { class: `btn small ${on ? "ghost" : ""}`, type: "button", onclick: () => (on ? unlink(p) : link(p)) }, on ? "断开" : "连接"));
      }))));
    } catch (err) { body.replaceChildren(h("div", { class: "error" }, err.message)); }
  }
  async function link(p) {
    try {
      const r = await apiData("/api/v1/pulse/user/providers/link", { method: "POST", body: JSON.stringify({ provider_slug: p.slug, platform: p.platform || "theta", auth_type: p.auth_type || "oauth2" }) });
      if (r?.link_web_url) {
        window.open(r.link_web_url, "_blank", "noopener");
        body.prepend(h("p", { class: "caption" }, "在新打开的页面里授权，完成后回到这里刷新。"));
      }
      setTimeout(load, 3000);
    } catch (err) { body.prepend(h("div", { class: "error" }, err.message)); }
  }
  async function unlink(p) {
    try { await apiData("/api/v1/pulse/user/providers/unlink", { method: "POST", body: JSON.stringify({ provider_slug: p.slug, platform: p.platform || "theta" }) }); load(); }
    catch (err) { body.prepend(h("div", { class: "error" }, err.message)); }
  }
  openSheet("连接设备", body);
  load();
}

// ---- 我的文件 ----
let filesTimer = null;
async function files(force = false) {
  if (!cache.files || force) cache.files = await apiData("/api/v1/data/uploaded-files?limit=20&offset=0");
  return cache.files;
}
// mirobody 先把文件标成"已处理"，过几秒才写入识别出的项数：刚上传 2 分钟内还是 0 项的，仍算识别中
const recent = (f) => Date.now() - Date.parse(f.upload_time || 0) < 2 * 60 * 1000;
const busy = (f) => !f.error && f.upload_status !== "failed" && (!f.processed || (!f.indicators_count && recent(f)));
function fileState(f) {
  if (f.error || f.upload_status === "failed") return ["没识别出来", "attention"];
  if (busy(f)) return ["识别中", ""];
  return f.indicators_count ? [`识别出 ${f.indicators_count} 项`, "good"] : ["没有识别出指标", ""];
}
function viewUrl(f) {
  const url = f.url_full || "";
  return url ? `${url}${url.includes("?") ? "&" : "?"}access_token=${encodeURIComponent(store.get())}` : "";
}
function fileRows(list) {
  return list.length ? h("div", { class: "rows" }, list.map((f) => {
    const [state, tone] = fileState(f);
    return h("button", { class: "row-item", type: "button", onclick: () => fileSheet(f) },
      h("span", { class: "mark" }, icon("file", "sm")),
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, f.original_name || f.file_name),
        h("span", { class: "row-sub" }, `上传于 ${md(f.upload_time)}${f.report_date ? ` · 报告 ${md(f.report_date)}` : ""}`)),
      h("span", { class: "row-end" }, chip(state, tone)));
  })) : h("div", { class: "empty" }, icon("upload"), "还没有上传过报告。");
}
async function filesSection() {
  const box = h("div", { class: "card", id: "files-box" });
  try { box.append(fileRows((await files(true)).files || [])); } catch (err) { box.append(h("div", { class: "error" }, err.message)); }
  if ((cache.files?.files || []).some(busy)) watchFiles();
  return section("我的文件", h("button", { class: "link", type: "button", onclick: uploadSheet }, icon("upload", "xs"), "上传"), box);
}
// 上传后每 3 秒看一次识别进度，最多 3 分钟；数据页开着时就地更新
function watchFiles(left = 60) {
  clearTimeout(filesTimer);
  filesTimer = setTimeout(async () => {
    try {
      const data = await files(true);
      const box = document.getElementById("files-box");
      if (box) box.replaceChildren(fileRows(data.files || []));
      if ((data.files || []).some(busy) && left > 0) watchFiles(left - 1);
      else { cache.metrics = null; const cat = document.getElementById("catalog-box"); if (cat) catalogSection().then((s) => cat.closest("section")?.replaceWith(s)); }
    } catch { /* 下次再看 */ }
  }, 3000);
}
function fileSheet(f) {
  const [state, tone] = fileState(f);
  const msg = h("div", { class: "muted", role: "status" });
  const date = h("input", { type: "date", value: String(f.report_date || "").slice(0, 10), max: new Date().toISOString().slice(0, 10), "aria-label": "报告日期" });
  const saveDate = h("button", { class: "btn ghost small", type: "button" }, "保存日期");
  saveDate.addEventListener("click", async () => {
    if (!date.value) return;
    try {
      await apiData("/api/v1/health-indicators/file-date", { method: "POST", body: JSON.stringify({ file_key: f.file_key, report_date: date.value }) });
      msg.className = "muted"; msg.textContent = "已改好，这份报告里的数据按新日期记。";
      cache.metrics = null; files(true).then((d) => { const box = document.getElementById("files-box"); if (box) box.replaceChildren(fileRows(d.files || [])); });
    } catch (err) { msg.className = "error"; msg.textContent = err.message; }
  });
  const del = h("div", { class: "form-actions" });
  const ask = () => del.replaceChildren(h("button", { class: "btn danger", type: "button", onclick: askDelete }, "删除这份文件"));
  const askDelete = () => del.replaceChildren(
    h("button", { class: "btn ghost", type: "button", onclick: ask }, "取消"),
    h("button", { class: "btn", style: "background:var(--heat);color:var(--accent-ink)", type: "button", onclick: async () => {
      try {
        await apiData("/api/v1/data/delete-files", { method: "POST", body: JSON.stringify({ message_id: f.created_source_id || f.id, file_keys: [f.file_key] }) });
        cache.files = null; cache.metrics = null; closeSheet(); render();
      } catch (err) { msg.className = "error"; msg.textContent = err.message; }
    } }, "确定删除"));
  ask();
  openSheet(f.original_name || f.file_name,
    h("div", { class: "tags" }, chip(state, tone), chip(String(f.file_type || f.type || "").toUpperCase()), chip(sizeText(f.file_size || 0))),
    h("div", {},
      h("div", { class: "kv" }, h("span", {}, "上传时间"), h("span", {}, md(f.upload_time))),
      h("div", { class: "kv" }, h("span", {}, "报告日期"), h("span", {}, f.report_date ? `${md(f.report_date)}${f.date_confirmed ? "" : "（未确认）"}` : "未识别出")),
      f.error ? h("div", { class: "kv" }, h("span", {}, "原因"), h("span", {}, f.error)) : null),
    viewUrl(f) ? h("a", { class: "btn ghost block", href: viewUrl(f), target: "_blank", rel: "noopener" }, icon("open", "sm"), "查看原文件") : null,
    h("div", {}, h("h3", {}, "报告日期不对？"), h("div", { class: "row" }, date, saveDate)),
    msg,
    h("div", {}, h("h3", {}, "删除"), h("p", { class: "caption" }, "删除后，从这份文件识别出的数据也会一起去掉。"), del));
}

// ---- 原始记录（含报告里识别出的化验值，§94 改名） ----
const LOINC_ZH = {
  "29463-7": "体重", "8302-2": "身高", "39156-5": "BMI", "8480-6": "收缩压", "8462-4": "舒张压",
  "40443-4": "静息心率", "8867-4": "心率", "41950-7": "步数", "80404-7": "心率变异性（SDNN）", "93832-4": "睡眠时长",
  "14647-2": "总胆固醇", "2093-3": "总胆固醇", "14646-4": "高密度脂蛋白胆固醇", "2085-9": "高密度脂蛋白胆固醇",
  "22748-8": "低密度脂蛋白胆固醇", "13457-7": "低密度脂蛋白胆固醇", "2089-1": "低密度脂蛋白胆固醇",
  "14927-8": "甘油三酯", "2571-8": "甘油三酯", "14771-0": "空腹血糖", "1558-6": "空腹血糖", "4548-4": "糖化血红蛋白",
  "718-7": "血红蛋白", "1742-6": "谷丙转氨酶（ALT）", "1920-8": "谷草转氨酶（AST）", "14682-9": "肌酐", "2160-0": "肌酐",
  "14933-6": "尿酸", "3084-1": "尿酸", "3016-3": "促甲状腺激素（TSH）", "2276-4": "铁蛋白", "1989-3": "25-羟维生素 D",
  "14635-7": "25-羟维生素 D", "6690-2": "白细胞", "789-8": "红细胞", "777-3": "血小板", "30522-7": "超敏 C 反应蛋白",
  "59408-5": "血氧饱和度", "2708-6": "血氧饱和度", "9279-1": "呼吸频率", "8310-5": "体温",
};
// 苹果健康导入后的每日汇总：名字是 dailyTotalSteps.apple_health_export 这种内部名，换成中文、注明来源
const DAILY_ZH = {
  dailytotalsteps: "步数", dailysteps: "步数", "dailytotalsleepanalysis_asleep(total)": "睡眠时长",
  "dailytotalsleepanalysis_asleep(core)": "核心睡眠", "dailytotalsleepanalysis_asleep(deep)": "深睡",
  "dailytotalsleepanalysis_asleep(rem)": "快速眼动睡眠", "dailytotalsleepanalysis_inbed": "在床时间",
  dailytotalactiveenergyburned: "活动能量", dailytotalbasalenergyburned: "静息能量",
  dailytotaldistancewalkingrunning: "步行跑步距离", dailytotalflightsclimbed: "爬楼层数", dailyavgheartrate: "平均心率",
};
const SOURCES_ZH = { apple_health_export: "苹果健康", apple_health: "苹果健康", garmin: "Garmin", oura: "Oura", whoop: "Whoop" };
function zhName(r) {
  if (LOINC_ZH[r.code]) return LOINC_ZH[r.code];
  const [base, source] = String(r.name || r.indicator || "").split(".");
  const zh = DAILY_ZH[base.toLowerCase()];
  if (zh) return source ? `${zh}（${SOURCES_ZH[source] || source}）` : zh;
  return r.indicator || r.name;
}
// 值按单位换成好读的写法：毫秒的睡眠换成小时，计数取整
function readable(r) {
  const n = Number(r.latest_value);
  const unit = String(r.unit || "");
  if (unit === "ms" && Number.isFinite(n)) return [String(Math.round((n / 3_600_000) * 10) / 10), "小时"];
  if ((unit === "{#}" || unit === "count") && Number.isFinite(n)) return [num(Math.round(n)), ""];
  return [Number.isFinite(n) && /\.0+$/.test(String(r.latest_value)) ? num(n) : String(r.latest_value), unit];
}
async function catalogSection() {
  const box = h("div", { class: "card", id: "catalog-box" });
  try {
    const rows = ((await apiData("/api/v1/health-indicators")).rows || []).filter((r) => r.latest_value != null)
      .sort((a, b) => String(b.last_date).localeCompare(String(a.last_date)));
    const row = (r) => h("button", { class: "row-item", type: "button", onclick: () => indicatorSheet(r) },
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, zhName(r)), h("span", { class: "row-sub" }, `${md(r.last_date)} · ${r.count} 条记录`)),
      h("span", { class: "row-end" }, h("b", { style: "color:var(--ink)" }, readable(r)[0]), readable(r)[1], icon("chevron", "sm")));
    const list = h("div", { class: "rows" }, rows.slice(0, 8).map(row));
    box.append(rows.length ? list : h("div", { class: "empty" }, icon("chart"), "还没有指标数据。"));
    if (rows.length > 8) {
      const all = h("button", { class: "link", type: "button", style: "align-self:flex-start" }, `显示全部 ${rows.length} 项`);
      all.addEventListener("click", () => { list.replaceChildren(...rows.map(row)); all.remove(); });
      box.append(all);
    }
  } catch (err) { box.append(h("div", { class: "error" }, err.message)); }
  return section("原始记录", null, box, h("p", { class: "caption", style: "padding:0 2px" }, "同步和导入的每一条数据，包括从上传的报告里识别出的化验值。"));
}
function indicatorSheet(r) {
  const name = zhName(r);
  openSheet(name,
    h("div", { class: "sheet-big" }, h("span", { class: "v" }, readable(r)[0], readable(r)[1] ? h("small", {}, readable(r)[1]) : null)),
    h("div", {},
      h("div", { class: "kv" }, h("span", {}, "最近一次"), h("span", {}, md(r.last_date))),
      h("div", { class: "kv" }, h("span", {}, "第一次"), h("span", {}, md(r.first_date))),
      h("div", { class: "kv" }, h("span", {}, "记录数"), h("span", {}, `${r.count} 条`)),
      h("div", { class: "kv" }, h("span", {}, "标准名"), h("span", {}, `${r.indicator || r.name}${r.code ? `（LOINC ${r.code}）` : ""}`))),
    h("button", { class: "btn ghost block", type: "button", onclick: () => askCoach(`我的${name}最近一次是 ${readable(r).join(" ").trim()}，正常吗？要注意什么？`) }, icon("coach", "sm"), "问问教练"));
}

// ---- 个人中心（spec [2026-10-23] §65）：头部摘要、目标与进度、身体数据、设置一页到底 ----------------
const SEX = { male: "男", female: "女" };
// 我（§140、§141）：角色卡、我的目标、设置收成一列（点了在弹出页里打开）；记忆不上页面，设置里一行能看能删
const ABOUT = "IronM 一个人回答训练、饮食、恢复和身体数据的问题，会记得你的情况，按你的数据和状态安排。建议仅供参考，不能代替医生；身体不适请及时就医。";
// 换背景（§434）：自带 9 张，或用自己的照片；只存在这个浏览器。dim 压多暗，和 App 一致
const WALLS = { manga: ["黑白", .36], ironm: ["铁馆", .42], burst: ["爆发", .54], flame: ["火", .3], ink: ["水墨", .51], street: ["街头", .47], sky: ["天空", .54], snow: ["雪", .3], dusk: ["黄昏", .4] };
const WALL_KEY = "iron.wall";
let wallNow = "manga";
function applyWall() {
  try { wallNow = localStorage.getItem(WALL_KEY) || "manga"; } catch { /* 隐私模式：用默认的 */ }
  const own = wallNow.startsWith("data:image/");
  if (!own && !WALLS[wallNow]) wallNow = "manga";
  const css = document.documentElement.style;
  css.setProperty("--wall", own ? `url("${wallNow}")` : `url(/iron/wall-${wallNow}-v1.webp)`);
  css.setProperty("--dim", String(own ? .54 : WALLS[wallNow][1]));
}
function wallSheet() {
  const msg = h("p", { class: "muted", role: "status" }, "只存在这个浏览器里。");
  const grid = h("div", { class: "walls" });
  const put = (v) => {
    try { localStorage.setItem(WALL_KEY, v); } catch { msg.textContent = "存不下，换一张小一点的。"; return; }
    applyWall(); draw();
  };
  const pick = h("input", { type: "file", accept: "image/*", class: "sr-only", onchange: (e) => {
    const f = e.currentTarget.files[0];
    if (!f) return;
    const img = new Image(), url = URL.createObjectURL(f);
    img.onerror = () => { URL.revokeObjectURL(url); msg.textContent = "这张打不开，换一张。"; };
    img.onload = () => {
      const k = Math.min(1, 1600 / Math.max(img.width, img.height)), cv = h("canvas", { width: String(Math.round(img.width * k)), height: String(Math.round(img.height * k)) });
      cv.getContext("2d").drawImage(img, 0, 0, cv.width, cv.height);
      URL.revokeObjectURL(url); put(cv.toDataURL("image/jpeg", .82));
    };
    img.src = url;
  } });
  const draw = () => grid.replaceChildren(...Object.entries(WALLS).map(([id, [name]]) =>
    h("button", { type: "button", "aria-pressed": String(wallNow === id), onclick: () => put(id) }, h("img", { src: `/iron/wall-${id}-s-v1.webp`, alt: "", loading: "lazy" }), h("span", {}, name))));
  draw();
  openSheet("换背景", grid, h("label", { class: "btn ghost block" }, pick, icon("image", "sm"), "用自己的照片"), msg);
}

async function me(view) {
  const [mine, tr] = await Promise.all([profile().catch(() => null), api("/iron/api/training").catch(() => null)]);
  const row = (ic, name, sub, act) => {
    const kids = [h("span", { class: "me-ic" }, icon(ic, "sm")), h("span", { class: "me-name" }, name), sub ? h("small", {}, sub) : null, icon("chevron", "xs")];
    return typeof act === "string" ? h("a", { class: "me-row", href: act, ...(act.startsWith("#") ? {} : { target: "_blank", rel: "noopener" }) }, ...kids) : h("button", { class: "me-row", type: "button", onclick: act }, ...kids);
  };
  const group = (ic, title, ...rows) => h("section", { class: "me-group" }, h("h2", { class: "me-group-h" }, icon(ic, "sm"), title), h("nav", { class: "card me-rows", "aria-label": title }, ...rows));
  const done = (tr?.workouts || []).filter((x) => x.done !== false && !x.rest);
  const mins = done.reduce((a, x) => a + (x.minutes || 0), 0);
  view.append(meHead(mine, [["累计训练", String(done.length), "次"], ["训练总时长", mins >= 60 ? (mins / 60).toFixed(1) : String(mins), mins >= 60 ? "h" : "分钟"]]), goalBlock(),
    group("dumbbell", "训练",
      row("dumbbell", "器材和场所", "排计划、换动作按这个", () => openSheet("器材和场所", gearSection())),
      row("sun", "城市和天气", "", () => openSheet("城市和天气", citySection())),
      row("image", "换背景", "", wallSheet)),
    group("file", "数据",
      row("wave", "身体数据", "体重、BMI、体脂率", "#body"),
      row("coach", "IronM 记得的事", "记错了可以删", memorySheet),
      row("upload", "导入健康数据和化验单", "", () => openSheet("导入健康数据和化验单", addGrid())),
      row("note", "我的文件", "", async () => { const box = h("div", {}, h("p", { class: "muted" }, "正在读取…")); openSheet("我的文件", box); box.replaceChildren(await filesSection()); })),
    group("user", "账号与模型",
      row("coach", "模型和 API", "可以用自己的模型", () => modelSheet()),
      row("info", "说明", "", () => openSheet("说明", h("p", { class: "muted" }, ABOUT))),
      row("download", "下载安卓 App", "", APP_URL)),
    group("file", "账号与隐私",
      row("download", "导出我的数据", "下载成文件", exportSheet),
      row("book", "隐私政策", "", "#privacy"),
      row("note", "用户协议", "", "#terms"),
      row("x", "注销账号", "删掉 IronM 里你的数据", deleteSheet)),
    h("button", { class: "btn danger block", type: "button", onclick: signOut }, icon("logout", "sm"), "退出登录"),
    h("p", { class: "muted legal-line" }, "IronM 是开源项目，", projectLink("在 GitHub 上查看源码、提问题")));
}


// ---- 账号与隐私（spec [2026-10-23] §180）：隐私政策、用户协议、导出我的数据、注销账号 ----
const LEGAL_DATE = "2026-11-06";
const LEGAL = {
  privacy: ["隐私政策", [
    ["这份说明管什么", "IronM（AI 健身助手）怎么收、存、用你的信息。IronM 跑在谁的电脑或服务器上，谁就保管你的数据：在你自己电脑上跑的，数据只在你自己电脑上。"],
    ["收哪些", "账号：邮箱和加密后的密码。档案：身高、出生日期、性别、目标、日常活动。训练：计划、每组记录、打卡和感受。饮食：记的餐、照片、饮食计划。身体数据：体重等读数，你导入的健康数据和化验单。你和 IronM 的对话，以及它记下的事（喜好、伤病、近期安排等）。你填的模型密钥。"],
    ["存在哪、怎么保护", "存在运行 IronM 的那台电脑或服务器的数据库里。对话、记忆、计划等内容加密存放；模型密钥加密存放，页面上只显示末四位；日志只记类别和条数，不记你说的话和具体数值。"],
    ["发给谁", "你问 IronM、拍照估热量、认器械时，内容发给你自己在「模型和 API」里填的模型服务商（如 DeepSeek、通义千问），由它按自己的隐私政策处理。查天气、用当前位置时，只把约 1 公里精度的经纬度发给 Open-Meteo 和 OpenStreetMap。动作和食物配图是从公开网站下载的，不带你的信息。除此之外不给第三方，不卖数据，不做广告。"],
    ["你能做什么", "在「我」里看和改档案、身体数据、IronM 记得的事；在「我 → 账号与隐私」导出你的数据、注销账号。注销后，IronM 里你的训练、饮食、计划、记忆等马上删除，不能恢复；体重等身体读数和其他健康记录、上传的文件、对话记录跟着账号一起关闭，不能再访问。"],
    ["未成年人", "未满 18 岁请在监护人同意下使用。"],
    ["改动", "这一页改了会更新下面的日期。"],
  ]],
  terms: ["用户协议", [
    ["IronM 是什么", "帮你安排训练和饮食、记录和解读身体数据的 AI 助手。"],
    ["不是医疗建议", "IronM 的建议仅供参考，不能代替医生、营养师或康复师。胸痛、头晕、呼吸困难、晕倒等情况请立刻停止并就医；有慢病、孕期、伤病的，开始训练前先问医生。"],
    ["你的账号", "邮箱就是登录名，密码自己保管。没配发信的服务找不回密码，请记好。"],
    ["你填的模型", "IronM 用你自己填的模型回答，费用记在你自己的账户上，请遵守服务商的规定。"],
    ["你发的内容", "排行榜里的评论、投票请真实友善，不发广告、违法或侵犯他人的内容；违规的内容会被删除。"],
    ["开源与免责", "IronM 的代码按 Apache-2.0 开源，按\"原样\"提供，不保证一定适合你的目的；因使用造成的损失，在法律允许的范围内不承担责任。"],
    ["停用", "你可以随时在「我 → 账号与隐私」注销账号；违反本协议的账号可能被停用。"],
  ]],
};
function legalPage(view, kind) {
  const [title, parts] = LEGAL[kind];
  const back = store.get() ? "#me" : "#";
  view.append(h("div", { class: "legal" },
    h("a", { class: "link", href: back }, "‹ 返回"),
    h("h1", {}, title),
    ...parts.flatMap(([hd, text]) => [h("h2", {}, hd), h("p", {}, text)]),
    h("p", { class: "caption" }, `更新日期：${LEGAL_DATE}`)));
}
// 下载要带登录凭证：先取回来再交给浏览器存成文件
async function download(path, name, accept) {
  const res = await fetch(path, { headers: { Authorization: `Bearer ${store.get()}`, ...(accept ? { Accept: accept } : {}) } });
  if (!res.ok) throw new Error(`没下载成（${res.status}），稍后再试`);
  const url = URL.createObjectURL(await res.blob());
  const a = h("a", { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}
function exportSheet() {
  const day = new Date().toISOString().slice(0, 10);
  const msg = h("p", { class: "muted", role: "status" });
  const go = (btn, path, name, accept) => async () => {
    btn.disabled = true; msg.className = "muted"; msg.textContent = "正在准备…";
    try { await download(path, name, accept); msg.textContent = `已下载：${name}`; }
    catch (err) { msg.className = "error"; msg.textContent = err.message; }
    btn.disabled = false;
  };
  const a = h("button", { class: "btn block", type: "button" }, icon("download", "sm"), "下载 IronM 的数据");
  const b = h("button", { class: "btn ghost block", type: "button" }, icon("download", "sm"), "下载健康记录");
  a.onclick = go(a, "/iron/api/export", `ironm-${day}.json`);
  b.onclick = go(b, "/api/user/data-export", `health-${day}.ndjson`, "application/x-ndjson");
  openSheet("导出我的数据", h("div", { class: "sheet-stack" },
    h("p", { class: "muted" }, "IronM 的数据：档案、计划、训练、饮食、目标、IronM 记得的事、器材场所、排行榜里你写的评论和投票，一个 JSON 文件。不含模型密钥、照片和内部运行记录。"),
    a,
    h("p", { class: "muted" }, "健康记录：体重等身体读数、化验、手表、导入的健康数据，另一个文件（每行一条）。"),
    b, msg));
}
function deleteSheet() {
  const email = h("input", { type: "email", autocomplete: "off", placeholder: "输入你的邮箱确认", "aria-label": "输入你的邮箱确认" });
  const msg = h("p", { class: "error", role: "status" });
  const btn = h("button", { class: "btn danger block", type: "button", disabled: true }, "注销账号");
  email.addEventListener("input", () => { btn.disabled = !email.value.includes("@"); });
  btn.addEventListener("click", async () => {
    btn.disabled = true; msg.className = "muted"; msg.textContent = "正在注销…";
    try {
      await api("/iron/api/account/delete", { method: "POST", body: JSON.stringify({ confirm: email.value.trim() }) });
      signOut(); flash(h("span", {}, "账号已注销，IronM 里你的数据已删除。"), 5000);
    } catch (err) { msg.className = "error"; msg.textContent = err.message; btn.disabled = false; }
  });
  openSheet("注销账号", h("div", { class: "sheet-stack" },
    h("p", {}, h("b", {}, "注销后：")),
    h("ul", { class: "muted legal-list" },
      h("li", {}, "马上不能再登录；"),
      h("li", {}, "IronM 里你的训练、饮食、计划、IronM 记得的事等马上删除，不能恢复；"),
      h("li", {}, "体重等身体读数和其他健康记录、上传的文件、对话记录跟着账号一起关闭，不能再访问。")),
    h("p", { class: "muted" }, "想留一份的，先在「导出我的数据」里下载。"),
    email, btn, msg));
}

// 用自己的模型（§153）：选服务商、填密钥、选模型，先测试再保存；密钥只显示末四位
// after：保存成功后关掉面板再做的事（建档完从这里填的，存好直接进首页，§326）
async function modelSheet(after) {
  const box = h("div", { class: "sheet-stack model-form" }, h("p", { class: "muted" }, "正在读取…"));
  openSheet("模型和 API", box);
  let r;
  try { r = await api("/iron/api/my-model"); } catch (err) { box.replaceChildren(h("p", { class: "error" }, err.message)); return; }
  const cur = r.model, presets = r.presets;
  const opt = (v, label, on) => h("option", { value: v, selected: on }, label);
  const provider = h("select", { "aria-label": "服务商" },
    ...Object.entries(presets).map(([k, p]) => opt(k, p.name, cur?.provider === k)), opt("custom", "自定义（兼容 OpenAI 格式）", cur?.provider === "custom"));
  const url = h("input", { type: "url", placeholder: "接口地址，以 https 开头", value: cur?.provider === "custom" ? cur.base_url : "", "aria-label": "接口地址" });
  const key = h("input", { type: "password", autocomplete: "off", placeholder: cur ? `已保存，末四位 ${cur.key_tail}；不改就留空` : "API 密钥", "aria-label": "API 密钥" });
  const chatModel = h("input", { type: "text", list: "model-chat", value: cur?.chat_model || "", placeholder: "对话用的模型名", "aria-label": "对话模型" });
  const visionModel = h("input", { type: "text", list: "model-vision", value: cur?.vision_model || "", placeholder: "看图用的模型名（不填就用上面那个）", "aria-label": "看图模型" });
  const chatList = h("datalist", { id: "model-chat" }), visionList = h("datalist", { id: "model-vision" });
  const urlRow = h("label", { class: "field" }, h("span", {}, "接口地址"), url);
  const sync = () => {
    const p = presets[provider.value];
    urlRow.hidden = Boolean(p);
    chatList.replaceChildren(...(p?.chat || []).map((m) => h("option", { value: m })));
    visionList.replaceChildren(...(p?.vision || []).map((m) => h("option", { value: m })));
    if (p && !chatModel.value && p.chat[0]) chatModel.value = p.chat[0];
  };
  provider.addEventListener("change", () => { chatModel.value = ""; visionModel.value = ""; sync(); });
  sync();
  const msg = h("div", { class: "muted", role: "status" });
  const body = () => JSON.stringify({ provider: provider.value, base_url: url.value.trim(), api_key: key.value.trim(), chat_model: chatModel.value.trim(), vision_model: visionModel.value.trim() });
  const line = (name, x) => h("div", { class: "kv" }, h("span", {}, name), h("span", { class: x.ok ? "good-text" : "error" }, x.ok ? "可以" : x.why || "不行"));
  const test = h("button", { class: "btn ghost", type: "button", onclick: async () => {
    test.disabled = true; msg.className = "muted"; msg.replaceChildren("正在测试，用你的密钥发几句很短的话…");
    try {
      const x = await api("/iron/api/my-model/test", { method: "POST", body: body() });
      msg.className = ""; msg.replaceChildren(line("能不能通", x.chat), line("能不能调工具", x.tools), line("能不能看图", x.vision));
    } catch (err) { msg.className = "error"; msg.replaceChildren(err.message); }
    test.disabled = false;
  } }, "测试连接");
  const save = h("button", { class: "btn", type: "button", onclick: async () => {
    save.disabled = true;
    try { await api("/iron/api/my-model", { method: "PUT", body: body() }); msg.className = "muted"; msg.replaceChildren("已保存：以后用你自己的模型，费用记在你的账户上。"); key.value = ""; document.querySelector(".model-card")?.remove();
      if (typeof after === "function") { closeSheet(); flash("模型存好了。"); after(); return; } }
    catch (err) { msg.className = "error"; msg.replaceChildren(err.message); }
    save.disabled = false;
  } }, icon("check", "sm"), "保存");
  const drop = cur ? h("button", { class: "link danger-link", type: "button", onclick: async () => {
    try { await api("/iron/api/my-model", { method: "DELETE" }); closeSheet(); flash("已删除。要用问答、估热量这些功能，得再填一个模型。"); } catch (err) { msg.className = "error"; msg.replaceChildren(err.message); }
  } }, "删除这个模型") : null;
  box.replaceChildren(
    h("p", { class: "muted" }, cur ? `现在用的是你自己的模型：${presets[cur.provider]?.name || "自定义"} · ${cur.chat_model}` : "还没填模型。IronM 用你自己的模型回答问题、估热量、认器械、每天看你的情况，费用记在你的账户上；记训练、看计划不用填也能用。"),
    h("label", { class: "field" }, h("span", {}, "服务商"), provider), urlRow,
    h("label", { class: "field" }, h("span", {}, "API 密钥"), key),
    h("label", { class: "field" }, h("span", {}, "对话模型"), chatModel, chatList),
    h("label", { class: "field" }, h("span", {}, "看图模型"), visionModel, visionList),
    h("div", { class: "btn-row" }, test, save), msg, drop,
    h("p", { class: "caption" }, "密钥加密存在服务器上，只显示末四位。对话要能调工具的模型；拍照识别要能看图的模型。你的模型出错时会如实告诉你，不会换成别的模型。"));
}

// 搭子记得的事（§121 需求 8）：列出来，不对的删掉（删前当页再点一次确认）
async function memorySheet() {
  const box = h("div", { class: "mem-list" }, skeleton(60, 60));
  openSheet("IronM 记得的事", box);
  let r;
  try { r = await api("/iron/api/memory"); } catch (err) { box.replaceChildren(failed(err, memorySheet)); return; }
  const live = r.items.filter((x) => x.status === "active" && !x.expired);
  if (!live.length) { box.replaceChildren(h("p", { class: "muted" }, "还没记下什么。聊天里说过的伤病、器材、作息、口味，IronM 会记在这里。")); return; }
  const groups = Object.entries(r.categories).map(([k, name]) => [name, live.filter((x) => x.category === k)]).filter(([, xs]) => xs.length);
  box.replaceChildren(...groups.map(([name, xs]) => h("div", { class: "mem-group" }, h("span", { class: "label" }, name),
    xs.map((x) => {
      const row = h("div", { class: "mem-row" }, h("p", {}, x.content, x.doubt ? h("span", { class: "caption mem-doubt" }, `可能过时了：你后来说「${x.doubt.said}」`) : null));
      const settle = (word, done) => async () => {
        try { await api(`/iron/api/memory/${encodeURIComponent(x.id)}/${word}`, { method: "POST" }); row.replaceWith(h("p", { class: "caption" }, done)); }
        catch (err) { flash(err.message); }
      };
      if (x.doubt) row.append(h("button", { class: "link", type: "button", onclick: settle("still", "好，照旧记着。") }, "还是这样"));
      if (x.category === "injury") row.append(twoStep("已经好了", "确定好了", settle("healed", "好，以后不再按这处伤来限制。"), "link"));
      row.append(twoStep("删掉", "确定删掉", async () => {
        try { await api(`/iron/api/memory/${encodeURIComponent(x.id)}`, { method: "DELETE" }); row.replaceWith(h("p", { class: "caption" }, "删掉了。")); }
        catch (err) { flash(err.message); }
      }, "link mem-del"));
      return row;
    }))));
}

// 头部：头像、账号，一行个人信息摘要；点"编辑"就地展开档案表单
function meHead(data, stats = []) {
  const email = tokenEmail();
  const box = h("div", { class: "me-sum" });
  const edit = h("button", { class: "link", type: "button", hidden: !data }, icon("edit", "xs"), "编辑");
  edit.addEventListener("click", () => { edit.hidden = true; profileForm(box, data, () => { edit.hidden = false; }, summary); });
  if (data) summary(box, data); else box.append(h("p", { class: "muted" }, "档案暂时读不到，稍后再试。"));
  return h("div", { class: "card me-head" },
    h("div", { class: "profile-head" },
      h("span", { class: "avatar" }, (email[0] || "我").toUpperCase()),
      h("div", { class: "row-main" }, h("span", { class: "row-title me-mail", title: email }, email || "已登录"), h("span", { class: "tag green" }, mech(16), "IronM 陪你练")),
      edit),
    stats.length ? h("div", { class: "me-stats" }, stats.map(([k, v, u]) => h("div", {}, h("span", {}, k), h("b", {}, v, h("small", {}, u))))) : null,
    box);
}
function summary(box, data) {
  const p = data.profile;
  const age = p.birth ? (() => {
    const [y, m, d] = p.birth.split("-").map(Number), now = new Date();
    return now.getFullYear() - y - (now.getMonth() + 1 < m || (now.getMonth() + 1 === m && now.getDate() < d) ? 1 : 0);
  })() : null;
  const parts = [p.height_cm ? `${num(p.height_cm)} 厘米` : "", age != null ? `${age} 岁` : "", SEX[p.sex] || "",
    data.options.goal[p.goal] || "", data.options.activity[p.activity] || ""].filter(Boolean);
  box.replaceChildren(h("p", { class: "me-line" }, parts.length ? parts.join(" · ") : "还没填身高、出生日期、性别和目标"),
    h("p", { class: "caption" }, "用来计算 BMI、基础代谢、每日热量和蛋白质目标。"));
}
// 城市：用来取实时天气（spec [2026-10-23] §13）
function citySection() {
  const box = h("div", { class: "card" });
  // 用当前位置（spec [2026-10-23] §173）：只在他点了才取，经纬度留两位小数（约 1 公里）交给服务端认城市
  const locate = (place, msg) => {
    if (!navigator.geolocation) { msg.textContent = "这个浏览器不能定位，手填城市就行"; return; }
    msg.textContent = "正在定位…";
    navigator.geolocation.getCurrentPosition(async (pos) => {
      const spot = { lat: Number(pos.coords.latitude.toFixed(2)), lon: Number(pos.coords.longitude.toFixed(2)) };
      try { draw(await api("/iron/api/place/locate", { method: "POST", body: JSON.stringify(spot) })); }
      catch (err) { msg.textContent = err.message; }
    }, (err) => {
      msg.textContent = err && err.code === 1 ? "没有同意定位，可以手填城市" : "这次没取到位置，可以手填城市";
    }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 });
  };
  const draw = (place) => {
    const msg = h("div", { class: "error" });
    box.replaceChildren(h("div", { class: "kv" }, h("span", {}, "城市"),
      h("span", {}, place.label || place.city || "未设置", " ", h("button", { class: "link", type: "button", onclick: () => edit(place) }, icon("edit", "xs"), place.city ? "修改" : "设置"),
        " ", h("button", { class: "link", type: "button", onclick: () => locate(place, msg) }, "用当前位置"))), msg);
  };
  const edit = (place) => {
    const input = h("input", { type: "text", maxlength: "30", value: place.city || "", placeholder: "比如：杭州、北京朝阳" });
    const msg = h("div", { class: "error" });
    const form = h("form", {}, h("label", {}, "所在城市", input), msg,
      h("div", { class: "form-actions" },
        h("button", { class: "btn ghost", type: "button", onclick: () => draw(place) }, "取消"),
        h("button", { class: "btn ghost", type: "button", onclick: () => locate(place, msg) }, "用当前位置"),
        h("button", { class: "btn", type: "submit" }, "保存")));
    form.addEventListener("submit", async (e) => {
      e.preventDefault(); msg.textContent = "正在查找…";
      try { draw(await api("/iron/api/place", { method: "PUT", body: JSON.stringify({ city: input.value.trim() }) })); }
      catch (err) { msg.textContent = err.message; }
    });
    box.replaceChildren(form); input.focus();
  };
  api("/iron/api/place").then(draw).catch(() => draw({}));
  return section("天气", null, box, h("p", { class: "caption", style: "padding:0 2px" }, "按城市取实时天气和空气质量，首页和 IronM 安排训练、饮食时会用上；问 IronM 天气也按这里。用当前位置只在你点了才取，只留到约 1 公里。"));
}

function profileForm(box, data, done, show) {
  const p = data.profile;
  const opts = (map, value) => [h("option", { value: "" }, "请选择"), ...Object.entries(map).map(([k, v]) => h("option", { value: k, selected: k === value }, v))];
  const msg = h("div", { class: "error" });
  const today = new Date().toISOString().slice(0, 10);
  const form = h("form", {},
    h("label", {}, "身高（厘米）", scrub(h("input", { name: "height_cm", type: "number", inputmode: "decimal", step: "0.1", min: "100", max: "250", value: p.height_cm ?? "" }), { step: 1, start: () => 170 })),
    h("label", {}, "出生日期", h("input", { name: "birth", type: "date", max: today, value: p.birth ?? "" })),
    h("label", {}, "性别", h("select", { name: "sex" }, opts(SEX, p.sex))),
    h("label", {}, "目标", h("select", { name: "goal" }, opts(data.options.goal, p.goal))),
    h("label", {}, "日常活动", h("select", { name: "activity" }, opts(data.options.activity, p.activity))),
    msg,
    h("div", { class: "form-actions" },
      h("button", { class: "btn ghost", type: "button", onclick: () => { show(box, data); done(); } }, "取消"),
      h("button", { class: "btn", type: "submit" }, "保存")));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = {};
    for (const [k, v] of new FormData(form)) if (v !== "") body[k] = k === "height_cm" ? Number(v) : v;
    msg.textContent = "保存中…";
    try {
      await api("/iron/api/profile", { method: "PUT", body: JSON.stringify(body) });
      cache.metrics = null;
      const fresh = await profile(true);
      Object.assign(data, fresh);
      show(box, data); done();
    } catch (err) { msg.textContent = err.message; }
  });
  box.replaceChildren(form);
}

// ---- 教练（对话） ---------------------------------------------------------------------------
const chat = { session: null, messages: [], busy: false, ctrl: null, loaded: false, pending: null, back: "home", els: null, files: [] };
function resetChat() { chat.ctrl?.abort(); Object.assign(chat, { session: null, messages: [], busy: false, ctrl: null, loaded: false, pending: null, files: [] }); }
// 对话附件（spec [2026-10-23] §11）：图片和报告，单个不超过 20MB；先传到存储，发问时带上，由这一轮登记和识别
const CHAT_EXT = [".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf"];
function attachPick(input) {
  const picked = [...input.files]; input.value = "";
  const uploads = [];
  for (const f of picked) {
    if (!CHAT_EXT.includes(extOf(f.name))) { chat.files.push({ name: f.name, error: "只能附图片或 PDF" }); continue; }
    if (f.size > 20 * MB) { chat.files.push({ name: f.name, error: "超过 20MB" }); continue; }
    const item = { name: f.name, progress: 0, data: null, error: "" };
    chat.files.push(item);
    const form = new FormData(); form.append("files", f);
    uploads.push(send("/files/upload", form, (x) => { item.progress = x; drawFiles(); })
      .then((body) => { const d = (body.data || [])[0]; if (d?.file_key) item.data = d; else item.error = body.msg || "上传失败"; })
      .catch((err) => { item.error = err.message; })
      .finally(() => { drawFiles(); syncComposer(); }));
  }
  drawFiles(); syncComposer();
  return Promise.all(uploads);
}
function drawFiles() {
  const box = chat.els?.files;
  if (!box) return;
  box.hidden = !chat.files.length;
  box.replaceChildren(...chat.files.map((f, i) => h("span", { class: `attach${f.error ? " bad" : ""}` },
    icon(extOf(f.name) === ".pdf" ? "file" : "upload", "xs"),
    h("span", { class: "attach-name" }, f.name),
    f.error ? h("small", {}, f.error) : f.data ? null : h("small", {}, `${Math.round(f.progress * 100)}%`),
    h("button", { type: "button", "aria-label": "去掉这个附件", onclick: () => { chat.files.splice(i, 1); drawFiles(); syncComposer(); } }, icon("x", "xs")))));
}
// intent 是 "plan"：要 IronM 改、排计划的按钮（§342），发问题前先告诉它，那一轮先装排计划规程、没出卡片会提醒它
function askCoach(question, intent = null) { chat.pending = question; chat.pendingIntent = intent; closeSheet(); location.hash = "#chat"; }

// 发训练视频（§224）：选动作、选视频，在这台设备上按摄像头看动作的同一套规则逐帧分析，结果写成一段文字交给
// IronM 点评；视频不上传、不保存。对话记录里这段显示成结果卡片
const VIDEO_RE = /〔动作视频分析〕\n([\s\S]*?)\n〔\/动作视频分析〕/;
const POSTURE_RE = /〔体态评估〕\n([\s\S]*?)\n〔\/体态评估〕/;  // 体态评估交给 IronM 点评（§421，同 §224 显示成卡片）
function videoCard(text) {
  const p = String(text || "").match(POSTURE_RE);
  if (p) {
    const lines = p[1].split("\n").filter((l) => l && !l.startsWith("参考值是"));
    return {
      card: h("div", { class: "vcard" },
        h("div", { class: "vcard-head" }, icon("body", "xs"), h("b", {}, "体态评估")),
        h("small", {}, lines[0]),
        lines.length > 1 ? h("details", {}, h("summary", {}, "各项结果"), h("ul", {}, lines.slice(1).map((l) => h("li", {}, l)))) : null),
      rest: String(text).replace(POSTURE_RE, "").trim(),
    };
  }
  const m = String(text || "").match(VIDEO_RE);
  if (!m) return null;
  const lines = m[1].split("\n");
  const result = (lines.find((l) => l.startsWith("结果：")) || "").slice(3);
  const bad = lines.filter((l) => /^第 \d+ (个|秒)/.test(l));
  return {
    card: h("div", { class: "vcard" },
      h("div", { class: "vcard-head" }, icon("clapper", "xs"), h("b", {}, "训练视频分析")),
      h("small", {}, lines[0].replace(/^动作：/, "")),
      h("p", {}, result),
      bad.length ? h("details", {}, h("summary", {}, `${bad.length} 处问题`), h("ul", {}, bad.map((l) => h("li", {}, l)))) : null),
    rest: String(text).replace(VIDEO_RE, "").trim(),
  };
}
function videoSheet() {
  const sel = h("select", { "aria-label": "哪个动作" }, h("option", { value: "" }, "选动作"),
    ...[...CAM_MOVES].sort((a, b) => a.localeCompare(b, "zh")).map((m) => h("option", { value: m }, m)));
  const file = h("input", { type: "file", accept: "video/*", class: "sr-only", disabled: true, onchange: () => {
    const f = file.files[0]; file.value = "";
    if (f && sel.value) { closeSheet(); openVideo(f, sel.value); }
  } });
  const pick = h("label", { class: "btn block off" }, file, icon("clapper", "sm"), "选视频");
  sel.addEventListener("change", () => { file.disabled = !sel.value; pick.classList.toggle("off", !sel.value); });
  openSheet("发训练视频", h("label", { class: "field vpick" }, h("span", {}, "动作"), sel),
    h("p", { class: "muted" }, "拍全身，侧面或正面，一组就行"), pick,
    h("p", { class: "muted small" }, "视频只在这台设备上分析，不上传"));
}
let vid = null;  // {el, video, run}
function closeVideo() {
  if (!vid) return;
  vid.run?.stop();
  const { video } = vid;
  video.pause();
  if (video.src.startsWith("blob:")) URL.revokeObjectURL(video.src);
  vid.el.remove(); document.body.classList.remove("fc-on");
  window.removeEventListener("hashchange", closeVideo);
  vid = null;
}
async function openVideo(file, move) {
  closeVideo();
  const video = h("video", { playsinline: "", muted: "" }), canvas = h("canvas");
  const count = h("b", { class: "num" }, "0"), unit = h("small", {}, "个");
  const bar = h("i"), statusEl = h("div", { class: "fc-status", role: "status" }, "正在加载识别…");
  const out = h("div", { class: "fc-result" });
  const stopBtn = h("button", { class: "btn block ghost", type: "button", onclick: () => vid?.run?.stop() }, "停在这里，看结果");
  const el = h("div", { class: "fc", role: "dialog", "aria-label": `训练视频分析：${move}` },
    h("div", { class: "fc-top" }, h("button", { class: "icon-btn", type: "button", "aria-label": "关掉", onclick: closeVideo }, icon("x", "sm")), h("b", {}, move)),
    h("div", { class: "fc-stage" }, video, canvas, h("div", { class: "fc-big" }, count, unit)),
    h("div", { class: "fc-prog" }, bar), statusEl, out, stopBtn,
    h("p", { class: "fc-note" }, "视频只在这台设备上分析，不上传"));
  document.body.append(el); document.body.classList.add("fc-on");
  vid = { el, video, run: null };
  window.addEventListener("hashchange", closeVideo);
  try {
    const fc = await import("/iron/formcheck.js");
    const hold = ["plank", "sideplank"].includes(fc.MOVES[move]);
    if (hold) unit.textContent = "秒";
    let n = 0;
    const run = await fc.analyseVideo({ file, move, video, canvas, on: {
      status: (t) => { statusEl.textContent = t; },
      progress: (x) => { bar.style.width = `${Math.round(x * 100)}%`; },
      event: (e) => {
        if (e.type === "rep") count.textContent = String(++n);
        else if (e.type === "tick") count.textContent = String(e.seconds);
      } } });
    if (vid?.el !== el) { run.stop(); return; }
    vid.run = run;
    const r = await run.done;
    if (vid?.el !== el) return;
    stopBtn.hidden = true; bar.style.width = "100%"; canvas.hidden = true; video.controls = true;
    if (!r.started) {
      statusEl.textContent = `没能分析：${r.status || "没认出人"}。换个角度再拍一段试试`;
      statusEl.classList.add("error");
      return;
    }
    const report = fc.videoReport(r);
    statusEl.textContent = `分析完了：${(report.split("\n").find((l) => l.startsWith("结果：")) || "").slice(3)}`;
    const jump = (at) => { video.currentTime = Math.max(0, at - 1.5); video.play(); };
    const marks = hold ? r.cues.map((c) => [c.at, `第 ${Math.round(c.at)} 秒 · ${fc.RULES.find((x) => x.id === c.id).name}`])
      : r.reps.filter((x) => x.faults.length).map((x) => [x.at, `第 ${x.n} 个 · 第 ${Math.round(x.at)} 秒 · ${x.faults.map((id) => fc.RULES.find((y) => y.id === id).name).join("、")}`]);
    const q = h("input", { class: "fc-ask", placeholder: "想问什么（可不填）", "aria-label": "想问 IronM 什么" });
    out.replaceChildren(
      marks.length ? h("div", { class: "fc-marks" }, marks.map(([at, t]) => h("button", { type: "button", onclick: () => jump(at) }, icon("play", "xs"), t))) : null,
      q,
      h("button", { class: "btn block", type: "button", onclick: () => {
        const ask_ = `${q.value.trim() || "帮我看看这组动作"}\n${report}`;
        if (chat.busy) { statusEl.textContent = "IronM 还在回答上一句，说完再点"; return; }
        closeVideo(); ask(ask_);
      } }, "交给 IronM 点评"));
  } catch (err) {
    statusEl.textContent = err.message || "没能分析"; statusEl.classList.add("error"); stopBtn.hidden = true;
  }
}

// 问答语音输入（§199）：点一下开始录、再点一下停。浏览器里录成 16kHz 单声道 WAV，传给我们自己服务器上的
// 语音模型转文字，填进输入框接在已打的字后面，不自动发。录音不在浏览器里留，服务器转完也不留。
const voice = { ok: null, max: 60 };
async function voiceReady() {
  if (voice.ok === null) {
    try { const r = await api("/iron/api/voice"); voice.ok = !!r.available; voice.max = r.max_seconds || 60; } catch { voice.ok = null; return false; }
  }
  return voice.ok;
}
function micError(err) {
  if (err?.name === "NotAllowedError" || err?.name === "SecurityError") return "没给话筒权限：在浏览器设置里允许这个网站用话筒";
  if (err?.name === "NotFoundError" || err?.name === "OverconstrainedError") return "没找到话筒";
  if (err?.name === "NotReadableError") return "话筒被别的应用占着";
  return err?.message || "话筒打不开";
}
async function startRecording() {
  if (!navigator.mediaDevices?.getUserMedia) throw new Error(window.isSecureContext ? "这个浏览器不支持录音" : "要用 https 打开才能用话筒");
  const Ctx = window.AudioContext || window.webkitAudioContext;
  const ctx = new Ctx();  // 先在点按里建好（iOS 要求），拿到话筒后再 resume
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } }); }
  catch (err) { ctx.close().catch(() => {}); throw new Error(micError(err)); }
  await ctx.resume().catch(() => {});
  const src = ctx.createMediaStreamSource(stream);
  const proc = ctx.createScriptProcessor(4096, 1, 1);
  const chunks = [];
  proc.onaudioprocess = (e) => chunks.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(proc); proc.connect(ctx.destination);
  const close = () => { proc.onaudioprocess = null; proc.disconnect(); src.disconnect(); stream.getTracks().forEach((t) => t.stop()); ctx.close().catch(() => {}); };
  return {
    stop() { close(); const blob = wavBlob(chunks, ctx.sampleRate); chunks.length = 0; return blob; },
    cancel() { close(); chunks.length = 0; },
  };
}
function wavBlob(chunks, rate) {
  const n = chunks.reduce((a, c) => a + c.length, 0);
  const all = new Float32Array(n);
  let o = 0;
  for (const c of chunks) { all.set(c, o); o += c.length; }
  const ratio = rate / 16000, len = Math.floor(n / ratio);
  const buf = new ArrayBuffer(44 + len * 2), v = new DataView(buf);
  const str = (at, t) => { for (let i = 0; i < t.length; i++) v.setUint8(at + i, t.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + len * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, 16000, true);
  v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data"); v.setUint32(40, len * 2, true);
  for (let i = 0; i < len; i++) {  // 每个新采样点取原来那一段的平均（顺带滤掉高频）
    const a = Math.floor(i * ratio), b = Math.min(n, Math.max(a + 1, Math.floor((i + 1) * ratio)));
    let s = 0;
    for (let j = a; j < b; j++) s += all[j];
    v.setInt16(44 + i * 2, Math.max(-1, Math.min(1, s / (b - a))) * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}
function voiceInput(input, grow) {
  const bar = h("div", { class: "voice-bar", hidden: true, "aria-live": "polite" });
  const mic = h("button", { class: "clip mic", type: "button", "aria-label": "说话输入", title: "说话输入", hidden: true }, icon("mic", "sm"));
  let rec = null, timer = 0, started = 0, busy = false, hideMsg = 0;
  const say = (...kids) => { clearTimeout(hideMsg); bar.hidden = !kids.length; bar.replaceChildren(...kids); };
  const flash = (text) => { say(h("span", { class: "voice-msg" }, text)); hideMsg = setTimeout(() => say(), 4000); };
  const clock = (sec) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  const end = () => { clearInterval(timer); rec = null; mic.classList.remove("rec"); mic.replaceChildren(icon("mic", "sm")); mic.setAttribute("aria-label", "说话输入"); };
  const cancel = () => { rec?.cancel(); end(); say(); };
  const finish = async () => {
    const blob = rec.stop(); end();
    busy = true; mic.disabled = true;
    say(h("span", { class: "typing" }, h("i"), h("i"), h("i")), h("span", {}, "正在转文字…"));
    try {
      const form = new FormData(); form.append("audio", blob, "voice.wav");
      const r = await send("/iron/api/voice/transcribe", form);
      if (!input.isConnected) return;
      const before = input.value.replace(/\s+$/, "");
      input.value = before ? `${before}${/[，。？！,.?!]$/.test(before) ? "" : "，"}${r.text}` : r.text;
      grow(); say(); input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    } catch (err) { flash(err.message); }
    finally { busy = false; mic.disabled = false; }
  };
  const tick = () => {
    if (!mic.isConnected) { cancel(); return; }  // 录着离开了对话页：不转
    const sec = Math.floor((Date.now() - started) / 1000);
    bar.querySelector(".voice-time").textContent = `${clock(sec)} / ${clock(voice.max)}`;
    if (sec >= voice.max) finish();
  };
  mic.addEventListener("click", async () => {
    if (busy) return;
    if (rec) { finish(); return; }
    busy = true;
    try { rec = await startRecording(); } catch (err) { busy = false; flash(err.message); return; }
    busy = false;
    if (!mic.isConnected) { cancel(); return; }
    started = Date.now();
    mic.classList.add("rec"); mic.replaceChildren(icon("stop", "sm")); mic.setAttribute("aria-label", "说完了，转成文字");
    say(h("span", { class: "voice-dot" }), h("span", {}, "正在听，说完点 ■"), h("span", { class: "voice-time" }, `0:00 / ${clock(voice.max)}`),
      h("button", { class: "btn ghost small", type: "button", onclick: cancel }, "取消"));
    timer = setInterval(tick, 250);
  });
  voiceReady().then((ok) => { mic.hidden = !ok; });
  return { mic, bar };
}

const STARTERS = [
  ["给我安排今天的训练", "按你的目标和状态"],
  ["深蹲时膝盖疼怎么办", "训练和恢复"],
  ["早餐怎么吃够蛋白质", "饮食"],
  ["我最近的静息心率正常吗", "身体数据"],
];

function chatPage(view) {
  const thread = h("div", { class: "thread" });
  const input = h("textarea", { rows: "1", placeholder: "问点什么…", "aria-label": "输入问题，也可以拍一张", enterkeyhint: "send" });
  const send = h("button", { class: "send", type: "submit", "aria-label": "发送" }, icon("send"));
  const fileInput = h("input", { type: "file", accept: CHAT_EXT.join(","), multiple: true, class: "sr-only", onchange: (e) => attachPick(e.currentTarget) });
  const clip = h("label", { class: "clip", "aria-label": "附图片或报告", title: "附图片或报告" }, fileInput, icon("plus", "sm"));
  const files = h("div", { class: "attach-row", hidden: true });
  // 拍一张（§152）：吃的、器械都行，IronM 看图自己判断；传好就发，没写字时问"帮我看看这个"
  const camInput = h("input", { type: "file", accept: "image/jpeg,image/png,image/webp", capture: "environment", class: "sr-only", onchange: async (e) => {
    await attachPick(e.currentTarget);
    if (chat.files.some((f) => f.data) && !chat.busy) form.requestSubmit();
  } });
  const cam = h("label", { class: "clip", "aria-label": "拍一张：吃的、器械都能认", title: "拍一张：吃的、器械都能认" }, camInput, icon("camera", "sm"));
  const grow = () => { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 140)}px`; syncComposer(); };
  const { mic, bar: voiceBar } = voiceInput(input, grow);  // 说话输入（§199）
  const form = h("form", { class: "composer" }, clip, cam, input, mic, send);
  const fresh = h("button", { class: "icon-btn", type: "button", "aria-label": "新对话", title: "新对话", onclick: () => { resetChat(); chat.loaded = true; drawThread(); input.focus(); } }, icon("plus", "sm"));
  const past = h("button", { class: "icon-btn", type: "button", "aria-label": "以前的对话", title: "以前的对话", onclick: historySheet }, icon("history", "sm"));
  // 发训练视频（§224）：放在顶上，不挤输入框；识别文件装好了才显示
  const film = h("button", { class: "icon-btn", type: "button", hidden: true, "aria-label": "发训练视频", title: "发训练视频", onclick: videoSheet }, icon("clapper", "sm"));
  poseReady().then((p) => { film.hidden = !p.available; });
  const facts = h("div", { class: "who-facts" });
  // 顶上的 IronM 卡片和消息一起滚，往下翻就滚走，不钉在顶上（§209 需求 5）；输入框照旧在底下
  const scroll = h("div", { class: "chat-scroll" },
    h("div", { class: "chat-bar buddy-card" },
      mech(40),
      h("div", { class: "who" }, h("b", {}, "IronM"), h("span", {}, "陪你练、帮你记"), facts),
      h("div", { class: "chat-tools" }, film, past, fresh)),
    thread);
  view.append(h("div", { class: "chat" }, scroll, files, voiceBar, form));
  buddyFacts(facts);
  chat.els = { thread, scroll, input, send, files };
  drawFiles();
  input.addEventListener("input", grow);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (chat.busy) { chat.ctrl?.abort(); return; }
    if (chat.files.some((f) => !f.data && !f.error)) return;  // 附件还在上传：回车也不发
    const q = input.value; input.value = ""; grow(); ask(q || (chat.files.some((f) => f.data) ? "帮我看看这个" : ""));
  });
  (async () => {
    const inbox = loadWeekMsg();  // IronM 的调整不在对话里了，到消息页看（§235）
    if (!chat.loaded) { thread.replaceChildren(h("div", { class: "welcome" }, h("div", { class: "typing" }, h("i"), h("i"), h("i")))); await loadLatest(); }
    await inbox;
    if (chat.els?.thread !== thread) return;  // 已经离开对话页
    drawThread();
    if (chat.pending) {
      const q = chat.pending, it = chat.pendingIntent; chat.pending = null; chat.pendingIntent = null;
      if (chat.busy) { input.value = q; grow(); } else ask(q, it);
    } else if (matchMedia("(min-width: 760px)").matches) input.focus();
  })();
}

// 对话页顶上的企鹅卡（§175，照参照图的伴练卡，只放我们有的数）：这周练了几次、连续打卡几天、最近一次破纪录
async function buddyFacts(box) {
  const [brief, cal, tr] = await Promise.all([api("/iron/api/brief").catch(() => null), api("/iron/api/calendar").catch(() => null), api("/iron/api/training").catch(() => null)]);
  const w = brief?.week, pr = prWall(tr?.workouts || []).find((x) => x.broke);
  box.replaceChildren(...[
    w?.planned ? h("span", { class: "tag green" }, `这周 ${w.done}/${w.planned} 次`) : null,
    cal?.streak_days ? h("span", { class: "tag coral" }, `连续打卡 ${cal.streak_days} 天`) : null,
    pr ? h("span", { class: "tag" }, `${pr.name}破纪录 ${pr.best.weight_kg} kg`) : null].filter(Boolean));
}

function syncComposer() {
  if (!chat.els) return;
  const { input, send } = chat.els;
  send.classList.toggle("stop", chat.busy);
  send.replaceChildren(icon(chat.busy ? "stop" : "send"));
  send.setAttribute("aria-label", chat.busy ? "停止" : "发送");
  const uploading = chat.files.some((f) => !f.data && !f.error);
  const ready = chat.files.some((f) => f.data);
  send.disabled = !chat.busy && (uploading || (!input.value.trim() && !ready));
}

function drawThread() {
  if (!chat.els) return;
  const { thread } = chat.els;
  if (!chat.messages.length) {
    thread.replaceChildren(h("div", { class: "welcome" },
      mech(74),
      h("div", {}, h("h2", {}, "想问点什么？"), h("p", { class: "muted" }, "练什么、吃什么、哪里不舒服，直接说就行。")),
      h("div", { class: "starters" }, STARTERS.map(([q, who]) => h("button", { class: "starter", type: "button", onclick: () => ask(q) }, q, h("span", {}, who))))));
  } else {
    thread.replaceChildren(...chat.messages.map((msg) => (msg.el = msgView(msg))));
  }
  if (weekMsg) thread.append(weekMsgView(weekMsg));  // IronM 发上周的周报（§147）
  syncComposer();
  // 还没聊过：从顶上卡片和欢迎区开头看起（§209 需求 4、5）；聊过才滚到最新一条
  const { scroll } = chat.els;
  scroll.scrollTop = chat.messages.length ? scroll.scrollHeight : 0;
}

function refresh(msg) {
  if (!chat.els || !msg.el || !msg.el.isConnected) return;
  const { scroll } = chat.els;
  const near = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 160;
  const el = msgView(msg);
  msg.el.replaceWith(el); msg.el = el;
  if (near) scroll.scrollTop = scroll.scrollHeight;
}

function paragraphs(text) {
  return text.trim().split(/\n{2,}/).map((p) => h("p", {}, p.split("\n").flatMap((line, i) => (i ? [h("br"), line] : [line]))));
}

function msgView(msg) {
  const at = msg.at ? h("time", { class: "msg-time", datetime: msg.at }, sessionTime(msg.at)) : null; // 提问和回答的时间（§50）
  const vc = msg.role === "user" ? videoCard(msg.text) : null;  // 训练视频分析（§224）、体态评估（§421）显示成卡片
  if (msg.role === "user") return h("div", { class: "msg-user" }, vc ? [vc.card, vc.rest] : msg.text,
    (msg.files || []).length ? h("div", { class: "msg-files" }, msg.files.map((n) => h("span", {}, icon("file", "xs"), n))) : null, at);
  const running = !msg.done;
  // 只有一个搭子（§121）：过程里只说搭子在做什么，不再按专业角色计数
  const head = msg.text ? "正在整理回答…" : msg.steps.length ? "IronM 正在查资料和数据…" : "正在理解你的问题…";
  const showList = msg.open || !msg.text;
  const prog = running ? h("div", { class: "prog" },  // 答完就收掉（§504）
    h("button", { class: "prog-head", type: "button", "aria-expanded": String(showList), onclick: () => { msg.open = !showList; refresh(msg); } },
      h("span", { class: "spin" }), head),
    showList && msg.steps.length ? h("ol", { class: "prog-list" }, msg.steps.map((x) => h("li", {},
      h("span", { class: "who" }, x.done ? h("span", { class: "ok-dot" }, icon("check")) : h("span", { class: "spin" }), x.id === "agent" ? "IronM" : x.name),
      x.task ? h("span", { class: "what" }, x.task) : null))) : null) : null;
  return h("div", { class: "msg-row" }, mech(34), h("div", { class: "msg-coach" },
    prog,
    msg.text ? h("div", { class: "answer" }, paragraphs(msg.text)) : running ? h("div", { class: "typing", "aria-label": "正在回答" }, h("i"), h("i"), h("i")) : null,
    // 没填自己的模型时服务端回这一句（§167）：下面给"去填模型"
    msg.done && (msg.text || "").startsWith(NO_MODEL.slice(0, 22)) ? h("button", { class: "btn small", type: "button", onclick: () => modelSheet() }, "去填模型") : null,
    msg.notices.map((t) => h("div", { class: "msg-note" }, t)),
    msg.done && msg.options?.length ? optionsView(msg) : null,
    choicesView(msg), todayView(msg),
    // 补全档案（§353）：只在最新一条回答下面给，点开建档里缺的那几屏
    msg.done && msg.intake?.length && chat.messages[chat.messages.length - 1] === msg
      ? h("button", { class: "btn small", type: "button", disabled: chat.busy, onclick: () => intakeSheet(msg.intake) },
        `补全档案（${msg.intake.map((k) => INTAKE_NAMES[k] || k).join("、")}）`) : null,
    msg.cards.map((c) => cardView(msg, c)),
    receiptsView(msg),
    msg.error ? h("div", { class: "msg-note" }, msg.error) : null,
    msg.sources ? h("details", { class: "sources", open: msg.srcOpen, ontoggle: (e) => { msg.srcOpen = e.currentTarget.open; } },
      h("summary", {}, icon("chevron", "xs"), "依据与来源"), h("div", { class: "src" }, msg.sources)) : null,
    msg.done && msg.id && msg.text ? h("div", { class: "rate" },
      h("button", { type: "button", class: msg.rating === 1 ? "on" : "", onclick: () => rate(msg, 1) }, icon("up", "xs"), "有用"),
      h("button", { type: "button", class: msg.rating === -1 ? "on" : "", onclick: () => rate(msg, -1) }, icon("down", "xs"), "没用")) : null,
    msg.done ? at : null));
}

function applyBlock(msg, b) {
  switch (b.type) {
    case "start": msg.id = b.id || msg.id; break;
    case "tool_call":
      if (b.id === "turn") { msg.turn = b.args?.turn || ""; break; }  // 这一轮的编号：评价时带回（spec [2026-10-23] §31）
      if (b.id === "sources") break;
      if (b.id === "options") { msg.options = (b.args?.options || []).map((o) => ({ ...o })); break; }  // 推荐下面的按钮（§261）
      if (b.id === "choices") { msg.choices = b.args?.choices || []; break; }  // 现成的答案，点了等于说这句（§516）
      if (b.id === "today") { msg.today = b.args?.today || []; break; }  // 列出今天的动作、今天的四顿（§516）
      if (b.id === "intake") { msg.intake = b.args?.missing || []; break; }  // 建档没填的：给"补全档案"按钮（§353）
      if (String(b.id || "").startsWith("card-")) { if (!msg.cards.some((c) => c.id === b.id)) msg.cards.push({ id: b.id, kind: b.args?.kind, draft: b.args?.draft, data: null, state: "", busy: false, error: "" }); break; }
      if (String(b.id || "").startsWith("receipt-")) { msg.receipts ||= []; if (!msg.receipts.some((c) => c.id === b.id)) msg.receipts.push({ id: b.id, data: null, state: "", busy: false }); break; }
      if (!msg.steps.some((x) => x.id === b.id)) msg.steps.push({ id: b.id, name: b.name || "", task: b.args?.["任务"] || "", result: "", done: false });
      break;
    case "tool_result": {
      if (b.tool_call_id === "sources") { msg.sources = String(b.content || ""); break; }
      if (String(b.tool_call_id || "").startsWith("card-")) {
        const card = msg.cards.find((c) => c.id === b.tool_call_id);
        if (card) { try { card.data = JSON.parse(b.content || "{}"); } catch { card.data = null; } }
        break;
      }
      if (String(b.tool_call_id || "").startsWith("receipt-")) {
        const r = (msg.receipts || []).find((c) => c.id === b.tool_call_id);
        if (r) { try { r.data = JSON.parse(b.content || "{}"); } catch { r.data = null; } }
        break;
      }
      const step = msg.steps.find((x) => x.id === b.tool_call_id);
      if (step) { step.done = true; step.result = String(b.content || ""); }
      break;
    }
    case "text": msg.text += b.text || ""; break;
    case "notice": if (b.text) msg.notices.push(b.text); break;
    case "error": msg.error = b.message || "这次没能回答，请稍后再试。"; break;
    case "end": msg.done = true; break;
    default: break;
  }
}

function coachMsg() { return { role: "coach", turn: "", steps: [], text: "", notices: [], sources: "", cards: [], options: [], optLoaded: false, id: "", error: "", done: false, open: false, srcOpen: false, rating: 0, el: null }; }

// 推荐下面的按钮（§261）：吃的"记这顿"直接按推荐时的内容记（不调模型），换动作"换这个"替他发出去；
// 选没选、过没过期从服务端取（刷新、回看以前的对话也对）
const MEAL_SLOTS = ["早餐", "午餐", "晚餐", "加餐", "夜宵", "练前", "练后"];
function mealNow() { const t = new Date().getHours(); return t < 10 ? "早餐" : t < 15 ? "午餐" : t < 21 ? "晚餐" : "夜宵"; }
async function loadOptions(msg) {
  try {
    const live = new Map(((await api("/iron/api/options/recent")).options || []).map((o) => [o.id, o]));
    for (const o of msg.options) { const now = live.get(o.id); o.expired = !now; if (now) o.chosen = now.chosen; }
  } catch { /* 读不到：按钮照常，点了由服务端说 */ }
  refresh(msg);
}
// 记之前先看每样多少（§516）：没改就按推荐的原样记，改了按改过的记
function logOption(msg, o) {
  const save = async (kind, foods) => {
    const got = await api(`/iron/api/options/${encodeURIComponent(o.id)}/log`, { method: "POST", body: JSON.stringify({ kind, ...(foods ? { foods } : {}) }) });
    o.chosen = true; cache.metrics = null;
    (msg.receipts ||= []).push({ id: got.card.id, data: got.card.data, state: "", busy: false });
    if (/没算进去/.test(got.receipt)) msg.notices.push(got.receipt);
    refresh(msg);
  };
  const lines = o.foods?.length ? foodLines(o.foods.map(foodRow)) : null;
  const was = lines && JSON.stringify(lines.read());
  kindSheet(o.label || "记这顿", null, async (kind) => {
    const foods = lines?.read();
    if (lines && !foods.length) throw new Error("至少留一样");
    await save(kind, lines && JSON.stringify(foods) !== was ? foods : null);
  }, lines ? h("div", {}, lines.el, (o.missed || []).length ? h("p", { class: "caption" }, `${o.missed.join("、")}在食物库里没有，不算进去`) : null) : null, mealNow());
}
// 记下的一餐、推荐的一顿 → 改份量那几行要的样子
const foodRow = (f) => ({ name: f.name, food_id: f.food_id, grams: f.grams, oil: f.oil, dish: f.dish, kcal0: f.macros.kcal, grams0: f.grams });
// 推荐的动作（§516）：先调组次再说；有要换掉的是"换这个"，没有的是"加进计划"
function moveOption(o) {
  let sets = o.sets || 3, reps = parseReps(o.reps || "8–12");
  const steps = h("div", { class: "ie-steps" });
  const step = (label, value, unit, f) => h("div", { class: "stepper" },
    h("button", { class: "step-btn", type: "button", "aria-label": `${label}减`, onclick: () => { f(-1); draw(); } }, "−"),
    h("span", { class: "step-val" }, h("b", { class: "num" }, value), h("small", {}, unit)),
    h("button", { class: "step-btn", type: "button", "aria-label": `${label}加`, onclick: () => { f(1); draw(); } }, "+"));
  const draw = () => steps.replaceChildren(
    step("组数", String(sets), "组", (d) => { sets = Math.min(10, Math.max(1, sets + d)); }),
    reps ? step("每组次数", repsText(reps), "次", (d) => { if (reps.every((x) => x + d >= 1 && x + d <= 50)) reps = reps.map((x) => x + d); })
      : h("p", { class: "caption" }, `每组 ${o.reps}`));
  draw();
  const said = () => `${o.instead_of ? `把${o.instead_of}换成${o.exercise}` : `把${o.exercise}加进计划`}，${sets} 组，每组 ${reps ? `${repsText(reps)} 次` : o.reps}`;
  openSheet(o.exercise, steps, h("p", { class: "caption" }, "IronM 会出一张预览，确认了才改计划"),
    h("button", { class: "btn block", type: "button", onclick: () => { closeSheet(); ask(said()); } }, o.instead_of ? "换这个" : "加进计划"));
}
function optionsView(msg) {
  if (!msg.optLoaded) { msg.optLoaded = true; loadOptions(msg); }
  return h("div", { class: "opt-list" }, msg.options.map((o, i) => {
    const meal = o.kind === "meal", add = !meal && !o.instead_of;
    const what = meal ? `${o.label}${o.kcal != null ? ` · 约 ${o.kcal} 千卡` : ""}`
      : `${add ? "" : "换成"}${o.exercise}${o.sets ? ` ${o.sets}×${o.reps || "8–12"}` : ""}${o.instead_of ? `（替${o.instead_of}）` : ""}`;
    const btn = o.chosen ? h("span", { class: "opt-done" }, meal ? "已记" : "已选")
      : o.expired ? h("span", { class: "opt-done" }, "已过期")
      : meal ? h("button", { class: "btn small", type: "button", disabled: chat.busy, onclick: () => logOption(msg, o) }, "记这顿")
      : h("button", { class: "btn small ghost", type: "button", disabled: chat.busy, onclick: () => moveOption(o) }, add ? "加进计划" : "换这个");
    return h("div", { class: "opt-row" }, h("span", { class: "opt-no" }, String(i + 1)), h("span", { class: "opt-what" }, what,
      meal && o.foods?.length ? h("small", {}, o.foods.map((f) => f.name).join("、")) : null), btn);
  }));
}
// 问他选哪个时现成的几个答案（§516）：只有最新一条能点，点了等于他说了这句
function choicesView(msg) {
  if (!msg.done || !msg.choices?.length || chat.busy || chat.messages[chat.messages.length - 1] !== msg) return null;
  return h("div", { class: "opt-kinds opt-say" }, msg.choices.map((x) => h("button", { class: "btn small ghost", type: "button", onclick: () => ask(x) }, x)));
}
const goLink = (href, text) => h("a", { class: "cd-go", href }, text, icon("chevron", "xs"));
// 一行一个动作，点了能改（§516）：只列变化的计划卡、临时调整卡、今天的训练共用
function moveRows(s, tap) {
  return h("div", { class: "cd-lis" }, s.items.map((x) => h("button", { class: "cd-li tap", type: "button", "aria-label": `改${x.exercise}`, onclick: () => tap(x) },
    h("b", {}, x.exercise), h("span", {}, `${x.sets}×${x.reps}`, icon("chevron", "xs")))));
}
// 四顿一行一个，点了换、改份数、去掉：饮食计划预览、今天的四顿共用
function slotRows(slots, order, tap) {
  return h("div", { class: "cd-lis" }, order.map((k) => {
    const x = slots[k];
    return h("button", { class: "cd-li tap", type: "button", "aria-label": x ? `改${k}：${x.name}` : `${k}选一样`, onclick: () => tap(k, x) },
      h("b", {}, h("i", { class: "cd-k" }, k), x ? x.name : "空着"), h("span", {}, x ? `${Math.round(x.kcal)} 千卡` : "选一样", icon("chevron", "xs")));
  }));
}
// 改一顿：份数、换一样、去掉。put(ref, 说明) 存；减脂餐、常吃的是固定一份，不改份数
async function slotSheet(k, x, put) {
  const swap = async () => {
    openSheet(x ? `换${k}` : `${k}选一样`, ...skeleton(64, 64, 64));
    planPickSheet(k, x, await dietPicks(), (o) => put(o.ref, x ? `${k}换成了${o.name}` : `${k}选了${o.name}`));
  };
  if (!x) return swap();
  let n = x.servings || 1;
  const box = h("div", { class: "ie-steps" });
  const save = h("button", { class: "btn block", type: "button", onclick: () => { closeSheet(); put({ type: x.type, id: x.id, servings: n }, `${k}改成 ${n} 份`); } }, "保存份数");
  const set = (d) => { n = Math.min(3, Math.max(0.5, n + d)); draw(); };
  const draw = () => {
    box.replaceChildren(h("div", { class: "stepper" }, h("button", { class: "step-btn", type: "button", "aria-label": "份数减", onclick: () => set(-0.5) }, "−"),
      h("span", { class: "step-val" }, h("b", { class: "num" }, String(n)), h("small", {}, "份")),
      h("button", { class: "step-btn", type: "button", "aria-label": "份数加", onclick: () => set(0.5) }, "+")),
      h("p", { class: "caption" }, `约 ${Math.round(x.kcal / (x.servings || 1) * n)} 千卡`));
    save.disabled = n === (x.servings || 1);
  };
  draw();
  const scaled = !x.missing && ["recipe", "mine"].includes(x.type);
  openSheet(`${k}：${x.name}`, (x.foods || []).length ? h("p", { class: "muted" }, x.foods.map((f) => `${f.name} ${Math.round(f.grams)} 克`).join("、")) : null,
    scaled ? box : null, scaled ? save : null,
    h("button", { class: "btn ghost block", type: "button", onclick: swap }, "换一样"),
    h("button", { class: "link danger-text", type: "button", onclick: () => { closeSheet(); put(null, `去掉了${k}`); } }, "这顿不要"));
}
// 说的就是今天练什么、吃什么，或刚改了今天的（§516）：下面列出今天的，点了能改。隔天再看不列
const isToday = (at) => !!at && new Date(at).toDateString() === new Date().toDateString();
function todayView(msg) {
  if (!msg.done || !msg.today?.length || !isToday(msg.at)) return null;
  if (!msg.day && !msg.dayBusy) { msg.dayBusy = true; loadToday(msg); }
  const d = msg.day;
  if (!d) return null;
  const s = d.train?.session, eat = d.eat, set = eat?.today_set, slots = eat?.sets?.[set] || {};
  const move = (it) => {
    if (chat.busy) return;
    itemSheet({ day: s.day, isToday: true, onlyToday: true, lib: cache.exercises, items: s.items, name: "今天",
      onDone: (r) => { flash(`今天改好了：${[...r.lines, ...r.warnings.map((w) => `提醒：${w.split("：")[0]}`)].join("；")}`, 4000); loadToday(msg); } }, it, { v: "today" });
  };
  const put = async (k, ref, said) => {
    try { msg.day = { ...d, eat: await api("/iron/api/diet/plan", { method: "PUT", body: JSON.stringify({ set, slot: k, ref }) }) }; flash(said); refresh(msg); }
    catch (err) { flash(err.message); }
  };
  return h("div", { class: "cd-now" },
    s ? h("div", { class: "preview cd" }, h("div", { class: "cd-hd" }, h("div", { class: "cd-ht" }, h("small", {}, "今天的训练"), h("b", {}, s.name))),
      moveRows(s, move), goLink("#plan", "去计划页看")) : null,
    eat && eat.slots.some((k) => slots[k]) ? h("div", { class: "preview cd" },
      h("div", { class: "cd-hd" }, h("div", { class: "cd-ht" }, h("small", {}, `${set === "weekend" ? "周末" : "工作日"}每天吃的`), h("b", {}, `约 ${eat.totals[set].kcal} 千卡`))),
      slotRows(slots, eat.slots, (k, x) => slotSheet(k, x, (ref, said) => put(k, ref, said))), goLink("#home/eat-plan", "去饮食计划看")) : null);
}
async function loadToday(msg) {
  const get = (want, url) => (msg.today.includes(want) ? api(url).catch(() => null) : null);
  const [train, eat] = await Promise.all([get("train", "/iron/api/plan/today"), get("eat", "/iron/api/diet/plan"), exercises().catch(() => null)]);
  msg.day = { train, eat }; refresh(msg);
}

// 预览卡片（计划、训练记录、临时调整……）：确认才写入，写入后能撤销；状态从服务端取（刷新后也对）
// §341（12-02 定稿"题材图形"）：计划卡画一周七格、改的那天亮起，下面配换掉和换上的动作图；调热量画成刻度尺
const CARD_STATE = { pending: "", confirmed: "已保存", cancelled: "已取消", undone: "已撤销" };
let cdLib = null;
const CD_DAYS = WEEK.map((w) => `周${w}`);
function cdThumb(name, cls) {  // 动作图（线稿白底）；没图的画同样大小的首字块
  const url = exImg(cache.exercises, name);
  return url ? h("img", { class: cls, src: url, alt: name, loading: "lazy" }) : h("span", { class: `${cls} cd-fb`, "aria-label": name }, String(name).slice(0, 1));
}
function cdItem(s) {  // "高脚杯深蹲 4×8–10（备注）" → 名字、组次
  const m = String(s).match(/^(.*?)\s+(\d[^（]*?)\s*(?:（.+）)?$/);
  return m ? { name: m[1], sets: m[2] } : { name: String(s), sets: "" };
}
function cdChanged(d) {  // 改了哪几天、每天写"换 1""加 1"
  const byDay = new Map(), tag = new Map();
  for (const r of d.rows || []) { if (!byDay.has(r.what)) byDay.set(r.what, []); byDay.get(r.what).push(r); }
  for (const [day, rs] of byDay) {
    const o = rs.filter((r) => r.after === "去掉").length, i = rs.filter((r) => !r.before).length, m = rs.length - o - i, sw = Math.min(o, i);
    tag.set(day, [sw && `换 ${sw}`, i - sw && `加 ${i - sw}`, o - sw && `减 ${o - sw}`, m && `改 ${m}`].filter(Boolean).join(" "));
  }
  if (!(d.rows || []).length && d.replaces) for (const s of d.sessions || []) if (s.changed) tag.set(s.day, "改");
  return { byDay, tag };
}
function cdWeek(d, mode = "") {  // mode：""=待确认（大格），ok / off=处理过（一条细带）
  const { tag } = cdChanged(d), ses = new Map((d.sessions || []).map((s) => [s.day, s])), removed = new Set(d.removed || []);
  const mini = !!mode;
  return h("div", { class: `cd-week${mini ? ` mini ${mode}` : ""}` }, CD_DAYS.map((day, i) => {
    const s = ses.get(day), hot = tag.has(day);
    const blk = s ? h("div", { class: `cd-blk${hot ? " hot" : ""}` }, mini ? (hot && mode === "ok" ? icon("check", "xs") : null)
      : h("b", {}, s.name))  // 一格太窄，只写训练名；分钟在下面每天那块里
      : h("div", { class: `cd-blk ${removed.has(day) ? "gone" : "rest"}` }, mini ? null : removed.has(day) ? "去掉" : "休");
    return h("div", { class: "cd-wd" }, h("i", {}, WEEK[i]), blk, !mini && tag.size ? h("em", { class: "cd-tag" }, tag.get(day) || "") : null);
  }));
}
function cdSwaps(d) {  // 改了的每一天：去掉的（灰、划线）→ 换上的；加上的单独一张
  const { byDay } = cdChanged(d);
  const pic = (text, kind) => {
    const it = cdItem(text);
    return h("div", { class: `cd-pic cd-${kind}` }, h("div", { class: "cd-frame" }, cdThumb(it.name, "cd-img"),
      h("em", {}, { out: "去掉", in: "换上", add: "加上" }[kind])), h("b", {}, it.name), h("span", {}, it.sets));
  };
  const to = () => h("div", { class: "cd-to" }, icon("chevron", "xs"));
  const ses = new Map((d.sessions || []).map((s) => [s.day, s]));
  return h("div", { class: "cd-sw" }, [...byDay].map(([day, rs]) => {
    const outs = rs.filter((r) => r.after === "去掉"), ins = rs.filter((r) => !r.before), mods = rs.filter((r) => r.before && r.after !== "去掉");
    const lines = [];
    for (let k = 0; k < Math.max(outs.length, ins.length); k++) {
      lines.push(h("div", { class: "cd-row" }, outs[k] ? pic(outs[k].before, "out") : null, outs[k] && ins[k] ? to() : null,
        ins[k] ? pic(ins[k].after, outs[k] ? "in" : "add") : null));
    }
    // 整天换了、改了时长这类不是动作的行：照旧写成一行字
    for (const r of mods) lines.push(cdItem(r.before).sets ? h("div", { class: "cd-row" }, pic(r.before, "out"), to(), pic(r.after, "in"))
      : h("p", { class: "cd-say" }, `${r.before} → ${r.after}`));
    return h("div", { class: "cd-grp" }, h("h4", {}, h("i", { class: "cd-dot" }), day, ses.get(day) ? h("span", {}, ses.get(day).name) : null), lines);
  }));
}
function cdImpact(d) {  // "每周组数：臀 16 → 19、腘绳肌 9 → 12" → 一行小条；别的影响照旧一行字
  return (d.impact || []).map((x) => {
    const cut = x.indexOf("："), head = cut > 0 ? x.slice(0, cut) : "", body = cut > 0 ? x.slice(cut + 1) : x;
    const ms = [...body.matchAll(/([^\s、，,]+)\s*(\d+(?:\.\d+)?)\s*→\s*(\d+(?:\.\d+)?)/g)];
    if (!ms.length) return h("p", { class: "muted" }, x);
    const max = Math.max(...ms.flatMap((m) => [+m[2], +m[3]]));
    return h("div", { class: "cd-imp" }, head ? h("small", {}, head) : null, ms.map((m) => {
      const a = +m[2], b = +m[3], lo = Math.min(a, b), hi = Math.max(a, b);
      return h("span", { class: "cd-ib" }, m[1], h("span", { class: "cd-trk" }, h("i", { class: "was", style: `width:${lo / max * 100}%` }),
        h("i", { class: b >= a ? "up" : "was", style: `left:${lo / max * 100}%;width:${(hi - lo) / max * 100}%` })), `${a} → `, h("b", {}, String(b)));
    }));
  });
}
function cdDays(d, tap = null) {  // 整份新计划：每天一块，练的那天配第一个动作的图；tap：待确认时点动作改（§354）
  const ses = new Map((d.sessions || []).map((s) => [s.day, s])), removed = new Set(d.removed || []);
  return h("div", { class: "cd-days" }, CD_DAYS.map((day) => {
    const s = ses.get(day);
    if (!s) return h("div", { class: `cd-off${removed.has(day) ? " gone" : ""}` }, h("b", {}, day), removed.has(day) ? "去掉" : "休息");
    const its = (s.items || []).map(cdItem);
    return h("div", { class: `cd-dt${s.changed && d.replaces ? " changed" : ""}` }, h("h4", {}, day, h("i", {}, s.name), h("em", {}, `约 ${s.minutes} 分钟`)),
      its.length ? cdThumb(its[0].name, "cd-hero") : h("span"),
      h("div", { class: "cd-lis" }, its.map((x) => tap
        ? h("button", { class: "cd-li tap", type: "button", "aria-label": `改${x.name}`, onclick: () => tap(day, x.name) }, h("b", {}, x.name), h("span", {}, x.sets, icon("chevron", "xs")))
        : h("div", { class: "cd-li" }, h("b", {}, x.name), h("span", {}, x.sets)))));
  }));
}
function cdRuler(before, after, mode = "") {  // 刻度尺：mode ""=待确认，ok=已调，lock=之后又调过撤不了，off=作废、取消、撤销
  const W = 300, P = 22, H = mode ? 100 : 118;  // 和卡片里实际的宽差不多，字不被缩小
  const lo = Math.floor((Math.min(after, before) - 100) / 100) * 100, hi = Math.ceil((Math.max(after, before) + 100) / 100) * 100;
  const X = (v) => +(P + (v - lo) / (hi - lo) * (W - 2 * P)).toFixed(1);
  const sy = mode ? 44 : 60, sh = mode ? 22 : 30, ty = mode ? 16 : 22;
  const xb = X(before), xa = X(after), a = Math.min(xa, xb), b = Math.max(xa, xb);
  let s = `<svg class="cd-r ${mode}" viewBox="0 0 ${W} ${H}" role="img" aria-label="每日热量目标 ${before} → ${after} 千卡">`;
  s += `<rect class="strip" x="${P - 12}" y="${sy}" width="${W - 2 * P + 24}" height="${sh}" rx="9"/><rect class="band" x="${a}" y="${sy}" width="${b - a}" height="${sh}"/>`;
  for (let v = lo; v <= hi; v += 25) {
    const big = v % 100 === 0;
    s += `<line class="tk" x1="${X(v)}" x2="${X(v)}" y1="${sy + sh}" y2="${sy + sh - (big ? 10 : v % 50 === 0 ? 6 : 3)}"/>`;
    if (big) s += `<text class="tl" x="${X(v)}" y="${sy + sh + 16}">${v}</text>`;
  }
  const on = mode === "ok" || mode === "lock";
  s += `<line class="mb" x1="${xb}" x2="${xb}" y1="${ty + 6}" y2="${sy + sh}"/><line class="ma" x1="${xa}" x2="${xa}" y1="${ty + 6}" y2="${sy + sh}"/>`;
  s += `<circle class="pb" cx="${xb}" cy="${sy}" r="4.5"/><circle class="pa" cx="${xa}" cy="${sy}" r="${on ? 8 : 6}"/>`;
  if (on) s += `<path class="ck" d="M${xa - 3.5} ${sy}l2.5 2.5 4.5-4.5"/>`;
  const L = { "": ["现在", "确认后"], ok: ["原来", "现在"], lock: ["原来", "这次调到"], off: ["", ""] }[mode];
  s += `<text class="lb" x="${xb}" y="${ty}">${L[0] ? L[0] + " " : ""}${before}</text><text class="la" x="${xa}" y="${ty}">${L[1] ? L[1] + " " : ""}${after}</text>`;
  const dir = xa < xb ? 1 : -1, y = sy - (mode ? 14 : 18);
  if (!mode) {
    s += `<path class="ar" d="M${xb - dir * 8} ${y}H${xa + dir * 11}M${xa + dir * 17} ${y - 5}L${xa + dir * 11} ${y}L${xa + dir * 17} ${y + 5}"/>`;
    s += `<text class="dl" x="${(xa + xb) / 2}" y="${y - 7}">${after - before > 0 ? "+" : "−"}${Math.abs(after - before)}</text>`;
  }
  if (mode === "lock") {  // 想撤回原来的值：回程箭头半路被拦住
    const mid = (xa + xb) / 2;
    s += `<path class="ar back" d="M${xa + dir * 10} ${y}H${xb - dir * 7}M${xb - dir * 12} ${y - 4}L${xb - dir * 7} ${y}L${xb - dir * 12} ${y + 4}"/>`;
    s += `<circle class="stop" cx="${mid}" cy="${y}" r="8"/><path class="stopx" d="M${mid - 3} ${y - 3}l6 6M${mid + 3} ${y - 3}l-6 6"/>`;
  }
  return svgBox("cd-rw", s + "</svg>");
}
// 改器材点了「加上」后（§344）：计划里缺器械的动作，带一个"让 IronM 按现在的器械调"；刷新页面后不再显示
function gearAfter(card, done) {
  const a = done && card.after;
  if (!a || (!a.lacking.length && !a.added)) return [];
  const said = a.lacking.length ? `我刚改了器材，计划里${a.lacking.join("、")}要用我没有的器械，帮我按现在的器械调一下计划` : "我刚加了新器材，帮我把它用进计划";
  const go = () => (location.hash === "#chat" && !chat.busy ? ask(said, "plan") : askCoach(said, "plan"));  // 就在对话页：直接发
  return [h("p", { class: "caption" }, a.lacking.length ? `计划里${a.lacking.join("、")}要用你现在没有的器械。` : "要把新器材用进计划吗？"),
    h("button", { class: "btn small", type: "button", onclick: go }, icon("coach", "sm"), "让 IronM 按现在的器械调")];
}
function cardView(msg, card) {
  const d = card.data;
  if (!d) return null;
  if (!card.state && !card.busy) { card.busy = true; loadCard(msg, card); }
  if (!cache.exercises && !cdLib) cdLib = exercises().then(() => refresh(msg)).catch(() => null);  // 动作图要动作库，只读一次
  const state = card.state || "pending";
  const expired = state === "pending" && Date.parse(d.expires) < Date.now();
  const plan = card.kind === "plan", temp = card.kind === "temp";  // temp：临时调整（§163），到期回到原计划
  const diet = card.kind === "diet";  // 换饮食方案（§190）：确认时按当时的热量目标算份数
  const kcal = card.kind === "kcal";  // 调热量（§333 需求 7）：确认才改每日热量目标
  const gear = card.kind === "gear";  // 改器材（§344）：点「加上」才改，改完问要不要按现在的器械调计划
  const act = (action) => cardAction(msg, card, action);
  const open = state === "pending" && !expired;
  const ruler = kcal && d.before != null && d.after != null;
  const voided = kcal && /作废/.test(card.error || "");  // 出卡后目标又调过：服务端已作废
  const locked = kcal && state === "confirmed" && /不能撤销/.test(card.error || "");  // 之后又调过，撤不了
  const handled = !open || voided;  // 处理过的卡收成一行状态
  const tile = (cls, name) => h("span", { class: `cd-tile ${cls}` }, icon(name, "sm"));
  const head = handled
    ? h("div", { class: "cd-hd" }, tile(state === "confirmed" && !voided ? "good" : "", state === "confirmed" && !voided ? (locked ? "lock" : "check") : expired ? "timer" : state === "undone" ? "history" : "x"),
      h("div", { class: "cd-ht" }, h("b", {}, voided ? d.title : state === "confirmed" ? (plan ? "计划已保存" : temp ? "已生效，到期回到原计划" : diet ? "饮食计划已换" : kcal ? "热量目标已调" : gear ? "器材已改" : "已记下") : d.title),
        h("small", { class: voided ? "strike" : "" }, d.headline || "")),
      state === "confirmed" && !voided ? h("button", { class: `btn quiet small${locked ? " dead" : ""}`, type: "button", disabled: card.busy || locked, onclick: () => act("undo") }, "撤销")
        : h("span", { class: "chip" }, voided ? "已作废" : expired ? (temp ? "已作废：过了开始日期还没确认" : "已过期，让教练重新生成") : temp && state === "undone" ? "已撤销，回到原计划" : CARD_STATE[state] || state))
    : h("div", { class: "cd-hd" }, tile("acc", plan ? "dumbbell" : temp ? "timer" : diet || kcal ? (kcal ? "flame" : "food") : "check"),
      h("div", { class: "cd-ht" }, h("small", {}, d.title), h("b", {}, d.headline || "")));
  const mode = state === "confirmed" && !voided ? (locked ? "lock" : "ok") : "off";
  const body = plan
    ? (handled ? [cdWeek(d, mode)]
      : [d.changes ? h("p", { class: "cd-say" }, d.changes) : null, cdWeek(d), d.rows ? cdSwaps(d) : cdDays(d, (day, name) => cardItemSheet(msg, card, day, name)),
        d.rows ? cardMoves(msg, card, [...cdChanged(d).byDay.keys()]) : null,
        ...(d.skipped || []).map((x) => h("p", { class: "msg-note" }, `没改：${x}`)), d.hint ? h("p", { class: "muted" }, d.hint) : null,
        ...cdImpact(d)])
    : ruler
    ? (handled ? [cdRuler(d.before, d.after, mode)]
      : [cdRuler(d.before, d.after), ...(d.items || []).map((it) => /^原因/.test(it) ? h("p", { class: "cd-why" }, icon("info", "xs"), it) : h("p", { class: "cd-cap" }, it))])
    : diet
    ? [open && card.diet ? dietCardRows(msg, card) : (d.items || []).length ? h("ul", {}, d.items.map((it) => h("li", {}, it))) : null,
      open ? h("p", { class: "caption" }, d.note || "确认后换掉工作日、周末四顿，份数按确认时的热量目标算；同时改了目标的，先确认改目标。") : null]
    : gear
    ? (handled ? gearAfter(card, state === "confirmed" && !voided) : [(d.items || []).length ? h("ul", {}, d.items.map((it) => h("li", {}, it))) : null])
    : temp
    ? [(d.items || []).length ? h("ul", { class: "temp-lines" }, d.items.map((it) => h("li", {}, it))) : null,
      open ? cardMoves(msg, card) : null,
      open ? h("p", { class: "caption" }, `${TEMP_RULE}没确认的过了开始日期就作废。`)
        : state === "confirmed" ? h("p", { class: "caption" }, "到了结束日期自动回到原计划，也可以提前撤销。") : null]
    : handled ? []
    : [(d.items || []).length ? h("ul", {}, d.items.map((it) => h("li", {}, it))) : null,
      d.rpe ? h("p", { class: "muted" }, `感受 ${d.rpe} 分`) : null, d.note ? h("p", { class: "muted" }, d.note) : null];
  const buttons = open && !voided ? h("div", { class: "pv-actions" },
    h("button", { class: "btn small", type: "button", disabled: card.busy, onclick: () => act("confirm") }, plan ? "确认，保存计划" : temp ? "确认，这几天这样练" : diet ? "确认，换饮食计划" : kcal ? "确认，调热量" : gear ? "加上" : "确认，记下"),
    h("button", { class: "btn quiet small", type: "button", disabled: card.busy, onclick: () => act("cancel") }, gear ? "不用" : "取消")) : null;
  // 确认后去哪看（§516）：那一页每次打开都重新读，看到的就是刚确认的
  const see = state === "confirmed" && !voided ? { plan: ["#plan", "去计划页看"], temp: ["#plan", "去计划页看"], diet: ["#home/eat-plan", "去饮食计划看"],
    log: ["#record/timeline", "去训练记录看"] }[card.kind] : null;
  return h("div", { class: `preview cd ${state}${handled ? " done" : ""}` }, head, ...body, buttons, see ? goLink(...see) : null,
    card.error ? h("p", { class: "cd-warn" }, icon("alert", "xs"), h("span", {}, card.error,
      card.stale ? h("button", { class: "link", type: "button", onclick: () => cardAction(msg, card, "confirm", true) }, " 仍然覆盖") : null)) : null);
}
// 对话里直接记下的一餐、读数（§333 需求 8）：回执带"撤销"，24 小时内点了删掉这一条。
// §341：同一条回答里的几条合成一张，上面一条今天的时间线标出记下的时刻（撤销期 24 小时，倒推记下的时刻）
const cdAt = (d) => new Date(Date.parse(d.until) - 864e5);
const cdHm = (t) => `${String(t.getHours()).padStart(2, "0")}:${String(t.getMinutes()).padStart(2, "0")}`;
function cdReceipt(title) {  // "午餐：米饭、番茄炒蛋，约 520 千卡"、"体重 72.5 公斤"
  let m = String(title).match(/^(.+?)：(.+?)，约\s*([\d.]+)\s*千卡$/);
  if (m) return { label: m[1], sub: m[2], pre: "约 ", num: m[3], unit: " 千卡" };
  m = String(title).match(/^(\S+?)\s+([\d.]+)\s*(\S+)$/);
  return m ? { label: m[1], num: m[2], unit: ` ${m[3]}` } : { label: "", value: String(title) };
}
function receiptsView(msg) {
  const list = (msg.receipts || []).filter((r) => r.data);
  if (!list.length) return null;
  const now = new Date(), pct = (t) => (t.getHours() * 60 + t.getMinutes()) / 1440 * 100;
  const today = (t) => t.toDateString() === now.toDateString();
  const meal = (r) => String(r.id).startsWith("receipt-meal-");
  const undo = async (r) => {
    r.busy = true; refresh(msg);
    try { await api(r.data.undo, { method: "DELETE" }); r.state = "undone"; cache.metrics = null; }
    catch (err) { r.state = /不存在/.test(err.message) ? "gone" : ""; r.error = r.state ? "" : err.message; }
    r.busy = false; refresh(msg);
  };
  const groups = new Map();  // 同一刻的几条挂在同一个点上
  for (const r of list) { const t = cdAt(r.data); if (today(t)) { const k = cdHm(t); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); } }
  const ribbon = groups.size ? h("div", { class: "cd-rib", "aria-hidden": "true" }, h("small", { class: "cd-today" }, "今天"), h("i", { class: "ln" }),
    h("i", { class: "past", style: `width:${pct(now)}%` }), [0, 6, 12, 18, 24].map((t) => h("em", { class: "t", style: `left:${t / 24 * 100}%` }, String(t))),
    [...groups].map(([k, rs]) => h("div", { class: "cd-pin", style: `left:${pct(cdAt(rs[0].data))}%` }, h("b", {}, k),
      h("div", { class: "ics" }, rs.map((r) => h("span", { class: `cd-pi${meal(r) ? "" : " reading"} ${r.state || ""}` }, icon(meal(r) ? "food" : "wave", "xs")))),
      h("i", { class: "stem" }), h("i", { class: `cd-pt ${rs.every((r) => r.state) ? "off" : ""}` })))) : null;
  for (const r of list) if (meal(r) && !r.checked) { r.checked = true; checkMeal(msg, r); }
  const live = list.filter((r) => meal(r) && !r.state);
  return h("div", { class: "preview cd cd-rc" }, ribbon, list.map((r) => {
    const p = cdReceipt(r.data.title), open = Date.parse(r.data.until) > Date.now();
    const right = r.state === "undone" ? h("span", { class: "chip" }, "已撤销") : r.state === "gone" ? h("span", { class: "chip" }, "这条已经删掉了")
      : open ? h("div", { class: "cd-rt" }, h("button", { class: "btn quiet small", type: "button", disabled: r.busy, onclick: () => undo(r) }, "撤销"),
        h("small", {}, `${today(new Date(r.data.until)) ? "" : "明天 "}${cdHm(new Date(r.data.until))} 前`)) : null;
    return h("div", { class: `cd-rr ${r.state || ""}` }, h("span", { class: `cd-tile ${meal(r) ? "acc" : "vio"}` }, icon(meal(r) ? "food" : "wave", "sm")),
      h("div", { class: "tx" }, h("small", {}, p.label ? `已记下 · ${p.label}` : "已记下"),
        h("p", { class: "v" }, p.num ? [p.pre || "", h("b", {}, p.num), p.unit] : p.value), p.sub ? h("p", { class: "sub" }, p.sub) : null,
        r.error ? h("p", { class: "msg-note" }, r.error) : null,
        r.meal && !r.state ? h("button", { class: "link", type: "button", onclick: () => editReceipt(msg, r) }, "改份量") : null),
      right);
  }), live.length ? goLink("#home/eat", "去饮食页看") : null);
}
// 记下的一餐现在是什么样（§516）：在饮食页改过的写现在的数，删掉的说一声
async function checkMeal(msg, r) {
  const id = String(r.id).slice("receipt-meal-".length), t = cdAt(r.data);
  const day = `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(t.getDate()).padStart(2, "0")}`;
  try {
    const got = await api(`/iron/api/meals?day=${day}`), x = got.meals.find((m) => m.id === id);
    if (x) setReceipt(r, x); else if (got.deleted.some((m) => m.id === id)) r.state ||= "gone";
  } catch { return; }  // 读不到：照记下时的写
  refresh(msg);
}
function setReceipt(r, x) {
  r.meal = x.foods?.length ? x : null;
  r.data = { ...r.data, title: `${x.kind}：${x.name}，约 ${Math.round(x.macros.kcal)} 千卡` };
}
function editReceipt(msg, r) {
  openSheet(`改${r.meal.kind}`, editFoods(r.meal, () => { cache.metrics = null; checkMeal(msg, r); }));
}
// 只列变化的计划卡、临时调整卡（§516）：改到的那几天每个动作一行，点开和计划页同一个面板。days 不给就列全部
function cardMoves(msg, card, days = null) {
  const list = (card.plan?.sessions || []).filter((s) => !days || days.includes(CD_DAYS[s.day - 1]));
  return list.length ? h("details", { class: "cd-more", open: !!card.open, ontoggle: (e) => { card.open = e.currentTarget.open; } },
    h("summary", {}, "逐个动作改", icon("chevron", "xs")), h("div", { class: "cd-days" }, list.map((s) => h("div", { class: "cd-dt cd-dt1" },
      h("h4", {}, CD_DAYS[s.day - 1], h("i", {}, s.name)), moveRows(s, (x) => cardItemSheet(msg, card, CD_DAYS[s.day - 1], x.exercise)))))) : null;
}
// 换饮食计划的预览（§516）：工作日、周末每顿一行，点了换、改份数、去掉，合计跟着变
function dietCardRows(msg, card) {
  const p = card.diet;
  const put = async (set, k, ref, said) => {
    card.error = "";
    try {
      const r = await api(`/iron/api/drafts/${encodeURIComponent(card.draft)}/diet`, { method: "POST", body: JSON.stringify({ set, slot: k, ref }) });
      card.diet = r.diet; card.data = { ...card.data, ...r.card };
      flash([said, ...r.warnings.map((w) => `提醒：${w}`)].join("；"), r.warnings.length ? 5000 : 2400);
    } catch (err) { flash(err.message, 5000); }
    refresh(msg);
  };
  return h("div", { class: "cd-days" }, [["weekday", "工作日"], ["weekend", "周末"]].map(([set, name]) => h("div", { class: "cd-dt cd-dt1" },
    h("h4", {}, name, h("em", {}, `约 ${p.totals[set].kcal} 千卡${p.target ? ` / 目标 ${p.target.kcal}` : ""}，蛋白 ${p.totals[set].protein_g} 克`)),
    slotRows(p.sets[set] || {}, p.slots, (k, x) => { if (!chat.busy) slotSheet(k, x, (ref, said) => put(set, k, ref, said)); }))));
}
// 计划卡片上点动作（§354）：和计划页同一个面板，改的是这张预览；改完卡片当场换成新的
function cardItemSheet(msg, card, dayLabel, name) {
  const day = CD_DAYS.indexOf(dayLabel) + 1, s = (card.plan?.sessions || []).find((x) => x.day === day);
  const it = s?.items.find((x) => x.exercise === name);
  if (!it || chat.busy) return;  // 预览还没读到，或正在回答
  const ctx = { draft: card.draft, day, isToday: false, lib: cache.exercises, items: s.items, name: dayLabel, onDone: (r) => {
    const keep = new Set((card.plan?.sessions || []).map((x) => x.day));  // 临时调整只列日期里有的那几天
    card.plan = card.kind === "temp" ? { ...r.plan, sessions: r.plan.sessions.filter((x) => keep.has(x.day)) } : r.plan;
    if (r.card) card.data = { ...card.data, ...r.card };
    flash(`改好了：${[...r.lines, ...r.warnings.map((w) => `提醒：${w.split("：")[0]}`)].join("；")}`, 4000);
    refresh(msg);
  } };
  itemSheet(ctx, it, { v: "always" });
}
async function loadCard(msg, card) {
  try {
    const r = await api(`/iron/api/drafts/${encodeURIComponent(card.draft)}`);
    card.state = r.draft.state; card.plan = r.draft.plan || r.plan || null; card.diet = r.diet || null;
    if (r.card) card.data = { ...card.data, ...r.card };  // 卡片上改过（§354）：显示改过的
  } catch { card.state = "pending"; }
  card.busy = false; refresh(msg);
}
async function cardAction(msg, card, action, force = false) {
  card.busy = true; card.error = ""; card.stale = false; refresh(msg);
  try {
    const r = await api(draftUrl(card.draft, action, force), { method: "POST", body: "{}" });
    card.state = r.draft.state;
    if (r.lacking) card.after = { lacking: r.lacking, added: r.added };  // 改器材点了加上（§344）：接着问要不要调计划
    cache.metrics = null;
  } catch (err) { card.error = err.message; card.stale = !!err.stale; }
  card.busy = false; refresh(msg);
}

async function ask(question, intent = null) {
  const q = String(question || "").trim();
  if (!q || chat.busy) return;
  const msg = coachMsg();
  const attached = chat.files.filter((f) => f.data).map((f) => f.data);
  chat.files = []; drawFiles();
  msg.at = new Date().toISOString();
  chat.messages.push({ role: "user", text: q, files: attached.map((f) => f.file_name), at: msg.at }, msg);
  chat.busy = true;
  drawThread();
  try {
    if (!chat.session) chat.session = (await apiData("/api/session", { method: "POST", body: "{}" })).session_id;
    if (intent) await api("/iron/api/chat/intent", { method: "POST", body: JSON.stringify({ kind: intent }) }).catch(() => {});  // 记不上也照常问
    await stream(q, msg, attached);
    if (!msg.text && !msg.error) msg.error = "这次没有收到回答，请稍后再试。";
  } catch (err) {
    if (err.name === "AbortError") msg.notices.push("已停止。");
    else msg.error = err.message || "这次没能回答，请稍后再试。";
  } finally {
    msg.done = true; chat.busy = false; chat.ctrl = null;
    refresh(msg); syncComposer();
  }
}

async function stream(question, msg, attached = []) {
  chat.ctrl = new AbortController();
  syncComposer();
  const res = await fetch("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json", Authorization: `Bearer ${store.get()}` },
    body: JSON.stringify({
      question, session_id: chat.session, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "",
      file_list: attached.map((f) => ({ file_key: f.file_key, file_name: f.file_name, file_type: f.file_type, file_url: f.file_url, file_size: f.file_size })),
    }),
    signal: chat.ctrl.signal,
  });
  if (res.status === 401 || res.status === 403) { signOut(); throw new Error("登录已失效，请重新登录"); }
  if (!res.ok || !res.body) throw new Error(`请求失败（${res.status}）`);
  if (!(res.headers.get("content-type") || "").includes("event-stream")) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.msg || "这次没能回答，请稍后再试。");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!line.startsWith("data:")) continue;
      let block;
      try { block = JSON.parse(line.slice(5)); } catch { continue; }
      if (block.type === "heartbeat") continue;
      applyBlock(msg, block);
      refresh(msg);
    }
  }
}

async function rate(msg, value) {
  if (msg.rating === value) return;
  try {
    await apiData("/api/rating", { method: "POST", body: JSON.stringify({ rating: value, responseId: msg.id }) });
    msg.rating = value; refresh(msg);
    if (msg.turn) api(`/iron/api/turns/${encodeURIComponent(msg.turn)}/rating`, { method: "POST", body: JSON.stringify({ rating: value }) }).catch(() => {});
  } catch { msg.notices.push("评价没有保存成功，请稍后再试。"); refresh(msg); }
}

async function loadLatest() {
  chat.loaded = true;
  try {
    const list = (await apiData("/api/history")).summaries || [];
    if (list.length) await loadSession(list[0].session_id);
  } catch { /* 读不到以前的对话就从空白开始 */ }
}

// 打开某一段以前的对话（spec [2026-10-23] §36）：读出消息，接着在这个会话里问
async function loadSession(sessionId) {
  const rows = (await apiData(`/api/history?session_id=${encodeURIComponent(sessionId)}`)).history || [];
  chat.session = sessionId;
  chat.messages = rows.slice(-30).map((row) => {
      if (row.role === "user") return { role: "user", text: String(row.content || ""), at: row.timestamp || "" };
      const msg = coachMsg();
      msg.at = row.timestamp || "";
      msg.id = row.id || ""; msg.done = true;
      if (Array.isArray(row.content_dict)) row.content_dict.forEach((b) => applyBlock(msg, b));
      if (!msg.text) msg.text = String(row.content || "");
      msg.done = true;
      return msg;
    });
}

// 以前的对话：标题和日期，点开回到那段对话
async function historySheet() {
  const box = h("div", { class: "rows" }, ...skeleton(48, 48, 48));
  openSheet("以前的对话", box);
  let list;
  try { list = (await apiData("/api/history")).summaries || []; }
  catch (err) { box.replaceChildren(failed(err, historySheet)); return; }
  if (!list.length) { box.replaceChildren(h("p", { class: "muted" }, "还没有以前的对话。")); return; }
  box.replaceChildren(...list.slice(0, 50).map((x) => pressable(h("div", { class: `row-item${x.session_id === chat.session ? " on" : ""}` },
    h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.summary || "（没有标题）"), h("span", { class: "row-sub" }, sessionTime(x.timestamp))),
    x.session_id === chat.session ? h("span", { class: "row-end" }, "当前") : icon("chevron", "sm")), async () => {
    if (chat.busy) return;
    closeSheet();
    try { await loadSession(x.session_id); } catch (err) { chat.messages = []; chat.session = x.session_id; }
    chat.loaded = true;
    if (chat.els) drawThread(); else location.hash = "#chat";
  })));
}
function sessionTime(ts) {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "";
  const today = isoDay(new Date()), day = isoDay(d), hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return day === today ? `今天 ${hm}` : `${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
}

// ---- 登录 ---------------------------------------------------------------------------------
// 注册和登录（§155）：邮箱验证码注册、设密码；平时用密码登录，也能用验证码登录；忘记密码用验证码重设。
// 底座回的是英文和错误码，这里按错误码换成中文
const AUTH_ERRORS = {
  "/password/register": { "-2": "邮箱格式不对", "-3": "密码至少 8 位", "-5": "先填邮箱收到的验证码", "-6": "验证码不对或已过期", "-4": "这个邮箱已经注册过，直接登录" },
  "/password/login": { "-2": "填一下邮箱和密码", "-3": "邮箱或密码不对" },
  "/password/reset": { "-2": "填一下邮箱和验证码", "-3": "密码至少 8 位", "-6": "验证码不对或已过期", "-7": "邮件服务还没配好，暂时不能找回密码" },
  "/email/verify": {},
};
// 验证码没通过时服务端写了原因（不对 / 过期 / 试错太多次）：如实说，不笼统写"不对或已过期"
function codeReason(msg) {
  if (/expired/i.test(msg)) return "验证码过期了（10 分钟内有效），重新获取一个";
  if (/too many/i.test(msg)) return "这个验证码试错太多次已经作废，重新获取一个";
  if (/code/i.test(msg)) return "验证码不对：用最新一封邮件里的 6 位数字（重新获取后，旧的就不能用了）";
  return "";
}
async function authCall(path, body) {
  let r;
  try { r = await api(path, { method: "POST", body: JSON.stringify(body) }); } catch (err) { throw new Error(err.message); }
  if (r?.code !== undefined && r.code !== 0) {
    const msg = String(r.msg || "");
    throw new Error((r.code === -6 || path === "/email/verify" ? codeReason(msg) : "") || AUTH_ERRORS[path]?.[String(r.code)] || (/SMTP|mail/i.test(msg) ? "邮件服务还没配好，暂时发不了验证码" : path === "/email/verify" ? "验证码不对或已过期" : "没有成功，稍后再试"));
  }
  return r;
}
function loginView(view) {
  let mode = "login", mail = null;  // login 密码登录 / code 验证码登录 / register 注册 / reset 忘记密码
  const msg = h("div", { class: "error lg-msg", role: "status" });
  const email = h("input", { name: "email", type: "email", placeholder: "邮箱", autocomplete: "email" });
  const password = h("input", { name: "password", type: "password", placeholder: "密码", autocomplete: "current-password" });
  const again = h("input", { name: "again", type: "password", placeholder: "再输一遍密码", autocomplete: "new-password" });
  const code = h("input", { name: "code", inputmode: "numeric", placeholder: "验证码", autocomplete: "one-time-code", maxlength: "8" });
  const sendCode = h("button", { type: "button", class: "lg-send" }, "获取验证码");
  let wait = 0;
  sendCode.addEventListener("click", async () => {
    msg.className = "error lg-msg"; msg.textContent = "";
    if (!email.value.includes("@")) { msg.textContent = "先填邮箱"; return; }
    sendCode.disabled = true; sendCode.textContent = "发送中…";  // 发信要十几秒：先变灰、说一声，免得连点（每点一次发一封，新码让旧码作废）
    msg.className = "muted lg-msg"; msg.textContent = "正在发送验证码，一般十几秒内到。";
    try {
      const r = await api("/email/login", { method: "POST", body: JSON.stringify({ email: email.value.trim() }) });
      if (r?.code !== undefined && r.code !== 0) throw new Error(/SMTP|mail/i.test(String(r.msg)) ? "邮件服务还没配好，暂时发不了验证码" : "验证码没发出去，稍后再试");
      msg.className = "lg-msg lg-ok"; msg.replaceChildren(icon("check", "sm"), h("span", {}, "验证码已发到邮箱，10 分钟内有效；收到几封时以最新一封为准。"));
      wait = 60;
      const tick = () => { sendCode.textContent = wait > 0 ? `${wait} 秒后重发` : "获取验证码"; sendCode.disabled = wait > 0; if (wait-- > 0) setTimeout(tick, 1000); };
      tick();
    } catch (err) { msg.className = "error lg-msg"; msg.textContent = err.message; sendCode.disabled = false; sendCode.textContent = "获取验证码"; }
  });
  const submit = h("button", { class: "btn block lg-go", type: "submit" }, "登录");
  const tabs = h("div", { class: "lg-seg", role: "tablist" });
  const form = h("form", { class: "lg-form" });
  const foot = h("div", { class: "lg-foot" });
  // 输入框外面套一层：左边线条图标，整块圆角浅底（§280 需求 2）
  const box = (ic, input) => h("label", { class: "lg-in" }, icon(ic, "sm"), input);
  const emailBox = box("mail", email), pwBox = box("lock", password), againBox = box("lockKey", again);
  const codeRow = h("div", { class: "lg-row" }, box("shieldCheck", code), sendCode);
  const to = (k) => () => { mode = k; draw(); };
  const draw = () => {
    msg.className = "error lg-msg"; msg.textContent = "";
    // 没配发信（§174）：注册只要邮箱和密码、不要验证码；验证码登录和找回密码先不给
    if (mail === false && (mode === "code" || mode === "reset")) mode = "login";
    const tab = (k, label) => h("button", { type: "button", role: "tab", class: (mode === k || (k === "login" && mode === "code")) ? "on" : "", "aria-selected": String(mode === k), onclick: to(k) }, label);
    // 找回密码不是标签页：换成带返回的标题行
    tabs.className = mode === "reset" ? "lg-head" : "lg-seg";
    tabs.setAttribute("role", mode === "reset" ? "group" : "tablist");
    tabs.replaceChildren(...(mode === "reset"
      ? [h("button", { type: "button", class: "lg-back", "aria-label": "返回登录", onclick: to("login") }, icon("back", "sm")), h("b", {}, "找回密码")]
      : [tab("login", "登录"), tab("register", "注册")]));
    const withCode = mode === "code" || mode === "reset" || (mode === "register" && mail !== false);
    password.placeholder = mode === "reset" ? "新密码（至少 8 位）" : mode === "register" ? "设密码（至少 8 位）" : "密码";
    password.autocomplete = mode === "login" ? "current-password" : "new-password";
    again.placeholder = mode === "reset" ? "再输一遍新密码" : "再输一遍密码";
    submit.textContent = { login: "登录", code: "登录", register: "注册", reset: "改好并登录" }[mode];
    form.replaceChildren(
      h("div", { class: "lg-fields" }, emailBox,
        mode === "login" ? pwBox : null,
        withCode ? codeRow : null,
        mode === "register" || mode === "reset" ? pwBox : null,
        mode === "register" || mode === "reset" ? againBox : null),
      mode === "register" && mail === false ? h("p", { class: "lg-note" }, "现在不发验证码，邮箱就是登录名；暂时不能找回密码，请记好密码。") : null,
      msg,
      (mode === "login" || mode === "code") && mail !== false ? h("button", { type: "button", class: "lg-forgot", onclick: to("reset") }, "忘记密码") : null,
      submit,
      mode === "login" && mail !== false ? h("button", { type: "button", class: "lg-alt", onclick: to("code") }, "用验证码登录") : null,
      mode === "code" ? h("button", { type: "button", class: "lg-alt", onclick: to("login") }, "用密码登录") : null,
      mode === "register" ? h("p", { class: "lg-legal" }, "注册即表示你同意", h("a", { href: "#terms" }, "《用户协议》"), "和", h("a", { href: "#privacy" }, "《隐私政策》")) : null,
      mode === "reset" ? h("p", { class: "lg-legal" }, "改好后旧密码就不能用了") : null);
    submit.disabled = false;
    // 底部招呼条（§280 需求 3）：IronM 头像和一句话，下面一行去注册／去登录
    const [title, line, q, link, k] = {
      login: ["欢迎回来", "登录后接着上次的计划练。", "还没有账号？", "去注册", "register"],
      code: ["欢迎回来", "登录后接着上次的计划练。", "还没有账号？", "去注册", "register"],
      register: ["第一次来", "注册后先问几个问题，再排计划。", "已有账号？", "去登录", "login"],
      reset: ["记录都还在", "改的只是密码，计划和记录不动。", "想起来了？", "去登录", "login"],
    }[mode];
    foot.replaceChildren(
      h("div", { class: "lg-hello" }, h("img", { src: "/iron/avatar-v1.png", width: "48", height: "48", alt: "", "aria-hidden": "true" }),
        h("div", {}, h("b", {}, title), line)),
      h("p", { class: "lg-fine" }, q, h("button", { type: "button", onclick: to(k) }, link)),
      h("p", { class: "lg-links" }, h("a", { href: APP_URL, target: "_blank", rel: "noopener" }, "下载安卓 App")));
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault(); msg.className = "error lg-msg"; msg.textContent = "";
    const mail_ = email.value.trim();
    if (!mail_.includes("@")) { msg.textContent = "邮箱格式不对"; return; }
    if ((mode === "register" || mode === "reset") && password.value.length < 8) { msg.textContent = "密码至少 8 位"; return; }
    if ((mode === "register" || mode === "reset") && password.value !== again.value) { msg.textContent = "两次输的密码不一样"; return; }
    submit.disabled = true;
    try {
      const r = mode === "login" ? await authCall("/password/login", { email: mail_, password: password.value })
        : mode === "code" ? await authCall("/email/verify", { email: mail_, code: code.value.trim() })
          : await authCall(mode === "register" ? "/password/register" : "/password/reset",
            { email: mail_, password: password.value, ...(mode === "register" && mail === false ? {} : { code: code.value.trim() }) });
      const token = r?.data?.access_token;
      if (!token) throw new Error("没有成功，稍后再试");
      store.set(token);
      if (mode === "register") location.hash = "#welcome";  // 新注册的先完善资料（§174 需求 4）
      render();
    } catch (err) { msg.textContent = err.message; await new Promise((ok) => setTimeout(ok, 1500)); }  // 没成功先停一下：连点会把验证码的 5 次机会用完
    submit.disabled = false;
  });
  draw();
  api("/iron/api/auth/options").then((r) => { mail = Boolean(r.mail); draw(); }).catch(() => {});
  // 上半屏露出背景画，字标压在画上（§434，和 App 一样）
  view.append(h("div", { class: "lg" },
    h("div", { class: "lg-hero" }, h("h1", { class: "lg-name" }, h("img", { src: "/iron/word-v1.png", alt: "IronM", height: "36" })),
      h("p", { class: "lg-say" }, "AI 健身助手，按你的情况排训练"),
      h("p", { class: "lg-say" }, "开源项目 · ", projectLink("GitHub"), " · 基于 ", projectLink("Mirobody", "mirobody"))),
    h("div", { class: "lg-sheet" }, tabs, form, foot)));
}

// ---- 注册后建档（§244，取代 §174 需求 4 的一整张表）：一屏问一个，选项是图标卡片；最后一屏"完成"一起存，接着挑一套方案（§545） ----
// 出生日期、身高、体重必填；其余能"先跳过"。中途关掉下次从头来（只在这一页记着）
const OB_LEVELS = [["none", "零基础"], ["lt6m", "不到 6 个月"], ["6m-2y", "6 个月到 2 年"], ["2y+", "2 年以上"]];
const OB_GOAL_ICONS = { muscle: "biceps", strength: "barbell", fat_loss: "flame", endurance: "wave", health: "heart" };
const OB_PLACES = [["gym", "健身房", "gym"], ["home", "家里", "home"], ["both", "都有", "both"]];
const OB_GEAR_ICONS = { 哑铃: "dumbbell", 壶铃: "kettlebell", 弹力带: "band", 杠铃: "barbell", 单杠: "pullup", 器械: "machine" };
const OB_PARTS = [["joint.shoulder", "肩"], ["joint.elbow", "肘"], ["joint.wrist", "腕"], ["joint.lumbar", "腰背"], ["joint.hip", "髋"], ["joint.knee", "膝"], ["joint.ankle", "踝"]];
const OB_DAYS = [2, 3, 4, 5, 6];
// 两屏安全题（§324）：题目自己写，不用 PAR-Q+ 的名称和原题
const OB_CONDITIONS = [["cardiac", "心脏病", "heart"], ["hypertension", "高血压", "bars"], ["diabetes", "糖尿病", "dna"], ["kidney", "肾病", "body"],
  ["medication", "在吃药", "note"], ["pregnancy", "怀孕或产后一年内", "user"], ["surgery", "近期做过手术", "alert"]];
const OB_SYMPTOMS = [["chest", "胸口发紧或疼", "heart"], ["breath", "稍微动一下就喘", "wave"], ["dizzy", "头晕或晕倒过", "alert"],
  ["palpitation", "心慌", "bars"], ["doctor", "医生说过不宜运动", "file"]];
const OB_MINUTES = [30, 45, 60, 90];

function obCard(ic, label, on, onclick, sub = "") {
  return h("button", { class: "ob-card", type: "button", "aria-pressed": String(on), onclick },
    h("span", { class: "ob-tick", "aria-hidden": "true" }, icon("check", "xs")),
    ic ? h("span", { class: "ob-ic" }, ic) : null, h("b", {}, label), sub ? h("small", {}, sub) : null);
}
// 大号数字 + 左右拖的刻度尺；也能点数字直接填。没动过时是空的（必填就得自己选一个）
function obRuler({ min, max, step, start, value, unit, label, onChange }) {
  const num = h("input", { class: "ob-num num", type: "number", inputmode: "decimal", min: String(min), max: String(max), step: String(step),
    value: value ?? "", placeholder: "—", "aria-label": label });
  const bar = h("input", { class: "ob-ruler", type: "range", min: String(min), max: String(max), step: String(step), value: String(value ?? start), "aria-label": `拖动选${label}` });
  bar.addEventListener("input", () => { num.value = bar.value; onChange(Number(bar.value)); });
  num.addEventListener("input", () => { const v = Number(num.value); onChange(num.value === "" ? null : v); if (v >= min && v <= max) bar.value = String(v); });
  return h("div", { class: "ob-measure" }, h("div", { class: "ob-num-wrap" }, num, h("span", { class: "ob-unit" }, unit)), bar,
    h("div", { class: "ob-scale", "aria-hidden": "true" }, h("span", {}, String(min)), h("span", {}, String(max))));
}
// 日期存在吗、晚不晚于今天；没问题返回空
function obBirthError(y, m, d, today) {
  if (!y || !m || !d) return "填一下出生日期";
  const t = new Date(Date.UTC(y, m - 1, d));
  if (t.getUTCMonth() !== m - 1) return `${y} 年 ${m} 月没有 ${d} 日`;
  return t.toISOString().slice(0, 10) > today ? "出生日期不能晚于今天" : "";
}

const INTAKE_NAMES = { schedule: "每周几天", place: "在哪练", injury: "伤病", screening: "安全问题" };
function intakeSheet(missing) {  // 老用户补建档（§353）：只弹缺的那几屏，补完替他说一句，接着排计划
  const body = h("div");
  openSheet("补全档案", body);
  welcomePage(body, missing, () => { closeSheet(); ask("档案补好了，按这个排"); });
}

async function welcomePage(view, only = null, onDone = null) {
  const box = h("div", { class: "ob" }, h("p", { class: "muted" }, "正在读取…"));
  view.append(only ? box : h("div", { class: "login ob-wrap" }, h("div", { class: "wordmark" }, "Iron", h("b", {}, "M")), box));
  let data;
  try { data = await profile(true); } catch (err) { box.replaceChildren(h("p", { class: "error" }, err.message)); return; }
  const p = data.profile, today = new Date().toISOString().slice(0, 10);
  const [by, bm, bd] = (p.birth || "").split("-").map(Number);
  const st = { sex: p.sex || null, goal: p.goal || null, activity: p.activity || null, y: by || 0, m: bm || 0, d: bd || 0,
    height: p.height_cm ?? null, weight: null, level: null, per_week: null, minutes: null,
    place: null, gear: new Set(), custom: [], kg: {}, tiers: {}, parts: new Set(), none: false, note: "",
    cond: new Set(), condNone: false, sym: new Set(), symNone: false };
  const msg = h("p", { class: "error ob-msg", role: "status" });
  let i = 0, moving = 0;
  const go = (to) => { msg.textContent = ""; i = to; draw(); };
  const pick = (key, v) => {  // 单选：先亮一下选中，再进下一屏；连点两下只走一屏
    st[key] = v; draw();
    const at = ++moving, from = i;
    setTimeout(() => { if (at === moving && i === from) forward(); }, 220);
  };
  const single = (key, opts, cls = "") => h("div", { class: `ob-grid ${cls}`.trim() }, opts.map(([k, label, ic, sub]) => obCard(ic, label, st[key] === k, () => pick(key, k), sub)));
  const acts = Object.entries(data.options.activity);
  const birth = () => {
    const sel = (label, n, opts, val, key) => h("label", { class: "ob-wheel" }, h("select", { "aria-label": label, onchange: (e) => {
      st[key] = Number(e.target.value); msg.textContent = st.y && st.m && st.d ? obBirthError(st.y, st.m, st.d, today) : ""; } },
      h("option", { value: "" }, "—"), opts.map((v) => h("option", { value: String(v), selected: v === val ? true : null }, String(v)))), h("span", {}, n));
    const year = Number(today.slice(0, 4));
    return h("div", { class: "ob-wheels" },
      sel("出生年份", "年", Array.from({ length: 101 }, (_, k) => year - k), st.y, "y"),
      sel("出生月份", "月", Array.from({ length: 12 }, (_, k) => k + 1), st.m, "m"),
      sel("出生日", "日", Array.from({ length: 31 }, (_, k) => k + 1), st.d, "d"));
  };
  const customAdd = () => {  // 家里还有的别的器材（同 §107 补充）
    const input = h("input", { type: "text", maxlength: "12", placeholder: "其他器材，比如跳绳、TRX", "aria-label": "其他器材", enterkeyhint: "done" });
    const add = () => {
      const v = input.value.replace(/[、，,；;。\s]+/g, "");
      msg.textContent = "";
      if (!v) return;
      if (/没有|无|不/.test(v)) { msg.textContent = "写有的器材就行，没有的不用写"; return; }
      if (st.custom.length >= 8) { msg.textContent = "最多加 8 样"; return; }
      const same = GEAR.find(([k, w]) => k === v || w === v), withKg = gearWithKg(v);
      if (same) st.gear.add(same[0]); else if (withKg) { st.gear.add(withKg.kind); if (st.tiers[withKg.kind]?.trim()) st.tiers[withKg.kind] += `、${withKg.kg}`; else st.kg[withKg.kind] = withKg.kg; }
      else if (!st.custom.includes(v)) st.custom.push(v);
      draw();
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); add(); } });
    return h("div", {}, st.custom.length ? h("div", { class: "st-chips" }, st.custom.map((n) => h("span", { class: "gear-tag" }, n,
      h("button", { type: "button", "aria-label": `删掉${n}`, onclick: () => { st.custom = st.custom.filter((x) => x !== n); draw(); } }, icon("x", "xs"))))) : null,
      h("div", { class: "gear-add" }, input, h("button", { class: "btn small ghost", type: "button", onclick: add }, "加上")));
  };
  const STEPS = [
    { q: "你的性别？", why: "算基础代谢要用", key: "sex", body: () => single("sex", [["male", "男", icon("male")], ["female", "女", icon("female")]]) },
    { q: "想练成什么样？", key: "goal", body: () => single("goal", Object.entries(data.options.goal).map(([k, v]) => [k, v, icon(OB_GOAL_ICONS[k] || "dumbbell")])) },
    { q: "平时活动多吗？", why: "不算专门的锻炼", key: "activity", body: () => single("activity", acts.map(([k, v], n) => { const [a, b] = v.split("，"); return [k, a, meterIcon(n + 1, acts.length), b || ""]; }), "one") },
    { q: "出生日期", need: true, body: birth, check: () => obBirthError(st.y, st.m, st.d, today) },
    { q: "身高", need: true, body: () => obRuler({ min: 100, max: 250, step: 1, start: st.sex === "female" ? 160 : 172, value: st.height, unit: "厘米", label: "身高", onChange: (v) => { st.height = v; msg.textContent = ""; } }),
      check: () => (st.height >= 100 && st.height <= 250 ? "" : "身高填 100–250 厘米之间") },
    { q: "体重", need: true, body: () => obRuler({ min: 20, max: 300, step: 0.5, start: st.sex === "female" ? 55 : 70, value: st.weight, unit: "公斤", label: "体重", onChange: (v) => { st.weight = v; msg.textContent = ""; } }),
      check: () => (st.weight >= 20 && st.weight <= 300 ? "" : "体重填 20–300 公斤之间") },
    { q: "练了多久？", why: "持续、规律地练的时间", key: "level", body: () => single("level", OB_LEVELS.map(([k, v], n) => [k, v, meterIcon(n + 1, OB_LEVELS.length)])) },
    { id: "schedule", q: "每周能练几天、每次多久？", multi: true, clear: () => { st.per_week = null; st.minutes = null; }, body: () => h("div", { class: "ob-stack" },
      h("span", { class: "label" }, "每周几天"),
      h("div", { class: "ob-grid five" }, OB_DAYS.map((n) => obCard(h("span", { class: "ob-big num" }, String(n)), "天", st.per_week === n, () => { st.per_week = st.per_week === n ? null : n; draw(); }))),
      h("span", { class: "label" }, "每次多久"),
      h("div", { class: "ob-grid four" }, OB_MINUTES.map((n) => obCard(icon("timer"), `${n} 分钟`, st.minutes === n, () => { st.minutes = st.minutes === n ? null : n; draw(); })))) },
    { id: "place", q: "一般在哪练？", multi: true, ok: () => !!st.place, check: () => { try { if (st.place !== "gym") gearTiersBody(st); return ""; } catch (err) { return err.message; } }, clear: () => { st.tiers = {}; st.place = null; st.gear.clear(); st.custom = []; }, body: () => h("div", { class: "ob-stack" },
      h("div", { class: "ob-grid three" }, OB_PLACES.map(([k, v, ic]) => obCard(icon(ic), v, st.place === k, () => { st.place = k; draw(); }))),
      st.place && st.place !== "gym" ? h("div", { class: "ob-stack" }, h("span", { class: "label" }, "家里有什么（可多选）"),
        h("div", { class: "ob-grid three" }, [...GEAR.map(([k, v]) => obCard(icon(OB_GEAR_ICONS[k]), v, st.gear.has(k), () => { if (!st.gear.delete(k)) st.gear.add(k); draw(); })),
          obCard(icon("body"), "只有自重", !st.gear.size && !st.custom.length, () => { st.gear.clear(); st.custom = []; draw(); })]),
        gearKgRow(st), customAdd()) : null) },
    { id: "injury", q: "有没有伤病？", why: "排计划时会避开", multi: true, ok: () => st.none || st.parts.size > 0, clear: () => { st.parts.clear(); st.none = false; st.note = ""; }, body: () => {
      const note = h("input", { class: "ob-note", type: "text", maxlength: "30", value: st.note, placeholder: "补一句（可不填），如 左膝半月板旧伤", "aria-label": "伤病补一句" });
      note.addEventListener("input", () => { st.note = note.value; });
      return h("div", { class: "ob-stack" },
        h("div", { class: "ob-grid four" }, [...OB_PARTS.map(([k, v]) => obCard(jointIcon(k), v, st.parts.has(k), () => { if (!st.parts.delete(k)) st.parts.add(k); st.none = false; draw(); })),
          obCard(icon("check"), "都没有", st.none, () => { st.none = !st.none; if (st.none) { st.parts.clear(); st.note = ""; } draw(); })]),
        st.parts.size ? note : null);
    } },
    ...[["有没有这些情况？", "cond", "condNone", OB_CONDITIONS], ["运动或平时有过这些吗？", "sym", "symNone", OB_SYMPTOMS]].map(([q, set, none, opts]) => ({
      id: "screening", q, why: "关系到从多大强度开始", multi: true, ok: () => st[none] || st[set].size > 0, clear: () => { st[set].clear(); st[none] = false; },
      body: () => h("div", { class: "ob-grid three" }, [...opts.map(([k, v, ic]) => obCard(icon(ic), v, st[set].has(k), () => { if (!st[set].delete(k)) st[set].add(k); st[none] = false; draw(); })),
        obCard(icon("check"), "都没有", st[none], () => { st[none] = !st[none]; if (st[none]) st[set].clear(); draw(); })]) })),
  ].filter((x) => !only || only.includes(x.id));
  const forward = () => {
    const step = STEPS[i];
    const why = step.check?.();
    if (why) { msg.textContent = why; return; }
    if (i < STEPS.length - 1) go(i + 1); else finish();
  };
  const finish = async () => {
    msg.className = "muted ob-msg"; msg.textContent = "保存中…";
    const body = { height_cm: st.height, birth: `${st.y}-${String(st.m).padStart(2, "0")}-${String(st.d).padStart(2, "0")}` };
    for (const k of ["sex", "goal", "activity"]) if (st[k]) body[k] = st[k];
    const intake = {};
    if (st.level) intake.level = st.level;
    if (st.per_week) intake.per_week = st.per_week;
    if (st.minutes) intake.minutes = st.minutes;
    if (st.parts.size) { intake.injuries = [...st.parts]; if (st.note.trim()) intake.note = st.note.trim().slice(0, 30); }
    if (st.none) intake.no_injury = true;  // 记下"没有伤病"，排计划前不再问（§353）
    const answered = [st.condNone || st.cond.size ? "conditions" : "", st.symNone || st.sym.size ? "symptoms" : ""].filter(Boolean);
    if (answered.length) Object.assign(intake, { answered, conditions: [...st.cond], symptoms: [...st.sym] });
    if (only && !st.place && !Object.keys(intake).length) { closeSheet(); return; }  // 补建档一屏都没答：不替他说
    try {
      if (!only) {  // 补建档只存缺的那几屏，不动基本资料
        await api("/iron/api/profile", { method: "PUT", body: JSON.stringify(body) });
        await api("/iron/api/readings", { method: "POST", body: JSON.stringify({ kind: "weight", value: st.weight }) });
      }
      if (st.place) await api("/iron/api/gear", { method: "PUT", body: JSON.stringify({ place: st.place, gear: st.place === "gym" ? [] : [...st.gear], custom: st.place === "gym" ? [] : st.custom, max_kg: st.place === "gym" ? {} : gearKgBody(st), tiers: st.place === "gym" ? {} : gearTiersBody(st) }) });
      if (Object.keys(intake).length) await api("/iron/api/intake", { method: "PUT", body: JSON.stringify(intake) });
      cache.metrics = null;
    } catch (err) { msg.className = "error ob-msg"; msg.textContent = err.message; return; }
    if (only) { onDone?.(); return; }
    const home = () => { location.hash = "#home"; };
    const doctor = st.sym.size || st.cond.size;  // §324 护栏：话由服务端给，这时也不给方案
    box.replaceChildren(h("h1", { class: "ob-q" }, doctor ? "资料存好了" : "挑一套就开练"), planPicks(home),
      h("button", { class: doctor ? "btn block" : "link", type: "button", onclick: home }, "先进首页"),
      h("p", { class: "caption" }, "想问 IronM、拍照估热量，以后在「我」里填个模型就行。"));
  };
  const skip = () => {  // 跳过：这一屏不答（之前选过的也不存）
    const step = STEPS[i];
    if (step.key) st[step.key] = null;
    step.clear?.();
    if (i === STEPS.length - 1) finish(); else go(i + 1);
  };
  const draw = () => {
    const step = STEPS[i], last = i === STEPS.length - 1;
    const blocked = !!(step.ok && !step.ok());
    const next = h("button", { class: "btn block", type: "button", disabled: blocked ? true : null, onclick: forward }, last ? "完成" : "下一步");
    box.replaceChildren(
      h("div", { class: "ob-top" },
        i ? h("button", { class: "icon-btn", type: "button", "aria-label": "上一步", onclick: () => go(i - 1) }, icon("back", "sm")) : h("span", { class: "ob-gap" }),
        h("div", { class: "ob-bar", role: "progressbar", "aria-label": "建档进度", "aria-valuemin": "1", "aria-valuemax": String(STEPS.length), "aria-valuenow": String(i + 1) },
          h("i", { style: `width:${((i + 1) / STEPS.length) * 100}%` })),
        h("span", { class: "ob-step num" }, `${i + 1}/${STEPS.length}`)),
      h("h1", { class: "ob-q" }, step.q, step.need ? h("b", { class: "req", "aria-hidden": "true" }, " *") : null),
      step.why ? h("p", { class: "caption ob-why" }, step.why) : null,
      step.body(), msg,
      h("div", { class: "ob-foot" },
        step.key && !st[step.key] ? null : next,  // 单选题点了就走；回到这一屏时有"下一步"
        step.need ? null : h("button", { class: "link ob-skip", type: "button", onclick: skip }, last ? "先跳过，完成" : "先跳过")));
  };
  draw();
}

// ---- 训练记录器（spec [2026-10-23] §71）：选动作开始训练，一组一组记重量、次数、用时 ------------------------
let liveNow = null;  // 进行中的训练（有就显示"继续训练"）
let liveTick = null;
let liveBack = "home";
const liveSound = { on: true };
// 摄像头看动作（§218）：这一期只看深蹲类；识别文件装好了才显示开关。语音三档只记在这次打开的页面里（浏览器只存登录凭证）
// 和 formcheck.js 的 MOVES 一致（§219：再加俯卧撑、硬拉、分腿蹲、臀桥、平板支撑、推举、平举）
const CAM_MOVES = new Set(["自重深蹲", "高脚杯深蹲", "箱式深蹲", "杠铃深蹲", "俯卧撑", "窄距俯卧撑", "上斜俯卧撑", "下斜俯卧撑",
  "罗马尼亚硬拉", "杠铃硬拉", "后撤弓步", "原地分腿蹲", "保加利亚分腿蹲", "臀桥", "哑铃臀推", "单腿臀桥", "平板支撑",
  "哑铃推举", "杠铃站姿推举", "侧平举", "哑铃前平举",
  // §220：照现有规则再扩 12 个
  "杠铃前蹲", "相扑深蹲", "深蹲跳", "跪姿俯卧撑", "六角杠硬拉", "架上硬拉", "壶铃相扑硬拉", "杠铃早安式", "侧平板支撑", "阿诺德推举",
  "拇指朝上斜前举", "哑铃耸肩",
  // §221：第二批，再加九类 18 个
  "哑铃弯举", "锤式弯举", "杠铃弯举", "佐特曼弯举", "杠铃反握弯举", "凳上臂屈伸", "双杠臂屈伸", "哑铃颈后臂屈伸",
  "引体向上", "反手引体向上", "器械辅助引体向上", "反向划船", "开合跳", "星形跳", "提踵", "哥萨克深蹲", "哑铃侧弓步", "仰卧举腿",
  // §222：第三批，再加九类 20 个
  "哑铃卧推", "杠铃卧推", "上斜哑铃卧推", "上斜杠铃卧推", "下斜杠铃卧推", "窄距杠铃卧推", "哑铃地板卧推", "哑铃对握卧推",
  "单臂哑铃划船", "杠铃俯身划船", "T 杠划船", "俯卧上斜哑铃划船", "杠铃彭德雷划船", "壶铃摇摆", "单腿罗马尼亚硬拉", "悬垂举腿",
  "哑铃直立划船", "俯身哑铃反向飞鸟", "哑铃俯身臂屈伸", "仰卧曲杆臂屈伸"]);
const liveCam = { mode: "count", info: null };  // 默认只报数：做完一起说（§558）
async function poseReady() {
  if (!liveCam.info) liveCam.info = await api("/iron/api/pose").catch(() => ({ available: false, mb: 0 }));
  return liveCam.info;
}
async function checkLive() {
  try { liveNow = (await api("/iron/api/live")).live; } catch { liveNow = null; }
  return liveNow;
}
async function startLive(body) {
  try { await api("/iron/api/live/start", { method: "POST", body: JSON.stringify(body) }); }
  catch (err) { flash(err.message); return; }
  const here = location.hash.slice(1) || "home";
  if (here !== "live") liveBack = here;
  closeSheet();
  if (here === "live") render(); else location.hash = "#live";
}
function liveEntry(body, label = "开始训练") {
  if (liveNow) {
    const mins = Math.max(0, Math.round((Date.now() - new Date(liveNow.started).getTime()) / 60000));
    return pressable(h("div", { class: "card live-entry on" }, icon("timer"),
      h("div", { class: "row-main" }, h("span", { class: "row-title" }, "训练进行中"), h("span", { class: "row-sub" }, `已开始 ${mins} 分钟，点这里继续记`)),
      h("span", { class: "row-end" }, "继续", icon("chevron", "sm"))), () => startLive(body));
  }
  return h("button", { class: "btn block live-start", type: "button", onclick: () => startLive(body) }, icon("timer", "sm"), label);
}
const pad2 = (n) => String(n).padStart(2, "0");
function clock(sec) {
  const s = Math.max(0, Math.round(sec)), hh = Math.floor(s / 3600), mm = Math.floor((s % 3600) / 60);
  return hh ? `${hh}:${pad2(mm)}:${pad2(s % 60)}` : `${mm}:${pad2(s % 60)}`;
}
// 提示音共用一个声音对象，在开始计时、打勾这些点按里先准备好（§343 需求 2）：iPhone 只在点按时放行声音，
// 原来到点才新建，组间休息结束那一声在 iPhone 上可能不响
let liveAudio = null;
function readyAudio() {
  try {
    liveAudio ||= new (window.AudioContext || window.webkitAudioContext)();
    if (liveAudio.state === "suspended") liveAudio.resume();
  } catch { /* 没有声音也不影响 */ }
}
function beep(ms = 300, hz = 880) {
  try {
    readyAudio();
    if (!liveAudio) return;
    const o = liveAudio.createOscillator(), g = liveAudio.createGain();
    o.frequency.value = hz; g.gain.value = 0.15; o.connect(g); g.connect(liveAudio.destination);
    o.start(); o.stop(liveAudio.currentTime + ms / 1000);
  } catch { /* 没有声音也不影响 */ }
}

// 训练中自己填的数（§178）：重量 0–500、最多一位小数，次数 0–100 的整数；空的、不是数、超范围的返回 null（不改原来的值）
function typedNum(text, { min = 0, max, dec = false }) {
  const t = String(text ?? "").trim().replace(/[，。]/g, ".").replace(/[０-９]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0));
  if (!/^\d+(\.\d+)?$/.test(t)) return null;
  const v = dec ? Math.round(Number(t) * 10) / 10 : Math.round(Number(t));
  return v >= min && v <= max ? v : null;
}

// ---- 训练页氛围（§355）：做组时四周红光、休息退到底边、破纪录四角冲进来、完成一组弹一句打气话 ----
// 这一组的光多亮：网页不数次数，按 次数 × 每次约 3 秒（按秒做的用目标秒数）估用时；从 0.3 涨到 1，最后两次那段 push
function glowLevel(sec, reps, goalS, cardio) {
  if (cardio) return { i: 0.3, push: false };
  const dur = goalS || Math.max(1, reps || 8) * 3;
  const pushAt = goalS ? goalS * 0.8 : dur - 6;
  return { i: Math.round((0.3 + 0.7 * Math.min(1, Math.max(0, sec / dur))) * 100) / 100, push: sec >= pushAt };
}
// 目标次数：从"目标 60 公斤 × 8 次 × 4 组""计划 4 组 × 8-12"里取；"上次 …"没有目标
function targetReps(t) {
  const m = /^目标/.test(t || "") ? t.match(/(\d+)(?:\s*[-–]\s*\d+)?\s*次/) : /^计划/.test(t || "") ? t.match(/×\s*(\d+)/) : null;
  return m ? Number(m[1]) : null;
}
// 打气话：热梗 + 这组记下的数。c = {exercise, w, r, set, target, plan, best:{w,r}|null, pr, lastOfMove, lastOfAll, vol}；
// 没有的数那句就不出；同一场连着两组不出同一句（prev 是上一句）
function cheerLine(c, prev = "", n = 0) {
  const wr = c.w && c.r ? `${c.w}×${c.r}` : c.r ? `${c.r} 次` : c.s ? (c.cardio ? `${Math.max(1, Math.round(c.s / 60))} 分钟` : `${c.s} 秒`) : "这组";
  const kinds = [
    [c.pr, [c.w && `${wr}！新纪录，遥遥领先以前的自己`, c.w && `新纪录到账 ${wr}，这组含金量拉满`]],
    [c.lastOfAll, ["最后一组拿下！今天这练，主打一个有始有终", `收官 ${wr}，今天的你已经赢麻了`]],
    [c.plan && c.w && c.w > c.plan, [`比计划多扛 ${Math.round((c.w - c.plan) * 10) / 10} 公斤，格局打开了`, `计划 ${c.plan}，你直接上 ${c.w}，属于是超常发挥`]],
    [c.target && c.r && c.r < c.target, [`差 ${c.target - c.r} 次问题不大，缓口气，下一组再拿捏`, `这组 ${c.r} 次，先稳住，下一组接着干`]],
    [c.lastOfMove, [c.vol && `${c.exercise}收工，这次一共 ${c.vol} 公斤，下一个`, `${c.exercise}做完了，下一个动作继续冲`]],
    [c.target && c.r && c.r >= c.target, [`${wr} 拿捏了，稳如老狗`, `目标 ${c.target} 次，做到 ${c.r}，这就是实力`]],
    [true, [c.vol && `第 ${c.set} 组完成，${c.exercise}已经累计 ${c.vol} 公斤`, `${wr} 打卡成功，进度条在涨，你也在涨`, `第 ${c.set} 组搞定，节奏在线`]],
  ];
  for (const [hit, lines] of kinds) {
    if (!hit) continue;
    const ok = lines.filter((x) => x && x !== prev);
    if (ok.length) return ok[n % ok.length];
  }
  return `第 ${c.set} 组完成`;
}
// 关键时刻的声音（§355 需求 5）：done 一声短响，pr 上扬三连音，tick 滴答
function chime(kind) {
  if (kind === "pr") [523, 659, 784].forEach((hz, k) => setTimeout(() => beep(k === 2 ? 320 : 120, hz), k * 130));
  else if (kind === "tick") beep(80, 988);
  else beep(90, 660);
}

// 组的类型和超级组（§519）：先做哪组、歇不歇、加在哪、怎么挪；手机 App 的 features/live/logic.ts 是同一套
const LIVE_KINDS = [["", "正式"], ["warmup", "热身"], ["drop", "递减"], ["failure", "力竭"]];
const liveSets = (() => {
  const isMain = (s) => s.kind !== "warmup" && s.kind !== "drop";
  const newId = () => Math.random().toString(36).slice(2, 10);
  const openAt = (it) => it.sets.findIndex((s) => !s.done);
  const mains = (it) => it.sets.filter((s) => s.done && isMain(s)).length;
  const mate = (items, i) => { const p = items[i]?.pair; return !p ? -1 : items[i + 1]?.pair === p ? i + 1 : items[i - 1]?.pair === p ? i - 1 : -1; };
  // 这个动作（连着的两个算一起）接下来做哪组：递减紧跟着做，热身先做完，再是正式组做得少的那个
  const block = (items, i) => {
    const m = mate(items, i);
    const open = (m < 0 ? [i] : [Math.min(i, m), Math.max(i, m)]).map((k) => ({ i: k, j: openAt(items[k]) })).filter((x) => x.j >= 0);
    if (open.length < 2) return open[0] ?? null;
    const at = (x) => items[x.i].sets[x.j];
    return open.find((x) => at(x).kind === "drop" && items[x.i].sets[x.j - 1]?.done) ?? open.find((x) => at(x).kind === "warmup")
      ?? (mains(items[open[1].i]) < mains(items[open[0].i]) ? open[1] : open[0]);
  };
  const next = (items) => { for (let i = 0; i < items.length; i++) { const p = block(items, i); if (p) return p; } return null; };
  // 这组做完歇谁的休息时间；不歇（后面跟着递减，或另一个动作这一轮还没做）是 null
  const restOf = (items, i, j) => {
    const it = items[i], after = it.sets[j + 1], m = mate(items, i);
    if (after && !after.done && after.kind === "drop") return null;
    if (m < 0 || it.sets[j].kind === "warmup") return i;
    if (mains(items[m]) >= mains(it)) return items[m].rest > it.rest ? m : i;
    return items[m].sets.some((s) => !s.done && isMain(s)) ? null : i;
  };
  const tidy = (items) => items.forEach((it, i) => { if (it.pair && mate(items, i) < 0) it.pair = ""; });
  const unlink = (items, i) => { const m = mate(items, i); items[i].pair = ""; if (m >= 0) items[m].pair = ""; };
  const link = (items, i) => { unlink(items, i); unlink(items, i + 1); items[i].pair = items[i + 1].pair = newId().slice(0, 6); };
  const drop = (items, i) => { items.splice(i, 1); tidy(items); };
  const span = (items, k) => { const m = mate(items, k); return m < 0 ? [k, k] : [Math.min(k, m), Math.max(k, m)]; };
  const move = (items, i, d) => {  // 连着的两个一起动，也整个越过别的超级组
    const [a, b] = span(items, i), k = d > 0 ? b + 1 : a - 1;
    if (k < 0 || k >= items.length) return false;
    const [x, y] = span(items, k), mine = items.slice(a, b + 1), other = items.slice(x, y + 1);
    items.splice(Math.min(a, x), mine.length + other.length, ...(d > 0 ? [...other, ...mine] : [...mine, ...other]));
    return true;
  };
  // 加一组：正式的放在最后一个正式组后面，热身放最前面（先摆一半重量），递减放最后（先摆八成）
  const add = (it, kind, step) => {
    if (it.sets.length >= 20) return false;
    const last = it.sets.findLastIndex(isMain), firstWork = it.sets.findIndex((s) => s.kind !== "warmup");
    const at = kind === "warmup" ? (firstWork < 0 ? it.sets.length : firstWork) : kind === "drop" || last < 0 ? it.sets.length : last + 1;
    const from = (kind === "warmup" ? it.sets.find(isMain) : kind === "drop" || last < 0 ? it.sets[it.sets.length - 1] : it.sets[last]) || {};
    const k = kind === "warmup" ? 0.5 : kind === "drop" ? 0.8 : 1, w = from.weight_kg ?? null;
    const own = it.tiers?.length ? it.tiers.findLast((x) => x <= w * k) ?? it.tiers[0] : 0;  // 填了有哪几档的，落在有的那档（§521）
    it.sets.splice(at, 0, { weight_kg: w == null || k === 1 ? w : own || Math.round(Math.floor((w * k) / step + 1e-9) * step * 100) / 100 || w,
      reps: it.timed ? null : from.reps ?? null, seconds: it.timed ? from.seconds ?? null : null, done: false, at: null, kind, id: newId() });
    return true;
  };
  const name = (it, j) => {  // 没标类型的还是"第 2/3 组"，热身、递减不占正式组的数
    const s = it.sets[j], n = (ok) => it.sets.slice(0, j + 1).filter(ok).length;
    return s.kind === "drop" ? "递减组" : s.kind === "warmup" ? `热身第 ${n((x) => x.kind === "warmup")} 组` : `第 ${n(isMain)}/${it.sets.filter(isMain).length} 组`;
  };
  return { isMain, mate, block, next, restOf, unlink, link, drop, move, add, name };
})();

// 从开始到最后做完的那一组多少分钟（§538，算法同服务端 live.minutes_of）；t0、now 都是手机的钟
function liveMinutes(items, t0, now) {
  const ats = items.flatMap((it) => it.sets.filter((s) => s.done).map((s) => (s.at ? Date.parse(s.at) : 0)));
  const end = ats.length && Math.min(...ats) >= t0 ? Math.min(now, Math.max(...ats)) : now;
  return { minutes: Math.max(1, Math.min(300, Math.round((end - t0) / 60000))), late: now - end > 10 * 60000 };
}
// 训练页在最前面时屏幕不自己熄（§537）：15 分钟没碰就放开，摄像头开着时一直亮。浏览器不支持就照旧熄
const stayOn = (() => {
  const LIMIT = 15 * 60000;
  let lock = null, asking = false, no = false, on = false, cam = () => false, last = 0;
  const want = () => on && document.visibilityState === "visible" && (cam() || Date.now() - last < LIMIT);
  const sync = async () => {
    if (!want()) { const x = lock; lock = null; x?.release().catch(() => {}); return; }
    if (lock || asking || no || !navigator.wakeLock) return;
    asking = true;
    try {
      const x = await navigator.wakeLock.request("screen");
      x.addEventListener("release", () => { if (lock === x) lock = null; });  // 切走时浏览器自己会放开
      lock = x;
    } catch { no = true; /* 省电模式等不给：照旧熄，下次碰屏幕再试 */ }
    asking = false;
    if (!want()) sync();
  };
  const touch = () => { last = Date.now(); no = false; if (on) sync(); };
  for (const e of ["pointerdown", "keydown"]) document.addEventListener(e, touch, { passive: true, capture: true });
  document.addEventListener("visibilitychange", touch);
  return { start: (isCam) => { on = true; cam = isCam; touch(); }, sync, stop: () => { on = false; sync(); } };
})();

async function livePage(view) {
  let data;
  try { data = await api("/iron/api/live"); } catch (err) { view.replaceChildren(failed(err, render)); return; }
  const back = h("a", { class: "icon-btn", href: `#${liveBack}`, "aria-label": "返回（训练不会结束）" }, icon("back", "sm"));
  if (!data.live) {
    view.replaceChildren(h("div", { class: "live" },
      h("div", { class: "chat-bar" }, back, h("div", { class: "who" }, h("b", {}, "训练"))),
      h("div", { class: "card live-none" },
        h("p", {}, data.expired ? `上次训练 6 小时没动，已自动结束，保存了完成的组：${data.expired.line}` : "现在没有进行中的训练。"),
        h("button", { class: "btn block", type: "button", onclick: () => startLive({ today_plan: true }) }, icon("timer", "sm"), "开始训练"))));
    return;
  }
  const L = data.live;
  const steps = data.steps || {};
  const [lib, tr, pose] = await Promise.all([exercises().catch(() => null), api("/iron/api/training").catch(() => null), poseReady()]);
  const bestKg = Object.fromEntries(prWall(tr?.workouts || []).map((x) => [x.name, x.best.weight_kg]));  // 最近 30 天最好的一组的重量（§175 照参照图）
  const prog = h("div", { class: "live-prog" });
  let warn = null;  // 页面内提示 {i, text, back}：超上限可以确定或改回，空的一组提醒先填
  const okKg = {};  // 已经确认过的重量（每个动作）
  const stepOf = (it) => steps[it.exercise] || 2.5;
  const curPos = () => liveSets.next(L.items);
  // 上下限：比计划重一档以内、10% 以内不提示；超出要确认；特殊人群和这次说过疼的不能比计划重；比以前最好成绩重 10% 以上提醒防手误
  const checkKg = (i, j, prev) => {
    const it = L.items[i], s = it.sets[j], w = s.weight_kg, plan = it.plan_kg;
    if (w == null || prev == null || w <= prev) { if (warn && warn.i === i) warn = null; return; }
    if (L.no_heavier && plan != null && w > plan) {
      s.weight_kg = prev <= plan ? prev : plan;
      warn = { i, text: "今天不比计划加重（身体情况或刚说过疼），按原来的重量练。" };
      return;
    }
    if (okKg[i] != null && w <= okKg[i]) return;
    const top = plan != null ? plan : prev;
    const over = w - top;
    if (plan != null && (over > stepOf(it) + 1e-9 || over > plan * 0.1 + 1e-9)) {
      warn = { i, text: `比计划重 ${Math.round((over / plan) * 100)}%，超过一档或一成，确定吗？`, back: plan, w };
    } else if (it.best && (e1rm(w, s.reps) || 0) > it.best * 1.1) {
      warn = { i, text: "比你以前最好的成绩重不少，确定没有多按？", back: prev, w };
    }
  };
  const skew = Date.now() - new Date(data.now).getTime();  // 手机和服务器的时钟差
  const t0 = new Date(L.started).getTime() + skew;
  let timing = null;  // 正在计时的一组 {i, j, from}
  let justDone = null;  // 刚点完成的一组：这一次画的时候弹一下（§92）
  let rest = null;    // 组间休息 {i, end}：i 是按谁的秒数歇（超级组用长的，§519）
  let saveT = null;
  const total = h("b", { class: "live-total" }, "0:00");
  const status = h("span", { class: "live-status" });
  const list = h("div", { class: "live-list" });
  const restBar = h("div", { class: "live-rest", hidden: true });
  // 氛围层（§355）：贴着屏幕边，不挡点按；setFrom 是这一组从什么时候开始做的（打开页面、休息结束或跳过）
  const burst = h("i", { class: "lfx-burst" });
  const fx = h("div", { class: "live-fx", "aria-hidden": "true" }, h("i", { class: "lfx-edge" }), h("i", { class: "lfx-floor" }), burst);
  const cheer = h("div", { class: "live-cheer", role: "status" });
  let setFrom = Date.now(), cheerPrev = "", cheerN = 0, cheerT = null;
  const sound =h("button", { class: "icon-btn", type: "button", "aria-label": "提示音", onclick: () => { liveSound.on = !liveSound.on; sound.replaceChildren(icon(liveSound.on ? "bell" : "mute", "sm")); } }, icon(liveSound.on ? "bell" : "mute", "sm"));

  // 手机上也开着同一次时，服务器按"上次看到的那份 + 每组改动的时间"合（§517）；网页不在浏览器里存训练内容
  const by = `web-${Math.random().toString(36).slice(2, 12)}`;
  const wallTime = (ms) => { const d = ms - skew; return new Date(d - new Date(d).getTimezoneOffset() * 60000).toISOString().slice(0, 23); };  // 服务器的钟面时间
  let was = structuredClone(L.items), rev = 0, putting = Promise.resolve(true);
  const stamp = () => {  // 改过的组记下时间
    const at = wallTime(Date.now());
    const nth = (items, i) => items.slice(0, i).filter((x) => x.exercise === items[i].exercise).length;
    L.items.forEach((it, i) => {
      const old = was.filter((x) => x.exercise === it.exercise)[nth(L.items, i)];
      it.sets.forEach((s, j) => { if (JSON.stringify(s) !== JSON.stringify(s.id ? old?.sets.find((x) => x.id === s.id) : old?.sets[j])) s.edited = at; });
    });
    was = structuredClone(L.items);
  };
  const adoptLive = (live) => { L.items = live.items; L.updated = live.updated; was = structuredClone(L.items); };
  const whole = () => ({ id: L.id, items: L.items, seen: L.updated, by });
  const save = (now = false) => {  // 一次传一份；返回存上没有
    clearTimeout(saveT);
    stamp();
    rev += 1;
    const go = () => (putting = putting.then(async () => {
      const mine = rev;
      try {
        const r = await api("/iron/api/live", { method: "PUT", body: JSON.stringify(whole()) });
        status.textContent = "";
        if (!r.merged) L.updated = r.live.updated;
        else if (mine === rev) { adoptLive(r.live); draw(); }  // 传的时候又改了就先不换，下一次再合
        return true;
      } catch (err) { status.textContent = err.message; if (err.message.includes("刷新")) render(); return false; }
    }));
    if (now) return go();
    saveT = setTimeout(go, 500);
  };
  const num = (v) => (v === "" || v == null ? null : Number(v));
  const field = (s, key, attrs, i, j) => {
    // 左右拖改数（§246）：空着时从这个动作上一组的数开始，没有就用格子里的目标数
    const before = () => L.items[i]?.sets?.slice(0, j).reverse().find((x) => x[key] != null)?.[key];
    const el = scrub(h("input", { type: "number", class: "live-in", value: s[key] ?? "", ...attrs }), { start: before });
    let prev = s[key];
    el.addEventListener("input", () => { s[key] = num(el.value); save(); });
    el.addEventListener("change", () => { if (key === "weight_kg") { checkKg(i, j, prev); draw(); } prev = s[key]; });
    return el;
  };
  // 有氧（§130）：页面填分钟，存秒
  const minutes = (s, j) => {
    const el = scrub(h("input", { type: "number", class: "live-in", value: s.seconds ? String(Math.round(s.seconds / 60)) : "", inputmode: "numeric", min: "1", max: "600", placeholder: "分钟", "aria-label": `第 ${j + 1} 段分钟数` }));
    el.addEventListener("input", () => { const m = num(el.value); s.seconds = m ? Math.round(m * 60) : null; save(); });
    return el;
  };
  const setVal = (i, j, key, v) => {
    const s = L.items[i].sets[j], prev = s[key];
    s[key] = v;
    if (key === "weight_kg") checkKg(i, j, prev);
    save(); draw();
  };
  const step = (it, kg, d) => (it.tiers?.length ? tierMove(it.tiers, kg, d) : Math.max(0, Math.round(((kg || 0) + d * stepOf(it)) * 100) / 100));  // 加减一档；填了档位的到有的下一档（§521）
  const bump = (i, j, key, d) => setVal(i, j, key, Math.max(0, Math.round(((L.items[i].sets[j][key] || 0) + d) * 100) / 100));
  const markDone = (i, j) => {
    readyAudio();
    const it = L.items[i], s = it.sets[j];
    if (s.done) { s.done = false; s.at = null; save(true); draw(); return; }
    const timingThis = timing && timing.i === i && timing.j === j;
    if (it.timed ? !(s.seconds > 0) && !timingThis : !(s.reps > 0)) {  // 空的一组不能打勾（§104 需求 1）
      warn = { i, text: it.cardio ? "先填做了多少分钟，或点计时。" : it.timed ? "先填秒数，或点计时。" : "先填这一组做了几次（和重量），再打勾。" };
      draw(); return;
    }
    if (warn && warn.i === i) warn = null;
    if (timing && timing.i === i && timing.j === j) { s.seconds = Math.max(1, Math.round((Date.now() - timing.from) / 1000)); timing = null; }
    s.done = true; s.at = new Date().toISOString();
    if (it.cut) it.cut = false;  // 换掉以后又回来做：照平常算（§536）
    const of = liveSets.restOf(L.items, i, j);  // 后面跟着递减、超级组另一个还没做：不歇（§519）
    rest = of == null ? null : { i: of, end: Date.now() + L.items[of].rest * 1000 };
    if (!rest) { restBar.hidden = true; setFrom = Date.now(); }
    const main = liveSets.isMain(s);
    // 破纪录：比以前最好的一组更重（一样重看次数），也超过这次已经做完的（同一次只提示新高的那一下，§92；比法同分享卡，§328）
    const was = liveBest(it);
    const bar = it.sets.filter((x, k) => x.done && k !== j && x.weight_kg && x.reps && liveSets.isMain(x)).reduce((a, x) => (!a || better(x, a) ? x : a), was);
    const pr = Boolean(main && was && s.weight_kg && s.reps && better(s, bar));
    if (pr) {
      buzz([30, 60, 30]);
      flash(h("span", {}, icon("trophy", "sm"), h("b", {}, "新纪录 "),
        `${it.exercise} ${s.weight_kg}×${s.reps}（以前 ${it.best_kg}×${it.best_reps}）`));
      burst.classList.remove("go"); void burst.offsetWidth; burst.classList.add("go");  // 四角冲进来一次（§355 需求 3）
    } else buzz(15);
    if (liveSound.on) chime(pr ? "pr" : "done");
    // 打气话（§355 需求 4）：用这组记下的数挑一句，4 秒后自己走
    const line = cheerLine({ exercise: it.exercise, w: it.timed ? null : s.weight_kg, r: it.timed ? null : s.reps, s: it.timed ? s.seconds : null, cardio: it.cardio,
      set: it.sets.filter((x, k) => k <= j && liveSets.isMain(x)).length || 1, target: it.timed || !main ? null : targetReps(it.target), plan: main ? it.plan_kg : null, pr,
      lastOfMove: it.sets.every((x) => x.done), lastOfAll: !curPos(),
      vol: Math.round(it.sets.reduce((a, x) => a + (x.done && !it.timed && x.kind !== "warmup" ? (x.weight_kg || 0) * (x.reps || 0) : 0), 0)) }, cheerPrev, cheerN++);
    cheerPrev = line;
    cheer.textContent = line; cheer.classList.add("on");
    clearTimeout(cheerT); cheerT = setTimeout(() => cheer.classList.remove("on"), 4000);
    // 后面还空着的组照这组填上（§343 需求 1）：第一次做的动作没有目标、没有上次，不用每组再填一遍；填了的、打了勾的不动
    for (const x of it.sets.slice(j + 1)) {
      if (x.done || !main || !liveSets.isMain(x)) continue;  // 热身的数不拿去填正式组
      for (const key of it.timed ? ["seconds"] : ["weight_kg", "reps"]) if (x[key] == null && s[key] != null) x[key] = s[key];
    }
    // 下一组的建议：这组次数没做够，下一组降一档（还是原来的重量时才改，他自己改过的不动）
    const next = it.sets[j + 1];
    if (!it.timed && next && !next.done && main && liveSets.isMain(next) && s.weight_kg && next.weight_kg === s.weight_kg && next.reps && s.reps < next.reps) {
      next.weight_kg = step(it, s.weight_kg, -1);
      if (next.weight_kg !== s.weight_kg) flash(`这组少了 ${next.reps - s.reps} 次，下一组先用 ${next.weight_kg} 公斤`);
    }
    justDone = { i, j };
    save(true); draw(); tick();
    justDone = null;
  };
  const toggleTiming = (i, j) => {
    readyAudio();
    timing = timing && timing.i === i && timing.j === j ? null : { i, j, from: Date.now() };
    draw();
  };
  const move = (i, d) => { if (!liveSets.move(L.items, i, d)) return; rest = null; timing = null; save(true); draw(); };
  const dropItem = (i) => { liveSets.drop(L.items, i); rest = null; timing = null; save(true); draw(); };
  const addSet = (i, kind = "") => { if (liveSets.add(L.items[i], kind, stepOf(L.items[i]))) { timing = null; save(true); draw(); } };
  const pairUp = (i, on) => { if (on) liveSets.link(L.items, i); else liveSets.unlink(L.items, i); rest = null; restBar.hidden = true; save(true); draw(); };
  const pickKind = (i, j) => {
    const s = L.items[i].sets[j];
    openSheet(`${liveSets.name(L.items[i], j)}是哪种`, h("div", { class: "kind-pick" }, LIVE_KINDS.map(([k, t]) => h("button", { class: `btn block${(s.kind || "") === k ? "" : " ghost"}`, type: "button",
      onclick: () => { s.kind = k; closeSheet(); save(true); draw(); } }, t))), h("p", { class: "caption" }, "热身不算训练量；递减接着上一组做，不歇"));
  };
  const dropSet = (i, j) => { L.items[i].sets.splice(j, 1); timing = null; save(true); draw(); };

  const row = (it, i, s, j) => {
    const live = timing && timing.i === i && timing.j === j;
    const tbtn = h("button", { class: `live-time${live ? " running" : ""}${s.seconds ? " has" : ""}`, type: "button", "aria-label": live ? "停止计时" : "这一组计时（可不计）", onclick: () => toggleTiming(i, j), disabled: s.done },
      icon("timer", "xs"), h("span", { "data-run": live ? "1" : "" }, live ? clock((Date.now() - timing.from) / 1000) : s.seconds ? `${s.seconds}″` : "计时"));
    const inputs = it.cardio
      ? [minutes(s, j), h("span", { class: "unit" }, "分钟")]
      : it.timed
      ? [field(s, "seconds", { inputmode: "numeric", min: "1", max: "3600", placeholder: "秒", "aria-label": `第 ${j + 1} 组秒数` }), h("span", { class: "unit" }, "秒")]
      : [field(s, "weight_kg", { inputmode: "decimal", min: "0", max: "500", step: "0.5", placeholder: "公斤", "aria-label": `第 ${j + 1} 组重量` }, i, j), h("span", { class: "unit" }, "×"),
        field(s, "reps", { inputmode: "numeric", min: "0", max: "100", placeholder: "次", "aria-label": `第 ${j + 1} 组次数` }, i, j)];
    const pop = justDone && justDone.i === i && justDone.j === j;
    const pr = s.done && liveSets.isMain(s) && liveBest(it) && better(s, liveBest(it));
    const here = curPos();
    if (here && here.i === i && here.j === j && !it.cardio && !it.timed) {  // 正在做的这组上面有大加减号，这里只显示，免得两处都能改（12-22）
      inputs.splice(0, inputs.length, h("span", { class: "set-ro num" }, s.weight_kg ?? "—"), h("span", { class: "unit" }, "×"), h("span", { class: "set-ro num" }, s.reps ?? "—"));
    }
    return h("div", { class: `set-row${s.done ? " done" : ""}${pop ? " pop" : ""}${here && here.i === i && here.j === j ? " cur" : ""}` },
      it.cardio ? h("span", { class: "set-n" }, String(j + 1)) : h("button", { class: `set-n${s.kind ? " kind" : ""}`, type: "button", "aria-label": `${liveSets.name(it, j)}${s.kind === "failure" ? "，力竭" : ""}，点一下改成热身、递减或力竭`, onclick: () => pickKind(i, j) },
        s.kind ? { warmup: "热", drop: "减", failure: "竭" }[s.kind] : String(it.sets.slice(0, j + 1).filter(liveSets.isMain).length)), ...inputs, it.timed ? null : tbtn,
      pr ? h("span", { class: "pr-tag" }, "新纪录") : null,
      h("button", { class: "live-done", type: "button", "aria-pressed": String(s.done), "aria-label": s.done ? "取消完成" : "完成这一组", onclick: () => markDone(i, j) }, icon("check", "sm")),
      !s.done && it.sets.length > 1 ? h("button", { class: "live-x", type: "button", "aria-label": "删掉这一组", onclick: twoTap(() => dropSet(i, j)) }, icon("x", "xs"), h("span", { class: "arm-t" }, "删除")) : h("span", { class: "live-x" }));
  };
  // 中间的大数字点一下就能自己填（§178）：回车或点别处存，填得不对就还原
  const bigNum = (label, value, hot, range, onSet) => {
    const el = h("input", { type: "text", inputmode: range.dec ? "decimal" : "numeric", enterkeyhint: "done", autocomplete: "off",
      class: `step-in num${hot ? " hot" : ""}`, value: value == null ? "" : String(value), placeholder: "–", "aria-label": `${label}，点一下直接填` });
    el.addEventListener("focus", () => el.select());
    el.addEventListener("keydown", (e) => { if (e.key === "Enter") el.blur(); });
    el.addEventListener("change", () => {
      const v = typedNum(el.value, range);
      if (v == null || v === value) { el.value = value == null ? "" : String(value); return; }
      onSet(v);
    });
    return el;
  };
  // 摄像头看动作（§218）：盖在训练页上的全屏面板。数到的次数填进当前这一组，点"完成这组"照常打勾、开始休息
  let cam = null;  // {el, i, restEl, coach}
  const closeCam = () => {
    if (!cam) return;
    cam.coach?.stop(); cam.el.remove(); document.body.classList.remove("fc-on");
    window.removeEventListener("hashchange", closeCam);
    cam = null;
  };
  // i 不给：不选动作，直接开始数（§559），数完再选刚才练的是什么
  const openCam = async (i = null) => {
    closeCam();
    const it = i == null ? { exercise: "不选动作" } : L.items[i], hold = Boolean(it.timed);  // 计时动作（平板支撑）数秒、填秒数
    let held = null;  // 不选动作时数到的 {reps, look}
    const video = h("video", { playsinline: "", muted: "" }), canvas = h("canvas");
    const count = h("b", { class: "num" }, "0");
    const cue = h("div", { class: "fc-cue", hidden: true });
    const statusEl = h("div", { class: "fc-status", role: "status" }, "正在加载识别…");
    const fps = h("span", { class: "fc-fps" });
    const restEl = h("div", { class: "fc-rest" });
    const seg = h("div", { class: "fc-seg", role: "group", "aria-label": "语音提示" });
    const drawSeg = () => seg.replaceChildren(...[["mute", "静音"], ["count", "只报数"], ["cue", "报数加提醒"]].map(([k, t]) =>
      h("button", { type: "button", class: liveCam.mode === k ? "on" : "", "aria-pressed": String(liveCam.mode === k),
        onclick: () => { liveCam.mode = k; if (cam?.coach) cam.coach.voice.mode = k; drawSeg(); } }, t)));
    drawSeg();
    const doneBtn = h("button", { class: "btn block fc-done", type: "button", onclick: () => doneSet() }, icon("check", "sm"), i == null ? "做完了，选动作" : "完成这组");
    const el = h("div", { class: "fc", role: "dialog", "aria-label": `摄像头看动作：${it.exercise}` },
      h("div", { class: "fc-top" }, h("button", { class: "icon-btn", type: "button", "aria-label": "关掉摄像头", onclick: closeCam }, icon("x", "sm")),
        h("b", {}, it.exercise), fps),
      h("div", { class: "fc-stage" }, video, canvas, h("div", { class: "fc-big" }, count, h("small", {}, hold ? "秒" : "个")), cue),
      statusEl, restEl, seg, doneBtn,
      h("p", { class: "fc-note" }, "画面只在这台设备上处理，不上传"));
    document.body.append(el); document.body.classList.add("fc-on");
    cam = { el, i, restEl, coach: null };
    window.addEventListener("hashchange", closeCam);
    let cueT = null, words = {};
    const showCue = (text, bad) => {
      cue.textContent = text; cue.className = `fc-cue ${bad ? "bad" : "ok"}`; cue.hidden = false;
      clearTimeout(cueT); cueT = setTimeout(() => { cue.hidden = true; }, 1800);
    };
    const doneSet = () => {
      if (i == null) {
        cam?.coach?.finishSet();
        if (!held) { statusEl.textContent = "还没数到，做两三次再点"; return; }
        closeCam(); addMove(held);
        return;
      }
      const here = curPos();
      if (!here || here.i !== i) { closeCam(); return; }
      const n = cam?.coach ? cam.coach.finishSet() : 0;
      if (n) setVal(i, here.j, hold ? "seconds" : "reps", n);
      markDone(i, here.j);  // 次数还是空的会照常提示先填
      count.textContent = "0";
      const next = curPos();
      if (!next || next.i !== i) { statusEl.textContent = next && L.items[i].sets.some((x) => !x.done) ? `接着做${L.items[next.i].exercise}，先关掉摄像头` : "这个动作做完了，可以关掉摄像头"; doneBtn.hidden = true; }
      else if (next.j !== here.j) statusEl.textContent = `第 ${here.j + 1} 组记好了，休息完接着做`;
    };
    try {
      const { startCoach, RULES } = await import("/iron/formcheck.js");
      words = Object.fromEntries(RULES.map((r) => [r.id, r.cue]));
      const coach = await startCoach({ video, canvas, move: it.exercise, src: window.__fcSrc || null, on: {  // __fcSrc：自测时拿一段视频代替摄像头
        status: (t) => { statusEl.textContent = t; },
        fps: (n) => { fps.textContent = `${n} 帧/秒`; },
        event: (e) => {
          if (e.type === "rep") { count.textContent = String(e.n); const bad = liveCam.mode === "cue" && e.faults.length > 0; showCue(bad ? words[e.faults[0]] : `第 ${e.n} 个`, bad); }
          else if (e.type === "cue") { if (liveCam.mode === "cue") showCue(words[e.id], true); }
          else if (e.type === "tick") count.textContent = String(e.seconds);
          else if (e.type === "set" && i == null) {
            held = { reps: e.reps, look: e.look || "" };
            count.textContent = String(e.reps); statusEl.textContent = `${e.text}。点下面选刚才练的动作`;
          }
          else if (e.type === "set") {
            const here = curPos();
            if (here && here.i === i) { L.items[i].sets[here.j].look = e.look || ""; setVal(i, here.j, hold ? "seconds" : "reps", hold ? e.seconds : e.reps); }
            count.textContent = "0";
            statusEl.textContent = `${e.text}。${hold ? "秒数" : "次数"}填好了，没问题点「完成这组」`;
          }
        } } });
      if (cam?.el !== el) { coach.stop(); return; }  // 加载时已经关掉了
      coach.voice.mode = liveCam.mode;
      cam.coach = coach;
    } catch (err) { statusEl.textContent = err.message || "摄像头没打开"; statusEl.classList.add("error"); }
  };
  // 当前这一组（§104 需求 6）：动作图、一句要点、− / + 一档、一个大按钮
  const stepper = (label, value, unit, onDown, onUp, hot, pill = null, edit = null) => h("div", { class: "stepper" },
    h("div", { class: "step-label" }, h("span", {}, label), pill),
    h("button", { class: "step-btn", type: "button", "aria-label": `${label}减`, onclick: onDown }, "−"),
    h("span", { class: "step-val" }, edit ? bigNum(label, value, hot, edit.range, edit.set) : h("b", { class: `num${hot ? " hot" : ""}` }, value == null ? "–" : String(value)), h("small", {}, unit)),
    h("button", { class: "step-btn", type: "button", "aria-label": `${label}加`, onclick: onUp }, "+"));
  const focus = (it, i) => {
    const here = curPos();
    if (!here || here.i !== i) return null;
    const j = here.j, s = it.sets[j], move = lib?.exercises?.find((x) => x.name === it.exercise);
    const hot = s.weight_kg != null && it.plan_kg != null && s.weight_kg > it.plan_kg;
    // 次数旁的小标签：服务端给的是"目标 …""上次 …"或"计划 N 组 × 次数"（live.py），计划的只取次数
    const plan = /^计划/.test(it.target || "") ? String(it.target).match(/×\s*([^，,、）)]+)/)?.[1] : null;
    const target = plan ? `目标 ${plan}${/\d$/.test(plan) ? " 次" : ""}` : it.target || "";
    return h("div", { class: "live-focus" },
      h("span", { class: "tag coral lf-now" }, icon("timer", "xs"), `进行中 · ${liveSets.name(it, j)}`),
      h("div", { class: "lf-top" }, thumb(lib, it.exercise, "lf-img"),
        h("div", { class: "row-main" }, move?.cues?.[0] ? h("span", { class: "lf-cue" }, icon("info", "xs"), move.cues[0]) : null)),
      it.timed ? null : h("div", { class: "lf-steps" },
        stepper("重量", s.weight_kg, "公斤", () => setVal(i, j, "weight_kg", step(it, s.weight_kg, -1)), () => setVal(i, j, "weight_kg", step(it, s.weight_kg, 1)), hot,
          bestKg[it.exercise] ? h("span", { class: "tag green" }, `最近最佳 ${bestKg[it.exercise]} kg`) : null,
          { range: { max: 500, dec: true }, set: (v) => setVal(i, j, "weight_kg", v) }),
        stepper("次数", s.reps, "次", () => bump(i, j, "reps", -1), () => bump(i, j, "reps", 1), false,
          target ? h("span", { class: "tag" }, target) : null,
          { range: { max: 100 }, set: (v) => setVal(i, j, "reps", v) })),
      it.tip ? h("p", { class: "lf-tip" }, it.tip) : null,  // 没记过重量：怎么试出来（§229）
      pose.available && CAM_MOVES.has(it.exercise)  // 平板支撑这种计时的也能看（§219）
        ? h("button", { class: "btn ghost block fc-open", type: "button", onclick: () => openCam(i) }, icon("camera", "sm"), "摄像头看动作",
          null)
        : null,
      warn && warn.i === i ? h("div", { class: "lf-warn", role: "status" }, h("span", {}, warn.text),
        warn.back != null ? h("button", { class: "btn small warn-ok", type: "button", onclick: () => { okKg[i] = warn.w; warn = null; draw(); } }, "确定") : null,
        warn.back != null ? h("button", { class: "link warn-back", type: "button", onclick: () => { s.weight_kg = warn.back; warn = null; save(); draw(); } }, `改回 ${warn.back}`) : null) : null,
      h("button", { class: "btn block lf-done", type: "button", onclick: () => markDone(i, j) }, icon("check", "sm"), `完成${liveSets.name(it, j).replace(/\/\d+/, "")}`));
  };
  const pairLine = (i) => {  // 和挨着的动作交替做（§519）
    const m = liveSets.mate(L.items, i), next = L.items[i + 1];
    if (m >= 0) return h("button", { class: "link", type: "button", onclick: () => pairUp(i, false) }, `和${L.items[m].exercise}分开做`);
    return next && !L.items[i].cardio && !next.cardio ? h("button", { class: "link", type: "button", onclick: () => pairUp(i, true) }, `和${next.exercise}交替做`) : null;
  };
  const card = (it, i) => h("section", { class: `card live-card${it.sets.length && it.sets.every((s) => s.done) ? " all-done" : ""}${curPos()?.i === i ? " cur" : ""}` },
    h("div", { class: "live-head" },
      h("div", { class: "row-main" }, h("b", {}, it.exercise, it.sets.length && it.sets.every((s) => s.done) ? h("span", { class: "done-mark", "aria-label": "这个动作做完了" }, icon("check", "xs")) : null),
        it.target ? h("span", { class: "row-sub" }, it.target) : null,
        liveSets.mate(L.items, i) >= 0 ? h("span", { class: "row-sub" }, `和${L.items[liveSets.mate(L.items, i)].exercise}交替做`) : null),
      h("button", { class: "icon-btn", type: "button", "aria-label": "上移", onclick: () => move(i, -1), disabled: i === 0 }, icon("arrowUp", "xs")),
      h("button", { class: "icon-btn", type: "button", "aria-label": "下移", onclick: () => move(i, 1), disabled: i === L.items.length - 1 }, icon("arrowDown", "xs")),
      h("button", { class: "icon-btn live-drop", type: "button", "aria-label": "删掉这个动作", onclick: twoTap(() => dropItem(i)) }, icon("x", "xs"), h("span", { class: "arm-t" }, "删除"))),
    focus(it, i),
    warn && warn.i === i && curPos()?.i !== i ? h("p", { class: "lf-warn", role: "status" }, warn.text) : null,
    it.timed ? h("p", { class: "caption" }, it.cardio ? "有氧：填做了多少分钟，或点开始计时" : "计时动作：填秒数，或点计时") : null,
    it.timed ? h("div", { class: "live-timed" }, h("button", { class: `btn small${timing && timing.i === i ? "" : " ghost"}`, type: "button", onclick: () => { const j = it.sets.findIndex((s) => !s.done); if (j >= 0) (timing && timing.i === i ? markDone(i, timing.j) : toggleTiming(i, j)); } }, icon("timer", "sm"), timing && timing.i === i ? "停，记下这组" : "开始计时")) : null,
    h("div", { class: "set-list" }, it.sets.map((s, j) => row(it, i, s, j))),
    h("div", { class: "live-more" }, h("button", { class: "link", type: "button", onclick: () => addSet(i) }, icon("plus", "xs"), it.cardio ? "再加一段" : "加一组"),
      it.sets.some((s) => !s.done && liveSets.isMain(s)) ? h("button", { class: "link", type: "button", onclick: () => swapMove(i) }, icon("replace", "xs"), "换一个") : null,
      it.timed ? null : [h("button", { class: "link", type: "button", onclick: () => addSet(i, "warmup") }, "加热身组"), h("button", { class: "link", type: "button", onclick: () => addSet(i, "drop") }, "加递减组")],
      pairLine(i)));
  // 光现在该是什么样（§355）：有提醒或摄像头开着就停；休息退到底边、最后 3 秒涨上来；做组按估计用时变亮
  const glow = () => {
    const at = curPos(), it = at && L.items[at.i], c = calm() ? " calm" : "";
    if (!it || warn || cam) { fx.className = "live-fx"; return; }
    if (rest) { fx.className = `live-fx rest${c}${rest.end - Date.now() <= 3000 ? " rise" : ""}`; return; }
    const from = timing && timing.i === at.i ? timing.from : setFrom;
    const g = glowLevel((Date.now() - from) / 1000, it.sets[at.j].reps, it.timed ? it.goal_s : null, it.cardio);
    fx.style.setProperty("--i", String(g.i));
    fx.className = `live-fx work${c}${g.push ? " push" : ""}`;
  };
  const draw = () => {
    glow();
    const all = L.items.reduce((a, it) => a + it.sets.length, 0), done = L.items.reduce((a, it) => a + it.sets.filter((s) => s.done).length, 0);
    prog.hidden = !all;
    const at = curPos(), pct = all ? Math.round((done / all) * 100) : 0;
    prog.replaceChildren(h("div", { class: "lp-head" }, h("span", {}, `总进度：第 ${at ? at.i + 1 : L.items.length}/${L.items.length} 个动作`), h("b", {}, `已做 ${done}/${all} 组（${pct}%）`)),
      h("div", { class: "thin-bar" }, h("span", { style: `width:${pct}%` })));
    list.replaceChildren(...(L.items.length ? L.items.map(card) : [h("div", { class: "card live-none" }, h("p", { class: "muted" }, L.session ? "今天的计划里没有动作。" : "还没有动作，点下面的「加动作」。"))]));
  };
  const tick = () => {
    total.textContent = clock((Date.now() - t0) / 1000);
    stayOn.sync();
    if (cam) cam.restEl.textContent = rest ? `组间休息 ${clock((rest.end - Date.now()) / 1000)}` : "";
    const run = list.querySelector('[data-run="1"]');
    if (run && timing) run.textContent = clock((Date.now() - timing.from) / 1000);
    // 按秒做的有目标秒数：到点前 3 秒每秒短响，到点长响并振动（§343 需求 2），每一秒只响一次
    const goal = timing && L.items[timing.i]?.timed && !L.items[timing.i]?.cardio ? L.items[timing.i].goal_s : null;
    if (goal) {
      const left = goal - Math.floor((Date.now() - timing.from) / 1000);
      if (left >= 0 && left <= 3 && left !== timing.cue) {
        timing.cue = left;
        if (liveSound.on) { if (left === 0) beep(700, 1046); else beep(120); }
        if (left === 0) navigator.vibrate?.([200, 100, 200]);
      }
    }
    if (rest) {
      const left = (rest.end - Date.now()) / 1000;
      if (left <= 0) {
        rest = null; restBar.hidden = true; setFrom = Date.now();
        if (liveSound.on) beep();
        navigator.vibrate?.([200, 100, 200]);
        glow();
        return;
      }
      const sec = Math.ceil(left);  // 最后 3 秒每秒滴答一声（§355 需求 2），每一秒只响一次
      if (sec <= 3 && sec !== rest.cue) { rest.cue = sec; if (liveSound.on) chime("tick"); }
      const it = L.items[rest.i];
      const adj = (d) => { it.rest = Math.min(600, Math.max(15, it.rest + d)); rest.end += d * 1000; save(); tick(); };
      restBar.hidden = false;
      restBar.replaceChildren(h("div", { class: "lr-head" }, h("span", {}, h("i", { class: "dot green" }), "组间休息中"), h("b", {}, clock(left), h("small", {}, ` / ${clock(it.rest)}`))),
        h("div", { class: "lr-bar" }, h("b", { style: `width:${Math.max(0, Math.min(100, Math.round((1 - left / it.rest) * 100)))}%` })),
        h("div", { class: "live-rest-btns" },
          h("button", { class: "btn ghost small", type: "button", onclick: () => adj(-15) }, "−15 秒"),
          h("button", { class: "btn ghost small", type: "button", onclick: () => adj(15) }, "+15 秒"),
          h("button", { class: "btn ghost small", type: "button", onclick: () => { rest = null; restBar.hidden = true; setFrom = Date.now(); glow(); } }, "跳过休息")));
    }
    glow();
  };
  // 换一个（§536）：器材被占时换成能替的；做完的组留着，只算这一次
  const swapMove = async (i) => {
    const old = L.items[i], name = old.exercise;
    const box = h("div", { class: "pv-alt" }, h("p", { class: "muted" }, "正在找…"));
    const msg = h("p", { class: "error", role: "alert" });
    openSheet(`换掉${name}`, box, msg);
    let r;
    try { r = await api(`/iron/api/live/alternatives?exercise=${encodeURIComponent(name)}`); }
    catch (err) { box.replaceChildren(); msg.textContent = `换动作要联网。${err.message}`; return; }
    if (!r.alternatives.length) { box.replaceChildren(h("p", { class: "muted" }, "按你的器械和身体情况，没找到合适的。")); return; }
    const pick = async (to, b) => {
      b.disabled = true;
      const at = L.items.indexOf(old), before = structuredClone(old);
      if (at < 0 || !(await save(true))) { msg.textContent = "刚才的改动没存上，连上网再换。"; b.disabled = false; return; }
      try {
        const got = await api("/iron/api/live/swap", { method: "POST", body: JSON.stringify({ id: L.id, item: at, exercise: name, to }) });
        adoptLive(got.live); Object.assign(steps, got.steps); rest = null; timing = null; restBar.hidden = true; closeSheet(); draw();
        flash(h("span", {}, `换成${to}了 `, h("button", { class: "link", type: "button", onclick: () => undoSwap(before, to) }, "撤销")), 8000);
      } catch (err) { msg.textContent = err.message; b.disabled = false; }
    };
    box.replaceChildren(...r.alternatives.map((a) => h("div", { class: "pv-alt-row" }, thumb(lib, a.name, "pv-alt-pic"),
      h("div", { class: "pv-main" }, h("b", {}, a.name), h("small", {}, [a.same ? "练的地方一样" : "练的地方相近", a.equipment.join("、")].filter(Boolean).join("，")), a.last ? h("small", {}, a.last) : null),
      h("button", { class: "pv-alt-go", type: "button", "aria-label": `换成${a.name}`, onclick: (e) => pick(a.name, e.currentTarget) }, "换"))));
  };
  const undoSwap = (before, to) => {
    const k = L.items.findIndex((x) => x.exercise === to);
    if (k < 0 || L.items[k].sets.some((s) => s.done)) { flash("换上的已经做了一组，撤不了；可以再换一次。"); return; }
    const c = L.items.findIndex((x) => x.cut && x.exercise === before.exercise);
    L.items[k] = { ...before, pair: L.items[k].pair };
    if (c >= 0) L.items.splice(c, 1);
    timing = null; save(true); draw(); flash("换回来了");
  };
  // got：不选动作数完的那组（§559），选了动作就填进它没做的第一组，看一眼再点完成
  const addMove = async (got = null) => {
    const fill = (name) => {
      const it = L.items.findLast((x) => x.exercise === name && x.sets.some((s) => !s.done)), s = it?.sets.find((x) => !x.done);
      if (!s) return false;
      if (it.timed) flash("这个动作按时间记，次数没填");
      else { s.reps = got.reps; s.look = got.look; save(); flash(`${got.reps} 个填进${name}了，看一眼再点完成`); }
      return true;
    };
    const [lib, mine] = await Promise.all([exercises(), myMoves()]);  // 我的动作排在前面（§198）
    const all = [...mine.map((x) => ({ ...x, muscles: "" })), ...lib.exercises];
    const q = h("input", { type: "search", placeholder: "搜动作，比如卧推", "aria-label": "搜动作" });
    const box = h("div", { class: "rows" });
    const show = () => {
      const k = q.value.trim();
      box.replaceChildren(...all.filter((x) => !k || avMatch(x, k)).slice(0, 30).map((x) => pressable(h("div", { class: "row-item" },
        h("div", { class: "row-main" }, h("span", { class: "row-title" }, x.name, x.mine ? h("em", { class: "mine-tag" }, "我的") : null), h("span", { class: "row-sub" }, `${x.part} · ${x.equipment.slice(0, 2).join("、")}`))), async () => {
        if (got && fill(x.name)) { closeSheet(); draw(); return; }  // 已经在练的，填进去就行
        if (!(await save(true))) { flash("刚才的改动没存上，连上网再加动作。"); return; }  // 不然服务器回的整份会冲掉它
        try { const r = await api("/iron/api/live/items", { method: "POST", body: JSON.stringify({ exercise: x.name }) }); adoptLive(r.live); Object.assign(steps, r.steps); if (got) fill(x.name); closeSheet(); draw(); }
        catch (err) { flash(err.message); }
      })));
    };
    q.addEventListener("input", show); show();
    openSheet(got ? `刚才的 ${got.reps} 个，练的是什么` : "加动作", q, box);
  };
  const finish = () => {
    const doneSets = L.items.flatMap((it) => it.sets.filter((s) => s.done && s.kind !== "warmup").map((s) => [it, s]));
    const vol = doneSets.reduce((n, [it, s]) => n + (it.timed ? 0 : (s.weight_kg || 0) * (s.reps || 0)), 0);
    let rpe = null;
    const chips = h("div", { class: "rpe-pick" });
    const drawChips = () => chips.replaceChildren(...Array.from({ length: 10 }, (_, k) => h("button", { type: "button", class: rpe === k + 1 ? "on" : "", "aria-pressed": String(rpe === k + 1), onclick: () => { rpe = rpe === k + 1 ? null : k + 1; drawChips(); } }, String(k + 1))));
    drawChips();
    const st = stateBox();
    // 时长算到最后一组（§538），能改：最后拉伸了一会儿没记组，自己加上
    const len = liveMinutes(L.items, t0, Date.now());
    const mins = scrub(h("input", { type: "number", class: "live-in", inputmode: "numeric", min: "1", max: "300", value: String(len.minutes), "aria-label": "总时长几分钟，能改" }));
    const msg = h("p", { class: "error" });
    const sure = h("div", { class: "btn-row", hidden: true },
      h("span", { class: "muted" }, "放弃后这次不留记录，确定吗？"),
      h("button", { class: "btn danger small", type: "button", onclick: async () => { await api("/iron/api/live", { method: "DELETE" }); liveNow = null; closeSheet(); location.hash = `#${liveBack}`; } }, "确定放弃"));
    const body = h("div", { class: "sheet-stack" },
      h("div", { class: "live-sum" },
        h("div", {}, h("span", { class: "muted" }, "总时长（分钟）"), mins, len.late && doneSets.length ? h("small", { class: "muted" }, "按最后一组算") : null),
        ...[["动作", `${new Set(doneSets.map(([it]) => it.exercise)).size} 个`], ["组数", `${doneSets.length} 组`], ["总训练量", `${Math.round(vol)} 公斤`]]
          .map(([k, v]) => h("div", {}, h("span", { class: "muted" }, k), h("b", {}, v)))),
      h("div", {}, h("h3", {}, "这次感受（1 很轻松 … 10 到极限，可不选）"), chips),
      st.el,
      msg,
      !doneSets.length ? h("button", { class: "btn block", type: "button", onclick: () => { sure.hidden = false; sure.scrollIntoView?.({ block: "nearest" }); } }, "放弃本次")  // 一组没做：没东西可存，放弃就是主按钮（12-22）
      : h("button", { class: "btn block", type: "button", onclick: async () => {
        const minutes = Number(mins.value);
        if (!Number.isInteger(minutes) || minutes < 1 || minutes > 300) { msg.textContent = "总时长写 1 到 300 分钟"; mins.focus(); return; }
        clearTimeout(saveT);
        stamp();
        await putting;
        let over = false;
        try {  // 整次训练一起交：成了就是全的，没成就没结束（§517）
          const r = await api("/iron/api/live/finish", { method: "POST", body: JSON.stringify({ rpe, minutes, ...st.read(), ...whole(), started: L.started, session: L.session, ended: wallTime(Date.now()) }) });
          over = true; liveNow = null; cache.metrics = null; stayOn.stop();
          const warn = await st.attach(r.workout?.id);
          if (warn) flash(warn);
          const line = r.workout?.line || "";
          // 练完的卡（§92）：完成动效、数字数上来、破纪录、本周进度环涨上去，刚好达成本周目标时放彩带
          const c = r.workout?.celebrate || {}, wk = c.week || {}, prs = c.prs || [];
          const won = Boolean(wk.reached_now);
          const nums = [["总时长", r.summary.minutes || 0, " 分钟"], ["组数", doneSets.length, " 组"], ["总训练量", Math.round(vol), " 公斤"]];
          const cells = nums.map(([k, v, u]) => { const b = h("b", {}, calm() ? String(v) : "0"); return { el: h("div", {}, h("span", { class: "muted" }, k), h("span", {}, b, h("small", { class: "muted" }, u))), b, v }; });
          const rg = wk.planned ? ring(wk.before ?? wk.done, wk.planned) : null;
          body.replaceChildren(
            h("div", { class: "done-hero" }, h("div", { class: "cheer-burst" }, icon("check")),
              h("b", { class: "done-title" }, won ? "本周目标达成" : prs.length ? "破纪录了" : "练完了"),
              h("p", { class: "muted" }, line)),
            h("div", { class: "live-sum done-sum" }, ...cells.map((x) => x.el)),
            prs.length ? h("div", { class: "pr-list" }, ...prs.map((p) => h("div", { class: "pr-item" }, icon("trophy", "sm"),
              h("div", {}, h("b", {}, `${p.exercise} ${p.weight_kg}×${p.reps}`), h("small", { class: "muted" }, `以前 ${p.before_kg}×${p.before_reps}`))))) : null,
            rg ? h("div", { class: "done-week" }, rg, h("p", {}, won ? "这一练让本周目标刚好达成！" : wk.done >= wk.planned ? "本周目标已经达成，这一练是额外加分。" : `本周第 ${wk.done} 练，还差 ${wk.planned - wk.done} 练。`)) : null,
            r.workout?.id ? h("button", { class: "btn block", type: "button", onclick: () => shareSheet(r.workout.id) }, "晒一下") : null,  // §147
            h("a", { class: "btn ghost block", href: "#home", onclick: closeSheet }, "回首页"));
          cells.forEach((x) => countUp(x.b, x.v));
          if (rg) setTimeout(() => {
            rg.style.setProperty("--p", String(Math.min(1, wk.done / wk.planned)));
            rg.querySelector("b").textContent = String(wk.done);
            if (wk.done >= wk.planned) rg.classList.add("full");
          }, calm() ? 0 : 350);
          buzz(won || prs.length ? [40, 60, 40] : 25);
          if (won || prs.length) confetti();
        } catch (err) { msg.textContent = over ? err.message : `没存上，这次还没结束，连上网再点一次。${err.message}`; }
      } }, "保存这次训练"),
      doneSets.length ? h("button", { class: "link danger-link", type: "button", onclick: () => { sure.hidden = false; } }, "放弃本次") : null, sure);
    openSheet("结束训练", body);
  };

  view.replaceChildren(h("div", { class: "live" },
    h("div", { class: "chat-bar live-bar" }, back,
      h("div", { class: "who" }, h("span", { class: "live-clock" }, icon("timer", "sm"), total), h("span", {}, L.session ? `训练中 · ${L.session}` : "训练中")),
      sound, h("button", { class: "btn quiet small live-end", type: "button", onclick: finish }, icon("stop", "xs"), "结束训练")),
    prog, restBar, status, list, fx, cheer,
    // 按计划的训练动作已经带好了；只有自由训练能加动作（§133）
    !L.session ? h("button", { class: "btn ghost", type: "button", onclick: () => addMove() }, icon("plus", "sm"), "加动作") : null,
    !L.session && pose.available ? h("button", { class: "btn ghost", type: "button", onclick: () => openCam() }, icon("camera", "sm"), "直接开始数") : null));
  draw(); tick();
  liveTick = setInterval(tick, 500);
  stayOn.start(() => Boolean(cam));
}

// ---- 路由 ---------------------------------------------------------------------------------
// ---- 消息（spec [2026-10-23] §235）：顶栏铃铛进来，IronM 的消息和系统消息各一个页签，里面就是记录 ----
let bellAt = 0;
function setBell(n) {
  const num = $("bell-n"), a = $("bell");
  if (!num || !a) return;
  num.hidden = !n; num.textContent = n > 99 ? "99+" : String(n);
  a.setAttribute("aria-label", n ? `消息，${n} 条没看` : "消息");
}
// 铃铛上的数字：一分钟里最多问一次；点过确认、看过消息以后马上再问
async function refreshBell(force = false) {
  if (!store.get() || (!force && Date.now() - bellAt < 60000)) return;
  bellAt = Date.now();
  try { setBell((await api("/iron/api/messages/unread")).total); } catch { /* 读不到就不显示数字 */ }
}
const two = (n) => String(n).padStart(2, "0");
const msgDay = (iso) => { const d = new Date(iso); return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`; };
const msgTime = (iso) => { const d = new Date(iso); return `${two(d.getHours())}:${two(d.getMinutes())}`; };
const msgDayWord = (day, today) => {
  const gap = Math.round((new Date(`${today}T00:00:00`) - new Date(`${day}T00:00:00`)) / 86400000);
  return gap === 0 ? "今天" : gap === 1 ? "昨天" : md(day);
};
const MSG_TABS = [["coach", "IronM", "IronM 还没有给你发过消息。"], ["system", "系统", "还没有系统消息。"]];
const DECIDED = { accept: "已确认", later: "暂不", undo: "已撤销" };
// 一条调整改了什么（§240）：一次改了几处的（标题里"："带出、"；"分开）拆成几行；下次目标每个动作一行
function msgChanges(m) {
  if (m.lines?.length) return { title: m.title, lines: m.lines };
  const at = m.title.indexOf("：");
  const parts = at > 0 ? m.title.slice(at + 1).split("；").map((t) => t.trim()).filter(Boolean) : [];
  return parts.length > 1 ? { title: m.title.slice(0, at), lines: parts } : { title: m.title, lines: [] };
}
const decidedLine = (m) => (m.decided ? `${DECIDED[m.decided.decision] || "已处理"} · ${md(msgDay(m.decided.at))} ${msgTime(m.decided.at)}` : "");
let msgTab = "coach";
let msgSeen = { coach: null, system: null };  // 这次打开之前每个页签看到什么时候：之后的算没看过（§238）
// 一条消息（§253，取代 §236 的一行）：IronM 发来的一句话——左边头像，右边气泡；气泡里先是这件事（加粗）和理由，
// 下面按内容带一个"附件"：改了数的两根条、下次目标每个动作一张小卡、一次改了几处的一条一行；能撤回去的"不用这样调"；
// 点过的写选择和时间；最下面几点。没看过的气泡右上角一个点（§238）。点气泡看"它为什么这么做"；系统的有去处就点过去
// 改了数的：改之前写着数，标题里写了调高 / 调低多少（或改成多少），就能算出现在的数
function msgNumbers(m) {
  const b = String(m.before || "").match(/-?\d+(?:\.\d+)?/);
  if (!b) return null;
  const before = Number(b[0]), unit = String(m.before).slice(b.index + b[0].length).trim();
  const step = m.title.match(/(上调|下调|调高|调低|增加|减少|加|减)\s*(\d+(?:\.\d+)?)/);
  const to = m.title.match(/(?:改成|调到|调成|变成)\s*(\d+(?:\.\d+)?)/);
  const after = step ? (/下调|调低|减少|减/.test(step[1]) ? before - Number(step[2]) : before + Number(step[2])) : to ? Number(to[1]) : null;
  return after == null ? null : { before, after: Math.round(after * 10) / 10, unit };
}
const exPic = (name) => { const x = cache.exercises?.exercises?.find((e) => e.name === name); return x?.images?.[0]?.url || x?.gif?.url || ""; };
function msgAttach(m, ch, coach) {
  if (!coach) return null;
  const nums = msgNumbers(m);
  if (nums) {
    const top = Math.max(nums.before, nums.after) || 1;
    const bar = (word, v, now) => h("div", { class: "mc-bar" }, h("span", {}, word), h("i", { class: now ? "now" : "", style: `width:${Math.max(6, Math.round((v / top) * 100))}%` }), h("b", { class: "num" }, String(v)));
    return h("div", { class: "mc-att mc-chg", role: "img", "aria-label": `之前 ${nums.before}，现在 ${nums.after}${nums.unit}` }, bar("之前", nums.before, false), bar("现在", nums.after, true));
  }
  if (m.before) return h("p", { class: "mc-att mc-diff" }, "之前 ", h("s", {}, m.before), " → 现在 ", h("b", {}, ch.title));
  if (!ch.lines.length) return msgPlanAtt(m.title);
  const goals = ch.lines.map((t) => t.match(/^(.+?)\s+下次\s+(.+)$/));
  if (goals.every(Boolean)) {  // 下次目标：每个动作一张小卡，每行最多两张；理由（跟在后面括号里的）单独一行小字、能换行（§276）
    return h("div", { class: "mc-att mc-cards" }, goals.map(([, name, rest]) => {
      const cut = rest.indexOf("（"), what = (cut < 0 ? rest : rest.slice(0, cut)).replace(/公斤/g, "kg");
      const why = cut < 0 ? "" : rest.slice(cut + 1).replace(/）$/, ""), gone = why === "已解除";
      const pic = exPic(name);
      return h("div", { class: `mc-card${gone ? " gone" : ""}` }, h("span", { class: "mc-pic" }, pic ? h("img", { src: pic, alt: "", loading: "lazy" }) : icon("dumbbell", "sm")),
        h("b", { class: "num" }, what), h("small", {}, name), why ? h("p", {}, why) : null);
    }));
  }
  return h("ul", { class: "mc-att mc-lines" }, ch.lines.map((t) => h("li", {}, t)));
}
// 说到某次训练、某几天的（挪到周四、周三减一组）：那次训练的小人（亮它练的肌肉，按计划里的动作）和一周七格（说到的那几天标出来，
// 挪的写旧的划掉、新的亮）。计划里找不到这次训练就只放七格；连哪天都没说就不放（§253 补：负责人"怎么全是文字"）
const WEEK_WORDS = "一二三四五六日";
function msgPlanAtt(title) {
  const t = String(title || "");
  const days = [...t.matchAll(/周([一二三四五六日天])/g)].map((x) => WEEK_WORDS.indexOf(x[1] === "天" ? "日" : x[1]));
  const s = (planSessions || []).filter((x) => x.name && t.includes(x.name)).sort((a, b) => b.name.length - a.name.length)[0];
  if (!days.length && !s) return null;
  const moved = days.length > 1 && /挪到|换到|改到|移到|调到/.test(t);
  const strip = days.length ? h("div", { class: "mc-week", "aria-hidden": "true" }, [...WEEK_WORDS].map((w, i) =>
    h("i", { class: moved && i === days[0] ? "was" : days.includes(i) ? "on" : "" }, w))) : null;
  const fig = s ? bodyFigs(todayMuscles(s.items).main, "mc-figs") : null;
  return h("div", { class: "mc-att mc-plan" }, fig, h("div", { class: "mc-plan-r" },
    s ? h("b", {}, s.name, h("small", {}, ` · ${s.items.length} 个动作`)) : null, strip));
}
const SYS_ICON = { coach_failed: "alert", video_text: "play", video_plan: "play" };
function msgRow(m, tab) {
  const coach = tab === "coach";
  const ch = coach ? msgChanges(m) : { title: m.title, lines: [] };
  const why = coach ? (m.lines?.length ? "" : m.why) : m.text;  // 下次目标的理由已经跟在每个动作后面
  const sub = h("small", { class: "msg-result" }, coach ? decidedLine(m) : "");  // 他点过的：结果和时间（§237）
  const acts = h("div", { class: "msg-acts" });
  const seenAt = msgSeen[tab], read = Boolean(m.decided) || (seenAt != null && new Date(m.at) <= new Date(seenAt));
  const bub = h("div", { class: "mc-bub" },
    h("span", { class: "msg-dot", "aria-hidden": "true" }),
    h("p", { class: "mc-said" }, h("b", {}, ch.title), why ? h("span", {}, why) : null),
    msgAttach(m, ch, coach), sub, acts, h("time", { datetime: m.at }, msgTime(m.at)));
  // 圆点（§238）：没看过的橙色、出问题没看过的深黄，看过的和他操作过的不显示
  // 样式名用 nt-row：对话页的回答也叫 msg-row（头像加气泡），撞名会把对话里的头像挤没（11-18）
  const row = h("div", { class: `nt-row${read ? " read" : m.level === "warn" ? " warn" : ""}${m.decided ? " decided" : ""}` },
    coach ? mech(34) : h("span", { class: `mc-sys${m.level === "warn" ? " warn" : ""}`, "aria-hidden": "true" }, icon(SYS_ICON[m.kind] || "info", "sm")), bub);
  if (!coach) {
    if (m.link) { pressable(bub, () => { location.hash = m.link; }); acts.append(h("a", { class: "btn quiet small", href: m.link }, SYS_GO[m.kind] || "去看")); }
    return row;
  }
  pressable(bub, () => msgSheet(m));
  const undo = m.undo ? h("button", { class: "link mc-undo", type: "button", onclick: async (e) => {
    e.stopPropagation(); undo.disabled = true;
    try {
      await api("/iron/api/coach/decide", { method: "POST", body: JSON.stringify({ key: m.key, decision: "undo" }) });
      m.undo = false; m.decided = { decision: "undo", at: new Date().toISOString() };
      sub.textContent = decidedLine(m); row.className = "nt-row read decided"; undo.hidden = true; live.hidden = true; refreshBell(true);
    } catch (err) { undo.disabled = false; acts.append(h("small", { class: "error" }, err.message)); }  // 已经撤不了的：照实说
  } }, "不用这样调") : null;
  const live = h("small", { class: "mc-live", hidden: !undo }, "已经生效");
  acts.append(live, undo);  // 只有还撤得回去的才给按钮；只是通知的没有（§240）
  return row;
}
const SYS_GO = { video_text: "去看方案", video_plan: "去看方案", coach_failed: "去首页重试" };
// 按天分段（§253）：每天一个居中的小标签，从早到晚排，最新的在最下面（像对话）
function msgGroups(items, tab, today = msgDay(new Date().toISOString())) {
  const days = [];
  for (const m of [...items].sort((a, b) => new Date(a.at) - new Date(b.at))) {
    const d = msgDay(m.at);
    if (!days.length || days[days.length - 1][0] !== d) days.push([d, []]);
    days[days.length - 1][1].push(m);
  }
  return days.map(([d, rows]) => h("section", { class: "msg-day" }, h("h3", {}, h("span", {}, msgDayWord(d, today))), h("div", { class: "mc-list" }, rows.map((m) => msgRow(m, tab)))));
}
// IronM 的一条点开（§253）：头像、几点、状态；一条竖线串起来：看到了什么、改了什么、预期、后来的效果、你的选择（有才写）；
// 去相关页面（有去处才有）、不用这样调（还能撤才有）。出处的编号不显示（§29：内部留底，追问才说）
function msgSheet(m) {
  const ch = msgChanges(m), nums = msgNumbers(m);
  const changed = nums ? `${nums.before} → ${nums.after}${nums.unit ? ` ${nums.unit}` : ""}` : m.before ? `之前 ${m.before} → 现在 ${ch.title}` : ch.lines.join("；");
  const state = m.decided ? decidedLine(m) : m.undo ? "已经生效" : m.status === "confirm" ? "等你确认" : "";
  const steps = [["看到了什么", m.why], ["改了什么", changed], ["预期", m.expect], ["后来的效果", m.outcome], ["你的选择", decidedLine(m)]].filter(([, v]) => v);
  const out = h("p", { class: "muted", role: "status" });
  const undo = m.undo
    ? h("button", { class: "btn ghost block", type: "button", onclick: async () => {
      undo.disabled = true;
      try { await api("/iron/api/coach/decide", { method: "POST", body: JSON.stringify({ key: m.key, decision: "undo" }) }); m.undo = false; undo.hidden = true; out.textContent = "好的，已经恢复原来的安排。"; refreshBell(true); }
      catch (err) { undo.disabled = false; out.className = "error"; out.textContent = err.message; }
    } }, "不用这样调") : null;
  const go = m.link && m.go ? h("a", { class: "btn block", href: m.link, onclick: () => closeSheet() }, m.go) : null;
  openSheet(m.title,
    h("div", { class: "mc-who" }, mech(36), h("span", {}, h("b", {}, "IronM"), h("small", {}, [`${md(msgDay(m.at))} ${msgTime(m.at)}`, state].filter(Boolean).join(" · ")))),
    steps.length ? h("ol", { class: "mc-story" }, steps.map(([k, v]) => h("li", {}, h("small", {}, k), h("p", {}, v)))) : null,
    go || undo ? h("div", { class: "mc-btns" }, go, undo) : null, out);
}
async function messagesPage(view) {
  let r = await api("/iron/api/messages");
  exercises().then(() => draw()).catch(() => {});  // 下次目标的小卡要动作图、小人要动作练到的肌肉（§253）
  api("/iron/api/training").then((t) => { if (t?.plan) { planSessions = t.plan.sessions || []; draw(); } }).catch(() => {});
  const seg = h("div", { class: "seg seg-2 msg-seg", role: "tablist", "aria-label": "消息分类" });
  const list = h("div", { class: "msg-list" });
  const today = r.days?.[0] || msgDay(new Date().toISOString());  // 服务器的今天（§238：按服务器的本地日期算）
  let day = "", q = "", timer = 0, asked = 0;  // 选的日期、关键字（§239）；都空是今天和昨天
  const seen = {};
  msgSeen = { coach: r.coach.seen, system: r.system.seen };
  // 查一次：关键字、日期都按现在框里的；来晚了的结果不要（边输边查时前一次可能后到）
  const load = async () => {
    const ask = ++asked, qs = new URLSearchParams();
    if (q) qs.set("q", q);
    if (day) qs.set("day", day);
    try {
      const got = await api(`/iron/api/messages${qs.toString() ? `?${qs}` : ""}`);
      if (ask !== asked) return;
      r = { ...got, coach: { ...got.coach, unread: r.coach.unread }, system: { ...got.system, unread: r.system.unread } };
      draw();
    } catch (err) { flash(err.message); }
  };
  // 搜索框和日期放在页签下面一行（§239）；它们不跟着列表重画，输入时不丢焦点
  const find = h("input", { type: "search", placeholder: "搜消息，如 热量、深蹲", maxlength: "20", enterkeyhint: "search", "aria-label": "搜索消息" });
  find.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { q = find.value.trim(); load(); }, 350); });
  const pick = h("input", { type: "date", max: today, "aria-label": "按日期查消息", onchange: (e) => { day = e.target.value || ""; load(); } });
  const back = () => { clearTimeout(timer); q = ""; day = ""; find.value = ""; pick.value = ""; load(); };
  const empty = () => (q ? `没找到和「${q}」有关的消息` : day ? "那天没有消息" : "今天和昨天没有消息");
  const bar = h("div", { class: "msg-search", hidden: true }, h("label", { class: "msg-q" }, icon("search", "sm"), find), pick);
  // "搜"点了才出搜索框和日期（§253）；有关键字或日期时一直显示
  const toggle = h("button", { class: "msg-find", type: "button", "aria-label": "搜消息", "aria-expanded": "false", onclick: () => {
    bar.hidden = !bar.hidden && !q && !day; toggle.setAttribute("aria-expanded", String(!bar.hidden));
    if (!bar.hidden) find.focus?.();
  } }, icon("search", "sm"), "搜");
  let shownTab = null;
  const draw = () => {
    const box = r[msgTab], waiting = msgTab === "coach" ? box.pending : [];
    if (q || day) bar.hidden = false;
    seg.replaceChildren(...MSG_TABS.map(([k, w]) => h("a", { href: "#messages", role: "tab", class: msgTab === k ? "on" : "", "aria-selected": String(msgTab === k),
      onclick: (e) => { e.preventDefault(); msgTab = k; draw(); } }, w, r[k].unread ? h("b", { class: "msg-n" }, String(r[k].unread)) : null)), toggle);
    // 等他确认的就是最下面的一个气泡（§253）：列表里同一件事没点过的那条不再出现一次
    const asking = new Set(waiting.map((x) => x.key));
    const items = box.items.filter((m) => !(asking.has(m.key) && !m.decided));
    list.replaceChildren(
      q || day ? h("div", { class: "msg-on-day" }, h("b", {}, [q ? `「${q}」` : "", day ? md(day) : ""].filter(Boolean).join(" · ")),
        h("button", { class: "link", type: "button", onclick: back }, "回到今天和昨天")) : null,
      ...msgGroups(items, msgTab, today),
      !items.length && (q || day || !waiting.length) ? h("p", { class: "muted msg-empty" }, empty()) : null,  // 搜了、按日期查了没有的照实说
      waiting.length ? h("section", { class: "msg-day msg-pending" }, h("h3", {}, h("span", {}, "等你回")),
        h("div", { class: "mc-list" }, waiting.map((x) => h("div", { class: "nt-row mc-ask" }, mech(34), h("div", { class: "mc-bub" }, pendingRow(x, msgPlanAtt(x.title))))))) : null);
    if (shownTab !== msgTab && !q && !day && typeof window !== "undefined") {  // 打开、换页签时停在最下面（最新的）
      shownTab = msgTab;
      setTimeout(() => window.scrollTo(0, document.documentElement.scrollHeight), 60);
    }
    if (!seen[msgTab]) {  // 打开哪个页签，那个页签就算看过：数字消掉（要确认的照样算）；圆点这次照旧，下次进来就是绿的
      seen[msgTab] = true;
      const tab = msgTab;
      api("/iron/api/messages/seen", { method: "POST", body: JSON.stringify({ tab }) })
        .then(() => { r[tab].unread = tab === "coach" ? r.coach.pending.length : 0; refreshBell(true); draw(); }).catch(() => {});
    }
  };
  draw();
  view.append(seg, bar, list);
}

// ---- 体态评估（spec [2026-10-23] §421、§348、§350）：传照片直接出分，逐项看原因和建议 ----------------------
// 照片、视频、关节点只在这台设备上处理；这次拍的画面留在内存里（刷新就没了），结果页拿来画量的线
const postureStills = new Map();
// 只留最新一次的照片：手机内存有限，新的一次进来先把旧的释放掉
function keepStills(id, stills) {
  for (const old of postureStills.values()) for (const v of ["front", "side", "back"]) old[v]?.bitmap?.close?.();
  postureStills.clear();
  postureStills.set(id, stills);
}
const PZ_BAND = { ok: "常见范围", near: "接近边界", watch: "值得留意", far: "明显偏离" };
const PZ_TONE = { far: "attention", watch: "attention", near: "", ok: "good" };
// 喝水（§448）：一行入口（今天页、记录页）；整页在 water.js 里，和体态分析一样按需加载
function waterRow(w, named = true) {
  if (!w) return null;
  const pct = Math.min(100, Math.round((w.total / Math.max(1, w.goal)) * 100));
  return h("a", { class: "card wt-row", href: "#water" }, icon("droplet", "sm"),
    h("span", { class: "mm" }, named ? h("b", {}, "喝水") : null, h("span", { class: "num" }, w.total >= w.goal ? `今天 ${w.total} 毫升 · 够了` : `今天 ${w.total} / ${w.goal} 毫升`)),
    h("span", { class: "wt-bar", "aria-hidden": "true" }, h("i", { style: `width:${pct}%` })), icon("chevron", "xs"));
}
function waterSheet(title, text, goal) {
  if (!goal) { openSheet(title, h("p", { class: "muted" }, text)); return; }
  const input = scrub(h("input", { type: "number", inputmode: "numeric", min: "500", max: "6000", step: "50", value: String(goal.value), "aria-label": "每天目标（毫升）" }));
  const msg = h("p", { class: "muted", role: "status" }, `按膳食指南默认 ${goal.fallback} 毫升`);
  const go = async (ml) => {
    try { await goal.save(ml); closeSheet(); } catch (err) { msg.textContent = err.message; }
  };
  openSheet(title, h("label", { class: "wt-goal-in" }, input, h("span", {}, "毫升")), msg,
    h("button", { class: "btn block", type: "button", onclick: () => { const v = Number(input.value); if (v >= 500 && v <= 6000) go(v); else msg.textContent = "要在 500 到 6000 毫升之间"; } }, "保存"),
    h("button", { class: "btn ghost block", type: "button", onclick: () => go(null) }, "用默认的"));
}
async function waterRoute(view) {
  const m = await import("/iron/water.js");
  await m.waterPage(view, { api, sheet: waterSheet, back: () => { if (history.length > 1) history.back(); else location.hash = "#record"; } });
}

const pzModule = () => import("/iron/posture.js");

function postureCard(data) {
  const latest = data?.latest, go = () => { location.hash = "#posture"; };
  if (!latest) {
    return h("button", { class: "card pz-card", type: "button", onclick: go },
      h("div", { class: "pz-card-main" }, h("b", {}, "体态分析"), h("span", { class: "muted" }, "站着拍正面、侧面，看 11 项体态")),
      h("span", { class: "btn small" }, "开始"));
  }
  const c = latest.counts || {};
  const bits = [c.far ? `明显偏离 ${c.far} 项` : "", c.watch ? `值得留意 ${c.watch} 项` : ""].filter(Boolean).join("、");
  return h("button", { class: "card pz-card", type: "button", onclick: go },
    h("div", { class: "pz-card-main" }, h("b", {}, "体态分析"), h("span", { class: "muted" }, `${md(latest.taken_at)} · ${bits || "评上的都在常见范围"}`)),
    h("span", { class: "pz-total" }, h("b", {}, latest.total ?? "—"), h("small", {}, latest.total == null ? "没出总分" : `按 ${latest.n} 项算`)),
    icon("chevron", "sm"));
}

async function posturePage(view, sub, id) {
  if (sub === "r" && id) return postureResult(view, id);
  if (sub === "how" && id) return postureHow(view, id);
  const data = await api("/iron/api/posture");
  if (sub === "shoot" || !data.latest) return postureShoot(view, data);
  const l = data.latest;
  view.append(section("最近一次", more("看结果", `#posture/r/${l.id}`),
    h("a", { class: "card pz-card", href: `#posture/r/${l.id}` },
      h("div", { class: "pz-card-main" }, h("b", {}, md(l.taken_at)), h("span", { class: "muted" }, l.total == null ? "评上的项不到一半，没出总分" : `按 ${l.n} 项算`)),
      l.total == null ? null : h("span", { class: "pz-total" }, h("b", {}, l.total))),
    h("a", { class: "btn block", href: "#posture/shoot" }, "再拍一次")));
  const row = (x) => h("div", { class: "row-item" },
    h("a", { class: "row-main pz-link", href: `#posture/r/${x.id}` }, h("span", { class: "row-title" }, `${md(x.taken_at)} ${new Date(x.taken_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}`), h("span", { class: "row-sub" }, x.total == null ? "没出总分" : `${x.total} 分 · 按 ${x.n} 项算`)),
    twoStep("删掉", "删掉这次结果？删了不能恢复", async (b) => {
      try { await api(`/iron/api/posture/${encodeURIComponent(x.id)}`, { method: "DELETE" }); flash("删掉了"); render(); }
      catch (err) { b.textContent = err.message; }
    }, "btn quiet small"));
  const scored = data.history.filter((x) => x.total != null), blank = data.history.filter((x) => x.total == null);
  view.append(section("历次", null, h("div", { class: "card" }, h("div", { class: "rows" }, scored.map(row)),
    blank.length ? h("details", { class: "pz-blank" }, h("summary", {}, `另有 ${blank.length} 次没出总分`), h("div", { class: "rows" }, blank.map(row))) : null)));
}

// 传照片（默认）：选完直接出分；现场拍、传视频在下面一行
function postureShoot(view, data) {
  const msg = h("p", { class: "muted pz-msg", role: "status" });
  const bad = h("ul", { class: "pz-bad" });
  const preg = data.sex === "female" ? h("input", { type: "checkbox" }) : null;
  const input = h("input", { type: "file", accept: "image/*", multiple: true, class: "sr-only" });
  const pick = h("label", { class: "btn block" }, input, "选照片");
  input.addEventListener("change", async () => {
    const files = [...input.files].slice(0, 3); input.value = "";
    if (!files.length) return;
    bad.replaceChildren(); msg.className = "muted pz-msg"; msg.textContent = "正在看照片…";
    try {
      const pz = await pzModule();
      const got = await pz.analysePhotos(files);
      bad.replaceChildren(...got.rejected.map((x) => h("li", {}, `${x.name}：${x.why}`)));
      const views = Object.keys(got.views);
      if (!views.length) { msg.className = "error pz-msg"; msg.textContent = "没有能用的照片，照下面的原因再拍"; return; }
      const payload = pz.buildPayload({ source: "photo", tilt: "frame", stands: [got.readings], notDone: got.notDone, pregnant: Boolean(preg?.checked),
        captures: views.map((v) => ({ view: v, kind: "natural", frames: 1, roll: null, stands: 1 })) });
      msg.textContent = "正在打分…";
      const r = await api("/iron/api/posture", { method: "POST", body: JSON.stringify(payload) });
      keepStills(r.id, { ...Object.fromEntries(views.map((v) => [v, { ...got.views[v].still, lines: got.views[v].lines }])), rejected: got.rejected });
      location.hash = `#posture/r/${r.id}`;
    } catch (err) { msg.className = "error pz-msg"; msg.textContent = err.message; }
  });
  view.append(section("体态分析", null, h("div", { class: "card pz-shoot" },
    h("p", {}, "传正面、侧面站姿照片，背面可选"),
    h("p", { class: "muted" }, "照片只在手机上处理，不上传"),
    preg ? h("label", { class: "pz-check" }, preg, "孕期或产后一年内") : null,
    pick, msg, bad,
    h("p", { class: "pz-alt" }, "也可以",
      h("button", { class: "link", type: "button", onclick: () => postureLive("live", preg) }, "现场拍"), "或",
      h("button", { class: "link", type: "button", onclick: () => postureLive("video", preg) }, "传视频")))));
}

// 现场拍（每面站两次）、传视频（每面一段）：正面 → 侧面 → 背面（可跳过）→ 可选尽量站直
async function postureLive(mode, preg) {
  const pz = await pzModule();
  if (mode === "live") await pz.askMotion();  // 要在点的那一下请求重力权限（iPhone）
  const video = h("video", { muted: true, playsinline: true }), canvas = h("canvas");
  const title = h("b", {}), status = h("p", { class: "fc-status", role: "status" }), act = h("div", { class: "pz-acts" });
  const el = h("div", { class: "fc", role: "dialog", "aria-label": "体态分析" },
    h("div", { class: "fc-top" }, h("button", { class: "icon-btn", type: "button", "aria-label": "关掉", onclick: () => close() }, icon("x", "sm")), title),
    h("div", { class: "fc-stage" }, video, canvas), status, act,
    h("p", { class: "fc-note" }, "画面只在这台设备上处理，不上传，只存数字"));
  let run = null;
  const close = () => { run?.stop?.(); el.remove(); document.body.classList.remove("fc-on"); window.removeEventListener("hashchange", close); };
  document.body.append(el); document.body.classList.add("fc-on"); window.addEventListener("hashchange", close);
  const NAMES = { front: "正面", side: "侧面", back: "背面" };
  const waitButtons = (...btns) => new Promise((ok) => act.replaceChildren(...btns.map(([label, v, cls = "btn"]) => h("button", { class: cls, type: "button", onclick: () => ok(v) }, label))));
  const fileOf = () => new Promise((ok) => {
    const input = h("input", { type: "file", accept: "video/*", class: "sr-only", onchange: () => ok(input.files[0] || null) });
    act.replaceChildren(h("label", { class: "btn" }, input, "选视频"), h("button", { class: "btn ghost", type: "button", onclick: () => ok(null) }, "跳过"));
  });
  const once = async (view, kind, baseRatio) => {
    if (mode === "video") {
      const file = await fileOf();
      if (!file) return null;
      status.textContent = "正在看视频…"; act.replaceChildren();
      const r = await pz.analyseStandVideo({ file, view, video, canvas, on: { status: (t) => { status.textContent = t; } } });
      if (r.error) { status.textContent = r.error; return once(view, kind, baseRatio); }
      return r;
    }
    run = await pz.startStand({ video, canvas, view, kind, baseRatio, on: { status: (t) => { status.textContent = t; } } });
    act.replaceChildren();
    return run.done;
  };
  try {
    const stands = [{}, {}], captures = [], stills = {}, upright = {};
    let baseRatio = null, rolls = [];
    for (const view of ["front", "side", "back"]) {
      title.textContent = NAMES[view];
      status.textContent = view === "side" ? "侧身对着手机站，全身入镜" : view === "back" ? "背对手机站，全身入镜" : "正对手机站，全身入镜，手臂放下";
      // 传视频时直接给"选视频""跳过"（在 once 里），现场拍才多一步"开始"
      const go = mode === "video" ? true : await waitButtons(["开始", true], ...(view === "back" ? [["跳过", false, "btn ghost"]] : []));
      if (!go) continue;
      const a = await once(view, "natural", baseRatio);
      if (!a) continue;
      if (view === "front" && a.ratio) baseRatio = a.ratio;
      stands[0][view] = a; stills[view] = a.still; if (a.roll != null) rolls.push(a.roll);
      let n = 1;
      if (mode === "live") {
        status.textContent = "走开两步，再回来站好";
        await waitButtons(["好了，再站一次", true]);
        const b = await once(view, "natural", baseRatio);
        if (b) { stands[1][view] = b; n = 2; }
      }
      captures.push({ view, kind: "natural", frames: a.frames, roll: a.roll ?? null, stands: n });
    }
    if (!captures.length) { close(); return; }
    title.textContent = "尽量站直";
    status.textContent = "想看看用力能不能摆正，可以再拍一次尽量站直";
    if (await waitButtons(["再拍一次尽量站直", true], ["跳过，看结果", false, "btn ghost"])) {
      for (const view of ["front", "side"].filter((v) => stands[0][v])) {
        title.textContent = `尽量站直 · ${NAMES[view]}`;
        const u = await once(view, "upright", baseRatio);
        if (!u) continue;
        for (const [id, x] of Object.entries(u.readings)) upright[id] = x.value;
        captures.push({ view, kind: "upright", frames: u.frames, roll: u.roll ?? null, stands: 1 });
      }
    }
    status.textContent = "正在打分…"; act.replaceChildren();
    const merged = stands.filter((s) => Object.keys(s).length).map((s) => pz.mergeViews(s));
    const notDone = Object.assign({}, ...merged.map((m) => m.notDone));
    const payload = pz.buildPayload({ source: mode, tilt: mode === "live" && rolls.length ? "gravity" : "frame",
      captures, stands: merged.map((m) => m.readings), upright, notDone, pregnant: Boolean(preg?.checked) });
    const r = await api("/iron/api/posture", { method: "POST", body: JSON.stringify(payload) });
    keepStills(r.id, stills);
    close();
    location.hash = `#posture/r/${r.id}`;
  } catch (err) {
    status.textContent = err.message;
    act.replaceChildren(h("button", { class: "btn ghost", type: "button", onclick: () => close() }, "关掉"));
  }
}

// 局部放大图：照片上量的那条线附近裁一块，画上线（只在这次拍完、照片还在内存里时有）
function pzShot(still, line, w = 96, hgt = 120) {
  if (!still?.bitmap || !line) return null;
  const lines = Array.isArray(line[0][0]) ? line : [line];  // 一条折线，或几条（两条腿）
  const xs = lines.flat().map((p) => p[0]), ys = lines.flat().map((p) => p[1]);
  const pad = Math.max(60, (Math.max(...xs) - Math.min(...xs) + Math.max(...ys) - Math.min(...ys)) * 0.35);
  let x0 = Math.min(...xs) - pad, y0 = Math.min(...ys) - pad, cw = Math.max(...xs) - x0 + pad, ch = Math.max(...ys) - y0 + pad;
  const k = Math.max(cw / w, ch / hgt); cw = w * k; ch = hgt * k;  // 保持比例
  x0 = Math.max(0, Math.min(still.width - cw, x0)); y0 = Math.max(0, Math.min(still.height - ch, y0));
  const c = h("canvas", { class: "pz-shot", width: String(w * 2), height: String(hgt * 2), "aria-hidden": "true" });
  const ctx = c.getContext("2d");
  ctx.drawImage(still.bitmap, x0, y0, cw, ch, 0, 0, w * 2, hgt * 2);
  const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "red";
  ctx.lineJoin = ctx.lineCap = "round";
  for (const [color, width] of [["#fff", 8], [accent, 4]]) {  // 白边垫底：画在橙色肌肉上也看得见
    ctx.strokeStyle = color; ctx.lineWidth = width;
    for (const one of lines) {
      ctx.beginPath();
      one.forEach(([x, y], i) => { const X = ((x - x0) / cw) * w * 2, Y = ((y - y0) / ch) * hgt * 2; if (i) ctx.lineTo(X, Y); else ctx.moveTo(X, Y); });
      ctx.stroke();
    }
  }
  return c;
}

// 这次拍的整张小图（不画线）
function pzThumb(still) {
  const W = 96, H = 144, c = h("canvas", { class: "pz-thumb", width: String(W), height: String(H), "aria-hidden": "true" });
  const k = Math.min(W / still.width, H / still.height), w = still.width * k, hh = still.height * k;
  c.getContext("2d").drawImage(still.bitmap, (W - w) / 2, (H - hh) / 2, w, hh);
  return c;
}

function pzRing(total) {
  const p = total == null ? 0 : total / 100;
  return h("div", { class: "pz-ring", style: `--p:${p}`, role: "img", "aria-label": total == null ? "没出总分" : `总分 ${total}` },
    h("b", {}, total ?? "—"), h("small", {}, "总分"));
}

async function postureResult(view, id) {
  const data = await api(`/iron/api/posture/${encodeURIComponent(id)}`);
  const r = data.rescored || data.result, stills = postureStills.get(String(id)) || {};
  const pz = Object.keys(stills).length ? await pzModule() : null;
  const diff = r.total != null && r.last_total != null ? r.total - r.last_total : null;
  const c = r.counts;
  const meta = [
    r.minor ? "未满 18 岁只看读数、不打分" : r.total == null ? `评上的项不到一半，没出总分${r.missing.length ? `（缺${r.missing.join("、")}）` : ""}` : `按 ${r.n} 项算`,
    diff ? `比上次${diff > 0 ? "高" : "低"} ${Math.abs(diff)} 分` : diff === 0 ? "和上次一样" : "",
    [c.far ? `明显偏离 ${c.far} 项` : "", c.watch ? `值得留意 ${c.watch} 项` : "", c.near ? `接近边界 ${c.near} 项` : ""].filter(Boolean).join("、"),
  ].filter(Boolean);
  const thumbs = ["front", "side", "back"].filter((v) => stills[v]?.bitmap).map((v) => pzThumb(stills[v]));
  view.append(h("div", { class: "pz-top" }, pzRing(r.minor ? null : r.total),
    h("div", { class: "pz-meta" }, meta.map((t) => h("p", {}, t)), thumbs.length ? h("div", { class: "pz-thumbs" }, thumbs) : null)));
  if (r.unsteady?.length) view.append(h("p", { class: "pz-flag" }, `${r.items.filter((x) => r.unsteady.includes(x.id)).map((x) => x.name).join("、")}两次站得不一样，建议再拍一次`));
  if (r.note) view.append(h("p", { class: "pz-flag" }, r.note));
  for (const x of stills.rejected || []) view.append(h("p", { class: "pz-flag" }, `${x.name} 没用上：${x.why}`));
  const scored = r.items.filter((x) => x.status === "done" || x.status === "no_score");
  const off = scored.filter((x) => x.band !== "ok").sort((a, b) => (a.score ?? 0) - (b.score ?? 0) || a.id.localeCompare(b.id));
  const slots = {};
  const card = (x) => {
    const still = stills[x.view] || (x.view === "front" ? stills.back : null);
    const line = still ? (still.lines?.[x.id] || pz?.lineFor(x.id, still.lm, still, still.view)) : null;
    slots[x.id] = h("div", { class: "pz-advice" });
    const last = x.last ? (x.last.same ? "没有明显变化" : `上次 ${x.last.score} 分`) : "";
    return h("div", { class: "card pz-item" }, pzShot(still, line),
      h("div", { class: "pz-bd" },
        h("div", { class: "pz-hd" }, h("b", {}, x.name), chip(PZ_BAND[x.band], PZ_TONE[x.band]), x.score != null ? h("span", { class: "pz-sc" }, x.score) : null),
        h("p", { class: "pz-rd" }, "你的读数 ", h("em", {}, x.shown), ` · ${x.ref.range}`),
        x.reasons?.[0] ? h("p", {}, x.reasons[0]) : null,
        x.reasons?.[1] ? h("p", { class: "pz-cause" }, x.reasons[1]) : null,
        x.upright ? h("p", { class: "pz-cause" }, x.upright.habit ? "用力能摆正，多半是习惯" : "用力也摆不正") : null,
        last ? h("p", { class: "pz-tr" }, last) : null,
        slots[x.id]));
  };
  if (off.length) view.append(section("要看的", h("span", { class: "muted" }, `${off.length} 项`), off.map(card)));
  const ok = scored.filter((x) => x.band === "ok");
  if (ok.length) view.append(section("在常见范围", h("span", { class: "muted" }, `${ok.length} 项`),
    h("div", { class: "card" }, ok.map((x) => h("div", { class: "pz-mini" }, h("span", {}, x.name), h("span", { class: "muted" }, x.shown), x.score != null ? h("b", { class: "pz-sc" }, x.score) : null)))));
  const rest = r.items.filter((x) => x.status === "describe" || x.status === "not_done");
  if (rest.length) view.append(section("不打分", null, h("div", { class: "card" },
    rest.map((x) => h("div", { class: "pz-mini" }, h("span", {}, x.name), h("span", { class: "muted" }, x.text || `没评：${x.reason}`))))));
  view.append(h("div", { class: "pz-foot" },
    h("button", { class: "btn block", type: "button", onclick: () => askCoach(`帮我看看这次体态评估\n${data.report}`) }, "交给 IronM 点评"),
    h("a", { class: "btn ghost block", href: `#posture/how/${encodeURIComponent(id)}` }, "分数怎么算"),
    h("p", { class: "muted pz-note" }, "按手机照片估算，不是医学诊断")));
  if (off.length) postureAdvice(id, slots, data.advice);
}

// 每个偏了的项一条建议：他自己的模型写，写一次就存下（§421 需求 12）
async function postureAdvice(id, slots, have, retry = false) {
  const boxes = Object.values(slots);
  const put = (make) => boxes.forEach((b) => b.replaceChildren(make()));
  if (!have) {
    put(() => h("p", { class: "muted" }, "建议生成中…"));
    try { have = (await api(`/iron/api/posture/${encodeURIComponent(id)}/advice${retry ? "?retry=1" : ""}`, { method: "POST" })).advice; }
    catch (err) {
      if (err.noModel) put(() => h("p", { class: "muted" }, "填了自己的模型才有建议 ", h("button", { class: "link", type: "button", onclick: () => modelSheet(() => postureAdvice(id, slots, null, retry)) }, "去填模型")));
      else put(() => h("p", { class: "muted" }, "建议没生成好 ", h("button", { class: "link", type: "button", onclick: () => postureAdvice(id, slots, null, retry) }, "重试")));
      return;
    }
  }
  const lib = await exercises().catch(() => null);
  for (const [key, box] of Object.entries(slots)) {
    const a = have[key];
    if (!a) {  // 模型漏写或被滤掉的项：可以再要一次，只补这几项（§421 需求 12）
      box.replaceChildren(h("p", { class: "muted" }, "这一项建议没写好 ", h("button", { class: "link", type: "button", onclick: () => postureAdvice(id, slots, null, true) }, "重试")));
      continue;
    }
    const names = (a.moves || []).map((m) => m.name).filter(Boolean);
    const parts = names.length ? a.text.split(new RegExp(`(${names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`)) : [a.text];
    box.replaceChildren(h("p", { class: "pz-tip" }, h("b", {}, "建议 "), parts.map((t) => {
      const m = (a.moves || []).find((x) => x.name === t), ex = m && lib?.exercises?.find((e) => e.id === m.id);
      return ex ? h("button", { class: "link", type: "button", onclick: () => exerciseSheet(ex, lib.note, new Set(), false, () => {}) }, t) : t;
    })));
  }
}

function pzLineText(ref, unit, id) {
  if (id === "P04") return `${Math.round((ref.center + ref.t2) * 100)}%`;
  if (id === "P09") return `${num(ref.center - ref.t2)}–${num(ref.center + ref.t2)} 以外`;
  return `${num(ref.center + ref.t2)}${unit}`;
}

async function postureHow(view, id) {
  const data = await api(`/iron/api/posture/${encodeURIComponent(id)}`);
  const r = data.rescored || data.result;
  view.append(section("分数怎么算", null, h("div", { class: "card pz-how" },
    h("p", {}, "每项按离理想值多远算：正好是 100 分，到常见范围边上 80 分，到值得留意线 60 分，再往外最低 0 分。"),
    h("p", {}, `总分是评上的项平均；评上的不到一半不出总分。参考值是 IronM 自己定的（${r.version}）。`),
    h("p", { class: "muted" }, "按手机照片估算，不是医学诊断"))));
  const rows = r.items.filter((x) => x.ref).map((x) => h("div", { class: "pz-mini pz-ref" },
    h("b", {}, x.name),
    h("span", {}, `${x.ref.range} · 留意线 ${pzLineText(x.ref, x.unit, x.id)}`),
    h("span", { class: "muted" }, `${x.ref.source_kind} · 误差约 ±${x.id === "P04" ? `${Math.round(x.ref.sem * 100)}%` : `${num(x.ref.sem)}${x.unit}`}`)));
  view.append(section("每项的参考值", null, h("div", { class: "card" }, rows),
    h("p", { class: "muted pz-note" }, "脚尖朝向、重心只描述不打分；背部明显不对称这一版先不评；骨盆旋转需要三维设备。")));
}

const PAGES = {
  home: { title: "今天", render: homePage, skeleton: [44, 300, 260] },  // 日期写在页里那一行（§175）
  plan: { title: "训练计划", tab: "home", render: trainPlan, skeleton: [60, 420] },
  atlas: { title: "图鉴", render: atlas, skeleton: [44, 60, 420] },
  rank: { title: "排行榜", tab: "atlas", render: rankPage, skeleton: [44, 60, 420] },
  record: { title: "记录", render: record, skeleton: [44, 260, 200] },
  messages: { title: "消息", tab: "home", render: messagesPage, skeleton: [44, 80, 80, 80] },  // §235
  me: { title: "我", tab: "none", render: me, skeleton: [120, 200, 320] },
  body: { title: "身体数据", tab: "record", render: body, skeleton: [120, 320, 320] },
  posture: { title: "体态分析", tab: "record", render: posturePage, skeleton: [120, 320] },  // §421
  water: { title: "喝水", full: true, render: waterRoute },  // §448
  chat: { title: "IronM", full: true, tabs: true, render: chatPage },  // 底栏一直在（§175）
  live: { title: "训练中", full: true, render: livePage },
  welcome: { title: "完善资料", full: true, render: welcomePage },  // 新注册的先到这里（§174）
  privacy: { title: "隐私政策", full: true, render: (v) => legalPage(v, "privacy") },  // §180
  terms: { title: "用户协议", full: true, render: (v) => legalPage(v, "terms") },
};
// 旧地址跳到新位置（§121 需求 1）
function moved(name, sub, rest) {
  const tail = (xs) => (xs.length ? `/${xs.join("/")}` : "");
  if (name === "data") return "#body";
  if (name === "moves") return "#atlas/moves";
  if (name === "food") return "#home/eat";
  if (name === "train") return sub === "log" ? "#record/timeline" : sub === "moves" ? "#atlas/moves" : "#plan";
  if (name === "record" && sub === "log") return "#record/timeline";  // 原训练轨迹 → 训练时间线（§139）
  // 榜单都搬进排行榜（§161）：原来夯榜、图鉴里各个榜单标签和条目详情的地址跳过去
  const rk = (xs) => `#rank${tail(xs.filter((x) => x != null && x !== ""))}`;
  if (name === "tier") return rk([sub, ...rest]);
  if ((name === "me" || name === "record") && sub === "tier") return rk(rest);
  if (name === "atlas" && sub === "recipes") return "#atlas/food/recipes";
  if (name === "atlas" && sub === "tier") return rk(rest);
  if (name === "atlas" && sub === "moves" && rest[0] === "rank") return rk(["move", rest[1] ? `p:${rest[1]}` : ""]);
  if (name === "atlas" && sub === "moves" && rest[0] === "gear") return "#rank/gear";
  if (name === "atlas" && sub === "moves" && rest[0] === "machines") return "#atlas/machines";  // 器械成了大标签（§175）
  if (name === "atlas" && sub === "food" && ["meal", "supplement", "protein"].includes(rest[0])) return `#rank/${rest[0]}`;
  if (name === "me" && sub) return "#me";
  return "";
}
// 底下一层的页：页头写页名、左边返回（§434）。底栏五格的首页只露背景
const UP = { "home/eat-plan": ["#home/eat", "饮食计划"], "record/timeline": ["#record", ""], "record/achievements": ["#record", ""],
  plan: ["#home"], messages: ["#home"], me: ["#home"], body: ["#record"], posture: ["#body"], rank: ["#atlas"] };  // 第二格是页名，空的是页里自己有大标题
const upOf = (page, sub) => UP[`${page}/${sub}`] || (page === "atlas" && sub ? ["#atlas", ATLAS_SEGS.find(([k]) => k === sub)?.[1]] : page === "rank" && sub ? ["#rank"] : UP[page]);
let renderSeq = 0;
let shownRoute = "";  // 上一次画出来的是哪一页：同一页重画不跳回顶部、不出骨架（§130）

async function render() {
  closeSheet();
  if (rankTimer) { clearInterval(rankTimer); rankTimer = null; }
  if (liveTick) { clearInterval(liveTick); liveTick = null; stayOn.stop(); }  // 离开训练页：停掉计时（训练本身存在服务端，回来接着计）
  if (hotTick) { clearInterval(hotTick); hotTick = null; }  // 热搜只在图鉴首页（§434）
  if ($("bar-hot")) $("bar-hot").hidden = true;
  if (location.hash !== "#plan") planDay = null;
  const seq = ++renderSeq;
  const view = $("view");
  const signedIn = Boolean(store.get());
  document.body.classList.remove("chatting");
  if (!signedIn) {
    $("bar").hidden = true; $("tabs").hidden = true; $("fab").hidden = true; chat.els = null;
    const legal = { "#privacy": "privacy", "#terms": "terms" }[location.hash];  // 隐私政策、用户协议不登录也能看（§180）
    view.replaceChildren(); if (legal) legalPage(view, legal); else loginView(view); return;
  }
  const [name, sub, ...rest] = (location.hash.slice(1) || "home").split("/");
  const to = moved(name, sub, rest);
  if (to) { location.replace(to); return; }
  const page = PAGES[name] ? name : "home";
  const cfg = PAGES[page];
  document.title = `${cfg.title} · IronM`;
  for (const a of document.querySelectorAll(".tabs a")) a.classList.toggle("on", a.dataset.tab === (page === "home" && /^eat/.test(sub || "") ? "eat" : cfg.tab || page));
  $("tabs").hidden = Boolean(cfg.full) && !cfg.tabs;
  document.body.classList.toggle("with-tabs", Boolean(cfg.tabs));
  $("bar").hidden = Boolean(cfg.full);
  refreshBell();  // 铃铛上的数字（§235）
  $("fab").hidden = true;  // 参照图没有悬浮的"＋"：记一餐、打卡都在首页卡片里（§175）
  if (cfg.full) {
    document.body.classList.add("chatting"); shownRoute = location.hash;
    view.replaceChildren(); cfg.render(view); return;
  }
  chat.els = null;
  const route = location.hash || "#home", samePage = route === shownRoute;
  shownRoute = route;
  const up = upOf(page, sub);
  const head = () => {
    $("back").hidden = !up; if (up) $("back").href = up[0];
    $("bell").hidden = $("me-avatar").hidden = route !== "#home";  // 和 App 一样只放今天页
    $("bar").classList.toggle("root", !up); document.body.classList.toggle("sub", Boolean(up));
    $("title").textContent = up?.[1] ?? (page === "home" && sub === "eat" ? "饮食" : cfg.title); $("kicker").textContent = cfg.kicker ? cfg.kicker() : ""; };
  // 切页不闪（§130）：先留着原来的内容，新内容读到了再换；读得慢（0.25 秒）才出骨架
  const slow = samePage ? 0 : setTimeout(() => {
    if (seq !== renderSeq) return;
    head(); view.replaceChildren(...skeleton(...(cfg.skeleton || [200]))); window.scrollTo(0, 0);
  }, 250);
  const box = document.createDocumentFragment();
  const holder = h("div");
  const show = (...kids) => {
    clearTimeout(slow); head();
    view.replaceChildren(...kids);
    if (samePage) return;
    window.scrollTo(0, 0);
    view.classList.remove("enter"); void view.offsetWidth; view.classList.add("enter");  // 新页淡入一下
  };
  try {
    await cfg.render(holder, sub, decodeURIComponent(rest.join("/")));
    if (seq !== renderSeq) return;
    box.append(...holder.childNodes);
    show(box);
  } catch (err) {
    if (seq !== renderSeq) return;
    show(failed(err, () => { cache.metrics = null; cache.profile = null; render(); }));
  }
}

window.addEventListener("hashchange", render);
document.addEventListener("DOMContentLoaded", () => {
  for (const el of document.querySelectorAll(".ti[data-icon]")) el.append(icon(el.dataset.icon));
  $("me-avatar").append(icon("user", "sm"));
  $("back").append(icon("back", "sm"));
  applyWall();
  $("fab").addEventListener("click", quickAdd);
  render();
});
