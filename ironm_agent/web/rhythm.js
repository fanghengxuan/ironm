// 摄像头看动作里数次数的那一半（spec §559）：看骨架各部位的波形，挑节奏最明显的那个部位数，不认幅度、不用大模型；认不出人时看画面自己的波形（picture.js）。
// 从研究版搬来（merge60），数值按公开视频定的，别手改；
// 那边改了要一起搬过来，用同样的骨架核对逐段一样。
const MODEL = {"tau": [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 22, 23, 25, 26, 28, 30, 32, 34, 37, 39, 42, 45, 48, 51, 54, 58, 62, 66, 71, 76, 81, 86, 92, 99, 105, 112], "C": {"top": 8, "theta": 0.45, "lam": 0.12, "prior": 0.05, "sw": 2.5, "start": 1.0, "floor": 0.03, "wf": 1.0, "ws": 1.0, "prom": 0.35, "gap": 0.55, "ends": 1, "short": 0.6, "edge": 0.5, "fit": 0.6, "loose": 1}, "mu": [0.3969032178214282, 0.7359247088186354, 0.3931507903494186, 0.42942491680532574, 0.14431218801996684, 0.18926788685524126, 1.7145070715474071, 2.016473114327431], "sd": [1.2365490190314314, 0.2596607328451389, 0.3848122901137334, 0.30144271433165687, 0.10211328105992676, 0.3917212716256741, 1.4987418771296073, 0.9975695898090299], "coef": [0.7397177338241763, 1.0329883580717225, -0.28641193002946846, 1.2204180486647982, -0.013219040506370844, 0.23311919764103034, 0.1081334170134117, -1.1829496569731093], "b": 0.2787815039603568, "ex": {"平举": {"per": [0.9968284559640144, 0.47820568231908417], "parts": {"手": {"end": "多", "pl": 1.1338804275055674}, "肘": {"end": "多", "pl": 0.9261430283171663}, "肩": {"end": "多", "pl": 1.1906311873883615}, "头": {"end": "多", "pl": -1.55644538229359}, "髋": {"end": "多", "pl": -0.4968672715152836}, "膝": {"end": "高", "pl": -0.3172408746933256}, "脚": {"end": "多", "pl": -0.11623556104670145}, "躯干": {"end": "多", "pl": -1.6997770795164049}}}, "深蹲": {"per": [0.7818532613126346, 0.3930674573931967], "parts": {"手": {"end": "低", "pl": 1.6601831114393364}, "肘": {"end": "多", "pl": 1.749842184346385}, "肩": {"end": "多", "pl": 1.5351399887174557}, "头": {"end": "多", "pl": 1.4714322394146573}, "髋": {"end": "多", "pl": 1.5859891611205754}, "膝": {"end": "多", "pl": 1.6765772152717293}, "脚": {"end": "多", "pl": 1.749842184346385}, "躯干": {"end": "多", "pl": 0.05982819683738782}}}, "引体": {"per": [0.6894628058912288, 0.5432133867716722], "parts": {"手": {"end": "多", "pl": 1.5848666517035948}, "肘": {"end": "多", "pl": 1.7518681402007523}, "肩": {"end": "多", "pl": 1.94119982475513}, "头": {"end": "多", "pl": 0.04129405845996503}, "髋": {"end": "多", "pl": 0.6623375964167479}, "膝": {"end": "多", "pl": 0.7368222440626072}, "脚": {"end": "多", "pl": 0.6403417891100912}, "躯干": {"end": "多", "pl": -1.075622770443411}}}, "卧推": {"per": [0.810902780621381, 0.5342227370139743], "parts": {"手": {"end": "多", "pl": -0.05104388672944252}, "肘": {"end": "多", "pl": 0.5140671176901617}, "肩": {"end": "多", "pl": -0.08023743068067485}, "头": {"end": "多", "pl": -1.3832594574247368}, "髋": {"end": "高", "pl": -0.7004464830415569}, "膝": {"end": "高", "pl": -0.7725979971241625}, "脚": {"end": "多", "pl": -1.026982632528855}, "躯干": {"end": "多", "pl": -1.0840841881051997}}}, "开合跳": {"per": [-0.04156011408571241, 0.28346734519284195], "parts": {"手": {"end": "多", "pl": 1.3046830256737278}, "肘": {"end": "多", "pl": 1.3166796869504582}, "肩": {"end": "多", "pl": 1.1927026373548961}, "头": {"end": "多", "pl": -2.1714783961391917}, "髋": {"end": "多", "pl": 0.7550016635571042}, "膝": {"end": "多", "pl": 1.072913045360528}, "脚": {"end": "多", "pl": 1.0518871742774474}, "躯干": {"end": "多", "pl": -4.736198448394496}}}, "仰卧起坐": {"per": [0.8544153281560676, 0.5546254023206131], "parts": {"手": {"end": "高", "pl": 0.5641169208162139}, "肘": {"end": "多", "pl": 0.786237603625957}, "肩": {"end": "多", "pl": 0.7597419693628839}, "头": {"end": "多", "pl": 0.5312344953971972}, "髋": {"end": "多", "pl": 0.7862376036259563}, "膝": {"end": "多", "pl": 0.6140098600012214}, "脚": {"end": "多", "pl": 0.5889743134977747}, "躯干": {"end": "多", "pl": 0.06872933215218029}}}, "俯卧撑": {"per": [0.6071353039033991, 0.6559442085775309], "parts": {"手": {"end": "多", "pl": 0.7923738144565058}, "肘": {"end": "多", "pl": 1.3543693736907068}, "肩": {"end": "多", "pl": 0.7201758529478653}, "头": {"end": "多", "pl": 0.07177968239413095}, "髋": {"end": "多", "pl": 0.8398351391856145}, "膝": {"end": "多", "pl": 0.8773753156244818}, "脚": {"end": "多", "pl": 1.3338685637800411}, "躯干": {"end": "多", "pl": 0.17081773231247058}}}, "弯举": {"per": [1.144, 0.45], "parts": {"手": {"end": "多", "pl": 2.665}, "肘": {"end": "多", "pl": 2.225}, "肩": {"end": "多", "pl": 0.081}, "头": {"end": "多", "pl": -1.176}, "髋": {"end": "多", "pl": -0.55}, "膝": {"end": "多", "pl": -0.378}, "脚": {"end": "多", "pl": -0.621}, "躯干": {"end": "多", "pl": -1.366}, "左手": {"end": "多", "pl": 1.58}, "右手": {"end": "多", "pl": 1.58}}}, "划船": {"per": [1.015, 0.45], "parts": {"手": {"end": "多", "pl": 1.056}, "肘": {"end": "多", "pl": 1.056}, "肩": {"end": "多", "pl": 1.91}, "头": {"end": "多", "pl": -2.234}, "髋": {"end": "多", "pl": 0.742}, "膝": {"end": "多", "pl": 0.46}, "脚": {"end": "多", "pl": -0.325}, "躯干": {"end": "多", "pl": 0.46}}}, "推举": {"per": [0.838, 0.45], "parts": {"手": {"end": "多", "pl": 0.47}, "肘": {"end": "多", "pl": 0.47}, "肩": {"end": "多", "pl": 0.47}, "头": {"end": "多", "pl": -3.219}, "髋": {"end": "多", "pl": -0.999}, "膝": {"end": "多", "pl": -1.705}, "脚": {"end": "多", "pl": -1.705}, "躯干": {"end": "多", "pl": -3.219}}}, "不选": {"per": [0.77, 0.578], "parts": {"手": {"end": "多", "pl": 1.118}, "肘": {"end": "多", "pl": 1.215}, "肩": {"end": "多", "pl": 0.972}, "头": {"end": "多", "pl": -0.962}, "髋": {"end": "多", "pl": 0.263}, "膝": {"end": "多", "pl": 0.226}, "脚": {"end": "多", "pl": 0.157}, "躯干": {"end": "多", "pl": -1.242}, "左手": {"end": "多", "pl": 1.58}, "右手": {"end": "多", "pl": 1.58}}}}};
const FPS = 15;
// 画面当一个部位用（研究 §53）：卧推总用；别的动作一成以上的帧没认出人才用；过半没认出人，骨架就不看了。keep：每帧的移动累加成“移到哪了”，慢慢忘掉旧的；px：画面里动不到 0.3 个像素（按 128 宽算）是读数误差，水印闪一下就这么大。pl：练习视频上画面里第一、二、三明显的那块数得准不准（离线版 §27 的数，直接拿来）
const VIEW = { on: ["卧推", "推举"], keep: 0.97, px: 0.3, miss: 0.1, blind: 0.5, top: 24, like: 0.6, pl: { 平举: [1.42, 1.1, 0.56], 深蹲: [1.65, 1.4, 0.57], 引体: [1.32, 0.49, -0.71], 卧推: [1.08, 0.37, -0.11], 开合跳: [0.24, 0.22, -0.08], 仰卧起坐: [1.43, 0.7, 0.26], 俯卧撑: [0.93, 0.19, -0.06], 弯举: [1.17, 0.61, -0.04], 划船: [1.17, 0.61, -0.04], 推举: [1.17, 0.61, -0.04] , 不选: [1.16, 0.63, 0.03]} };  // 后三个没单独量过，拿前七个的平均
const { tau: TAU, C } = MODEL, K = TAU.length;
const sorted = (a) => Float64Array.from(a).sort();
const pct = (a, p) => { const s = sorted(a), k = (p / 100) * (s.length - 1), i = Math.floor(k); return s.length ? s[i] + (k - i) * ((s[i + 1] ?? s[i]) - s[i]) : NaN; };
const median = (a) => pct(a, 50);
const mean = (a) => { let s = 0; for (const x of a) s += x; return s / a.length; };
const std = (a) => { const m = mean(a); let s = 0; for (const x of a) s += (x - m) ** 2; return Math.sqrt(s / a.length); };
const med5 = (x) => { const n = x.length, o = new Float64Array(n), w = new Float64Array(5); for (let i = 0; i < n; i += 1) { for (let j = -2; j <= 2; j += 1) w[j + 2] = x[Math.min(n - 1, Math.max(0, i + j))]; w.sort(); o[i] = w[2]; } return o; };
const unwrap = (a) => { const o = Float64Array.from(a); let k = 0; for (let i = 1; i < a.length; i += 1) { const d = a[i] - a[i - 1]; if (d > Math.PI) k -= 2 * Math.PI; else if (d < -Math.PI) k += 2 * Math.PI; o[i] = a[i] + k; } return o; };
const corr = (a, b) => { const p = mean(a), q = mean(b); let s = 0, u = 0, v = 0; for (let i = 0; i < a.length; i += 1) { s += (a[i] - p) * (b[i] - q); u += (a[i] - p) ** 2; v += (b[i] - q) ** 2; } return s / Math.sqrt(u * v); };
const angle = (a, b, c) => { const u = [a[0] - b[0], a[1] - b[1]], v = [c[0] - b[0], c[1] - b[1]]; return (Math.acos(Math.max(-1, Math.min(1, (u[0] * v[0] + u[1] * v[1]) / (Math.hypot(...u) * Math.hypot(...v) + 1e-6)))) * 180) / Math.PI; };

