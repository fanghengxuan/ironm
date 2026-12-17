// 体态评估：在设备上从站姿照片、视频量读数（spec [2026-10-23] §421、§348、§350）。
// 照片、视频、关节点坐标都不离开设备，发给服务端的只有读数。阈值和打分在服务端（posture.py），这里只量。
// 上半部分是纯函数（node 里能测），不碰 window、document；浏览器部分在文件后面。

export const MEASURE_VERSION = "posture-measure-2";
export const MODEL_VERSION = "pose_landmarker_lite@1";

// 每项用哪一面、要哪些关节点；part 是没拍到时写给用户的部位
export const ITEMS = {
  P01: { view: "side", points: [7, 8, 11, 12], part: "头和肩" },
  P02: { view: "front", points: [7, 8], part: "两只耳朵" },
  P03: { view: "front", points: [11, 12], part: "肩" },
  P04: { view: "side", points: [11, 12, 23, 24], part: "上身", contour: true },
  P05: { view: "side", points: [7, 8, 11, 12, 23, 24], part: "上背", contour: true },
  P06: { view: "front", points: [11, 12, 23, 24], part: "髋" },
  P07: { view: "front", points: [23, 24], part: "髋" },
  P08: { view: "front", points: [23, 24, 27, 28], part: "腿" },
  P09: { view: "side", points: [11, 12, 23, 24], part: "腰臀", contour: true },
  P10: { view: "front", points: [23, 24, 25, 26, 27, 28], part: "腿" },
  P11: { view: "side", points: [23, 25, 27], part: "腿" },
  P12: { view: "front", points: [23, 24, 29, 30, 31, 32], part: "脚" },
  P13: { view: "front", points: [0, 11, 12, 23, 24, 27, 28], part: "全身" },
};

const VIS = 0.6; // 底座 Q3：认得够确定
const deg = (r) => (r * 180) / Math.PI;
const r1 = (x) => Math.round(x * 10) / 10;
const r2 = (x) => Math.round(x * 100) / 100;
const px = (p, s) => ({ x: p.x * s.width, y: p.y * s.height, v: p.visibility ?? 1 });
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, v: Math.min(a.v, b.v) });
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const seen = (lm, ids) => ids.every((i) => lm[i] && (lm[i].visibility ?? 1) >= VIS && lm[i].x >= 0 && lm[i].x <= 1 && lm[i].y >= 0 && lm[i].y <= 1);
const median = (xs) => { const s = [...xs].sort((a, b) => a - b), n = s.length; return n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2; };
const quantile = (xs, q) => { const s = [...xs].sort((a, b) => a - b), i = (s.length - 1) * q, lo = Math.floor(i); return s[lo] + (s[Math.ceil(i)] - s[lo]) * (i - lo); };

// 两侧的点按画面定左右，不用模型的左右标签（背面照模型常认反，底座第 4 节）
export function userSides(lm, view) {
  // 传左侧的编号（11 肩、23 髋……），按画面位置挑出用户真正的左边、右边那个点
  const pair = (i) => {
    const a = lm[i], b = lm[i + 1];
    if (view === "side") return [a, b];
    const aIsLeft = view === "front" ? a.x >= b.x : a.x <= b.x; // 正面：用户的左边在画面右边
    return aIsLeft ? [a, b] : [b, a];
  };
  return { left: (i) => pair(i)[0], right: (i) => pair(i)[1] };
}

// 侧面一对点里靠镜头的那个（远侧常被挡住、认不清）
function near(lm, i) {
  return (lm[i].visibility ?? 0) >= (lm[i + 1].visibility ?? 0) ? lm[i] : lm[i + 1];
}

function torso(lm, s) {
  const sh = mid(px(lm[11], s), px(lm[12], s));
  if (seen(lm, [23, 24])) return dist(sh, mid(px(lm[23], s), px(lm[24], s)));
  return 2.5 * dist(sh, mid(px(lm[7], s), px(lm[8], s))); // 看不到髋：耳到肩的 2.5 倍
}

// 底座 Q4：两肩水平距离 ÷ 躯干长，≥ 0.3 正/背面，≤ 0.25 侧面（§421 需求 13：原 0.2 认不出略转身的侧面）；看得到脸是正面
export function viewOf(lm, s) {
  if (!seen(lm, [11, 12]) && !(lm[11] && lm[12])) return null;
  const t = torso(lm, s);
  if (!(t > 0)) return null;
  const k = Math.abs(lm[11].x - lm[12].x) * s.width / t;
  if (k <= 0.25) return "side";
  if (k < 0.3) return null;
  return [0, 2, 5].every((i) => (lm[i].visibility ?? 0) >= VIS) ? "front" : "back";
}

// 侧面时脸朝哪边：鼻子在耳朵画面右边为 1
export function facingOf(lm) {
  return lm[0].x >= (lm[7].x + lm[8].x) / 2 ? 1 : -1;
}

// 按手机左右倾斜把点转正（现场拍有重力数据时）；roll 为 null 时不转
export function unroll(lm, rollDeg, s) {
  if (rollDeg == null || rollDeg === 0) return lm;
  const a = (-rollDeg * Math.PI) / 180, c = Math.cos(a), n = Math.sin(a), cx = s.width / 2, cy = s.height / 2;
  return lm.map((p) => {
    const x = p.x * s.width - cx, y = p.y * s.height - cy;
    return { ...p, x: (x * c - y * n + cx) / s.width, y: (x * n + y * c + cy) / s.height };
  });
}

const VIEW_FAIL = { front: "正对手机", back: "正对手机", side: "转成侧面" };

