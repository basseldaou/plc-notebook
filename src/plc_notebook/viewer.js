// Signal viewer: timing diagram on a canvas. Time is PLC time in ms; a value holds until the next change.
const MAX_CHANGES = 20000;
const AXIS_H = 26, BOOL_H = 34, WAVE_H = 76, PAD = 6;
const ROLE = { input: "--plcv-input", output: "--plcv-output", internal: "--plcv-internal" };
const SPANS = [[1000, "1 s"], [5000, "5 s"], [10000, "10 s"], [30000, "30 s"], [60000, "1 min"], [300000, "5 min"]];

const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};

/** Index of the last change at or before t, or -1. */
function indexAt(times, t) {
  let lo = 0, hi = times.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (times[m] <= t) lo = m + 1; else hi = m; }
  return lo - 1;
}

function formatDuration(ms) {
  if (ms === 0) return "T#0ms";
  let rest = Math.abs(ms), out = "";
  for (const [u, n] of [["d", 86400000], ["h", 3600000], ["m", 60000], ["s", 1000], ["ms", 1]]) {
    const q = Math.floor(rest / n);
    rest -= q * n;
    if (q) out += q + u;
  }
  return "T#" + (ms < 0 ? "-" : "") + out;
}

const formatSeconds = ms => (ms / 1000).toFixed(3) + " s";

function formatValue(sig, v) {
  if (v === undefined) return "";
  if (v === null) return "NaN";
  if (sig.kind === "bool") return v ? "TRUE" : "FALSE";
  if (sig.kind === "time") return formatDuration(v);
  if (sig.kind === "enum") return sig.labels?.[v] ?? String(v);
  if (sig.kind === "text") return `'${v}'`;
  return Number.isInteger(v) ? String(v) : String(Number(v.toPrecision(6)));
}

function niceStep(raw) {
  const p = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map(m => m * p).find(s => s >= raw);
}