function groups(P) {  // 每个部位的几条波形（sig.py signals）
  const mid = (f, a) => [(f[a][0] + f[a + 1][0]) / 2, (f[a][1] + f[a + 1][1]) / 2], dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const S = P.map((f) => mid(f, 11)), Q = P.map((f) => mid(f, 23)), tor = pct(P.map((_, i) => dist(S[i], Q[i])), 75) + 1e-6, G = {}, map = (g) => med5(P.map(g));
  const vis = (js) => { let s = 0; for (const f of P) for (const j of js) s += f[j][2]; return s; }, sd = vis([11, 13, 15, 23, 25, 27]) >= vis([12, 14, 16, 24, 26, 28]) ? 0 : 1;
  G.头 = [map((f) => f[0][1] / tor), map((f) => f[0][0] / tor), map((f, i) => dist(f[0], Q[i]) / tor)];
  for (const [n, j] of [["肩", 11], ["肘", 13], ["手", 15], ["髋", 23], ["膝", 25], ["脚", 27]]) {
    const m = P.map((f) => mid(f, j)), a = [map((_, i) => m[i][1] / tor), map((_, i) => m[i][0] / tor)];
    if (j !== 23) a.push(map((_, i) => (m[i][1] - Q[i][1]) / tor), map((_, i) => dist(m[i], Q[i]) / tor));
    if (j !== 11) a.push(map((_, i) => (m[i][1] - S[i][1]) / tor), map((f) => (dist(f[j], f[11]) + dist(f[j + 1], f[12])) / 2 / tor));
    a.push(map((f) => dist(f[j], f[j + 1]) / tor)); G[n] = a;
  }
  for (const [n, a, b, c] of [["肘", 11, 13, 15], ["肩", 13, 11, 23], ["髋", 11, 23, 25], ["膝", 23, 25, 27]]) {
    G[n].push(map((f) => (angle(f[a], f[b], f[c]) + angle(f[a + 1], f[b + 1], f[c + 1])) / 120), map((f) => angle(f[a + sd], f[b + sd], f[c + sd]) / 60));
  }
  G.手.push(map((f) => (mid(f, 15)[1] - mid(f, 27)[1]) / tor));
  for (const [n, s, e, w, h] of [["左手", 11, 13, 15, 23], ["右手", 12, 14, 16, 24]]) G[n] = [map((f) => (f[w][1] - f[s][1]) / tor), map((f) => dist(f[w], f[s]) / tor), map((f) => dist(f[w], f[h]) / tor), map((f) => angle(f[s], f[e], f[w]) / 60)];  // 单看一只手：左右交替时用（研究 §55）
  G.躯干 = [med5(unwrap(P.map((_, i) => Math.atan2(S[i][0] - Q[i][0], S[i][1] - Q[i][1]))))];
  return G;
}
function adj(x, d, m, R, amp) {  // 前 d 帧和后 d 帧的波形相关；m < d 时只拿 m 帧比（只做两下时用）
  const n = x.length, len = n - d - m + 1; R.fill(0); if (len < 1 || n < 2 * d + 1) return;
  const o = (m + d) >> 1; let a = 0, b = 0, aa = 0, bb = 0, ab = 0;
  for (let i = 0; i < n - d; i += 1) {
    const p = x[i], q = x[i + d]; a += p; b += q; aa += p * p; bb += q * q; ab += p * q;
    if (i >= m) { const u = x[i - m], v = x[i - m + d]; a -= u; b -= v; aa -= u * u; bb -= v * v; ab -= u * v; }
    const s = i - m + 1; if (s < 0) continue;
    const ma = a / m, mb = b / m, sa = Math.sqrt(Math.max(aa / m - ma * ma, 0)), sb = Math.sqrt(Math.max(bb / m - mb * mb, 0)), k = Math.min(sa, sb);
    if (k > amp && s + o < n) R[s + o] = Math.max(0, ((ab / m - ma * mb) / (sa * sb + 1e-9)) * Math.sqrt(k / (Math.max(sa, sb) + 1e-9)) - 0.15 * Math.min(Math.abs(ma - mb) / (k + 1e-9), 3));
  }
}
const STEP = TAU.map((a) => TAU.map((b) => { const s = C.sw * Math.abs(Math.log(a / b)); return s > C.sw * 0.35 ? 9 : s; }));
function track1(X, per, f, start) {  // 每刻的节奏（帧，0 = 没在做）、每条波形的可信度
  const n = X.length ? X[0].length : 0, top = Math.min(2, X.length), keep = [], emit = [];
  TAU.forEach((d) => {
    const Rs = X.map((x) => { const R = new Float32Array(n); adj(x, d, f < 1 ? Math.max(5, Math.trunc(f * d)) : d, R, C.floor); return R; }); keep.push(Rs);
    const z = (Math.log(d / FPS) - per[0]) / per[1], off = -C.theta - 9 * (d / FPS < 0.45) - C.lam * Math.log2(d / FPS) * 0.5 - C.prior * Math.min(z * z, 6) * 0.5, e = new Float64Array(n);
    for (let t = 0; t < n; t += 1) { let a = 0, b = 0; for (const R of Rs) { const v = R[t]; if (v > a) { b = a; a = v; } else if (v > b) b = v; } e[t] = (((top > 1 ? (a + b) / 2 : a) + off) / FPS) * 4; }
    emit.push(e);
  });
  let v = new Float64Array(K + 1).fill(-1e9); v[K] = 0; const B = [];
  for (let t = 0; t < n; t += 1) {
    const u = new Float64Array(K + 1), b = new Uint8Array(K + 1), off = v[K] - start; let j = 0; for (let k = 1; k <= K; k += 1) if (v[k] > v[j]) j = k;
    for (let k = 0; k < K; k += 1) { let best = -1e18, at = 0; for (let q = 0; q < K; q += 1) { const s = v[q] - STEP[k][q]; if (s > best) { best = s; at = q; } } b[k] = best >= off ? at : K; u[k] = Math.max(best, off) + emit[k][t]; }
    u[K] = v[j]; b[K] = j; v = u; B.push(b);
  }
  const p = new Int32Array(n), pi = new Int32Array(n).fill(-1), q = new Float64Array(X.length); let c = 0, on = 0; for (let k = 1; k <= K; k += 1) if (v[k] > v[c]) c = k;
  for (let t = n - 1; t >= 0; t -= 1) { if (c !== K) { p[t] = TAU[c]; pi[t] = c; } c = B[t][c]; }
  for (let t = 0; t < n; t += 1) if (p[t]) { on += 1; for (let i = 0; i < X.length; i += 1) q[i] += keep[pi[t]][i][t]; }
  return [p, q.map((x) => x / Math.max(on, 1))];
}
function track(X, per) { const r = track1(X, per, 1, C.start); return r[0].some((x) => x) ? r : track1(X, per, C.short, 0.3); }
const like = (a, b) => { const p = [], q = []; a.forEach((v, i) => { if (Number.isFinite(v) && Number.isFinite(b[i])) { p.push(v); q.push(b[i]); } }); if (p.length < 11) return 0; const sa = std(p), sb = std(q); return Math.min(sa, sb) > 1e-6 ? corr(p, q) * Math.sqrt(Math.min(sa, sb) / (Math.max(sa, sb) + 1e-9)) : 0; };
function second(x, ok) {  // 第二下定样子，后面的波形对得上才算
  if (ok.length < 3) return ok;
  const at = (t) => { if (t < 0 || t > x.length - 1) return NaN; const i = Math.floor(t); return x[i] + (t - i) * ((x[i + 1] ?? x[i]) - x[i]); };
  const c = ok.map((o, n) => { const h = (n ? o - ok[n - 1] : ok[1] - ok[0]) / 2; return Array.from({ length: 21 }, (_, i) => at(o - h + (2 * h * i) / 20)); });
  let j = -1; for (let n = 0; n < ok.length - 1; n += 1) if (like(c[n], c[n + 1]) >= C.fit) { j = n; break; }
  if (j < 0) return ok;
  const s = Math.max(j, 1), out = [ok[s - 1], ok[s]]; for (let n = s + 1; n < ok.length; n += 1) if (like(c[s], c[n]) >= C.fit) out.push(ok[n]);
  return out;
}
const minOf = (x, a, b) => { let m = Infinity; for (let i = a; i < b; i += 1) if (x[i] < m) m = x[i]; return m; };
function beats(X, p, q, end) {  // 有节奏的那几段里把可信的波形合成一条，数峰 → 时刻（帧）、合成波形
  const n = p.length, W = new Float64Array(n), at = [], seg = [];
  for (let i = 0; i < n; ) { if (!p[i]) { i += 1; continue; } let j = i; while (j < n && p[j]) j += 1; const T = median(p.slice(i, j)); let a = Math.max(0, Math.trunc(i - T)); const b = Math.min(n, Math.trunc(j + T)); if (seg.length && a < seg.at(-1)[1]) { const m = (a + seg.at(-1)[1]) >> 1; seg.at(-1)[1] = m; a = m; } seg.push([a, b, T]); i = j; }
  const best = [...q.keys()].sort((a, b) => q[b] - q[a]).slice(0, 2).filter((j) => q[j] > 0);
  for (const [a, b, T0] of seg) {
    const T = Math.max(Math.trunc(T0), 5), len = b - a; if (len < T || !best.length) continue;
    const Y = best.map((j) => {
      const x = X[j].slice(a, b), k = Math.trunc(1.5 * T) | 1, h = k >> 1, g = (i) => x[Math.min(len - 1, Math.max(0, i))], y = new Float64Array(len); let s = 0;
      for (let i = -h; i <= h; i += 1) s += g(i); for (let i = 0; i < len; i += 1) { y[i] = x[i] - s / k; s += g(i + h + 1) - g(i - h); }      // 去掉慢漂移
      const w = 3 * T, z = new Float64Array(len), all = y.reduce((u, v) => u + v * v, 0) / len;
      for (let i = 0; i < len; i += 1) { if (len < w) { z[i] = all; continue; } let u = 0; const e = i + ((w - 1) >> 1); for (let r = Math.max(0, e - w + 1); r <= Math.min(len - 1, e); r += 1) u += y[r] * y[r]; z[i] = u / w; }
      return y.map((v, i) => (v / (Math.sqrt(z[i]) + 1e-6)) * q[j]);                                                                    // 幅度只跟左右几下比
    }).map((y) => { const m = mean(y); return y.map((v) => v - m); });
    let y = Y[0];
    if (Y.length > 1) { let r = 0, s = 0, t = 0; for (let i = 0; i < len; i += 1) { r += Y[0][i] ** 2; s += Y[0][i] * Y[1][i]; t += Y[1][i] ** 2; } const g = 0.5 * Math.atan2(2 * s, r - t), c = Math.cos(g), d = Math.sin(g); y = y.map((v, i) => c * v + d * Y[1][i]); }
    const h = Math.max(1, Math.trunc(T / 6)), sm = new Float64Array(len); for (let i = 0; i < len; i += 1) { let s = 0; for (let j = -h; j <= h; j += 1) s += y[Math.min(len - 1, Math.max(0, i + j))]; sm[i] = s; }
    const sd = std(sm) + 1e-12; y = sm.map((v) => v / sd); if (end !== "多" && corr(y, X[0].slice(a, b)) < 0) y = y.map((v) => -v);
    const cand = [1, -1].map((g) => {
      const x = y.map((v) => g * v), pk = []; for (let i = 1; i < len - 1; i += 1) if (x[i] >= x[i - 1] && x[i] > x[i + 1]) pk.push(i);
      let ok = []; for (const i of pk.sort((u, v) => x[v] - x[u])) if (ok.every((o) => Math.abs(i - o) >= C.gap * T)) ok.push(i);
      ok.sort((u, v) => u - v); const L = Math.max(1, Math.trunc(T * 0.6)); ok = ok.filter((i) => x[i] - Math.max(minOf(x, Math.max(0, i - L), i + 1), minOf(x, i, Math.min(len, i + L + 1))) > C.prom * 2);
      if (ok.length > 3) { const r = ok.map((i) => Math.min(x[i] - minOf(x, Math.max(0, i - T), i + 1), x[i] - minOf(x, i, Math.min(len, i + T + 1)))), m = median(r.slice(1, -1)); ok = ok.filter((_, i) => (i && i < r.length - 1) || r[i] >= C.edge * m); }  // 头尾起伏不到中间一半的不算
      return [second(x, ok), x];
    });
    const [ok, x] = end === "低" ? cand[0] : end === "高" ? cand[1] : cand[1][0].length > cand[0][0].length ? cand[1] : cand[0];
    W.set(x, a); for (const i of ok) at.push(a + i);
  }
  return [at, W];
}
// 歇一下、越做越慢，间隔变了但样子没变（§46、§47）：有节奏的几截留着，只到空档里找跟前面长得像的补上
const FILL = { fit: 0.6, slow: [1, 1.5, 2], gap: 1.5 };
function fill(X, q, at) {
  if (at.length < 3) return at;
  const J = [...q.keys()].sort((a, b) => q[b] - q[a]).slice(0, 2).filter((j) => q[j] > 0), n = X[0].length, d = at.slice(1).map((v, i) => v - at[i]);
  const cut = (x, c, w) => Array.from({ length: 21 }, (_, i) => { const t = c - w / 2 + (w * i) / 20, k = Math.floor(t); return t < 0 || t > n - 1 ? NaN : x[k] + (t - k) * ((x[k + 1] ?? x[k]) - x[k]); });
  const runs = [[at[0]]]; d.forEach((v, i) => { const by = d.slice(Math.max(0, i - 3), i + 4).filter((_, k) => k !== Math.min(i, 3)); if (by.length && v > FILL.gap * median(by)) runs.push([]); runs.at(-1).push(at[i + 1]); });
  const keep = runs.filter((r) => r.length > 2).map((r) => ({ r, T: median(r.slice(1).map((v, i) => v - r[i])) })); if (!keep.length) return at;
  const mids = (r) => r.slice(1).map((v, i) => (v + r[i]) / 2), x0 = X[J[0]], lv = (L) => median(L.map((t) => x0[Math.round(t)])), { r: r0, T } = keep[0], rest = median(x0.slice(Math.round(r0[0]), n));
  const turn = Math.abs(rest - lv(r0)) < Math.abs(rest - lv(mids(r0)));                                              // 数点落在停顿处：动作在两个数点中间
  const shape = J.map((j) => { const L = (turn ? mids(r0) : r0).map((c) => cut(X[j], c, T)); return Array.from({ length: 21 }, (_, i) => { const v = L.map((c) => c[i]).filter(Number.isFinite); return v.length ? median(v) : NaN; }); });
  const sim = (c, w) => mean(J.map((j, i) => like(shape[i], cut(X[j], c, w))));
  const find = (a, b) => {  // [a, b] 里最像的先挑，互相隔开
    const c = []; for (let t = Math.ceil(a); t <= b; t += Math.max(1, Math.round(T / 12))) for (const k of FILL.slow) { if (t - (k * T) / 2 < 0 || t + (k * T) / 2 > n - 1) continue; const v = sim(t, k * T); if (v >= FILL.fit) c.push([v, t, k * T]); }
    const o = []; for (const e of c.sort((u, v) => v[0] - u[0])) if (o.every((k) => Math.abs(k[1] - e[1]) >= (0.7 * (k[2] + e[2])) / 2)) o.push(e); return o.sort((u, v) => u[1] - v[1]);
  };
  const moves = keep.map(({ r, T: w }) => { const m = mids(r), on = (L) => mean(L.map((c) => sim(c, w))); return (on(m) > on(r) ? m : r).map((c) => [1, c, w]); });  // 每一截都换成“动作中间”的时刻
  const out = [], first = moves[0][0]; let add = 0;
  if (turn) out.push(...find(Math.max(0, first[1] - 1.3 * T), first[1] - 0.7 * T).slice(-1));                          // 第一个停顿点前面那一下
  moves.forEach((m, i) => { out.push(...m); const e = m.at(-1), z = moves[i + 1]?.[0], got = find(e[1] + 0.7 * e[2], z ? z[1] - 0.7 * z[2] : n); add += got.length; out.push(...got); });
  if (!add || (runs.length === 1 && out.length <= at.length)) return at;                                              // 没东西可补：原来的数一个不动
  return out.map((e) => (turn ? Math.min(n - 1, e[1] + e[2] / 2) : e[1]));
}
// 没认出人的帧：前后认出来的连成直线；头尾照抄
function fillP(P) {
  const ok = []; P.forEach((f, i) => { if (f) ok.push(i); }); if (ok.length === P.length || !ok.length) return P;
  let j = 0; return P.map((f, i) => { if (f) return f; while (j < ok.length - 1 && ok[j + 1] < i) j += 1; const a = ok[j], b = ok[j + 1]; if (i < a || b === undefined) return P[a]; const w = (i - a) / (b - a); return P[a].map((q, k) => q.map((v, c) => v + w * (P[b][k][c] - v))); });
}
// 画面里一起动的格子并成一块，最多三块：[{ J 格子, X 整块平均和动得最多的三格 }]
function blocks(V) {
  const sd = V.map(std), left = [...sd.keys()].sort((a, b) => sd[b] - sd[a]).slice(0, VIEW.top), o = [];
  while (left.length && o.length < 3) {
    const a = left[0], g = left.map((i) => [i, i === a ? 1 : corr(V[a], V[i]) || 0]).filter(([, r]) => Math.abs(r) > VIEW.like), m = new Float64Array(V[a].length);
    for (const [i, r] of g) { const k = Math.sign(r) / g.length; V[i].forEach((v, t) => { m[t] += k * v; }); left.splice(left.indexOf(i), 1); }
    const J = g.slice(0, 3).map(([i]) => i); o.push({ J, X: [m, ...J.map((i) => V[i])] });
  }
  return o;
}
// 左右交替着做（弯举，研究 §55）：两只手幅度差不多、又不一起上下。练习视频上一起做的相关最低 0.53，交替的最高 0.39；单臂的另一只手基本不动
const SWAP = { ratio: 0.7, amp: 0.2, like: 0.45 };
const swap = (G) => { const a = G.左手[0], b = G.右手[0], p = std(a), q = std(b); return Math.min(p, q) > SWAP.amp && Math.min(p, q) > SWAP.ratio * Math.max(p, q) && corr(a, b) < SWAP.like; };
// 各部位各数一遍 → 按“哪个最明显”排好：[{ part, p 分数, at 时刻（帧）, T 节奏（帧）, X 最可信的两条波形}]
function count(ex, P0, F) {
  const E = MODEL.ex[ex], miss = P0.filter((f) => !f).length / P0.length, P = fillP(P0), G = miss < 1 ? groups(P) : {};
  const one = (part, X, end, pl) => {
    const [p, q] = track(X, E.per), [at, W] = beats(X, p, q, end), on = p.filter((x) => x), n = at.length, y = n ? at.map((i) => W[i]) : [0], gap = at.slice(1).map((v, i) => Math.log(Math.max((v - at[i]) / FPS, 0.1)));
    let j = 0; q.forEach((v, i) => { if (v > q[j]) j = i; }); const a = on.length ? std(X[j].filter((_, i) => p[i])) / C.floor : 0;
    const f = [pl, q[j], Math.min(gap.length > 1 ? std(gap) : 1, 1.5), on.length / p.length, Math.min(std(y) / (Math.abs(mean(y)) + 0.1), 3), n < 3 ? 1 : 0, Math.log(a + 0.1), Math.log1p(n)];
    const J = [...q.keys()].sort((a, b) => q[b] - q[a]).slice(0, 2).filter((i) => q[i] > 0);
    return { part, key: part, J, G, X: J.map((i) => X[i]), sim: q[j], at: fill(X, q, at), T: on.length ? median(on) : 0, p: 1 / (1 + Math.exp(-f.reduce((s, v, i) => s + ((v - MODEL.mu[i]) / MODEL.sd[i]) * MODEL.coef[i], MODEL.b))) };
  };
  const L = F && miss > VIEW.blind ? [] : Object.entries(E.parts).filter(([p]) => !E.parts.左手 || miss === 1 || swap(G) === (p === "左手" || p === "右手")).map(([part, { end, pl }]) => one(part, G[part], end, pl));
  if (F && (VIEW.on.includes(ex) || miss > VIEW.miss)) {
    const V = G.画面 = Array.from({ length: 96 }, (_, c) => { let y = 0; return med5(F.map((f) => (y = VIEW.keep * y + (f ? f[c] : 0))).map((v) => (v * C.floor) / VIEW.px)); });
    blocks(V).map(({ J, X }) => ({ ...one("画面", X, "多", 0), J })).sort((a, b) => b.sim - a.sim).forEach((r, i) => {
      const up = Math.exp((VIEW.pl[ex][i] / MODEL.sd[0]) * MODEL.coef[0]) * (r.p / (1 - r.p)); L.push({ ...r, part: `画面${i + 1}`, p: up / (1 + up) });  // 第几明显排好了才知道 pl，补进分数里
    });
  }
  return L.sort((a, b) => b.p - a.p);
}