// 每一帧（每张照片）过的关：Q3、Q4、Q5、Q7、Q9（底座第 4 节）。Q1 人数、Q6 站稳在拍摄那层查
export function frameGates(lm, view, o) {
  const s = { width: o.width, height: o.height };
  const fail = (why) => ({ ok: false, fail: why });
  if (o.tilt === "gravity" && o.roll != null && (Math.abs(o.roll) > 3 || Math.abs(o.pitch ?? 0) > 10)) return fail("把手机放正");
  if (!seen(lm, [11]) && !seen(lm, [12])) return fail("看不清，调一下手机或光线");
  const got = viewOf(lm, s);
  if (got !== view) {
    if (view === "front" && got === "back") return fail("可能是背面照");
    return fail(VIEW_FAIL[view]);
  }
  if (view !== "side" && !seen(lm, [11, 12])) return fail("看不清，调一下手机或光线");
  const feetIn = view === "side" ? seen(lm, [27]) || seen(lm, [28]) : seen(lm, [27, 28]);
  // §421 需求 15：上传的照片半身也评，拍到哪评到哪；现场拍、视频照旧要全身（能提示往后退）
  if (!feetIn && !o.partial) return fail("没拍全身");
  // §421 需求 13：脸到脚不到画面 0.45 高（约人不到画面一半），关节点差两三像素读数就偏；半身照人被画面截断，不查
  const ys = (a, b) => lm.slice(a, b + 1).map((p) => p.y);
  if (feetIn && Math.max(...ys(27, 32)) - Math.min(...ys(0, 10)) < 0.45) return fail("离手机太远，靠近一点");
  // shortcut: 没拍到脚时身长按躯干长的 3 倍估，只用于"手臂放下"这道粗检查
  const L = bodyLength(lm, s) ?? 3 * torso(lm, s);
  if (view !== "side" && seen(lm, [23, 24])) {
    if (seen(lm, [25, 26, 27, 28])) {  // 正对镜头坐着：大腿朝镜头，竖直方向比小腿短得多
      const y = (a, b) => ((lm[a].y + lm[b].y) / 2) * s.height, thigh = y(25, 26) - y(23, 24), shin = y(27, 28) - y(25, 26);
      if (shin > 0 && thigh / shin < 0.5) return fail("像是坐着，要站着拍");
    }
    const hipW = dist(px(lm[23], s), px(lm[24], s)), shW = dist(px(lm[11], s), px(lm[12], s));
    if (o.baseRatio && Math.abs(shW / hipW / o.baseRatio - 1) >= 0.15) return fail("身体正对手机，别转身");
    if (seen(lm, [27, 28])) {
      const feet = dist(px(lm[27], s), px(lm[28], s)) / hipW;
      if (feet < 0.7 || feet > 1.5) return fail("两脚分开，与髋同宽");
      // §421 需求 13：髋中点到两脚中点斜过 3°，是重心压在一条腿上，骨盆侧移量的成了站法
      const hm = mid(px(lm[23], s), px(lm[24], s)), fm = mid(px(lm[27], s), px(lm[28], s));
      if (Math.abs(deg(Math.atan2(fm.x - hm.x, fm.y - hm.y))) > 3) return fail("两腿平均用力站好");
    }
    const sh = mid(px(lm[11], s), px(lm[12], s)), hip = mid(px(lm[23], s), px(lm[24], s));
    if (Math.abs(deg(Math.atan2(sh.x - hip.x, hip.y - sh.y))) > 15) return fail("没站直");
  }
  if (view !== "side") {
    // 看不到髋（只拍到胸口）时按肩下一个躯干长估髋的位置（§421 需求 15）
    const hipY = seen(lm, [23, 24]) ? mid(px(lm[23], s), px(lm[24], s)).y : mid(px(lm[11], s), px(lm[12], s)).y + torso(lm, s);
    const up = [15, 16].filter((i) => seen(lm, [i])).some((i) => lm[i].y * s.height < hipY - 0.05 * L);
    if (L && up) return fail("手臂自然放下");
  }
  if (view === "side" && seen(lm, [23, 25, 27])) {
    const leg = sideLeg(lm, s);
    if (leg && leg.angle < 160) return fail("没站直");
  }
  return { ok: true, fail: null };
}

// 身长 L：耳中点到脚跟中点的竖直距离（底座第 5 节）
function bodyLength(lm, s) {
  const heels = [29, 27].find((i) => seen(lm, [i]) || seen(lm, [i + 1]));
  if (heels == null) return null;
  const ear = mid(px(lm[7], s), px(lm[8], s));
  const heel = mid(px(lm[heels], s), px(lm[heels + 1], s));
  return Math.abs(heel.y - ear.y) || null;
}

function kneeAngle(hip, knee, ankle) {
  const a = { x: hip.x - knee.x, y: hip.y - knee.y }, b = { x: ankle.x - knee.x, y: ankle.y - knee.y };
  return deg(Math.acos(Math.max(-1, Math.min(1, (a.x * b.x + a.y * b.y) / (Math.hypot(a.x, a.y) * Math.hypot(b.x, b.y))))));
}

// 侧面靠镜头那条腿（髋、膝、踝 visibility 平均大的）
function sideLeg(lm, s) {
  const v = (ids) => ids.reduce((t, i) => t + (lm[i].visibility ?? 0), 0) / ids.length;
  const ids = v([23, 25, 27]) >= v([24, 26, 28]) ? [23, 25, 27] : [24, 26, 28];
  if (!seen(lm, ids)) return null;
  const [hip, knee, ankle] = ids.map((i) => px(lm[i], s));
  return { hip, knee, ankle, angle: kneeAngle(hip, knee, ankle) };
}

