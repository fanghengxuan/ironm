// 画面自己的波形（研究 spec §53）：不靠骨架、不用模型。64×48 的灰度分 8×6 格，每格从上一帧到这一帧往哪动了多少（减掉整个画面一起动的）。
export const PIC = { w: 64, h: 48, cols: 8, rows: 6 };
const { w: PW, h: PH, cols: CO, rows: RO } = PIC, CELLS = CO * RO;
const blur = (g) => { const o = new Float32Array(PW * PH); for (let y = 0; y < PH; y += 1) for (let x = 0; x < PW; x += 1) { let s = 0; for (let j = -1; j <= 1; j += 1) for (let i = -1; i <= 1; i += 1) s += g[Math.min(PH - 1, Math.max(0, y + j)) * PW + Math.min(PW - 1, Math.max(0, x + i))] * (i ? 1 : 2) * (j ? 1 : 2); o[y * PW + x] = s / 16; } return o; };
const mid = (a) => { const s = Float32Array.from(a).sort(); return (s[(s.length - 1) >> 1] + s[s.length >> 1]) / 2; };
// g：64×48 的灰度（0–255）。返回 96 个数：48 格横着动、48 格竖着动（按 128 宽的像素算，跟离线版一个单位）；第一帧返回 null
export function createPicture() {
  let prev = null;
  return (g) => {
    const b = blur(g), a = prev; prev = b; if (!a) return null; const out = new Float32Array(2 * CELLS), cw = PW / CO, ch = PH / RO;
    for (let c = 0; c < CELLS; c += 1) {
      const x0 = (c % CO) * cw, y0 = Math.floor(c / CO) * ch; let xx = 0, yy = 0, xy = 0, xt = 0, yt = 0, st = 0, sx = 0, sy = 0, n = 0;
      for (let y = Math.max(1, y0 - 2); y < Math.min(PH - 1, y0 + ch + 2); y += 1) for (let x = Math.max(1, x0 - 2); x < Math.min(PW - 1, x0 + cw + 2); x += 1) {
        const i = y * PW + x, ix = (a[i + 1] - a[i - 1] + b[i + 1] - b[i - 1]) / 4, iy = (a[i + PW] - a[i - PW] + b[i + PW] - b[i - PW]) / 4, it = b[i] - a[i];
        xx += ix * ix; yy += iy * iy; xy += ix * iy; xt += ix * it; yt += iy * it; st += it; sx += ix; sy += iy; n += 1;
      }
      xt -= (sx * st) / n; yt -= (sy * st) / n; xx += 4 * n - (sx * sx) / n; yy += 4 * n - (sy * sy) / n; xy -= (sx * sy) / n;  // 整格一起变亮变暗不算动；没纹理的格子压到 0
      const d = xx * yy - xy * xy; out[c] = (2 * (xy * yt - yy * xt)) / d; out[CELLS + c] = (2 * (xy * xt - xx * yt)) / d;
    }
    for (const s of [0, CELLS]) { const m = mid(out.subarray(s, s + CELLS)); for (let c = 0; c < CELLS; c += 1) out[s + c] -= m; }
    return out;
  };
}
