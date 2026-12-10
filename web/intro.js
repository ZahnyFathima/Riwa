"use strict";

// Intro: a painted take on a night photo of the Moreeb Dune festival. The camera pushes in and tilts up to the stars,
// Liwa is written in a flowing script and breathes with a soft
// glow, fireworks bloom, then the camera flies smoothly into the letters and the site fades in behind them.
(() => {
  const root = document.getElementById("night");
  const arrive = () => document.body.classList.add("arrived");
  if (!root) { arrive(); return; }
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || location.hash === "#login") { root.remove(); arrive(); return; }
  document.documentElement.classList.add("intro-lock");

  const scene = root.querySelector(".night-scene"), ctx = scene.getContext("2d", { alpha: false });
  const logoCanvas = root.querySelector(".night-logo");
  const slot = root.querySelector(".sky-logo");

  // Timeline, in seconds.
  const ZOOM = [0.1, 2.1], TILT = [1.5, 3.5], LOGO = 3.0, DIVE = 7.6, DIVE_LEN = 2.3, END = DIVE + DIVE_LEN;
  const ZOOM_TO = 1.35, FOCUS_Y = 0.36, DIVE_TO = 70;
  const BURSTS = [
    { at: 5.6, x: 0.2, y: 0.46, size: 1.0, c: ["255,214,140", "255,186,96", "255,240,214"] },
    { at: 6.05, x: 0.8, y: 0.42, size: 0.9, c: ["255,120,130", "255,196,196", "255,236,236"] },
    { at: 6.55, x: 0.5, y: 0.5, size: 0.8, c: ["255,246,224", "255,220,150", "190,210,255"] },
  ];

  const rnd = (a, b) => a + Math.random() * (b - a);
  const c01 = (t) => Math.min(Math.max(t, 0), 1);
  const inOut = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
  const sine = (t) => (1 - Math.cos(Math.PI * t)) / 2;
  const pick = (list) => list[Math.floor(Math.random() * list.length)];

  const sprites = {};
  function glow(rgb) {
    if (sprites[rgb]) return sprites[rgb];
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const g = c.getContext("2d"), r = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    r.addColorStop(0, `rgba(${rgb},1)`); r.addColorStop(0.2, `rgba(${rgb},.5)`); r.addColorStop(0.55, `rgba(${rgb},.1)`); r.addColorStop(1, `rgba(${rgb},0)`);
    g.fillStyle = r; g.fillRect(0, 0, 64, 64);
    return (sprites[rgb] = c);
  }
  const blit = (c, rgb, x, y, w, h, a) => { c.globalAlpha = a; c.drawImage(glow(rgb), x - w / 2, y - h / 2, w, h); };

  // ---------- camera ----------
  // The final dive scales everything about one point (OX, OY) by CS. camSet applies it on top of a drawing transform.
  let CS = 1, OX = 0, OY = 0;
  const camSet = (c, a, b, cc, d, e, f) =>
    c.setTransform(DPR * CS * a, DPR * CS * b, DPR * CS * cc, DPR * CS * d, DPR * (CS * e + OX * (1 - CS)), DPR * (CS * f + OY * (1 - CS)));

  // ---------- the painted photo ----------
  // The photo is widened to the screen's shape (the edges are mirrored, stretched and shaded outwards), then
  // painted with a Kuwahara filter, the classic "oil paint" look. Three slightly smudged copies are cycled
  // Only one smudged copy is used: the picture stays perfectly still (no "boil"), which keeps the motion smooth.
  const PH = 720;
  let photo, sky = "4,4,6", W, H, DPR, PW, frames = [], stars;

  function composePlate() {
    PW = Math.max(Math.round((PH * W) / H), 400);
    const c = document.createElement("canvas");
    c.width = PW; c.height = PH;
    const g = c.getContext("2d"), s = PH / photo.naturalHeight, iw = photo.naturalWidth * s, ox = (PW - iw) / 2;
    g.fillStyle = `rgb(${sky})`; g.fillRect(0, 0, PW, PH);
    if (ox > 0) {
      const strip = Math.min(ox, iw * 0.3) / s;   // source pixels mirrored out to each side
      g.save(); g.translate(ox, 0); g.scale(-1, 1); g.drawImage(photo, 0, 0, strip, photo.naturalHeight, 0, 0, ox + 1, PH); g.restore();
      g.save(); g.translate(ox + iw, 0); g.scale(-1, 1);
      g.drawImage(photo, photo.naturalWidth - strip, 0, strip, photo.naturalHeight, -(ox + 1), 0, ox + 1, PH); g.restore();
      for (const [x0, x1] of [[0, ox], [PW, PW - ox]]) {           // shade towards the outer edges
        const gr = g.createLinearGradient(x0, 0, x1, 0);
        gr.addColorStop(0, "rgba(0,0,0,.6)"); gr.addColorStop(1, "rgba(0,0,0,0)");
        g.fillStyle = gr; g.fillRect(Math.min(x0, x1), 0, Math.abs(x1 - x0), PH);
      }
    }
    g.drawImage(photo, ox, 0, iw, PH);
    return g.getImageData(0, 0, PW, PH);
  }

  function kuwahara(img, r) {
    const w = img.width, h = img.height, d = img.data, W1 = w + 1, n = W1 * (h + 1);
    const SR = new Float64Array(n), SG = new Float64Array(n), SB = new Float64Array(n), SL = new Float64Array(n), SQ = new Float64Array(n);
    for (let y = 0; y < h; y++) {
      let r0 = 0, g0 = 0, b0 = 0, l0 = 0, q0 = 0;
      for (let x = 0; x < w; x++) {
        const i = (y * w + x) * 4, R = d[i], G = d[i + 1], B = d[i + 2], L = 0.3 * R + 0.59 * G + 0.11 * B;
        r0 += R; g0 += G; b0 += B; l0 += L; q0 += L * L;
        const j = (y + 1) * W1 + x + 1, k = j - W1;
        SR[j] = SR[k] + r0; SG[j] = SG[k] + g0; SB[j] = SB[k] + b0; SL[j] = SL[k] + l0; SQ[j] = SQ[k] + q0;
      }
    }
    const res = new ImageData(w, h), o = res.data;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      let best = Infinity, br = 0, bg = 0, bb = 0;
      for (let q = 0; q < 4; q++) {
        const x0 = Math.max(q & 1 ? x : x - r, 0), x1 = Math.min(q & 1 ? x + r : x, w - 1) + 1;
        const y0 = Math.max(q & 2 ? y : y - r, 0), y1 = Math.min(q & 2 ? y + r : y, h - 1) + 1;
        const a = y0 * W1 + x0, b = y0 * W1 + x1, c = y1 * W1 + x0, e = y1 * W1 + x1, cnt = (x1 - x0) * (y1 - y0);
        const m = (SL[e] - SL[b] - SL[c] + SL[a]) / cnt, v = (SQ[e] - SQ[b] - SQ[c] + SQ[a]) / cnt - m * m;
        if (v < best) { best = v; br = (SR[e] - SR[b] - SR[c] + SR[a]) / cnt; bg = (SG[e] - SG[b] - SG[c] + SG[a]) / cnt; bb = (SB[e] - SB[b] - SB[c] + SB[a]) / cnt; }
      }
      const i = (y * w + x) * 4;
      o[i] = br; o[i + 1] = bg; o[i + 2] = bb; o[i + 3] = 255;
    }
    return res;
  }

  // A smudged copy: every pixel is pulled from a nearby spot, following smooth, mostly sideways noise.
  function smudge(img) {
    const w = img.width, h = img.height, d = img.data, cell = 28, gw = Math.ceil(w / cell) + 2, gh = Math.ceil(h / cell) + 2;
    const nx = Float32Array.from({ length: gw * gh }, () => rnd(-1, 1)), ny = Float32Array.from({ length: gw * gh }, () => rnd(-1, 1));
    const res = new ImageData(w, h), o = res.data;
    for (let y = 0; y < h; y++) {
      const fy = y / cell, iy = fy | 0, ty = fy - iy;
      for (let x = 0; x < w; x++) {
        const fx = x / cell, ix = fx | 0, tx = fx - ix, k = iy * gw + ix;
        const dx = (nx[k] * (1 - tx) + nx[k + 1] * tx) * (1 - ty) + (nx[k + gw] * (1 - tx) + nx[k + gw + 1] * tx) * ty;
        const dy = (ny[k] * (1 - tx) + ny[k + 1] * tx) * (1 - ty) + (ny[k + gw] * (1 - tx) + ny[k + gw + 1] * tx) * ty;
        const sx = Math.min(Math.max(Math.round(x + dx * 4.5), 0), w - 1), sy = Math.min(Math.max(Math.round(y + dy * 1.8), 0), h - 1);
        const i = (y * w + x) * 4, j = (sy * w + sx) * 4;
        o[i] = d[j]; o[i + 1] = d[j + 1]; o[i + 2] = d[j + 2]; o[i + 3] = 255;
      }
    }
    return res;
  }

  function buildPlate() {
    const painted = kuwahara(composePlate(), 4);
    frames = [0].map(() => {
      const c = document.createElement("canvas");
      c.width = PW; c.height = PH;
      const g = c.getContext("2d");
      const tmp = document.createElement("canvas");
      tmp.width = PW; tmp.height = PH;
      tmp.getContext("2d").putImageData(smudge(painted), 0, 0);
      g.filter = "blur(0.7px)";                                           // soften the filter's square edges
      g.drawImage(tmp, 0, 0); g.filter = "none";
      g.globalCompositeOperation = "destination-out";                    // let the photo's black sky melt into ours
      const fade = g.createLinearGradient(0, 0, 0, PH * 0.2);
      fade.addColorStop(0, "rgba(0,0,0,1)"); fade.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = fade; g.fillRect(0, 0, PW, PH * 0.2);
      return c;
    });
    stars = [];
    for (let i = 0, n = Math.round((PW * PH * 1.1) / 900); i < n; i++) {
      const y = rnd(-0.9 * PH, 0.22 * PH), big = Math.random() < 0.05;
      stars.push({ x: rnd(0, PW), y, big, r: big ? rnd(0.7, 1.1) : rnd(0.25, 0.6), a: rnd(0.3, 1) * c01((0.22 * PH - y) / (0.25 * PH)),
                   tw: rnd(0.8, 2.6), ph: rnd(0, 6.3) });
    }
  }


  // Paper grain, laid once over the picture.
  const grain = document.createElement("canvas");
  grain.width = grain.height = 256;
  {
    const g = grain.getContext("2d"), id = g.createImageData(256, 256);
    for (let i = 0; i < id.data.length; i += 4) { const v = Math.random() * 255; id.data[i] = id.data[i + 1] = id.data[i + 2] = v; id.data[i + 3] = 255; }
    g.putImageData(id, 0, 0);
  }

  let bgGrad, overlay;
  function drawScene(t) {
    const z = 1 + (ZOOM_TO - 1) * inOut(c01((t - ZOOM[0]) / (ZOOM[1] - ZOOM[0])));
    const pan = inOut(c01((t - TILT[0]) / (TILT[1] - TILT[0]))) * H * 1.3;
    const k = H / PH, fx = W / 2, fy = H * FOCUS_Y;
    ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    ctx.fillStyle = bgGrad; ctx.fillRect(0, 0, W, H);
    camSet(ctx, z * k, 0, 0, z * k, fx * (1 - z), fy * (1 - z) + pan);
    if (fy * (1 - z) + pan < H) ctx.drawImage(frames[0], 0, 0, PW, PH);
    ctx.fillStyle = "#fff";
    for (const s of stars) {
      const a = s.a * (0.6 + 0.4 * Math.sin(t * s.tw + s.ph));
      if (s.big) { blit(ctx, "255,248,235", s.x, s.y, s.r * 8, s.r * 8, a); continue; }
      ctx.globalAlpha = a; ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  // Grain and vignette are baked once into one screen-sized layer, so each frame only pays for a single copy.
  function bakeOverlay() {
    overlay = document.createElement("canvas");
    overlay.width = scene.width; overlay.height = scene.height;
    const g = overlay.getContext("2d");
    g.globalAlpha = 0.05;
    for (let y = 0; y < overlay.height; y += 256) for (let x = 0; x < overlay.width; x += 256) g.drawImage(grain, x, y);
    g.globalAlpha = 1;
    const vig = g.createRadialGradient(overlay.width / 2, overlay.height / 2, Math.min(overlay.width, overlay.height) * 0.35,
                                       overlay.width / 2, overlay.height / 2, Math.max(overlay.width, overlay.height) * 0.75);
    vig.addColorStop(0, "rgba(0,0,0,0)"); vig.addColorStop(1, "rgba(0,0,0,.55)");
    g.fillStyle = vig; g.fillRect(0, 0, overlay.width, overlay.height);
  }
  function drawOverlay(t) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1 - c01((CS - 1) / 4); ctx.drawImage(overlay, 0, 0);
    if (t < 0.6) { ctx.globalAlpha = 1 - t / 0.6; ctx.fillStyle = "#000"; ctx.fillRect(0, 0, scene.width, scene.height); }
    ctx.globalAlpha = 1;
  }

  // ---------- Liwa, signed in a flowing script ----------
  // The word is set in Mrs Saint Delafield and revealed by a pen that sweeps up and down along it from left to right,
  // like a signature being written: fast at the start of a stroke, easing off at the end. The pen's trail is the mask,
  // so only the ink that has been "written" shows. Then a warm glow settles in and breathes very slowly.
  const FONT_PX = 400, FONT = `${FONT_PX}px "Mrs Saint Delafield", "Brush Script MT", cursive`, WORD = "Liwa";
  const BOX = [40, 90, 760, 270];                         // matches the .sky-logo placeholder's viewBox
  const INK = "#f6eee3", WRITE = 2.6;                     // seconds the pen takes to write the word
  let lctx, mask, mctx, textC, tctx, map = { k: 1, x: 0, y: 0 }, diveX = 0, diveY = 0, LDPR = 1;
  let textX = 0, baseY = 0, pen = null;
  const writeEase = (u) => sine(c01(u));
  mask = document.createElement("canvas"); textC = document.createElement("canvas");

  function layoutLogo() {
    const r = slot.getBoundingClientRect(), k = r.width / BOX[2];
    map = { k, x: r.left - BOX[0] * k, y: r.top - BOX[1] * k };
    LDPR = Math.min(devicePixelRatio || 1, 2);
    for (const c of [logoCanvas, mask, textC]) { c.width = Math.round(W * LDPR); c.height = Math.round(H * LDPR); }
    lctx = logoCanvas.getContext("2d"); mctx = mask.getContext("2d"); tctx = textC.getContext("2d");
    // centre the word's ink in the box
    lctx.font = FONT;
    const m = lctx.measureText(WORD), left = m.actualBoundingBoxLeft, right = m.actualBoundingBoxRight;
    const up = m.actualBoundingBoxAscent, down = m.actualBoundingBoxDescent;
    textX = BOX[0] + (BOX[2] - (left + right)) / 2 + left;
    baseY = BOX[1] + (BOX[3] - (up + down)) / 2 + up;
    // the pen: a zigzag sweeping over the ink box from left to right, dense enough that its trail leaves no gaps
    const x0 = textX - left - 30, x1 = textX + right + 30, y0 = baseY - up - 20, y1 = baseY + down + 20;
    const step = 22, amp = (y1 - y0) / 2, mid = (y0 + y1) / 2, pts = [];
    for (let x = x0, i = 0; x <= x1; x += 2, i++) {
      const ph = ((x - x0) / step) * Math.PI;
      pts.push(x, mid - amp * Math.cos(ph));
    }
    pen = { pts, n: pts.length / 2, width: step * 1.9 };
    diveX = map.x + (BOX[0] + BOX[2] / 2) * k; diveY = map.y + (BOX[1] + BOX[3] / 2) * k;
  }

  function drawLogo(t) {
    const c = lctx, m = mctx, u = t - LOGO;
    c.setTransform(1, 0, 0, 1, 0, 0); c.clearRect(0, 0, logoCanvas.width, logoCanvas.height);
    if (u < 0 || !pen) return;
    const set = (ctx) => ctx.setTransform(LDPR * CS * map.k, 0, 0, LDPR * CS * map.k,
                                          LDPR * (CS * map.x + OX * (1 - CS)), LDPR * (CS * map.y + OY * (1 - CS)));
    const k = writeEase(u / WRITE);
    // 1. the pen's trail
    m.setTransform(1, 0, 0, 1, 0, 0); m.clearRect(0, 0, mask.width, mask.height);
    set(m);
    if (k >= 1) { m.fillStyle = "#fff"; m.fillRect(BOX[0] - 200, BOX[1] - 200, BOX[2] + 400, BOX[3] + 400); }
    else {
      const end = Math.max(1, Math.floor(k * (pen.n - 1)));
      m.strokeStyle = "#fff"; m.lineCap = m.lineJoin = "round"; m.lineWidth = pen.width;
      m.beginPath();
      for (let i = 0; i <= end; i++) i ? m.lineTo(pen.pts[i * 2], pen.pts[i * 2 + 1]) : m.moveTo(pen.pts[0], pen.pts[1]);
      m.stroke();
    }
    // 2. the word, shown only where the pen has been
    tctx.setTransform(1, 0, 0, 1, 0, 0); tctx.clearRect(0, 0, textC.width, textC.height);
    set(tctx); tctx.font = FONT; tctx.fillStyle = INK; tctx.fillText(WORD, textX, baseY);
    m.setTransform(1, 0, 0, 1, 0, 0); m.globalCompositeOperation = "source-in"; m.drawImage(textC, 0, 0);
    m.globalCompositeOperation = "source-over";
    // 3. onto the screen with a soft warm glow that settles in, then breathes very slowly
    const build = sine(c01((u - 1.2) / 2)), breathe = 0.5 + 0.5 * Math.sin(((u - 3) * 2 * Math.PI) / 4);
    c.shadowColor = `rgba(255, 210, 160, ${(build * (0.5 + 0.2 * breathe) + 0.4 * c01((CS - 1) / 6)).toFixed(3)})`;
    c.shadowBlur = 26 * LDPR * map.k * Math.min(CS, 4);
    c.drawImage(mask, 0, 0);
    c.shadowBlur = 0; c.shadowColor = "transparent";
  }

  // ---------- fireworks: big, soft blooms ----------
  let sparks = [];
  function bloom(b) {
    const s = Math.min(W, H) / 900, R = 230 * s * b.size, n = Math.round(130 * b.size + 50);
    for (let i = 0; i < n; i++) {
      const u = rnd(-1, 1), th = rnd(0, 6.283), rr = Math.sqrt(1 - u * u);   // a point on a sphere, seen flat
      const sp = R * rnd(0.92, 1.05) * 2.2;
      sparks.push({ x: b.x * W, y: b.y * H, vx: Math.cos(th) * rr * sp, vy: Math.sin(th) * rr * sp, trail: [],
                    life: rnd(1.7, 2.4), max: 2.4, c: pick(b.c), w: rnd(1.4, 2.2) * Math.max(s, 0.7), tw: rnd(0, 6.3) });
    }
    b.flash = true;
  }
  function drawFireworks(t, dt) {
    camSet(ctx, 1, 0, 0, 1, 0, 0);
    ctx.globalCompositeOperation = "lighter";
    const s = Math.min(W, H) / 900;
    for (const b of BURSTS) {
      if (!b.flash && t >= b.at) { if (t < b.at + 0.5) bloom(b); else b.flash = "skipped"; }
      const f = (t - b.at) / 0.7;
      if (b.flash === true && f < 1) blit(ctx, b.c[0], b.x * W, b.y * H, 700 * s * b.size, 700 * s * b.size, 0.35 * (1 - f) * (1 - f));
    }
    const drag = Math.exp(-2.3 * dt);
    sparks = sparks.filter((p) => (p.life -= dt) > 0);
    ctx.lineCap = ctx.lineJoin = "round";
    for (const p of sparks) {
      p.vx *= drag; p.vy = p.vy * drag + 42 * s * dt;
      p.x += p.vx * dt; p.y += p.vy * dt;
      p.trail.push(p.x, p.y);
      if (p.trail.length > 36) p.trail.splice(0, 2);
      // A smooth shimmer instead of random flicker as the spark dies.
      const age = p.life / p.max, a = c01(age * 1.6) * (age < 0.3 ? 0.75 + 0.25 * Math.sin(t * 18 + p.tw) : 1);
      ctx.strokeStyle = `rgb(${p.c})`;
      const L = p.trail.length;
      for (let part = 0; part < 3; part++) {                              // the trail in three fading pieces
        const i0 = Math.floor((L / 2) * part / 3) * 2, i1 = Math.min(Math.floor((L / 2) * (part + 1) / 3) * 2 + 2, L);
        if (i1 - i0 < 4) continue;
        ctx.globalAlpha = a * 0.9 * Math.pow((part + 1) / 3, 1.5);
        ctx.lineWidth = p.w * (0.45 + 0.2 * part);
        ctx.beginPath(); ctx.moveTo(p.trail[i0], p.trail[i0 + 1]);
        for (let i = i0 + 2; i < i1; i += 2) ctx.lineTo(p.trail[i], p.trail[i + 1]);
        ctx.stroke();
      }
      blit(ctx, p.c, p.x, p.y, p.w * 6, p.w * 6, a);
    }
    ctx.globalAlpha = 1; ctx.globalCompositeOperation = "source-over";
  }

  // ---------- the dive: fly smoothly into LIWA, and let the site appear behind it ----------
  // Scale grows exponentially on an eased clock, so the push in starts gently, speeds up evenly and never jolts.
  function dive(t) {
    const p = c01((t - DIVE) / DIVE_LEN), e = sine(p);
    CS = Math.exp(Math.log(DIVE_TO) * e); OX = diveX; OY = diveY;
    if (p > 0 && music && !music.fading) { music.fading = true; music.fade(3.5); }
    if (p > 0.55) arrive();                              // the page starts rising in while the dive fades out
    root.style.opacity = String(1 - sine(c01((p - 0.5) / 0.5)));
  }

  function build() {
    W = innerWidth; H = innerHeight;
    DPR = Math.min(devicePixelRatio || 1, 1.25);          // the painted scene is soft anyway; the letters get full resolution
    scene.width = Math.round(W * DPR); scene.height = Math.round(H * DPR);
    buildPlate();
    bgGrad = ctx.createLinearGradient(0, 0, 0, H);
    bgGrad.addColorStop(0, "#010103"); bgGrad.addColorStop(1, `rgb(${sky})`);
    bakeOverlay(); layoutLogo();
  }

  // ---------- music: a quiet oud phrase in maqam Hijaz over a low drone ----------
  // Synthesised in the browser (Karplus-Strong plucked strings, a soft frame drum, a generated reverb), so there is no
  // audio file. Browsers only allow sound after the visitor has interacted with the page, so if it cannot start right
  // away it starts on the first click, tap or key press during the intro.
  let music = null;
  function makeMusic() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    const ac = new AC(), out = ac.createGain(), wet = ac.createConvolver(), dry = ac.createGain(), wetGain = ac.createGain();
    out.gain.value = 0; out.connect(ac.destination);
    dry.gain.value = 0.75; wetGain.gain.value = 0.5; dry.connect(out); wet.connect(wetGain); wetGain.connect(out);
    { // reverb: two seconds of decaying noise
      const len = ac.sampleRate * 2.4, ir = ac.createBuffer(2, len, ac.sampleRate);
      for (let ch = 0; ch < 2; ch++) { const d = ir.getChannelData(ch); for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.6); }
      wet.buffer = ir;
    }
    const bus = ac.createGain(); bus.connect(dry); bus.connect(wet);
    const pluckCache = {};
    function pluck(freq) {                                   // a plucked string, slightly dark and woody like an oud
      if (pluckCache[freq]) return pluckCache[freq];
      const sr = ac.sampleRate, len = Math.round(sr * 2.2), buf = ac.createBuffer(1, len, sr), d = buf.getChannelData(0);
      const P = Math.round(sr / freq), ring = new Float32Array(P);
      for (let i = 0; i < P; i++) ring[i] = (Math.random() * 2 - 1) * (0.6 + 0.4 * Math.sin((Math.PI * i) / P));
      let idx = 0, prev = 0;
      for (let i = 0; i < len; i++) {
        const cur = ring[idx], nxt = ring[(idx + 1) % P], v = 0.4985 * (cur + nxt);
        ring[idx] = v; idx = (idx + 1) % P;
        prev = prev + 0.55 * (cur - prev);                   // soften the attack
        d[i] = prev * (i < 60 ? i / 60 : 1);
      }
      return (pluckCache[freq] = buf);
    }
    function note(at, freq, vel) {
      const s = ac.createBufferSource(), g = ac.createGain(), lp = ac.createBiquadFilter();
      s.buffer = pluck(freq); lp.type = "lowpass"; lp.frequency.value = 2600; g.gain.value = 0.55 * vel;
      s.connect(lp); lp.connect(g); g.connect(bus); s.start(at);
    }
    function drum(at, low) {                                 // dum (low) / tak (high), very soft
      const o = ac.createOscillator(), g = ac.createGain();
      o.frequency.setValueAtTime(low ? 110 : 320, at); o.frequency.exponentialRampToValueAtTime(low ? 48 : 180, at + 0.18);
      g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(low ? 0.32 : 0.08, at + 0.01); g.gain.exponentialRampToValueAtTime(0.0001, at + (low ? 0.45 : 0.12));
      o.connect(g); g.connect(bus); o.start(at); o.stop(at + 0.5);
    }
    function drone(at, dur) {                                // D and A, low and breathing
      for (const [f, v] of [[73.42, 0.05], [110, 0.025], [146.83, 0.018]]) {
        const o = ac.createOscillator(), g = ac.createGain(), lp = ac.createBiquadFilter();
        o.type = "triangle"; o.frequency.value = f; lp.type = "lowpass"; lp.frequency.value = 500;
        g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(v, at + 2.5); g.gain.setValueAtTime(v, at + dur - 2);
        g.gain.exponentialRampToValueAtTime(0.0001, at + dur);
        o.connect(lp); lp.connect(g); g.connect(bus); o.start(at); o.stop(at + dur + 0.1);
      }
    }
    // Hijaz on D: D Eb F# G A Bb C D
    const N = { D4: 293.66, Eb4: 311.13, Fs4: 369.99, G4: 392, A4: 440, Bb4: 466.16, C5: 523.25, D5: 587.33, D3: 146.83 };
    const beat = 0.62;
    const phrase = [["D3", 1], ["A4", 1], ["Bb4", 0.5], ["A4", 0.5], ["G4", 1], ["Fs4", 0.5], ["G4", 0.5], ["A4", 2],
                    ["D5", 0.5], ["C5", 0.5], ["Bb4", 1], ["A4", 0.5], ["G4", 0.5], ["Fs4", 1], ["Eb4", 0.5], ["D4", 3]];
    return {
      ac,
      play() {
        const t0 = ac.currentTime + 0.05;
        out.gain.cancelScheduledValues(t0); out.gain.setValueAtTime(0, t0); out.gain.linearRampToValueAtTime(0.22, t0 + 2);
        let t = t0 + 0.4;
        drone(t0, 14);
        for (const [n, b] of phrase) {
          note(t, N[n], n === "D3" ? 0.8 : 1);
          if (b >= 1) note(t + beat * 0.5, N[n], 0.35);     // the soft repeated pluck of an oud on long notes
          t += b * beat;
        }
        for (let i = 0; i < 18; i++) drum(t0 + 0.4 + i * beat, i % 4 === 0 || i % 4 === 3);
      },
      fade(sec) { const t = ac.currentTime; out.gain.cancelScheduledValues(t); out.gain.setValueAtTime(out.gain.value, t); out.gain.linearRampToValueAtTime(0, t + sec); },
      stop() { try { ac.close(); } catch (e) { /* already closed */ } },
    };
  }
  function startMusic() {
    music = makeMusic();
    if (!music) return;
    const go = () => { music.ac.resume().then(() => { if (!music.started) { music.started = true; music.play(); } }); };
    if (music.ac.state === "running") { go(); return; }
    go();                                                    // works if the browser already allows sound here
    const once = () => { removeEventListener("pointerdown", once); removeEventListener("keydown", once); removeEventListener("touchstart", once); go(); };
    addEventListener("pointerdown", once); addEventListener("keydown", once); addEventListener("touchstart", once);
  }

  // ---------- clock ----------
  const QS = new URLSearchParams(location.search);   // testing only: ?introAt=4 starts mid-way, add &introFreeze to hold still
  const AT = Math.max(0, parseFloat(QS.get("introAt")) || 0), FREEZE = QS.has("introFreeze");
  let start = null, last = 0;
  function finish() { root.remove(); document.documentElement.classList.remove("intro-lock"); arrive(); if (music) setTimeout(() => music.stop(), 2500); }
  function frame(now) {
    if (start === null) start = now - AT * 1000;
    const t = FREEZE ? AT : (now - start) / 1000, dt = Math.min(Math.max(t - last, 0), 0.05);
    last = t;
    dive(t);
    drawScene(t); drawFireworks(t, dt); drawOverlay(t); drawLogo(t);
    if (t < END || FREEZE) requestAnimationFrame(frame); else finish();
  }
  let resizeTimer;
  addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { if (root.isConnected && photo.complete) build(); }, 150);
  });

  photo = new Image();
  photo.onload = () => {
    const c = document.createElement("canvas");                          // the photo's own sky colour
    c.width = 16; c.height = 2;
    const g = c.getContext("2d");
    g.drawImage(photo, 0, 0, photo.naturalWidth, photo.naturalHeight * 0.05, 0, 0, 16, 2);
    const d = g.getImageData(0, 0, 16, 2).data;
    let r = 0, gg = 0, b = 0;
    for (let i = 0; i < d.length; i += 4) { r += d[i]; gg += d[i + 1]; b += d[i + 2]; }
    sky = [r, gg, b].map((v) => Math.round(v / 32)).join(",");
    const ready = document.fonts ? Promise.race([document.fonts.load(`${FONT_PX}px "Mrs Saint Delafield"`), new Promise((r) => setTimeout(r, 1500))]) : Promise.resolve();
    ready.then(() => { build(); if (!FREEZE) startMusic(); requestAnimationFrame(frame); });
  };
  photo.onerror = finish;
  photo.src = "/img/liwa-night.jpg";
})();