// 一帧的读数（P04、P05、P09 走轮廓，见 contourItems）
export function measureFrame(lm, o) {
  const s = { width: o.width, height: o.height }, out = {};
  const has = (id) => seen(lm, ITEMS[id].points);
  if (o.view === "side") {
    const f = o.facing ?? facingOf(lm);
    const ok = (...ids) => ids.every((i) => (near(lm, i).visibility ?? 1) >= VIS);
    if (ok(7, 11)) {
      // 耳中点—肩中点连线与竖直线的夹角，头在前为正；用中点同参考值出处（Roggio 2024），身体稍转向镜头时近侧肩点会偏后十几度（§421 需求 14）
      const ear = mid(px(lm[7], s), px(lm[8], s)), sh = mid(px(lm[11], s), px(lm[12], s));
      out.P01 = r1(deg(Math.atan2((ear.x - sh.x) * f, sh.y - ear.y)));
    }
    const leg = sideLeg(lm, s);
    if (leg) {
      const lineX = leg.hip.x + ((leg.ankle.x - leg.hip.x) * (leg.knee.y - leg.hip.y)) / (leg.ankle.y - leg.hip.y);
      const behind = (leg.knee.x - lineX) * f < 0; // 膝在髋—踝连线后方为超伸
      out.P11 = r1((behind ? 1 : -1) * (180 - leg.angle));
    }
    const L = bodyLength(lm, s);
    const foot = ok(29, 31) ? mid(px(near(lm, 29), s), px(near(lm, 31), s)) : null;
    if (L && foot && ok(7, 11, 23, 25)) {
      const xs = [7, 11, 23, 25].map((i) => (px(near(lm, i), s).x - foot.x) * f);
      const fb = r1((xs.reduce((a, b) => a + b, 0) / xs.length / L) * 100);
      out.P13 = { value: fb, detail: { fb } };
    }
    if (o.mask) {
      const c = contourItems(lm, o.mask, { ...s, maskW: o.maskW, maskH: o.maskH, facing: f });
      out.contourFail = c.fail ?? c.why;
      if (!c.fail) Object.assign(out, c);
    }
    return out;
  }
  const u = userSides(lm, o.view), Ldir = o.view === "front" ? 1 : -1; // 用户左边在画面的哪个方向
  const P = (pt) => px(pt, s);
  const lvl = (i) => { const a = P(u.left(i)), b = P(u.right(i)); return deg(Math.atan2(b.y - a.y, Math.abs(a.x - b.x))); };
  // 两耳挤在一起（头盔、侧脸、头发挡住）时连线太短，角度不可信：两耳距离不到肩宽两成就不量
  if (has("P02") && dist(P(lm[7]), P(lm[8])) >= 0.2 * dist(P(lm[11]), P(lm[12]))) out.P02 = r1(-lvl(7)); // 左耳低为正
  if (has("P03")) out.P03 = r1(lvl(11)); // 左肩高为正
  if (has("P07")) out.P07 = r1(lvl(23)); // 左髋高为正
  if (has("P06")) {
    const sh = mid(P(lm[11]), P(lm[12])), hip = mid(P(lm[23]), P(lm[24]));
    out.P06 = r1(deg(Math.atan2((sh.x - hip.x) * Ldir, hip.y - sh.y)));
  }
  if (o.view !== "front") return out; // 背面只量 P03 P06 P07
  const hipL = P(u.left(23)), hipR = P(u.right(23)), hipW = dist(hipL, hipR), hipM = mid(hipL, hipR);
  if (has("P08")) out.P08 = r1(((hipM.x - mid(P(lm[27]), P(lm[28])).x) * Ldir / hipW) * 100);
  if (has("P10")) {
    const leg = (side) => {
      const [h, k, a] = [23, 25, 27].map((i) => P(side === "left" ? u.left(i) : u.right(i)));
      const d = 180 - kneeAngle(h, k, a);
      const lineX = h.x + ((a.x - h.x) * (k.y - h.y)) / (a.y - h.y);
      return Math.abs(k.x - hipM.x) < Math.abs(lineX - hipM.x) ? d : -d; // 膝在连线内侧（靠中线）为 X 型
    };
    const l = r1(leg("left")), r = r1(leg("right"));
    out.P10 = { value: Math.abs(l) >= Math.abs(r) ? l : r, detail: { left: l, right: r } };
  }
  if (has("P12")) {
    const foot = (side) => {
      const heel = P(side === "left" ? u.left(29) : u.right(29)), toe = P(side === "left" ? u.left(31) : u.right(31));
      return r2(((toe.x - heel.x) * Ldir * (side === "left" ? 1 : -1)) / hipW); // 脚尖往外为正
    };
    const l = foot("left"), r = foot("right");
    out.P12 = { value: Math.abs(l) >= Math.abs(r) ? l : r, detail: { left: l, right: r } };
  }
  const L = bodyLength(lm, s);
  if (L && has("P13")) {
    const feet = mid(P(lm[27]), P(lm[28])).x, sh = mid(P(lm[11]), P(lm[12])).x;
    const xs = [P(lm[0]).x, sh, hipM.x].map((x) => (x - feet) * Ldir);
    const lr = r1((xs.reduce((a, b) => a + b, 0) / xs.length / L) * 100);
    out.P13 = { value: lr, detail: { lr } };
  }
  return out;
}

// ---- 头前伸：同一张照片换 16 种取景各看一次（§421 需求 19）------------------------------------------
// 关节点每次认的位置会漂十几个像素，耳到肩只有一百多像素，只看一次换个截法能差 7°；镜像抵消模型对左右的偏差
export const LOOKS = [3.5, 4.2, 5, 6].flatMap((size) => [1.2, 1.7].flatMap((up) => [false, true].map((flip) => ({ size, up, flip }))));

// 取景框 [x, y, 宽, 高]（像素）：高是耳肩距的 size 倍，耳朵上面留 up 倍，超出照片的部分切掉
export function lookBox(lm, s, { size, up }) {
  const ear = mid(px(lm[7], s), px(lm[8], s)), sh = mid(px(lm[11], s), px(lm[12], s)), d = dist(ear, sh), w = 0.75 * size * d;
  const x = Math.max(0, sh.x - w / 2), y = Math.max(0, ear.y - up * d);
  return [x, y, Math.min(s.width, sh.x + w / 2) - x, Math.min(s.height, ear.y + (size - up) * d) - y];
}

