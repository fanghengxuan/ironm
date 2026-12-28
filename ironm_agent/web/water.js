// 喝水（spec [2026-10-23] §448）：整页是一个杯子，水从屏幕底往上涨，涨到虚线是今天的目标；
// 水下画的是当前背景图（弯一点、偏蓝），点哪里加一杯、水花溅在哪里，往下拉撤回。
// 上半部分是纯函数（node 里能测）；浏览器部分在后面。手机 App 里用内嵌网页打开这一页（同 §435 体态分析）。

export const CUPS = [[100, "一口"], [250, "一杯"], [500, "一瓶"]];

export const pctOf = (total, goal) => Math.round((total / Math.max(1, goal)) * 100);
/** 这次加完是不是刚跨过目标（只庆祝一次）。 */
export const crossed = (prev, now, goal) => prev < goal && now >= goal;
export function leftLine(total, goal, next) {
  const left = goal - total;
  if (left <= 0) return "今天喝够了";
  return next ? `还差 ${left}，下次提醒 ${next}` : `还差 ${left} 毫升`;
}

// ---- 浏览器 ------------------------------------------------------------------------------
const ICON_BACK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 5l-7 7 7 7"/></svg>';
const ICON_BELL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 16V11a6 6 0 1112 0v5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 004 0"/></svg>';

function spring(x, v, target, k, c, dt = 1 / 60) {
  const a = -k * (x - target) - c * v;
  v += a * dt;
  return [x + v * dt, v];
}

/** App 内嵌时由 App 注入：一杯多少、下次提醒几点、点铃铛交给 App（§448 需求 4）。 */
const inApp = () => Boolean(window.ReactNativeWebView);
const appCfg = () => window.__ironWater || {};
const toApp = (msg) => window.ReactNativeWebView?.postMessage(JSON.stringify({ t: "ironm-water", ...msg }));