function render({ model, el: root }) {
  const plain = new AbortController();
  // JupyterLab must not act on plain keys pressed in here: "d d" would delete the cell. Ctrl+S and Alt+T still work.
  addEventListener("keydown", ev => {
    if (root.contains(ev.target)) ev.target.toggleAttribute("data-lm-suppress-shortcuts", !(ev.ctrlKey || ev.metaKey || ev.altKey));
  }, { capture: true, signal: plain.signal });
  const signals = new Map();               // name -> {name, label, kind, role, labels, t: [], v: []}
  let info = { time_ms: 0, state: "STOP", cycle_ms: 10 }, epoch = null;
  let follow = true, span = null, end = 0; // span null: everything recorded
  let started = false;                     // the first data decides between "all" and a live window
  let pointer = null, marks = [];          // crosshair and measuring marks, in PLC time
  let drag = null, queued = false, errTimer = 0;

  // -- controls --
  const live = el("button", { type: "button", title: "Follow the newest cycle" });
  const spanBox = el("select", { title: "Visible time" });
  spanBox.append(...SPANS.map(([ms, t]) => el("option", { value: ms, textContent: t })),
    el("option", { value: "all", textContent: "All" }), el("option", { value: "custom", textContent: "Zoomed", hidden: true }));
  const zoomIn = el("button", { type: "button", textContent: "+", title: "Zoom in", ariaLabel: "Zoom in" });
  const zoomOut = el("button", { type: "button", textContent: "−", title: "Zoom out", ariaLabel: "Zoom out" });
  const listId = "plcv-" + Math.random().toString(36).slice(2);
  const list = el("datalist", { id: listId });
  const addBox = el("input", { placeholder: "Add signal", ariaLabel: "Add signal" });
  addBox.setAttribute("list", listId);
  const addBtn = el("button", { type: "button", textContent: "Add" });
  const csv = el("button", { type: "button", textContent: "Save CSV", title: "Save the visible time range" });
  const names = el("div", { className: "plcv-names" });
  const canvas = el("canvas", { tabIndex: 0 });
  canvas.setAttribute("role", "img");
  const plot = el("div", { className: "plcv-plot" }, canvas);
  const status = el("span"), read = el("span", { className: "read" });
  const keys = ["input", "output", "internal"].map(r => {
    const k = el("span", { className: "plcv-key", textContent: r[0].toUpperCase() + r.slice(1) });
    k.style.setProperty("--c", `var(${ROLE[r]})`);
    return k;
  });
  const err = el("div", { className: "plcv-err" });
  err.setAttribute("role", "alert");
  const box = el("div", { className: "plcv" },
    el("div", { className: "plcv-bar" }, live, spanBox, zoomOut, zoomIn, el("span", { className: "plcv-gap" }),
      addBox, list, addBtn, csv),
    err, el("div", { className: "plcv-body" }, names, plot),
    el("div", { className: "plcv-foot" }, status, read, el("span", { className: "plcv-gap" }), ...keys));
  root.append(box);
  const ctx = canvas.getContext("2d");

  // -- view --
  const firstTime = () => Math.min(info.time_ms, ...[...signals.values()].filter(s => s.t.length).map(s => s.t[0]));
  const view = () => {
    const all = firstTime();
    const e = follow ? info.time_ms : end;
    const w = Math.max(span ?? e - all, info.cycle_ms * 5);
    return { a: span === null ? all : e - w, w };
  };
  const laneHeight = s => (s.kind === "number" || s.kind === "time" ? WAVE_H : BOOL_H);
  const snap = t => Math.round(t / info.cycle_ms) * info.cycle_ms;

  function setSpan(ms, center) {
    const v = view();
    const c = center ?? (follow ? v.a + v.w : v.a + v.w / 2);
    const ratio = (c - v.a) / v.w;
    span = Math.min(Math.max(ms, info.cycle_ms * 5), 86400000);
    if (!follow) end = c + span * (1 - ratio);
    queue();
  }

  function setFollow(on) {
    if (!on && follow) { const v = view(); end = v.a + v.w; if (span === null) span = v.w; }
    follow = on;
    queue();
  }

  function buildLanes() {
    names.replaceChildren(...[...signals.values()].map(s => {
      const value = el("span", { className: "v" });
      s.maxEl = el("span", { className: "r", title: "Largest value in view" });
      s.minEl = el("span", { className: "r", title: "Smallest value in view" });
      const values = el("span", { className: "vs" }, ...(laneHeight(s) === WAVE_H ? [s.maxEl, value, s.minEl] : [value]));
      const drop = el("button", { type: "button", textContent: "×", title: `Remove ${s.label}`, ariaLabel: `Remove ${s.label}` });
      drop.onclick = () => { signals.delete(s.name); model.send({ type: "remove", name: s.name }); buildLanes(); queue(); };
      const lane = el("div", { className: "plcv-lane" }, el("span", { className: "n", textContent: s.label, title: `${s.label} : ${s.type}` }), values, drop);
      lane.style.height = laneHeight(s) + "px";
      lane.style.setProperty("--c", `var(${ROLE[s.role]})`);
      s.valueEl = value;
      return lane;
    }));
  }

  function queue() { if (!queued) { queued = true; requestAnimationFrame(draw); } }

  function isDark() {
    const jp = document.body.dataset.jpThemeLight;
    return jp !== undefined ? jp === "false" : matchMedia("(prefers-color-scheme: dark)").matches;
  }

  // -- drawing --
  function draw() {
    queued = false;
    box.classList.toggle("dark", isDark());
    const css = getComputedStyle(box), color = n => css.getPropertyValue(n).trim();
    const W = plot.clientWidth;
    if (!W) return;
    const H = [...signals.values()].reduce((h, s) => h + laneHeight(s), 0) + AXIS_H;
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) {
      canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); canvas.style.height = H + "px";
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    ctx.font = "11px " + css.fontFamily;
    const { a, w } = view(), X = t => (t - a) / w * W;
    const grid = color("--plcv-grid"), muted = color("--plcv-muted"), text = css.color;
    // time axis
    const step = niceStep(w / Math.max(2, W / 90)), digits = Math.max(0, -Math.floor(Math.log10(step / 1000) + 1e-9));
    ctx.strokeStyle = grid; ctx.fillStyle = muted; ctx.lineWidth = 1; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    for (let t = Math.ceil(a / step) * step; t <= a + w; t += step) {
      const x = Math.round(X(t)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H - AXIS_H + 4); ctx.stroke();
      if (x > 18 && x < W - 18) ctx.fillText((t / 1000).toFixed(digits) + " s", x, H - AXIS_H / 2 + 2);
    }
    // lanes
    let y = 0;
    const last = Math.min(a + w, info.time_ms), at = pointer ?? last;
    for (const s of signals.values()) {
      const h = laneHeight(s);
      drawLane(s, y, h, { a, w, W, X, last, color: color(ROLE[s.role]), muted, text });
      y += h;
      ctx.strokeStyle = grid; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(0, y - 0.5); ctx.lineTo(W, y - 0.5); ctx.stroke();
      const i = at > info.time_ms ? -1 : indexAt(s.t, at);
      s.valueEl.textContent = i < 0 ? "" : formatValue(s, s.v[i]);
    }
    // crosshair and marks
    const line = (t, dash) => {
      const x = Math.round(X(t)) + 0.5;
      ctx.strokeStyle = text; ctx.lineWidth = 1; ctx.setLineDash(dash);
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H - AXIS_H); ctx.stroke(); ctx.setLineDash([]);
    };
    marks.forEach(t => line(t, [4, 3]));
    if (pointer !== null) line(pointer, []);
    const to = marks[1] ?? pointer;
    read.textContent = marks.length && to !== null
      ? `${formatSeconds(marks[0])} to ${formatSeconds(to)}: Δt = ${formatSeconds(Math.abs(to - marks[0]))} (${Math.round(Math.abs(to - marks[0]) / info.cycle_ms)} cycles)`
      : pointer !== null ? `t = ${formatSeconds(pointer)}` : "Click two points to measure";
    status.textContent = `${model.get("plc")}: ${info.state}, PLC time ${formatSeconds(info.time_ms)}`;
    live.textContent = follow ? "Live" : "Paused";
    live.setAttribute("aria-pressed", String(follow));
    const known = span === null ? "all" : SPANS.some(([ms]) => ms === span) ? String(span) : "custom";
    if (document.activeElement !== spanBox || known !== "custom") spanBox.value = known;
    canvas.setAttribute("aria-label", `Timing diagram of ${[...signals.values()].map(s => s.label).join(", ")}. ` +
      "Arrow keys move the cursor, with Shift to the next change, Enter sets a measuring mark.");
  }

  function drawLane(s, top, h, g) {
    const from = Math.max(0, indexAt(s.t, g.a)), to = indexAt(s.t, g.last);
    if (to < 0 || !s.t.length) return;
    const y0 = top + h - PAD, y1 = top + PAD;
    if (s.kind === "enum" || s.kind === "text") return drawStates(s, from, to, y0, y1, g);
    let min = 0, max = 1;
    if (s.kind !== "bool") {
      min = Infinity; max = -Infinity;
      for (let i = from; i <= to; i++) { const v = s.v[i]; if (v !== null) { if (v < min) min = v; if (v > max) max = v; } }
      if (min > max) return;
    }
    const flat = max === min;
    const Y = v => flat ? (y0 + y1) / 2 : y0 - (v - min) / (max - min) * (y0 - y1);
    ctx.save();
    ctx.beginPath(); ctx.rect(0, top, g.W, h); ctx.clip();
    // Several changes can fall into one pixel column: draw their full range there, so no pulse disappears.
    const path = new Path2D();
    let col = null, prev = null;
    const flush = () => { if (col && col.lo !== col.hi) { path.moveTo(col.x, Y(col.lo)); path.lineTo(col.x, Y(col.hi)); } };
    for (let i = from; i <= to; i++) {
      const v = s.v[i] === null ? null : Number(s.v[i]);
      const x = Math.max(-2, g.X(s.t[i])), xe = i < to ? g.X(s.t[i + 1]) : g.X(g.last);
      const px = Math.floor(x);
      if (v === null) { prev = null; continue; }
      if (!col || col.x !== px + 0.5) { flush(); col = { x: px + 0.5, lo: v, hi: v }; if (prev !== null) { col.lo = Math.min(v, prev); col.hi = Math.max(v, prev); } }
      else { col.lo = Math.min(col.lo, v); col.hi = Math.max(col.hi, v); }
      if (Math.floor(xe) > px || i === to) {
        path.moveTo(px + 0.5, Y(v)); path.lineTo(xe, Y(v));
        if (s.kind === "bool" && v) { ctx.fillStyle = g.color; ctx.globalAlpha = 0.16; ctx.fillRect(x, y1, Math.max(xe - x, 1), y0 - y1); ctx.globalAlpha = 1; }
      }
      prev = v;
    }
    flush();
    ctx.strokeStyle = g.color; ctx.lineWidth = 2; ctx.lineCap = "square"; ctx.stroke(path);
    if (s.kind !== "bool") {
      s.maxEl.textContent = flat ? "" : formatValue(s, max);
      s.minEl.textContent = flat ? "" : formatValue(s, min);
    }
    ctx.restore();
  }

  function drawStates(s, from, to, y0, y1, g) {
    ctx.textAlign = "left";
    let busy = -1;
    for (let i = from; i <= to; i++) {
      const x = Math.max(0, g.X(s.t[i])), xe = Math.min(g.W, i < to ? g.X(s.t[i + 1]) : g.X(g.last));
      if (xe <= x || Math.floor(xe) === busy) continue;
      busy = xe - x < 2 ? Math.floor(xe) : -1;
      ctx.fillStyle = g.color; ctx.globalAlpha = 0.16; ctx.fillRect(x, y1, Math.max(xe - x - 1, 1), y0 - y1);
      ctx.globalAlpha = 1; ctx.fillRect(x, y1, 2, y0 - y1);
      const t = formatValue(s, s.v[i]);
      if (ctx.measureText(t).width + 12 < xe - x) { ctx.fillStyle = g.text; ctx.fillText(t, x + 7, (y0 + y1) / 2); }
    }
  }

  // -- pointer and keyboard --
  function timeAt(ev, edges) {
    const r = canvas.getBoundingClientRect(), { a, w } = view();
    const t = a + (ev.clientX - r.left) / r.width * w;
    if (edges) {                           // catch a change within 6 pixels, first in the lane under the pointer
      const near = 6 / r.width * w;
      let y = r.top, lane = null;
      for (const s of signals.values()) { y += laneHeight(s); if (ev.clientY < y) { lane = s; break; } }
      const i = lane ? indexAt(lane.t, t) : -1;
      const hits = lane ? [lane.t[i], lane.t[i + 1]].filter(x => x !== undefined && Math.abs(x - t) <= near) : [];
      if (hits.length) return hits.sort((p, q) => Math.abs(p - t) - Math.abs(q - t))[0];
    }
    return snap(t);
  }
  const mark = t => { marks = marks.length === 1 ? [marks[0], t] : marks.length ? [] : [t]; };

  canvas.onpointerdown = ev => { if (ev.button) return; drag = { x: ev.clientX, moved: false, v: view() }; canvas.setPointerCapture(ev.pointerId); };
  canvas.onpointermove = ev => {
    if (drag && (drag.moved || Math.abs(ev.clientX - drag.x) > 4)) {
      if (!drag.moved) { setFollow(false); drag.moved = true; }
      end = drag.v.a + drag.v.w - (ev.clientX - drag.x) / canvas.clientWidth * drag.v.w;
    }
    pointer = timeAt(ev, true);
    queue();
  };
  canvas.onpointerup = ev => { if (drag && !drag.moved) mark(timeAt(ev, true)); drag = null; queue(); };
  canvas.onpointercancel = () => { drag = null; };
  canvas.onpointerleave = () => { if (!drag) { pointer = null; queue(); } };
  canvas.addEventListener("wheel", ev => {
    if (!ev.ctrlKey && !ev.shiftKey) return;   // plain scrolling still moves the page
    ev.preventDefault();
    setSpan(view().w * ((ev.deltaY || ev.deltaX) > 0 ? 1.25 : 0.8), follow ? undefined : timeAt(ev));
  }, { passive: false });
  canvas.onkeydown = ev => {
    const dir = { ArrowLeft: -1, ArrowRight: 1 }[ev.key];
    if (dir) {
      setFollow(false);
      const v = view();
      let t = pointer ?? snap(v.a + v.w / 2);
      if (ev.shiftKey) {
        const next = [...signals.values()].map(s => { const i = indexAt(s.t, t); return dir > 0 ? s.t[i + 1] : s.t[i] < t ? s.t[i] : s.t[i - 1]; })
          .filter(x => x !== undefined);
        if (next.length) t = dir > 0 ? Math.min(...next) : Math.max(...next);
      } else t += dir * info.cycle_ms;
      pointer = Math.min(Math.max(t, firstTime()), info.time_ms);
      if (pointer < v.a) end -= v.a - pointer; else if (pointer > v.a + v.w) end += pointer - v.a - v.w;
    } else if (ev.key === "Enter" && pointer !== null) mark(pointer);
    else if (ev.key === "Escape") { marks = []; pointer = null; }
    else return;
    ev.preventDefault(); ev.stopPropagation();
    queue();
  };

  // -- buttons --
  live.onclick = () => setFollow(!follow);
  zoomIn.onclick = () => setSpan(view().w / 2);
  zoomOut.onclick = () => setSpan(view().w * 2);
  spanBox.onchange = () => {
    if (spanBox.value === "all") { span = null; follow = true; queue(); } else setSpan(Number(spanBox.value));
  };
  const add = () => { const n = addBox.value.trim(); if (n) { err.textContent = ""; model.send({ type: "add", name: n }); addBox.value = ""; } };
  addBtn.onclick = add;
  addBox.addEventListener("keydown", ev => { ev.stopPropagation(); if (ev.key === "Enter") add(); });
  csv.onclick = () => {
    const { a, w } = view(), b = Math.min(a + w, info.time_ms), all = [...signals.values()];
    const times = new Set([Math.max(a, firstTime())]);
    for (const s of all) for (let i = indexAt(s.t, a) + 1; i < s.t.length && s.t[i] <= b; i++) times.add(s.t[i]);
    const cell = v => { const t = String(v); return /[",\n]/.test(t) ? `"${t.replaceAll('"', '""')}"` : t; };
    const rows = [["PLC time [ms]", ...all.map(s => s.label)]];
    for (const t of [...times].sort((p, q) => p - q)) {
      rows.push([t, ...all.map(s => { const i = indexAt(s.t, t); return i < 0 ? "" : s.kind === "time" ? s.v[i] : s.kind === "text" ? s.v[i] : formatValue(s, s.v[i]); })]);
    }
    const url = URL.createObjectURL(new Blob([rows.map(r => r.map(cell).join(",")).join("\r\n") + "\r\n"], { type: "text/csv" }));
    el("a", { href: url, download: `${model.get("plc")}_signals.csv` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  // -- data from the kernel --
  function onMessage(msg) {
    if (msg.type === "names") list.replaceChildren(...msg.names.map(n => el("option", { value: n })));
    if (msg.type === "error") {
      err.textContent = msg.text;
      clearTimeout(errTimer);
      if (msg.brief) errTimer = setTimeout(() => { err.textContent = ""; }, 6000);
    }
    if (msg.type !== "data") return;
    if (epoch !== null && msg.epoch !== epoch) { marks = []; pointer = null; follow = true; }
    epoch = msg.epoch;
    info = msg.info;
    let lanes = false;
    for (const d of msg.signals) {
      let s = signals.get(d.name);
      if (!s) {
        if (!d.restart) continue;          // answer to a request made before the lane was removed
        s = { t: [], v: [] };
        signals.set(d.name, s);
        lanes = true;
      }
      lanes ||= s.kind !== d.kind || s.role !== d.role;
      if (d.restart) { s.t = []; s.v = []; }
      Object.assign(s, { name: d.name, label: d.label, type: d.type, kind: d.kind, role: d.role, labels: d.labels });
      for (let i = 0; i < d.t.length; i++) { s.t.push(d.t[i]); s.v.push(d.v[i]); }
      if (s.t.length > 2 * MAX_CHANGES) { s.t.splice(0, s.t.length - MAX_CHANGES); s.v.splice(0, s.v.length - MAX_CHANGES); }
    }
    if (!started && !msg.more) {
      started = true;
      const w = model.get("window");       // [from, to, recording]: the period a stopped PLC was traced for
      if (w.length && w[2] === epoch) { follow = false; end = w[1]; span = Math.max(w[1] - w[0], info.cycle_ms * 5); }
      else if (info.state === "RUN") span = 10000;
    }
    if (lanes) buildLanes();
    queue();
  }
  model.on("msg:custom", onMessage);
  const resize = new ResizeObserver(queue);
  resize.observe(plot);
  const theme = new MutationObserver(queue);
  theme.observe(document.body, { attributes: true, attributeFilter: ["data-jp-theme-light"] });
  model.send({ type: "ready" });
  return () => { plain.abort(); clearTimeout(errTimer); model.off("msg:custom", onMessage); resize.disconnect(); theme.disconnect(); };
}

export default { render };