// 取景框里认出的点换回整张照片的像素位置
export const fromLook = (lm, [x, y, w, h], flip) => lm.map((p) => ({ ...p, x: x + (flip ? 1 - p.x : p.x) * w, y: y + p.y * h }));

// looks：每次看到的关节点（像素），没认出人是 null。线按 22 张真人侧面照定：看得清的至少认出 12 次、朝向全一致、读数散开不到 8.1°
export function steadyHead(looks) {
  const good = looks.filter(Boolean), unclear = { fail: "看不清头和肩，摘掉帽子口罩再拍" };
  if (good.length < 0.75 * looks.length) return unclear;
  const right = good.filter((lm) => facingOf(lm) === 1).length / good.length, facing = right >= 0.5 ? 1 : -1;
  if (Math.max(right, 1 - right) < 0.9) return { fail: "认不出脸朝哪边，换一张再拍", turned: true };
  const ears = good.map((lm) => mid(lm[7], lm[8])), shs = good.map((lm) => mid(lm[11], lm[12]));
  const angle = (ear, sh) => deg(Math.atan2((ear.x - sh.x) * facing, sh.y - ear.y));
  const each = ears.map((ear, i) => angle(ear, shs[i]));
  if (quantile(each, 0.75) - quantile(each, 0.25) > 10) return unclear;
  const core = (xs) => { const c = Math.floor(xs.length / 4), m = [...xs].sort((a, b) => a - b).slice(c, xs.length - c); return m.reduce((a, b) => a + b, 0) / m.length; }; // 去掉两头各四分之一再平均
  const at = (ps) => ({ x: core(ps.map((p) => p.x)), y: core(ps.map((p) => p.y)) }), ear = at(ears), sh = at(shs);
  return { value: r1(angle(ear, sh)), facing, line: [[sh.x, sh.y], [ear.x, ear.y]] };
}

// ---- 侧面轮廓：圆肩 P04、驼背 P05、腰臀曲线 P09（底座 P04、P05、P09）------------------------------
const LOOSE = "穿贴身上衣、头发扎起再拍"; // 底座 Q8
const BLOCKED = "后背被手臂或头发挡住，挪开再拍"; // §421 需求 18

// 分割图逐行取人的最左、最右像素，按朝向分前后缘（单位：分割图的列）；没有人的行为 NaN
export function edges(mask, w, h, facing = 1) {
  const front = new Float32Array(h).fill(NaN), back = new Float32Array(h).fill(NaN);
  let top = -1;
  for (let r = 0; r < h; r++) {
    let lo = -1, hi = -1;
    for (let c = 0; c < w; c++) if (mask[r * w + c] > 0.5) { if (lo < 0) lo = c; hi = c; }
    if (lo < 0) continue;
    if (top < 0) top = r;
    front[r] = facing === 1 ? hi : lo;
    back[r] = facing === 1 ? lo : hi;
  }
  return { top, front, back };
}

