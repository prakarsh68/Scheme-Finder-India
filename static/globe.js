// The landing page's globe: static/world.json (built by tools/build_world.py from
// Natural Earth, public domain) drawn on a canvas in orthographic projection.
// No library. It turns slowly like the real Earth: the surface moves left to right.

const DEG = Math.PI / 180;
const SPIN = 5;          // degrees a second
const TILT = 14;         // latitude at the centre of the view, so India sits a little above the middle
const FOCUS = "IND";
const STAR_COUNT = 220;

// The same colour with no opacity, so a fade to it does not pass through grey.
const clear = (rgba) => rgba.replace(/rgba?\(([^,]+),([^,]+),([^,)]+)(,[^)]*)?\)/, "rgba($1,$2,$3,0)");
const ease = (t) => (t < .5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function prepare(flat) {
  const n = flat.length / 2;
  const ring = { n, lam: new Float32Array(n), cp: new Float32Array(n), sp: new Float32Array(n) };
  for (let i = 0; i < n; i++) {
    const lam = flat[2 * i] * DEG;
    const phi = flat[2 * i + 1] * DEG;
    ring.lam[i] = lam;
    ring.cp[i] = Math.cos(phi);
    ring.sp[i] = Math.sin(phi);
  }
  return ring;
}

function graticule() {
  const lines = [];
  for (let lon = -180; lon < 180; lon += 30) {
    const flat = [];
    for (let lat = -90; lat <= 90; lat += 3) flat.push(lon, lat);
    lines.push(prepare(flat));
  }
  for (let lat = -60; lat <= 60; lat += 30) {
    const flat = [];
    for (let lon = -180; lon <= 180; lon += 3) flat.push(lon, lat);
    lines.push(prepare(flat));
  }
  return lines;
}

export async function createGlobe(canvas, { onPick }) {
  const res = await fetch("world.json");
  if (!res.ok) throw new Error("world.json is missing");
  const world = await res.json();
  const countries = world.countries.map((c) => ({ id: c.id, rings: c.rings.map(prepare) }));
  const focus = world.countries.find((c) => c.id === FOCUS);
  if (!focus) throw new Error("India is missing from world.json");

  // The middle of India's largest outline, used to centre the view and place the marker.
  const main = focus.rings.reduce((a, b) => (b.length > a.length ? b : a));
  let [minX, minY, maxX, maxY] = [180, 90, -180, -90];
  for (let i = 0; i < main.length; i += 2) {
    minX = Math.min(minX, main[i]); maxX = Math.max(maxX, main[i]);
    minY = Math.min(minY, main[i + 1]); maxY = Math.max(maxY, main[i + 1]);
  }
  const centre = { lon: (minX + maxX) / 2, lat: (minY + maxY) / 2 };
  const grid = graticule();

  // Background stars: random dots that drift slowly left to right (each at its own
  // speed, so nearer-looking ones pass faster) and twinkle. Positions are fractions of the canvas.
  const stars = Array.from({ length: STAR_COUNT }, () => {
    const depth = Math.random() ** 2; // most stars are small and slow
    return {
      x: Math.random(), y: Math.random(), depth,
      r: .5 + depth * 1.6,
      speed: .003 + depth * .012,
      phase: Math.random() * 2 * Math.PI,
      warm: Math.random() < .25,
    };
  });

  const ctx = canvas.getContext("2d");
  // India starts on the left and drifts towards the middle.
  const view = { lon: reduceMotion() ? centre.lon : centre.lon + 55, lat: TILT, zoom: 1 };
  let colors = {};
  let size = { w: 0, h: 0, dpr: 1 };
  let indiaPath = null;
  let hover = false;
  let running = false;
  let frame = 0;
  let last = 0;
  let tween = null;
  let buffer = new Float64Array(0);

  function readColors() {
    const css = getComputedStyle(canvas);
    const get = (name) => css.getPropertyValue(name).trim();
    colors = {
      ocean1: get("--globe-ocean-1"), ocean2: get("--globe-ocean-2"), land: get("--globe-land"),
      border: get("--globe-border"), india: get("--globe-india"), indiaHover: get("--globe-india-hover"),
      glow: get("--globe-glow"), grid: get("--globe-grid"), label: get("--globe-label"),
      star: get("--star"), starWarm: get("--star-warm"),
    };
  }

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (!w || !h) return;
    size = { w: w * dpr, h: h * dpr, dpr };
    canvas.width = size.w;
    canvas.height = size.h;
    if (!running) draw();
  }

  // Adds a ring to the path. Points on the far side are pulled to the edge of the disc,
  // so a country crossing the edge is cut along it. Returns false if all of it is hidden.
  function addRing(path, ring, cx, cy, R, closed) {
    const l0 = view.lon * DEG;
    const p0 = view.lat * DEG;
    const s0 = Math.sin(p0);
    const c0 = Math.cos(p0);
    if (buffer.length < ring.n * 3) buffer = new Float64Array(ring.n * 3);
    let visible = false;
    for (let i = 0; i < ring.n; i++) {
      const d = ring.lam[i] - l0;
      const cd = Math.cos(d);
      const cp = ring.cp[i];
      const sp = ring.sp[i];
      let x = cp * Math.sin(d);
      let y = c0 * sp - s0 * cp * cd;
      const front = s0 * sp + c0 * cp * cd >= 0;
      if (front) visible = true;
      else if (closed) {
        const k = 1 / (Math.hypot(x, y) || 1);
        x *= k;
        y *= k;
      }
      buffer[3 * i] = cx + x * R;
      buffer[3 * i + 1] = cy - y * R;
      buffer[3 * i + 2] = front ? 1 : 0;
    }
    if (!visible) return false; // wholly on the far side: drawing it pulled to the edge would be wrong
    let started = false;
    for (let i = 0; i < ring.n; i++) {
      if (!closed && !buffer[3 * i + 2]) { started = false; continue; } // lines simply stop at the edge
      if (started) path.lineTo(buffer[3 * i], buffer[3 * i + 1]);
      else { path.moveTo(buffer[3 * i], buffer[3 * i + 1]); started = true; }
    }
    if (closed) path.closePath();
    return true;
  }

  function point(lon, lat, cx, cy, R) {
    const d = (lon - view.lon) * DEG;
    const p = lat * DEG;
    const p0 = view.lat * DEG;
    const front = Math.sin(p0) * Math.sin(p) + Math.cos(p0) * Math.cos(p) * Math.cos(d) > 0.15;
    const x = Math.cos(p) * Math.sin(d);
    const y = Math.cos(p0) * Math.sin(p) - Math.sin(p0) * Math.cos(p) * Math.cos(d);
    return { x: cx + x * R, y: cy - y * R, front };
  }

  function draw(now = performance.now()) {
    const { w, h, dpr } = size;
    if (!w) return;
    // The canvas covers the whole landing page. At rest the globe sits on the right
    // (on top on a narrow screen); as it zooms into India it moves to the middle.
    const wide = w > 900 * dpr;
    const baseX = wide ? w * 0.7 : w / 2;
    const baseY = wide ? h / 2 : h * 0.3;
    const k = Math.min(Math.max((view.zoom - 1) / 2.2, 0), 1);
    const cx = baseX + (w / 2 - baseX) * k;
    const cy = baseY + (h / 2 - baseY) * k;
    const R = (wide ? Math.min(w * 0.25, h * 0.4) : Math.min(w * 0.42, h * 0.25)) * view.zoom;
    ctx.clearRect(0, 0, w, h);
    drawStars(now);

    // Soft halo, then the ocean with light from the top left.
    const halo = ctx.createRadialGradient(cx, cy, R * .9, cx, cy, R * 1.18);
    halo.addColorStop(0, colors.glow);
    halo.addColorStop(1, clear(colors.glow));
    ctx.fillStyle = halo;
    ctx.beginPath(); ctx.arc(cx, cy, R * 1.18, 0, 2 * Math.PI); ctx.fill();

    const ocean = ctx.createRadialGradient(cx - R * .35, cy - R * .4, R * .1, cx, cy, R);
    ocean.addColorStop(0, colors.ocean1);
    ocean.addColorStop(1, colors.ocean2);
    ctx.fillStyle = ocean;
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, 2 * Math.PI); ctx.fill();

    ctx.save();
    ctx.beginPath(); ctx.arc(cx, cy, R, 0, 2 * Math.PI); ctx.clip();

    const lines = new Path2D();
    for (const g of grid) addRing(lines, g, cx, cy, R, false);
    ctx.strokeStyle = colors.grid;
    ctx.lineWidth = dpr;
    ctx.stroke(lines);

    const land = new Path2D();
    let india = null;
    for (const c of countries) {
      if (c.id === FOCUS) {
        india = new Path2D();
        for (const r of c.rings) addRing(india, r, cx, cy, R, true);
        continue;
      }
      for (const r of c.rings) addRing(land, r, cx, cy, R, true);
    }
    ctx.fillStyle = colors.land;
    ctx.fill(land);
    ctx.strokeStyle = colors.border;
    ctx.lineWidth = .7 * dpr;
    ctx.stroke(land);

    ctx.fillStyle = hover ? colors.indiaHover : colors.india;
    ctx.fill(india);
    ctx.strokeStyle = colors.border;
    ctx.lineWidth = 1.2 * dpr;
    ctx.stroke(india);
    indiaPath = india;

    // Shade the edge of the disc so it reads as a ball.
    const shade = ctx.createRadialGradient(cx - R * .3, cy - R * .35, R * .2, cx, cy, R * 1.02);
    shade.addColorStop(0, "rgba(255,255,255,.10)");
    shade.addColorStop(.7, "rgba(0,0,0,0)");
    shade.addColorStop(1, "rgba(0,0,0,.35)");
    ctx.fillStyle = shade;
    ctx.fillRect(cx - R, cy - R, 2 * R, 2 * R);
    ctx.restore();

    // A pulsing ring and a label on India while it faces us.
    const m = point(centre.lon, centre.lat, cx, cy, R);
    if (m.front && view.zoom < 1.5) {
      const t = reduceMotion() ? .5 : (now % 1800) / 1800;
      ctx.strokeStyle = colors.india;
      ctx.globalAlpha = 1 - t;
      ctx.lineWidth = 2 * dpr;
      ctx.beginPath(); ctx.arc(m.x, m.y, (10 + 26 * t) * dpr, 0, 2 * Math.PI); ctx.stroke();
      ctx.globalAlpha = 1;
      ctx.font = `600 ${15 * dpr}px system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.lineWidth = 4 * dpr;
      ctx.strokeStyle = colors.ocean2;
      ctx.strokeText("India", m.x, m.y - 44 * dpr);
      ctx.fillStyle = colors.label;
      ctx.fillText("India", m.x, m.y - 44 * dpr);
    }
  }

  function drawStars(now) {
    const { w, h, dpr } = size;
    const still = reduceMotion();
    // While zooming into India the stars spread outwards, as if flying towards the globe.
    const spread = 1 + (view.zoom - 1) * .35;
    for (const s of stars) {
      const twinkle = still ? .8 : .45 + .55 * (.5 + .5 * Math.sin(now / (700 + 900 * (1 - s.depth)) + s.phase));
      const x = w / 2 + (s.x * w - w / 2) * spread;
      const y = h / 2 + (s.y * h - h / 2) * spread;
      ctx.globalAlpha = twinkle;
      ctx.fillStyle = s.warm ? colors.starWarm : colors.star;
      ctx.beginPath();
      ctx.arc(x, y, s.r * dpr, 0, 2 * Math.PI);
      ctx.fill();
      if (s.r > 1.6) { // a soft cross on the brightest stars
        ctx.globalAlpha = twinkle * .5;
        ctx.fillRect(x - s.r * 3 * dpr, y - .5 * dpr, s.r * 6 * dpr, dpr);
        ctx.fillRect(x - .5 * dpr, y - s.r * 3 * dpr, dpr, s.r * 6 * dpr);
      }
    }
    ctx.globalAlpha = 1;
  }

  function tick(now) {
    if (!running) return;
    const dt = Math.min((now - last) / 1000, .1);
    last = now;
    if (tween) {
      const t = Math.min((now - tween.start) / tween.ms, 1);
      const k = ease(t);
      view.lon = tween.from.lon + tween.dLon * k;
      view.lat = tween.from.lat + (tween.to.lat - tween.from.lat) * k;
      view.zoom = tween.from.zoom + (tween.to.zoom - tween.from.zoom) * k;
      if (t === 1) {
        const done = tween.done;
        tween = null;
        done?.();
      }
    } else if (!hover && !reduceMotion()) {
      view.lon -= SPIN * dt; // the surface moves left to right, like the real Earth
    }
    if (!reduceMotion()) {
      for (const s of stars) {
        s.x += s.speed * dt;
        if (s.x > 1.02) { s.x -= 1.04; s.y = Math.random(); }
      }
    }
    draw(now);
    frame = requestAnimationFrame(tick);
  }

  function animateTo(to, ms, done) {
    if (reduceMotion()) {
      Object.assign(view, to);
      draw();
      done?.();
      return;
    }
    const from = { ...view };
    const dLon = ((to.lon - from.lon + 540) % 360) - 180; // the short way round
    tween = { from, to, dLon, ms, start: performance.now(), done };
  }

  const hitIndia = (e) => {
    if (!indiaPath) return false;
    const r = canvas.getBoundingClientRect();
    return ctx.isPointInPath(indiaPath, (e.clientX - r.left) * size.dpr, (e.clientY - r.top) * size.dpr);
  };
  canvas.addEventListener("pointermove", (e) => {
    if (tween) return;
    hover = hitIndia(e);
    canvas.classList.toggle("over-india", hover);
    if (!running) draw();
  });
  canvas.addEventListener("pointerleave", () => {
    hover = false;
    canvas.classList.remove("over-india");
  });
  canvas.addEventListener("click", (e) => {
    if (!tween && hitIndia(e)) onPick();
  });

  new ResizeObserver(resize).observe(canvas);
  readColors();
  resize();

  return {
    start() {
      if (running) return;
      running = true;
      last = performance.now();
      frame = requestAnimationFrame(tick);
    },
    stop() {
      running = false;
      cancelAnimationFrame(frame);
    },
    // Turn to India and zoom in, then call done.
    flyToIndia(done) {
      hover = false;
      canvas.classList.remove("over-india");
      animateTo({ lon: centre.lon, lat: centre.lat, zoom: 3.2 }, 1300, done);
    },
    // Start zoomed in on India and pull back out, then keep turning.
    returnFromIndia() {
      Object.assign(view, { lon: centre.lon, lat: centre.lat, zoom: 3.2 });
      animateTo({ lon: centre.lon + 25, lat: TILT, zoom: 1 }, 1300);
    },
    refreshColors() {
      readColors();
      if (!running) draw();
    },
  };
}