// ---- 边做边数 ------------------------------------------------------------------------------------
// own、any：两个部位没对上时，要数到几下才开口（正在数的是这两个之一 / 不是）；hold：一次多出两下以上，要连着几次重数都这样才认
// resume：一组自己结束后这么多秒以内接着做同样的动作，还是那一组
// rest、off：停了几倍间隔算歇久了、波形差几倍起伏算对不上；keep、drop：最多留多长、太长了切掉多长
const SET = { every: 3, sw: 0.05, idle: 8, hold: 3, keep: 60 * FPS, drop: 20 * FPS, own: 4, any: 6, rest: 2, off: 0.8, resume: 30 };
// 每个动作看哪两个有联系的部位：都跟上同一个节奏才算真开始，站着小晃或比划不算（研究 §45）
const PAIR = { 平举: ["手", "肘"], 卧推: ["手", "肘"], 开合跳: ["手", "肘"], 引体: ["肩", "头"], 俯卧撑: ["肩", "头"], 仰卧起坐: ["肩", "头"], 深蹲: ["肩", "髋"], 弯举: ["手", "肘"], 划船: ["手", "肘"], 推举: ["手", "肘"] };
const LINKS = [["手", "肘"], ["肩", "头"], ["肩", "髋"]];  // 不选动作（研究 §59）：看正在数的部位和跟它相连的
const together = ([a, b]) => a && b && a.at.length && b.at.length && Math.max(a.T, b.T) / Math.min(a.T, b.T) < 1.15;
const started = (ex, est, all) => {
  const find = (two) => two.map((k) => all.find((r) => r.part === k)), both = all.some((r) => r.part === "左手");
  if (ex === "不选" && !both) return LINKS.some((q) => q.includes(est.part) && together(find(q))) || est.at.length >= (est.key === "画面" ? SET.own : SET.any);
  const two = both ? ["左手", "右手"] : PAIR[ex];
  return together(find(two)) || est.at.length >= (two.includes(est.part) || est.key === "画面" ? SET.own : SET.any);
};
// 歇久了才冒出来的一下，波形又跟前面几下对不上：多半是走开、放杠，等下一下来了才认（研究 §48）
function stray({ at, X }) {
  if (at.length < 4) return false; const c = at.at(-1), old = at.slice(-10, -1), T = median(old.slice(1).map((v, i) => v - old[i])); if (c - at.at(-2) <= SET.rest * T) return false;
  const h = Math.round(T / 2), see = Math.min(2 * h + 1, X[0].length - Math.round(c) + h);
  return mean(X.map((x) => { const v = (t, i) => x[Math.min(x.length - 1, Math.max(0, Math.round(t) - h + i))], m = Array.from({ length: 2 * h + 1 }, (_, i) => median(old.map((o) => v(o, i)))); return Math.sqrt(mean(m.slice(0, see).map((y, i) => (v(c, i) - y) ** 2))) / (std(m) + 1e-9); })) > SET.off;
}
// 前后两组是不是同一个动作（§479）：把“一下”的样子对起来，同一个部位、同几条波形；数点可能一组落在底、一组落在顶，错开半下也试。两头都要像
function alike(a, b) {
  const wave = (s, r, off) => r.J.map((j) => {
    const x = s.G[r.key]?.[j]; if (!x) return Array(21).fill(NaN); const n = x.length, L = s.at.map((c) => Array.from({ length: 21 }, (_, i) => { const t = c + (off - 0.5 + i / 20) * s.T, k = Math.floor(t); return t < 0 || t > n - 1 ? NaN : x[k] + (t - k) * ((x[k + 1] ?? x[k]) - x[k]); }));
    return Array.from({ length: 21 }, (_, i) => { const v = L.map((c) => c[i]).filter(Number.isFinite); return v.length ? median(v) : NaN; });
  });
  const one = (r, o) => { const w = wave(r, r, 0); return Math.max(...[0, 0.1, -0.1, 0.4, -0.4, 0.5, -0.5].map((f) => { const v = wave(o, r, f); return mean(w.map((x, i) => like(x, v[i]))); })); };
  return Math.min(one(a, b), one(b, a)) >= C.fit;
}
// ex：深蹲、引体、俯卧撑、卧推、平举、开合跳。每次都把这组从头重数一遍：报出去的只往上走；多报了就不出声，等重数的追上来
export function createCounter(ex, W, H) {
  let P, F, kept, t0, last, est, all, done, from, n, jump, tick, link, prev = null;  // prev：自己结束的上一组；link：这一组跟它是什么关系； P：一秒 15 帧的骨架；done：太长切掉的那一截里每一下的时刻（秒）
  const clear = () => { P = []; F = []; kept = null; t0 = last = null; est = null; all = []; done = []; from = -1; n = 0; jump = 0; tick = 0; link = null; };
  clear();
  const now = () => t0 + (P.length - 1) / FPS, sec = (a) => t0 + a / FPS, total = () => (est ? done.length + est.at.length : 0);
  const list = () => [...done, ...est.at.map(sec)].map((at) => ({ at: at * 1000, gap: (est.T / FPS) * 1000 }));  // 每一下的时刻、平时的间隔（毫秒）
  function trim() {  // 太长了：从某一下切开，前面的记到 done
    const j = est ? est.at.findLastIndex((a) => a < SET.drop) : -1; if (j < 0) { if (P.length > 2 * SET.keep) { P.splice(0, SET.drop); F.splice(0, SET.drop); t0 += SET.drop / FPS; } return; }
    const c = Math.trunc(est.at[j]); done.push(...est.at.slice(0, j + 1).map(sec)); from = 0.4 * est.T; P.splice(0, c); F.splice(0, c); t0 += c / FPS; est.at = est.at.slice(j + 1).map((a) => a - c);
  }
  function pick(sw) {  // 重数一遍，挑最明显的部位；比原来那个好得不多就不换
    const L = (all = count(ex, P, last[2] && F)); L.forEach((r) => { r.at = r.at.filter((a) => a > from); }); const R = L.filter((r) => done.length + r.at.length >= 2), old = est && R.find((r) => r.part === est.part);
    if (R.length) est = old && R[0].p <= old.p + sw ? old : R[0]; return R.length > 0;
  }
  const base = () => (link === "同一组" ? prev.reps.length : 0);
  const relate = () => { link = !prev ? null : !alike(prev, est) ? "不像" : list()[0].at - prev.reps.at(-1).at < SET.resume * 1000 ? "同一组" : "新一组"; return link !== "不像" || total() >= Math.min(prev.reps.length + 1, SET.any); };  // 不像刚才那组的：比它多、或到 6 下才认
  function look(out) {
    if (!pick(SET.sw) || (!n && !started(ex, est, all)) || stray(est) || (!n && !relate())) return;
    const m = total(); jump = m > n + 1 && n ? jump + 1 : 0; if (m <= n || (jump && jump < SET.hold)) return;
    list().slice(n).forEach((r, i) => out.push({ type: "rep", n: base() + n + i + 1, late: !n && n + i + 1 < m, ...r })); n = m; jump = 0; kept = { list: list(), est: { ...est } };  // 只有开始时补上的算 late
  }
  const lost = () => { const L = list(), g = L[0].gap; return kept.list.filter((r) => r.at < L[0].at - g || r.at > L.at(-1).at + g).length > 2; };  // 结束时重数，把报过的一截整个丢了
  return {
    // t 毫秒；lm：33 个点（x、y 是 0–1 的画面坐标），没认出人给 null。返回 { type: "rep", n, late, at, gap }、{ type: "set", reps, list }（list：最后重数的每一下）
    // v：这一帧画面的波形（picture.js），没有就只看骨架；有它的时候没认出人也接着数
    step(t, lm, v = null) {
      const out = []; t /= 1000;
      if (lm || v) {
        const f = lm && lm.map((q) => [q.x * W, q.y * H, q.visibility ?? 1]);
        if (!P.length) { P.push(f); F.push(v); t0 = t; } else for (let g = now() + 1 / FPS; g <= t + 1e-9; g = now() + 1 / FPS) {  // 补成一秒 15 帧
          const w = (g - last[0]) / (t - last[0]), a = last[1]; P.push(a && f ? f.map((q, j) => q.map((v, c) => a[j][c] + w * (v - a[j][c]))) : null); F.push(v); tick += 1;
        }
        last = [t, f, v]; if (tick >= SET.every) { tick = 0; look(out); if (P.length > SET.keep) trim(); }
      }
      if ((n || link === "不像") && est?.at.length && t - sec(est.at.at(-1)) > Math.max(SET.idle, (3 * est.T) / FPS)) out.push(...this.pause());
      return out;
    },
    // 这组自己结束（停久了、走开了）：记住它，后面又数出来的跟它对。again：接着上一组、或者顶掉上一组
    pause() {
      const out = [], fresh = !n && P.length && pick(0) && relate();  // 停下来还没开过口的，也把总数报出来
      if (n && pick(0) && total() > n && stray(est)) est.at.pop();
      const back = n && (total() < n || lost());  // 重数比报过的还少：按报过的算（研究 §60）
      if (back) est = kept.est; const L = back ? kept.list : n || fresh ? list() : [];
      if (n || fresh) { const reps = [...(link === "同一组" ? prev.reps : []), ...L]; out.push({ type: "set", reps: reps.length, list: reps, again: link === "同一组" || link === "不像" }); prev = { reps, part: est.part, key: est.key, J: est.J, G: est.G, T: est.T, at: est.at }; }
      clear(); return out;
    },
    get part() { return est?.part; },
    get picture() { return !!est?.part.startsWith("画面"); },  // 现在数的是画面：认不出人不等于走开了
    end() { const out = this.pause(); prev = null; return out; },  // 点“完成这组”：下一组从头来
  };
}