// fail：整条轮廓不可用；why：轮廓可用，但这一项要的部位被截断、被挡住或看不出来
export function contourItems(lm, mask, o) {
  const f = o.facing ?? 1, sx = o.width / o.maskW, sy = o.height / o.maskH;
  const e = edges(mask, o.maskW, o.maskH, f);
  const feet = seen(lm, [29]) || seen(lm, [30]);
  // 身高（分割图的行数，头顶到脚跟）：没拍到脚跟按肩约在 0.2 处推；不用髋，没拍到腿时模型把髋往上猜 5%–15%（§421 需求 17）
  const H = e.top < 0 ? 0 : (near(lm, feet ? 29 : 11).y * o.maskH - e.top) / (feet ? 1 : 0.2);
  if (!(H > 0)) return { fail: LOOSE };
  const last = e.back.findLastIndex((x) => !Number.isNaN(x));
  const post = (r) => e.back[r] * sx * -f; // 越大越靠后
  const pick = (lo, hi, best) => {
    let at = -1;
    for (let r = Math.round(e.top + lo * H); r <= Math.round(e.top + hi * H) && r < o.maskH; r++) {
      if (Number.isNaN(e.back[r])) continue;
      if (at < 0 || best(post(r), post(at))) at = r;
    }
    return at;
  };
  const neck = pick(0.08, 0.22, (a, b) => a < b), up = pick(0.18, 0.40, (a, b) => a > b);
  const why = {};
  let waist, butt;
  if (feet) {
    butt = pick(0.42, 0.65, (a, b) => a > b);
    waist = pick(0.30, butt < 0 ? 0.55 : Math.min(0.55, (butt - e.top) / H), (a, b) => a < b); // 只在臀部上面找，免得找到大腿上
  } else {
    // 半身：从上往下沿后缘找转折，dir -1 找最凹、1 找最鼓；往回走够身高的 0.8% 才算，走到画面边还没转就是没拍到
    const turn = (from, lo, dir) => {
      let at = Math.max(from, Math.round(e.top + lo * H));
      for (let r = at + 1; r <= last; r++) {
        if (Number.isNaN(e.back[r])) continue;
        const d = (post(r) - post(at)) * dir;
        if (!(d <= 0)) at = r; // 起点那行没有人时 d 是 NaN，也往下挪
        else if (-d >= 0.008 * H * sy) return at;
      }
      return -1;
    };
    waist = turn(up, 0.30, -1);
    butt = waist < 0 ? -1 : turn(waist, 0.42, 1);
    // 画面已经过了腰、臀该在的高度还没转折，是衣服宽松看不出来，不是没拍到
    const shown = (last - e.top) / H;
    if (waist < 0) why.P05 = shown >= 0.55 ? LOOSE : "没拍到腰";
    if (butt < 0) why.P09 = why.P05 === LOOSE || shown >= 0.65 ? LOOSE : "没拍到臀部";
  }
  // 身高 0.5% 的高度里后缘横移超过身高的 0.8%，那里就不是后背；BodyM 600 人 95% 在 0.6% 以内，超线的是手、肘、马尾、碎块
  const step = Math.max(1, Math.round(0.005 * H)), to = butt < 0 ? Math.min(last, e.top + 0.55 * H) : butt;
  for (let r = up; up >= 0 && r + step <= to; r++) if (Math.abs(post(r + step) - post(r)) > 0.008 * H * sy) why.P05 = why.P09 = BLOCKED;
  const span = [Math.round(e.top + 0.08 * H), Math.min(last, Math.round(e.top + 0.65 * H))];
  let gaps = 0;
  for (let r = span[0]; r <= span[1]; r++) if (Number.isNaN(e.back[r])) gaps++;
  if (gaps > 0.05 * (span[1] - span[0] + 1) || !(neck >= 0 && neck < up && (why.P05 || up < waist) && (why.P09 || waist < butt))) return { fail: LOOSE };
  const point = (r) => ({ x: e.back[r] * sx, y: (r + 0.5) * sy });
  // 弦两端之间，轮廓离弦最远的距离 ÷ 弦长 × 100；out 为真取向后鼓的，否则取向前凹的
  const index = (from, to, out) => {
    const A = point(from), B = point(to), Lc = dist(A, B);
    let n = { x: -(B.y - A.y) / Lc, y: (B.x - A.x) / Lc };
    if (n.x * -f < 0) n = { x: -n.x, y: -n.y }; // 法线指向身后
    let most = 0;
    for (let r = from + 1; r < to; r++) {
      if (Number.isNaN(e.back[r])) continue;
      const P = point(r), d = (P.x - A.x) * n.x + (P.y - A.y) * n.y;
      most = Math.max(most, out ? d : -d);
    }
    return r1((most / Lc) * 100);
  };
  const out = { lines: {} }, xy = (r) => { const q = point(r); return [q.x, q.y]; }; // lines：结果页画弦用，不发给服务端
  if (!why.P05) { out.P05 = index(neck, waist, true); out.lines.P05 = [xy(neck), xy(waist)]; }
  if (!why.P09) { out.P09 = index(up, butt, false); out.lines.P09 = [xy(up), xy(butt)]; }
  if (Object.keys(why).length) out.why = why;
  const sh = near(lm, 11), row = Math.round((sh.y * o.height) / sy);
  if ((sh.visibility ?? 1) >= VIS && row >= 0 && row < o.maskH && !Number.isNaN(e.back[row])) {
    const b = e.back[row] * sx, fr = e.front[row] * sx;
    if (Math.abs(fr - b) > 0) {
      out.P04 = r2(Math.abs(sh.x * o.width - b) / Math.abs(fr - b));
      out.lines.P04 = [[b, (row + 0.5) * sy], [fr, (row + 0.5) * sy]];
    }
  }
  return out;
}

// 多帧：逐项取中位数和四分位距；少于 15 帧的项不出（底座第 5 节）
export function aggregate(frames, minFrames = 15) {
  const by = {};
  for (const f of frames) for (const [k, v] of Object.entries(f)) (by[k] ||= []).push(v);
  const out = {};
  for (const [k, vs] of Object.entries(by)) {
    if (vs.length < minFrames) continue;
    const nums = vs.map((v) => (typeof v === "number" ? v : v.value));
    const item = { value: r2(median(nums)), iqr: r2(quantile(nums, 0.75) - quantile(nums, 0.25)), frames: vs.length };
    if (typeof vs[0] === "object") {
      item.detail = {};
      for (const key of Object.keys(vs[0].detail || {})) item.detail[key] = r2(median(vs.map((v) => v.detail[key])));
    }
    out[k] = item;
  }
  return out;
}

// 满足条件的最长连续段 [start, end)，不足 minSeconds 返回 null
export function longestRun(flags, fps, minSeconds = 2) {
  let best = null, start = -1;
  for (let i = 0; i <= flags.length; i++) {
    if (i < flags.length && flags[i]) { if (start < 0) start = i; continue; }
    if (start >= 0 && (!best || i - start > best[1] - best[0])) best = [start, i];
    start = -1;
  }
  return best && best[1] - best[0] >= fps * minSeconds ? best : null;
}

// 肩中点（÷ 躯干长）帧间标准差超过 1% 算人在动（底座第 5 节）
export function moving(frames, s = { width: 1, height: 1 }) {
  const xs = frames.filter((lm) => seen(lm, [11, 12])).map((lm) => mid(px(lm[11], s), px(lm[12], s)).x / torso(lm, s));
  if (xs.length < 2) return false;
  const m = xs.reduce((a, b) => a + b, 0) / xs.length;
  return Math.sqrt(xs.reduce((a, x) => a + (x - m) ** 2, 0) / xs.length) > 0.01;
}

// 两次站立取平均，两次都留下
export function combineStands(a, b) {
  return { value: r2((a + b) / 2), stands: [a, b] };
}