export async function waterPage(view, { api, back, sheet }) {
  let data;
  try { data = await api("/iron/api/water"); }
  catch (err) { view.replaceChildren(Object.assign(document.createElement("p"), { className: "error", textContent: err.message })); return; }

  const root = document.createElement("div");
  root.className = "wt";
  root.innerHTML = `
    <canvas class="wt-cv" aria-hidden="true"></canvas>
    <div class="wt-top"><button class="wt-rb" type="button" aria-label="返回">${ICON_BACK}</button><h1>喝水</h1>
      <button class="wt-rb" type="button" aria-label="提醒设置">${ICON_BELL}</button></div>
    <div class="wt-head"><div class="wt-big num" aria-live="polite">0</div><div class="wt-unit">毫升</div><p class="wt-left"></p></div>
    <div class="wt-goal"><button type="button" class="wt-goal-b"></button></div>
    <div class="wt-pct num"></div>
    <p class="wt-hint">点一下加一杯，加错了点下面的「撤回」</p>
    <div class="wt-chips">${CUPS.map(([ml, t]) => `<button type="button" class="wt-chip${ml === 250 ? " main" : ""}" data-ml="${ml}"><b class="num">${ml}</b><span>${t}</span></button>`).join("")}</div>
    <div class="wt-toast" role="status"><span></span><button type="button">撤回</button></div>
    <div class="wt-yay" aria-hidden="true"><b>今天喝够了</b></div>`;
  view.replaceChildren(root);
  const $ = (s) => root.querySelector(s);
  const cv = $(".wt-cv"), ctx = cv.getContext("2d"), big = $(".wt-big"), goalEl = $(".wt-goal");
  const [backBtn, bellBtn] = root.querySelectorAll(".wt-rb");
  backBtn.onclick = () => (inApp() ? toApp({ back: true }) : back());
  bellBtn.onclick = () => (inApp() ? toApp({ open: "remind" }) : sheet("喝水提醒", "提醒要在手机 App 里用，网页收不到通知。"));

  // 尺寸、目标线的位置（大字下面）
  let W = 0, H = 0, YG = 0, dpr = 1;
  const size = () => {
    dpr = Math.min(2, devicePixelRatio || 1); W = innerWidth; H = innerHeight;
    cv.width = W * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    YG = Math.min(H * 0.5, $(".wt-head").getBoundingClientRect().bottom + 28);
    goalEl.style.top = `${YG}px`;
  };
  // 水下画的背景图：和 body::before 同一张、同样的裁法（横向居中，竖向靠上；宽屏 14%）
  const img = new Image();
  const wall = getComputedStyle(document.documentElement).getPropertyValue("--wall").match(/url\(["']?(.*?)["']?\)/)?.[1] || "/iron/wall-manga-v1.webp";
  img.src = wall;
  const dim = Number(getComputedStyle(document.documentElement).getPropertyValue("--dim")) || 0.36;

  let total = data.total, goal = data.goal;
  const frac = () => Math.min(1, total / goal);  // 超了也只画到目标线，水面不压到大数字
  let L = frac(), Lv = 0, amp = 3.5, ampV = 0, phase = 0, tilt = 0, tiltT = 0, alive = true;
  const bubbles = [], splash = [];
  const yOf = (f) => H - f * (H - YG);
  const sy = (x) => yOf(L) + Math.tan(tilt) * (x - W / 2) + Math.sin(x * 0.022 + phase) * amp + Math.sin(x * 0.051 - phase * 1.3) * amp * 0.45;

  const paintText = (from) => {
    const to = total, t0 = performance.now();
    const step = (t) => {
      const k = Math.min(1, (t - t0) / 700), e = 1 - (1 - k) ** 3;
      big.textContent = Math.round(from + (to - from) * e);
      if (k < 1 && alive) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
    $(".wt-left").textContent = leftLine(total, goal, appCfg().next);
    $(".wt-pct").textContent = total >= goal ? "" : `${pctOf(total, goal)}%`;  // 喝够了上面已经写了，不再压着"目标"
    $(".wt-goal-b").textContent = `目标 ${goal}`;
  };

  function frame() {
    if (!alive) return;
    if (!root.isConnected) { alive = false; removeEventListener("deviceorientation", onTilt); removeEventListener("resize", size); return; }  // 离开这一页就停
    phase += 0.035 + amp * 0.003;
    [L, Lv] = spring(L, Lv, frac(), 50, 9);
    [amp, ampV] = spring(amp, ampV, 3.2, 35, 3.5);
    tilt += (tiltT - tilt) * 0.06;
    ctx.clearRect(0, 0, W, H);
    ctx.save();
    ctx.beginPath(); ctx.moveTo(0, H);
    for (let x = 0; x <= W + 5; x += 5) ctx.lineTo(x, sy(x));
    ctx.lineTo(W, H); ctx.closePath(); ctx.clip();
    if (img.complete && img.naturalWidth) {
      const s = Math.max(W / img.width, H / img.height), ox = (W - img.width * s) / 2;
      const oy = W >= 760 ? (H - img.height * s) * 0.14 : 0;
      for (let y = Math.max(0, Math.floor(yOf(L) - 40)); y < H; y += 3) {  // 折射：一条条横着错开
        const dx = Math.sin(y * 0.045 + phase * 2.2) * (2.5 + amp * 0.5) - 6;
        ctx.drawImage(img, -ox / s, (y - oy) / s, W / s, 3 / s, dx - 8, y, W + 16, 3.4);
      }
      ctx.fillStyle = `rgba(8,10,14,${Math.min(0.6, dim * 0.6)})`; ctx.fillRect(0, 0, W, H);
    }
    ctx.globalCompositeOperation = "multiply"; ctx.fillStyle = "rgb(120,185,245)"; ctx.fillRect(0, 0, W, H);
    ctx.globalCompositeOperation = "source-over";
    const g = ctx.createLinearGradient(0, yOf(L), 0, H);
    g.addColorStop(0, "rgba(40,130,230,.08)"); g.addColorStop(0.6, "rgba(10,52,120,.32)"); g.addColorStop(1, "rgba(4,16,40,.8)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    ctx.globalCompositeOperation = "lighter";  // 水下光纹
    for (let i = 0; i < Math.ceil(W / 60); i++) {
      const x = ((i * 71 + phase * 30) % (W + 80)) - 40;
      const lg = ctx.createLinearGradient(x, 0, x + 40, 0);
      lg.addColorStop(0, "rgba(120,190,255,0)"); lg.addColorStop(0.5, "rgba(120,190,255,.07)"); lg.addColorStop(1, "rgba(120,190,255,0)");
      ctx.fillStyle = lg; ctx.save(); ctx.translate(x, yOf(L)); ctx.transform(1, 0, 0.35, 1, 0, 0); ctx.fillRect(0, 0, 40, H); ctx.restore();
    }
    ctx.globalCompositeOperation = "source-over";
    for (let i = bubbles.length - 1; i >= 0; i--) {
      const b = bubbles[i]; b.y -= b.v; b.x += Math.sin(b.y * 0.06 + b.p) * 0.5;
      if (b.y < sy(b.x) + 2) { bubbles.splice(i, 1); continue; }
      ctx.beginPath(); ctx.arc(b.x, b.y, b.r, 0, 7); ctx.strokeStyle = "rgba(255,255,255,.6)"; ctx.lineWidth = 1; ctx.stroke();
    }
    if (Math.random() < 0.08) bubbles.push({ x: Math.random() * W, y: H + 5, r: 1 + Math.random() * 2.5, v: 0.4 + Math.random() * 0.6, p: Math.random() * 6 });
    ctx.restore();
    ctx.beginPath();
    for (let x = 0; x <= W + 5; x += 5) x ? ctx.lineTo(x, sy(x)) : ctx.moveTo(x, sy(x));
    ctx.strokeStyle = "rgba(255,255,255,.95)"; ctx.lineWidth = 2.4; ctx.stroke();
    ctx.save(); ctx.translate(0, 6); ctx.strokeStyle = "rgba(170,215,255,.35)"; ctx.lineWidth = 8; ctx.stroke(); ctx.restore();
    for (let i = splash.length - 1; i >= 0; i--) {
      const d = splash[i]; d.vy += 0.32; d.x += d.vx; d.y += d.vy;
      if (d.vy > 0 && d.y > sy(d.x)) { splash.splice(i, 1); continue; }
      ctx.beginPath(); ctx.arc(d.x, d.y, d.r, 0, 7); ctx.fillStyle = "rgba(220,238,255,.95)"; ctx.fill();
    }
    $(".wt-pct").style.top = `${Math.min(H - 150, Math.max(YG - 34, yOf(Math.min(1.08, frac())) - 30))}px`;  // 水少时别钻到按钮底下
    requestAnimationFrame(frame);
  }

  const burst = (x, n = 16) => {
    const y = sy(x);
    for (let i = 0; i < n; i++) splash.push({ x: x + (Math.random() - 0.5) * 30, y, vx: (Math.random() - 0.5) * 5, vy: -3 - Math.random() * 6, r: 1.5 + Math.random() * 2.5 });
    for (let i = 0; i < 14; i++) bubbles.push({ x: x + (Math.random() - 0.5) * 60, y: y + 20 + Math.random() * 120, r: 1.5 + Math.random() * 4, v: 0.8 + Math.random() * 1.4, p: Math.random() * 6 });
  };
  const plus = (x, text) => {
    const p = document.createElement("div"); p.className = "wt-plus num"; p.textContent = text;
    p.style.left = `${x}px`; p.style.top = `${sy(x) - 30}px`; root.append(p); setTimeout(() => p.remove(), 1100);
  };
  let toastT;
  const toast = (text, undo = true) => {
    const t = $(".wt-toast"); t.firstChild.textContent = text; t.lastChild.hidden = !undo;
    t.classList.add("on"); clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 2600);
  };
  const celebrate = () => {
    const y = $(".wt-yay"); y.classList.remove("on"); void y.offsetWidth; y.classList.add("on");
    for (let k = 0; k < 5; k++) setTimeout(() => burst((W / 6) * (k + 1), 22), k * 120);
    ampV += 120; navigator.vibrate?.([30, 60, 30]);
  };

  let busy = Promise.resolve();
  const add = (ml, x = W / 2) => {
    const prev = total; total += ml;  // 先动，再存；存不上退回
    ampV += 70 + ml / 5; setTimeout(() => burst(x), 120); plus(x, `+${ml}`); paintText(prev);
    navigator.vibrate?.(12);
    if (crossed(prev, total, goal)) setTimeout(celebrate, 500);
    toast(`加了 ${ml} 毫升`);
    busy = busy.then(() => api("/iron/api/water", { method: "POST", body: JSON.stringify({ ml }) }))
      .then((d) => { total = d.total; goal = d.goal; toApp({ total, goal }); })
      .catch((err) => { const p = total; total -= ml; paintText(p); toast(err.message, false); });
  };
  const undo = () => {
    busy = busy.then(() => api("/iron/api/water/last", { method: "DELETE" }))
      .then((d) => { const p = total; total = d.total; goal = d.goal; ampV -= 40; paintText(p); toast("撤回了", false); toApp({ total, goal }); })
      .catch((err) => toast(err.message, false));
  };
  $(".wt-toast button").onclick = undo;
  root.querySelectorAll(".wt-chip").forEach((b) => (b.onclick = () => add(Number(b.dataset.ml))));
  $(".wt-goal-b").onclick = () => sheet("每天目标", "", {
    value: goal, fallback: data.goal_default,
    save: async (ml) => { const d = await api("/iron/api/water/goal", { method: "PUT", body: JSON.stringify(ml ? { ml } : {}) }); goal = d.goal; data.goal_default = d.goal_default; paintText(total); },
  });
  // 点屏幕加一杯；往下拉撤回
  let down = null;
  cv.addEventListener("pointerdown", (e) => (down = { x: e.clientX, y: e.clientY }));
  cv.addEventListener("pointerup", (e) => {
    if (!down) return;
    const dx = e.clientX - down.x, dy = e.clientY - down.y, d0 = down; down = null;
    if (dy > 70 && Math.abs(dx) < 80) { undo(); return; }
    if (Math.hypot(dx, dy) < 10) {
      const r = document.createElement("div"); r.className = "wt-ripple"; r.style.left = `${d0.x}px`; r.style.top = `${d0.y}px`;
      root.append(r); setTimeout(() => r.remove(), 800);
      add(appCfg().cup || 250, d0.x);
    }
  });
  const onTilt = (e) => { if (e.gamma != null) tiltT = Math.max(-0.2, Math.min(0.2, -e.gamma / 90)); };
  addEventListener("deviceorientation", onTilt);
  addEventListener("resize", size);
  size(); paintText(0); requestAnimationFrame(frame);
}
