/**
 * Abstract — two painted (not ASCII) wallpapers in the style of soft abstract desktop pictures.
 *
 * `silk`: dark satin sheets sweeping up from the bottom-left and curling off the top, each edged
 * with a thin line of light. They ripple slowly, a sheen slides along them and a blue light
 * breathes at the right.
 *
 * `ridges`: layered ridges in pink, magenta and violet falling into a misty valley. They sway a
 * little, mist drifts through the valley, and the colours follow the clock: pale by day, warm at
 * dawn and dusk, deep indigo at night.
 *
 * Paints the canvas itself (scene.paint, core/app.js). The soft fills are painted at half
 * resolution and scaled up, which is cheap and suits them; silk's edge lines go on top at full
 * resolution.
 *
 * URL params: style=silk (or ridges), hour=13.5 (pin the time of day), cycle=120 (a whole day
 * in this many seconds).
 */
Wallpaper.scene("abstract", (api) => {
  "use strict";

  const { grid, params, floatParam, setTheme } = api;
  const { clamp, lerp, smoothstep } = Wallpaper.math;

  const STYLES = ["silk", "ridges"];
  const STYLE = STYLES.includes(params.get("style")) ? params.get("style") : STYLES[0];
  const PIN_HOUR = floatParam("hour", NaN);
  const CYCLE = floatParam("cycle", 0);
  /** The soft layer's resolution, as a fraction of the screen's device pixels. */
  const SOFT = 0.5;

  setTheme("dark");

  let W = 0, H = 0;
  const soft = document.createElement("canvas");
  const sg = soft.getContext("2d", { alpha: false });

  // ------------------------------------------------------------- the clock

  const started = performance.now();
  function clockHour() {
    const d = new Date();
    const h = Number.isFinite(PIN_HOUR) ? PIN_HOUR : d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600;
    const run = CYCLE > 0 ? ((performance.now() - started) / 1000 / CYCLE) * 24 : 0;
    return (((h + run) % 24) + 24) % 24;
  }

  /** Light through the day: [hour, sky top, sky bottom, brightness, tint]. */
  const NIGHT = [[26, 26, 52], [50, 42, 84], 0.4, [0.78, 0.82, 1.22]];
  const DAY = [[212, 224, 238], [230, 226, 238], 1, [1, 1, 1]];
  const LIGHT = [
    [0, ...NIGHT],
    [4.8, ...NIGHT],
    [6.4, [196, 168, 204], [252, 202, 188], 0.8, [1.1, 0.9, 0.9]],
    [8.5, ...DAY],
    [16.5, ...DAY],
    [18.4, [188, 148, 192], [252, 172, 160], 0.78, [1.12, 0.88, 0.9]],
    [19.8, [60, 48, 94], [104, 72, 116], 0.52, [0.92, 0.85, 1.15]],
    [21, ...NIGHT],
    [24, ...NIGHT],
  ];
  const env = { top: [0, 0, 0], bottom: [0, 0, 0], light: 1, tint: [1, 1, 1], day: 1 };

  function setEnv(hour) {
    let i = 0;
    while (i < LIGHT.length - 2 && LIGHT[i + 1][0] <= hour) i++;
    const a = LIGHT[i], b = LIGHT[i + 1], k = smoothstep(a[0], b[0], hour);
    for (let c = 0; c < 3; c++) {
      env.top[c] = lerp(a[1][c], b[1][c], k);
      env.bottom[c] = lerp(a[2][c], b[2][c], k);
      env.tint[c] = lerp(a[4][c], b[4][c], k);
    }
    env.light = lerp(a[3], b[3], k);
    env.day = smoothstep(5.6, 7.5, hour) * (1 - smoothstep(18, 20, hour));
  }

  // ------------------------------------------------------------- helpers

  const rgb = (c, a = 1) =>
    `rgba(${Math.round(clamp(c[0], 0, 255))},${Math.round(clamp(c[1], 0, 255))},${Math.round(clamp(c[2], 0, 255))},${a})`;
  const mixc = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
  /** A colour under the current light. */
  const lit = (c, k = 1) => [c[0] * env.light * k * env.tint[0], c[1] * env.light * k * env.tint[1], c[2] * env.light * k * env.tint[2]];

  /**
   * Points given as [u, v] fractions of the screen, in px, each swaying slowly on its own. The
   * end points sway least: they sit off-screen and anchor the curve.
   */
  function sway(pts, t, amp, seed) {
    return pts.map(([u, v], i) => {
      const a = i === 0 || i === pts.length - 1 ? amp * 0.3 : amp;
      return [
        (u + a * Math.sin(t * 0.09 + i * 1.7 + seed)) * W,
        (v + a * Math.sin(t * 0.067 + i * 2.3 + seed * 1.3)) * H,
      ];
    });
  }

  /** A smooth curve through the points (Catmull-Rom as Béziers), continuing the current path. */
  function curve(ctx, P) {
    ctx.lineTo(P[0][0], P[0][1]);
    for (let i = 0; i < P.length - 1; i++) {
      const p0 = P[Math.max(0, i - 1)], p1 = P[i], p2 = P[i + 1], p3 = P[Math.min(P.length - 1, i + 2)];
      ctx.bezierCurveTo(
        p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6,
        p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6,
        p2[0], p2[1],
      );
    }
  }

  function strokeCurve(ctx, P) {
    ctx.beginPath();
    ctx.moveTo(P[0][0], P[0][1]);
    curve(ctx, P);
    ctx.stroke();
  }

  // ======================================================== silk

  /**
   * The sheets, back to front. Each is the region up and to the left of its curve, which runs
   * from the bottom-left (or the bottom) to the top edge (or the right). They never cross.
   */
  // Traced from the reference picture: u across its width, v down its height (it is SILK_ASPECT
  // wide to 1 tall), bottom to top. The right three fan out of the top-right corner; the left two
  // come in at the top, swell into a round hook and sweep down to the bottom-left.
  const SILK = [
    {
      base: [22, 27, 46], sheen: [96, 120, 200], edge: [140, 158, 214], edgeA: 0.7,
      pts: [[0.668, 1.08], [0.672, 1.0], [0.678, 0.846], [0.704, 0.72], [0.743, 0.595], [0.799, 0.489], [0.864, 0.376], [0.929, 0.282], [0.972, 0.188], [0.995, 0.1], [1.01, 0.0]],
    },
    {
      base: [15, 16, 30], sheen: [90, 102, 190], edge: [124, 138, 206], edgeA: 0.6,
      pts: [[0.29, 1.08], [0.298, 1.0], [0.311, 0.909], [0.346, 0.802], [0.41, 0.689], [0.497, 0.589], [0.605, 0.489], [0.734, 0.388], [0.864, 0.288], [0.95, 0.188], [0.99, 0.09], [1.01, -0.02]],
    },
    {
      base: [22, 21, 34], sheen: [104, 100, 198], edge: [136, 140, 232], edgeA: 0.85,
      pts: [[0.0, 1.08], [0.026, 0.94], [0.073, 0.846], [0.143, 0.752], [0.238, 0.664], [0.346, 0.583], [0.475, 0.495], [0.605, 0.407], [0.734, 0.326], [0.864, 0.238], [0.95, 0.157], [0.99, 0.07], [1.01, -0.03]],
    },
    {
      base: [26, 24, 40], sheen: [120, 110, 214], edge: [158, 148, 248], edgeA: 0.95, double: true,
      pts: [[-0.02, 1.08], [0.008, 0.93], [0.039, 0.815], [0.099, 0.714], [0.181, 0.626], [0.281, 0.545], [0.389, 0.476], [0.497, 0.414], [0.596, 0.351], [0.674, 0.282], [0.717, 0.226], [0.73, 0.163], [0.708, 0.081], [0.648, 0.025], [0.56, 0.0], [0.48, -0.02]],
    },
    {
      base: [34, 31, 52], sheen: [122, 110, 214], edge: [156, 146, 246], edgeA: 0.9, double: true,
      pts: [[-0.03, 1.06], [0.0, 0.95], [0.022, 0.8], [0.069, 0.664], [0.143, 0.551], [0.225, 0.439], [0.294, 0.351], [0.341, 0.263], [0.362, 0.188], [0.358, 0.12], [0.328, 0.048], [0.27, 0.0], [0.2, -0.04]],
    },
  ];
  const SILK_ASPECT = 1.45;

  /**
   * Silk's points in px: the reference fills the screen like a "fill" desktop picture (scaled to
   * cover, centred, the overflow cropped), so its curves keep their shape on any screen. They
   * sway in one smooth field, so neighbouring lines move together and never cross.
   */
  function silkPoints(pts, t, seed) {
    const s = Math.max(W / SILK_ASPECT, H), ox = (W - SILK_ASPECT * s) / 2, oy = (H - s) / 2, A = 0.014;
    return pts.map(([u, v], i) => {
      const du = A * Math.sin(t * 0.09 + v * 3.1 + u * 1.7) + A * 0.2 * Math.sin(t * 0.13 + i + seed);
      const dv = A * Math.sin(t * 0.07 + u * 3.4 - v * 1.6) + A * 0.2 * Math.sin(t * 0.11 + i * 1.3 + seed);
      return [ox + (u + du) * SILK_ASPECT * s, oy + (v + dv) * s];
    });
  }

  /** Where the blue light sits in the reference (right edge, a little above the middle), in px. */
  function silkGlow() {
    const s = Math.max(W / SILK_ASPECT, H), ox = (W - SILK_ASPECT * s) / 2, oy = (H - s) / 2;
    return [ox + 1.0 * SILK_ASPECT * s, oy + 0.44 * s, 0.42 * SILK_ASPECT * s];
  }

  /**
   * A soft, blurred stroke along a curve: drawn far off to the side so that only its shadow,
   * which canvas blurs, lands where it belongs. shadowBlur works in WebKitGTK too, where
   * ctx.filter may not.
   */
  function blurStroke(ctx, P, width, color, blur, dx = 0, dy = 0) {
    const sx = soft.width / W, sy = soft.height / H, off = W * 4;
    ctx.save();
    ctx.translate(-off, 0);
    ctx.lineWidth = width;
    ctx.strokeStyle = "#000";
    ctx.shadowColor = color;
    ctx.shadowBlur = blur * sx;
    ctx.shadowOffsetX = (off + dx) * sx;
    ctx.shadowOffsetY = dy * sy;
    strokeCurve(ctx, P);
    ctx.restore();
  }

  /** Silk stays dark: day only lifts it a little; dusk and dawn warm the sheen. */
  function silkLight(c, k = 1) {
    const L = lerp(0.82, 1.08, env.day) * k;
    return [c[0] * L * lerp(1, env.tint[0], 0.15), c[1] * L * lerp(1, env.tint[1], 0.15), c[2] * L * lerp(1, env.tint[2], 0.15)];
  }

  function sheetPath(ctx, P) {
    ctx.beginPath();
    ctx.moveTo(P[0][0], P[0][1]);
    curve(ctx, P);
    const last = P[P.length - 1];
    ctx.lineTo(last[0], -0.2 * H);
    ctx.lineTo(-0.2 * W, -0.2 * H);
    ctx.lineTo(-0.2 * W, P[0][1]);
    ctx.closePath();
  }

  function paintSilkSoft(ctx, t, sheets) {
    const bg = ctx.createLinearGradient(0, 0, W, H);
    bg.addColorStop(0, rgb(silkLight([22, 20, 34])));
    bg.addColorStop(1, rgb(silkLight([14, 16, 28])));
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);
    // The light on the right, breathing.
    const breath = 0.8 + 0.2 * Math.sin(t * 0.21);
    const [lx, ly, lr] = silkGlow();
    const glow = ctx.createRadialGradient(lx, ly, 0, lx, ly, lr);
    glow.addColorStop(0, rgb(silkLight([126, 146, 190]), (0.8 * breath).toFixed(3)));
    glow.addColorStop(0.5, rgb(silkLight([70, 86, 130]), (0.35 * breath).toFixed(3)));
    glow.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, W, H);

    ctx.lineJoin = "round";
    sheets.forEach((s, i) => {
      const P = s.P;
      // The shadow this sheet casts on the one behind it, just below its edge.
      blurStroke(ctx, P, W * 0.03, "rgba(2,2,8,0.85)", W * 0.04, W * 0.012, H * 0.02);
      const fill = ctx.createLinearGradient(0, 0, W * 0.8, H);
      fill.addColorStop(0, rgb(silkLight(s.base, 1.1)));
      fill.addColorStop(1, rgb(silkLight(s.base, 0.85)));
      ctx.fillStyle = fill;
      sheetPath(ctx, P);
      ctx.fill();

      ctx.save();
      sheetPath(ctx, P);
      ctx.clip();
      // A broad sheen along the inside of the edge, swelling and fading slowly.
      const col = silkLight(s.sheen);
      const swell = 0.55 + 0.2 * Math.sin(t * 0.13 + i * 1.9);
      blurStroke(ctx, P, W * 0.1, rgb(col, (0.5 * swell).toFixed(3)), W * 0.12);
      blurStroke(ctx, P, W * 0.014, rgb(col, (0.5 * swell).toFixed(3)), W * 0.02);
      // And a glow sliding slowly along the sheet, like light moving over satin.
      const k = 0.5 + 0.45 * Math.sin(t * 0.035 + i * 1.3);
      const j = Math.min(P.length - 2, Math.floor(k * (P.length - 1)));
      const f = k * (P.length - 1) - j;
      const gx = lerp(P[j][0], P[j + 1][0], f) - W * 0.06, gy = lerp(P[j][1], P[j + 1][1], f) - H * 0.04;
      const glow = ctx.createRadialGradient(gx, gy, 0, gx, gy, W * 0.22);
      glow.addColorStop(0, rgb(col, 0.22));
      glow.addColorStop(1, rgb(col, 0));
      ctx.fillStyle = glow;
      ctx.fillRect(0, 0, W, H);
      ctx.restore();
    });
  }

  /** The thin bright edges, at full resolution. */
  function paintSilkEdges(ctx, t, sheets) {
    ctx.lineCap = "round";
    sheets.forEach((s, i) => {
      const col = silkLight(s.edge, 1.05);
      const c = 0.5 + 0.35 * Math.sin(t * 0.045 + i * 1.3);
      const line = ctx.createLinearGradient(0, H, W, 0);
      line.addColorStop(0, rgb(col, 0.35));
      line.addColorStop(clamp(c, 0.02, 0.98), rgb(col, 1));
      line.addColorStop(1, rgb(col, 0.7));
      ctx.strokeStyle = line;
      ctx.globalAlpha = 0.22 * s.edgeA;
      ctx.lineWidth = Math.max(5, W * 0.005);
      strokeCurve(ctx, s.P);
      // The two front sheets show their thickness: a fainter second edge just outside the first.
      if (s.double) {
        const d = Math.max(2.5, W * 0.0022);
        ctx.save();
        ctx.translate(d, d * 0.5);
        ctx.globalAlpha = 0.4 * s.edgeA;
        ctx.lineWidth = Math.max(1, W * 0.0008);
        strokeCurve(ctx, s.P);
        ctx.restore();
      }
      ctx.globalAlpha = s.edgeA;
      ctx.lineWidth = Math.max(1.8, W * (s.double ? 0.0016 : 0.0012));
      strokeCurve(ctx, s.P);
    });
    ctx.globalAlpha = 1;
  }

  // ======================================================== ridges

  /**
   * The ridges, back to front. A "left" ridge fills below its line (which runs in from the left
   * edge); a "right" one fills to the right of its line (which rises from the bottom). `haze`
   * fades it toward the sky.
   */
  const RIDGES = [
    { side: "right", haze: 0.8, c: [214, 206, 232], pts: [[0.22, 1.15], [0.3, 0.6], [0.38, 0.34], [0.46, 0.16], [0.56, 0.06], [0.7, 0.02], [0.85, -0.02], [1.06, -0.06]] },
    { side: "right", haze: 0.62, c: [216, 184, 216], pts: [[0.42, 1.15], [0.48, 0.62], [0.55, 0.4], [0.62, 0.26], [0.68, 0.12], [0.76, 0.04], [0.88, -0.02], [1.06, -0.04]] },
    { side: "right", haze: 0.42, c: [212, 158, 200], pts: [[0.5, 1.15], [0.55, 0.66], [0.61, 0.47], [0.67, 0.36], [0.74, 0.18], [0.82, 0.08], [0.92, 0.02], [1.06, 0.0]] },
    { mist: true },
    { side: "left", haze: 0.12, c: [212, 124, 142], pts: [[-0.05, 0.06], [0.05, 0.08], [0.14, 0.12], [0.22, 0.17], [0.27, 0.25], [0.33, 0.3], [0.4, 0.37], [0.47, 0.5], [0.55, 0.66], [0.65, 0.86], [0.72, 1.15]] },
    { side: "left", haze: 0.08, c: [200, 92, 160], pts: [[-0.05, 0.15], [0.08, 0.17], [0.16, 0.22], [0.24, 0.3], [0.32, 0.35], [0.38, 0.41], [0.44, 0.51], [0.52, 0.67], [0.6, 0.84], [0.66, 1.15]] },
    { side: "right", haze: 0.15, c: [200, 112, 162], pts: [[0.52, 1.15], [0.58, 0.7], [0.66, 0.56], [0.75, 0.42], [0.82, 0.28], [0.88, 0.2], [0.95, 0.15], [1.06, 0.13]] },
    { mist: true, low: true },
    { side: "left", haze: 0.04, c: [186, 68, 176], pts: [[-0.05, 0.24], [0.06, 0.28], [0.12, 0.34], [0.2, 0.39], [0.28, 0.43], [0.36, 0.49], [0.43, 0.59], [0.5, 0.71], [0.57, 0.86], [0.62, 1.15]] },
    { side: "right", haze: 0.06, c: [178, 64, 200], pts: [[0.56, 1.15], [0.66, 0.86], [0.76, 0.73], [0.86, 0.64], [0.95, 0.55], [1.06, 0.5]] },
    { side: "left", haze: 0, c: [148, 40, 192], pts: [[-0.05, 0.37], [0.08, 0.42], [0.2, 0.48], [0.3, 0.53], [0.4, 0.61], [0.5, 0.72], [0.58, 0.8], [0.68, 0.86], [0.8, 0.88], [0.92, 0.85], [1.06, 0.8]] },
    { side: "left", haze: 0, c: [112, 30, 204], pts: [[-0.05, 0.47], [0.1, 0.5], [0.25, 0.56], [0.37, 0.64], [0.47, 0.75], [0.58, 0.84], [0.7, 0.89], [0.82, 0.9], [0.93, 0.87], [1.06, 0.84]] },
    { side: "left", haze: 0, c: [78, 20, 190], pts: [[-0.05, 0.57], [0.12, 0.58], [0.27, 0.62], [0.38, 0.68], [0.47, 0.77], [0.57, 0.86], [0.69, 0.92], [0.82, 0.95], [0.94, 0.93], [1.06, 0.92]] },
    { side: "left", haze: 0, c: [50, 20, 142], pts: [[-0.05, 0.68], [0.15, 0.72], [0.3, 0.79], [0.42, 0.87], [0.55, 0.95], [0.7, 1.0], [0.85, 1.03], [1.06, 1.06]] },
    { side: "left", haze: 0, c: [32, 18, 104], pts: [[-0.05, 0.8], [0.18, 0.84], [0.34, 0.91], [0.48, 0.99], [0.58, 1.15]] },
  ];

  /** Banks of mist drifting through the valley: [u, v, radius, speed, phase]. */
  const MIST = [
    [0.45, 0.3, 0.3, 0.006, 0], [0.62, 0.22, 0.26, -0.004, 1.3], [0.55, 0.45, 0.24, 0.005, 2.1],
    [0.7, 0.55, 0.22, -0.006, 3.4], [0.5, 0.62, 0.2, 0.004, 4.2],
  ];

  function paintMist(ctx, t, low) {
    const c = mixc(env.bottom, [255, 255, 255], 0.25 * env.light);
    for (const [u, v, r, speed, ph] of MIST) {
      if (low !== v > 0.4) continue;
      const x = (u + 0.08 * Math.sin(t * speed * 6 + ph)) * W, y = (v + 0.02 * Math.sin(t * 0.05 + ph)) * H, R = r * W;
      const a = (0.22 + 0.12 * Math.sin(t * 0.07 + ph * 2)) * lerp(0.6, 1, env.day);
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(1, 0.45);
      const g = ctx.createRadialGradient(0, 0, 0, 0, 0, R);
      g.addColorStop(0, rgb(c, a.toFixed(3)));
      g.addColorStop(1, rgb(c, 0));
      ctx.fillStyle = g;
      ctx.fillRect(-R, -R, R * 2, R * 2);
      ctx.restore();
    }
  }

  function paintRidges(ctx, t) {
    const sky = ctx.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, rgb(env.top));
    sky.addColorStop(0.6, rgb(env.bottom));
    sky.addColorStop(1, rgb(env.bottom));
    ctx.fillStyle = sky;
    ctx.fillRect(0, 0, W, H);

    RIDGES.forEach((r, i) => {
      if (r.mist) return paintMist(ctx, t, !!r.low);
      const P = sway(r.pts, t, 0.008, i * 0.9);
      ctx.beginPath();
      ctx.moveTo(P[0][0], r.side === "right" ? 1.2 * H : P[0][1]);
      curve(ctx, P);
      const last = P[P.length - 1];
      if (r.side === "right") {
        ctx.lineTo(1.2 * W, last[1]);
        ctx.lineTo(1.2 * W, 1.2 * H);
      } else {
        ctx.lineTo(last[0], 1.2 * H);
        ctx.lineTo(P[0][0], 1.2 * H);
      }
      ctx.closePath();
      // Lighter, hazier along the top, deeper below.
      let top = Infinity;
      for (const p of P) top = Math.min(top, p[1]);
      const base = lit(r.c);
      const fill = ctx.createLinearGradient(0, Math.max(0, top), 0, H);
      fill.addColorStop(0, rgb(mixc(base, env.bottom, Math.min(1, r.haze + 0.18))));
      fill.addColorStop(0.5, rgb(mixc(base, env.bottom, r.haze)));
      fill.addColorStop(1, rgb(mixc(lit(r.c, 0.86), env.bottom, r.haze * 0.8)));
      ctx.fillStyle = fill;
      ctx.fill();
    });

    // Sunlight sliding slowly across the upper slopes by day.
    if (env.day > 0.02) {
      const x = W * (0.55 + 0.3 * Math.sin(t * 0.02)), R = W * 0.5;
      const g = ctx.createRadialGradient(x, H * 0.1, 0, x, H * 0.1, R);
      g.addColorStop(0, `rgba(255,246,236,${(0.18 * env.day).toFixed(3)})`);
      g.addColorStop(1, "rgba(255,246,236,0)");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, W, H);
    }
  }

  // ------------------------------------------------------------- scene

  function resize() {
    W = grid.W;
    H = grid.H;
    soft.width = Math.max(1, Math.ceil(W * grid.dpr * SOFT));
    soft.height = Math.max(1, Math.ceil(H * grid.dpr * SOFT));
  }

  /** The menu, island and other glass go light over pale daytime ridges, dark otherwise. */
  let theme = "dark";
  function followTheme() {
    const next = STYLE === "ridges" && env.light > 0.7 ? "light" : "dark";
    if (next !== theme) setTheme((theme = next));
  }

  function paint(g, w, h, t) {
    setEnv(clockHour());
    followTheme();
    sg.setTransform(soft.width / W, 0, 0, soft.height / H, 0, 0);
    let sheets = null;
    if (STYLE === "silk") {
      sheets = SILK.map((s, i) => ({ ...s, P: silkPoints(s.pts, t, i * 1.1) }));
      paintSilkSoft(sg, t, sheets);
    } else {
      paintRidges(sg, t);
    }
    g.imageSmoothingEnabled = true;
    g.drawImage(soft, 0, 0, W, H);
    if (sheets) paintSilkEdges(g, t, sheets);
  }

  return { resize, paint, chat: false };
});