// 拼成服务端的请求体：stands 是每次站立的读数（{ id: { value, iqr?, detail? } }），一到两次
export function buildPayload({ source, tilt, captures, stands, upright = {}, notDone = {}, pregnant = false }) {
  const readings = {};
  const ids = new Set(stands.flatMap((x) => Object.keys(x)));
  for (const id of ids) {
    const got = stands.map((x) => x[id]).filter(Boolean);
    const one = got[0];
    const item = got.length === 2 ? combineStands(got[0].value, got[1].value) : { value: one.value };
    if (got.length === 1 && one.iqr != null) item.iqr = one.iqr;
    if (got.length === 2 && one.iqr != null && got[1].iqr != null) item.iqr = Math.max(one.iqr, got[1].iqr);
    if (one.detail) item.detail = one.detail;
    if (upright[id] != null) item.upright = upright[id];
    readings[id] = item;
  }
  const not_done = Object.fromEntries(Object.entries(notDone).filter(([k]) => !(k in readings)));
  return { source, tilt, model: MODEL_VERSION, measure: MEASURE_VERSION, captures, readings, not_done, pregnant };
}

// ---- 照片、两次站立、视频：按面分组、合并（纯函数）------------------------------------------------
const IS_ITEM = /^P(0[1-9]|1[0-3])$/;
export const onlyItems = (r) => Object.fromEntries(Object.entries(r).filter(([k]) => IS_ITEM.test(k)));

// 按认出的面分组：每一面用第一张，同一面第二张不用
export function pickViews(list) {
  const views = {}, rejected = [];
  for (const x of list) {
    if (!x.view) rejected.push({ name: x.name, why: x.why || "认不出是正面还是侧面" });
    else if (views[x.view]) rejected.push({ name: x.name, why: "同一面传了两张，用了第一张" });
    else views[x.view] = x.name;
  }
  return { views, rejected };
}

// 竖着拿手机时，画面相对重力转了多少（roll），前后仰了多少（pitch）
export function tiltFromGravity({ x, y, z }) {
  const up = y < 0 ? 1 : -1; // 安卓和苹果的符号相反
  return { roll: r1(deg(Math.atan2(x * up, Math.abs(y)))) || 0, pitch: r1(deg(Math.atan2(z * up, Math.hypot(x, y)))) || 0 };
}

// 各面读数合成一份：正面和背面都量了的（高低肩、躯干侧倾、骨盆侧倾）取平均
export function mergeViews(views) {
  const readings = {}, notDone = {};
  for (const v of ["front", "side", "back"]) {
    const got = views[v];
    if (!got) continue;
    for (const [id, x] of Object.entries(got.readings)) {
      const item = typeof x === "number" ? { value: x } : { ...x };
      if (readings[id] && id === "P13") readings[id] = { ...readings[id], detail: { ...readings[id].detail, ...item.detail } };  // 正面左右、侧面前后各留各的
      else if (readings[id]) readings[id] = { ...readings[id], value: r2((readings[id].value + item.value) / 2) };
      else readings[id] = item;
    }
    for (const [id, why] of Object.entries(got.notDone || {})) if (!(id in notDone)) notDone[id] = why;
  }
  for (const id of Object.keys(readings)) delete notDone[id];
  return { readings, notDone };
}

// 这一面该量、却没量出的项写原因；contourFail 是整条轮廓的原因，或按项的原因
export function missing(view, readings, contourFail) {
  const out = {};
  for (const [id, it] of Object.entries(ITEMS)) {
    if (it.view !== view && !(view === "back" && ["P03", "P06", "P07"].includes(id)) && !(id === "P13" && view === "side")) continue;
    if (id in readings) continue;
    out[id] = (it.contour && (typeof contourFail === "string" ? contourFail : contourFail?.[id])) || `没拍到${it.part}`;
  }
  return out;
}

// 结果页上画量的线（像素坐标）；轮廓项的线在量的时候已经算好（contourItems 的 lines）
export function lineFor(id, lm, s, view = "front") {
  const P = (p) => [p.x * s.width, p.y * s.height];
  const M = (a, b) => [(a.x + b.x) / 2 * s.width, (a.y + b.y) / 2 * s.height];
  const u = userSides(lm, view);
  switch (id) {
    case "P01": return [M(lm[11], lm[12]), M(lm[7], lm[8])];
    case "P02": return [P(lm[7]), P(lm[8])];
    case "P03": return [P(lm[11]), P(lm[12])];
    case "P06": return [M(lm[23], lm[24]), M(lm[11], lm[12])];
    case "P07": return [P(lm[23]), P(lm[24])];
    case "P08": return [M(lm[23], lm[24]), M(lm[27], lm[28])];
    case "P10": return [[P(u.left(23)), P(u.left(25)), P(u.left(27))], [P(u.right(23)), P(u.right(25)), P(u.right(27))]]; // 两条腿都画
    case "P11": { const i = (near(lm, 25) === lm[25]) ? 0 : 1; return [P(lm[23 + i]), P(lm[25 + i]), P(lm[27 + i])]; }
    case "P12": return [P(lm[29]), P(lm[31])];
    default: return null;
  }
}

// ---- 浏览器部分：模型、照片、现场两次站立、视频 -------------------------------------------------
const BASE = "/iron/pose";
const models = {};
let lastTs = 0;
const stamp = (x) => (lastTs = Math.max(lastTs + 1, Math.round(x)));

// 自己一份识别器（不和练动作那边共用：要两个人的检测、要分割图，时间戳也各管各的）
// 只有 GPU 要分割图：CPU 上开分割图，识别时整个 wasm 会崩（浏览器走查实测），没有 GPU 的手机就不量轮廓三项
export const NO_MASK = "这台手机量不了这一项";
function model(mode) {
  if (!models[mode]) models[mode] = (async () => {
    const { PoseLandmarker, FilesetResolver } = await import(`${BASE}/vision_bundle.mjs`);
    const vision = await FilesetResolver.forVisionTasks(BASE);
    const make = (delegate) => PoseLandmarker.createFromOptions(vision, {
      baseOptions: { modelAssetPath: `${BASE}/pose_landmarker_lite.task`, delegate },
      runningMode: mode, numPoses: 2, outputSegmentationMasks: delegate === "GPU" });
    try { return await make("GPU"); } catch { return await make("CPU"); }
  })().catch((err) => { delete models[mode]; throw err; });
  return models[mode];
}

// 识别结果里的人和分割图；分割图读完就释放
function read(res) {
  const people = res?.landmarks || [];
  const m = res?.segmentationMasks?.[0];
  const mask = m ? { data: m.getAsFloat32Array().slice(), maskW: m.width, maskH: m.height } : null;
  res?.segmentationMasks?.forEach((x) => x.close());
  return { people, mask };
}

function measureOne(lm, size, view, mask, facing = facingOf(lm)) {
  const got = measureFrame(lm, { ...size, view, facing, ...(mask && view === "side" ? { mask: mask.data, maskW: mask.maskW, maskH: mask.maskH } : {}) });
  const contourFail = got.contourFail || (view === "side" && !mask ? NO_MASK : null);
  return { readings: onlyItems(got), lines: got.lines || {}, contourFail, facing };
}

function headLooks(lm, bitmap, one, size) {
  const c = document.createElement("canvas"), g = c.getContext("2d");
  return LOOKS.map((q) => {
    const box = lookBox(one, size, q);
    c.width = Math.round(box[2]); c.height = Math.round(box[3]); // 改大小会清掉上一次的画面和翻转
    if (q.flip) { g.translate(c.width, 0); g.scale(-1, 1); }
    g.drawImage(bitmap, ...box, 0, 0, c.width, c.height);
    const res = lm.detect(c);
    res.segmentationMasks?.forEach((x) => x.close());
    return res.landmarks.length === 1 ? fromLook(res.landmarks[0], box, q.flip) : null;
  });
}

// 照片：每张认面、过关、量；照片和关节点只留在这台设备的内存里
// 照片长边缩到 1280 再量：读数都是角度和比例，不受影响；原图 1200 万像素解码约 48MB，分割图还要一份
export function fitSize(w, h, max = 1280) {
  const k = Math.min(1, max / Math.max(w, h));
  return [Math.round(w * k), Math.round(h * k)];
}
async function decode(file) {
  const full = await createImageBitmap(file, { imageOrientation: "from-image" });
  const [w, h] = fitSize(full.width, full.height);
  if (w === full.width) return full;
  try { const small = await createImageBitmap(full, { resizeWidth: w, resizeHeight: h, resizeQuality: "high" }); full.close(); return small; }
  catch { return full; }  // shortcut: 不支持缩放的浏览器用原图，内存大一些
}

export async function analysePhotos(files) {
  const lm = await model("IMAGE");
  const list = [], per = {};
  for (const file of files) {
    let bitmap;
    try { bitmap = await decode(file); }
    catch { list.push({ name: file.name, view: null, why: "这张打不开，换成 JPG 再试" }); continue; }
    const size = { width: bitmap.width, height: bitmap.height };
    const { people, mask } = read(lm.detect(bitmap));
    const one = people[0];
    let why = null, view = null, head = null;
    if (people.length === 0) why = "没认出人，换一张全身照";
    else if (people.length > 1) why = "画面里只能有一个人";
    else if (!seen(one, [11]) && !seen(one, [12])) why = "没拍到肩膀";
    else {
      view = viewOf(one, size);
      const g = view ? frameGates(one, view, { ...size, tilt: "frame", baseRatio: null, partial: true }) : { ok: false, fail: "认不出是正面还是侧面" };
      if (!g.ok) { why = g.fail === "没站直" && view === "side" ? "像是坐着，要站着拍" : g.fail; view = null; }
      else if (view === "side" && !per.side) {
        head = steadyHead(headLooks(lm, bitmap, one, size));
        if (head.turned) { why = head.fail; view = null; } // 侧面各项都靠朝向分前后
      }
    }
    list.push({ name: file.name, view, why });
    if (view && !per[view]) {
      const m = measureOne(one, size, view, mask, head?.facing), notDone = missing(view, m.readings, m.contourFail);
      if (head && "P01" in m.readings) {
        if (head.fail) { delete m.readings.P01; notDone.P01 = head.fail; }
        else { m.readings.P01 = head.value; m.lines.P01 = head.line; }
      }
      per[view] = { ...m, notDone, still: { bitmap, lm: one, ...size, view } };
    } else bitmap.close?.();
  }
  const picked = pickViews(list);
  const views = Object.fromEntries(Object.keys(picked.views).map((v) => [v, per[v]]));
  return { views, rejected: picked.rejected, ...mergeViews(views) };
}

// 重力：要在用户点按钮的那一下请求权限（iPhone）
export async function askMotion() {
  try { if (typeof DeviceMotionEvent?.requestPermission === "function") return (await DeviceMotionEvent.requestPermission()) === "granted"; }
  catch { return false; }
  return typeof DeviceMotionEvent !== "undefined";
}

function gravity() {
  const state = { last: null };
  const on = (e) => { const g = e.accelerationIncludingGravity; if (g && g.y != null) state.last = tiltFromGravity(g); };
  window.addEventListener("devicemotion", on);
  return { get: () => state.last, stop: () => window.removeEventListener("devicemotion", on) };
}

// 现场站一次：连续 15 帧过关后收 3 秒，取中位数（底座第 5 节）
export async function startStand({ video, canvas, view, kind = "natural", on = {}, src = null, baseRatio = null }) {
  on.status?.("正在加载识别…");
  const lm = await model("VIDEO");
  let stream = null;
  if (src) { video.src = src; video.loop = true; video.muted = true; }
  else {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error(window.isSecureContext ? "这个浏览器打不开摄像头" : "要用 https 打开才能用摄像头");
    try { stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 1280 } }, audio: false }); }
    catch (err) { throw new Error(err.name === "NotAllowedError" ? "没给摄像头权限，在浏览器设置里打开后再试" : "打不开摄像头，可能被别的应用占着"); }
    video.srcObject = stream;
  }
  video.playsInline = true;
  await video.play();
  const g = src ? null : gravity();
  let running = true, okRun = 0, startAt = 0, lastT = -1, resolve, reject, fail = null;
  const frames = [], lms = [], rolls = [];
  let still = null;
  const done = new Promise((ok, bad) => { resolve = ok; reject = bad; });
  const stop = () => { running = false; g?.stop(); stream?.getTracks().forEach((t) => t.stop()); };
  const loop = () => {
    if (!running) return;
    if (video.readyState >= 2 && video.currentTime !== lastT) {
      lastT = video.currentTime;
      const size = { width: video.videoWidth, height: video.videoHeight };
      canvas.width = size.width; canvas.height = size.height;
      let res = null;
      try { res = lm.detectForVideo(video, stamp(performance.now())); } catch { /* 这一帧跳过 */ }
      const { people, mask } = read(res);
      const tilt = g?.get();
      const p = people.length === 1 ? unroll(people[0], tilt?.roll ?? null, size) : null;
      const gate = people.length > 1 ? { ok: false, fail: "画面里只能有一个人" }
        : !p ? { ok: false, fail: "没看到人，退后一点站全身" }
        : frameGates(p, view, { ...size, tilt: tilt ? "gravity" : "frame", roll: tilt?.roll, pitch: tilt?.pitch, baseRatio });
      if (!gate.ok) { okRun = 0; frames.length = 0; lms.length = 0; on.status?.(gate.fail); }
      else if (++okRun < 15) on.status?.("站好别动");
      else {
        if (!startAt) startAt = performance.now();
        const m = measureOne(p, size, view, mask);
        frames.push(m.readings); lms.push(p); if (tilt) rolls.push(tilt.roll); fail = m.contourFail;
        if (!still && performance.now() - startAt > 1500) {
          still = { lm: p, ...size, view, lines: m.lines };
          createImageBitmap(video).then((b) => { still.bitmap = b; }).catch(() => {});
        }
        on.status?.("保持住…");
        if (performance.now() - startAt >= 3000) {
          if (moving(lms, size)) { okRun = 0; startAt = 0; frames.length = 0; lms.length = 0; still = null; on.status?.("站好别动"); }
          else {
            stop();
            const readings = aggregate(frames, Math.min(15, frames.length));
            const hip = dist(px(p[23], size), px(p[24], size)), sh = dist(px(p[11], size), px(p[12], size));
            resolve({ readings, notDone: missing(view, readings, fail), frames: frames.length,
              roll: rolls.length ? median(rolls) : null, ratio: view === "side" ? null : sh / hip, still, kind });
            return;
          }
        }
      }
    }
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  return { stop: () => { stop(); reject(new Error("已取消")); }, done };
}

// 视频按固定时间点看（每秒 10 帧、只看前 60 秒）：同一段视频每次看的帧一样，结果也一样
export const VIDEO_FPS = 10;
export function sampleTimes(duration, fps = VIDEO_FPS, maxSeconds = 60) {
  const n = Math.ceil(Math.min(duration, maxSeconds) * fps - 1e-9);
  return Array.from({ length: Math.max(0, n) }, (_, i) => Math.round((i / fps) * 1000) / 1000);
}

const seek = (video, t) => new Promise((ok) => { video.onseeked = () => ok(); video.currentTime = t; setTimeout(ok, 3000); });

// 有的视频（比如浏览器录的）一开始不知道时长：跳到很后面，浏览器就算出来了
async function durationOf(video) {
  if (Number.isFinite(video.duration) && video.duration > 0) return video.duration;
  await seek(video, 1e9);
  return Number.isFinite(video.duration) ? video.duration : video.currentTime;
}

// 上传的站姿视频：逐帧单独量（不带上一帧的跟踪），取过关的最长一段（至少 2 秒）
export async function analyseStandVideo({ file, view, video, canvas, on = {} }) {
  on.status?.("正在加载识别…");
  const lm = await model("IMAGE");
  video.muted = true; video.playsInline = true; video.loop = false; video.src = URL.createObjectURL(file);
  await new Promise((ok, bad) => { video.onloadedmetadata = ok; video.onerror = () => bad(new Error("这个视频放不了，换成 MP4 再试")); });
  const size = { width: video.videoWidth, height: video.videoHeight };
  canvas.width = size.width; canvas.height = size.height;
  const times = sampleTimes(await durationOf(video));
  on.status?.("正在看视频…");
  const flags = [], frames = [], lms = [];
  for (const [i, t] of times.entries()) {
    await seek(video, t);
    let res = null;
    try { res = lm.detect(video); } catch { /* 这一帧跳过 */ }
    const { people, mask } = read(res);
    const p = people.length === 1 ? people[0] : null;
    const ok = !!p && frameGates(p, view, { ...size, tilt: "frame", baseRatio: null }).ok;
    flags.push(ok); lms.push(p);
    frames.push(ok ? measureOne(p, size, view, mask) : null);
    on.progress?.((i + 1) / times.length);
  }
  const run = longestRun(flags, VIDEO_FPS);
  const pick = run ? lms.slice(run[0], run[1]) : [];
  if (!run || moving(pick, size)) return { error: "没找到站稳的一段，站着别动拍 5 秒再传" };
  const got = frames.slice(run[0], run[1]);
  const readings = aggregate(got.map((x) => x.readings), Math.min(15, got.length));
  const midI = Math.floor((run[0] + run[1]) / 2);
  await seek(video, times[midI]);
  let bitmap = null;
  try { bitmap = await createImageBitmap(video); } catch { /* 没有画面就不画 */ }
  return { readings, notDone: missing(view, readings, got[0]?.contourFail), frames: got.length,
    still: { bitmap, lm: lms[midI], ...size, view, lines: frames[midI]?.lines || {} } };
}
