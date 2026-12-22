// Dashboard: operator interface of a PLC. The kernel sends all values about 20 times per second.
// Motion is drawn a little behind the newest value, so positions in between can be interpolated.
const NS = "http://www.w3.org/2000/svg";
const DELAY_MS = 120;
const SERIES = ["--plcd-1", "--plcd-2", "--plcd-3", "--plcd-4"];
const AXIS_STATES = ["Disabled", "Standstill", "Homing", "Stopping", "DiscreteMotion", "ContinuousMotion",
  "SynchronizedMotion", "ErrorStop"];
const STOPPING = 3, SYNCHRONIZED = 6, ERRORSTOP = 7;

const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
const svg = (tag, attrs = {}, ...kids) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  e.append(...kids);
  return e;
};
const set = (e, attrs) => { for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); };
const setText = (e, t) => { if (e.textContent !== t) e.textContent = t; };
const fixed = (v, digits) => v.toFixed(digits).replace(/^-(0(\.0+)?)$/, "$1");      // no "-0.0"
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

function niceStep(raw) {
  const p = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map(m => m * p).find(s => s >= raw * 0.999);
}
function ticks(lo, hi, count) {
  const step = niceStep((hi - lo) / count), out = [];
  for (let i = Math.ceil(lo / step - 1e-9); i * step <= hi + step * 1e-6; i++) out.push(i * step);
  return { list: out, digits: Math.max(0, -Math.floor(Math.log10(step) + 1e-9)) };
}

// ── PLCopen state diagram ────────────────────────────────────────────────────
const BOX_W = 138, BOX_H = 34;
const PLACE = [[235, 312], [235, 218], [79, 312], [79, 218], [79, 118], [391, 118], [235, 30], [391, 218]];
// [from, to, both ways]; Stopping and ErrorStop are reached from many states, shown by their own short arrows.
const EDGES = [[0, 1, 1], [1, 2, 1], [1, 4, 1], [1, 5, 0], [1, 6, 0], [4, 5, 1], [4, 6, 1], [5, 6, 1], [3, 1, 0], [7, 1, 0], [7, 0, 0]];

/** Point where the line from the centre of box a to the centre of box b leaves box a. */
function border(a, b) {
  const [x, y] = PLACE[a], dx = PLACE[b][0] - x, dy = PLACE[b][1] - y;
  const k = Math.min((BOX_W / 2 + 3) / Math.abs(dx || 1e-9), (BOX_H / 2 + 3) / Math.abs(dy || 1e-9));
  return [x + dx * k, y + dy * k];
}

let nextId = 0;

function render({ model, el: root }) {
  const data = model.get("layout_data"), view = Math.random().toString(36).slice(2), uid = "plcd" + nextId++;
  const updates = [], frames = [];                      // functions run for new values / for every picture
  let values = null, info = null, samples = [], played = 0, last = 0, raf = 0, writes = 0;
  const pending = new Map();                            // element -> number of the write still on its way
  const releases = new Set();                           // buttons pressed at the moment
  const observers = [];
  let keep = 1000;                                      // ms of history that the elements need
  root.dataset.lmSuppressShortcuts = "true";            // keys belong to the dashboard, not to JupyterLab

  const act = (element, value) => {
    pending.set(element, ++writes);
    model.send({ type: "write", element, value, id: writes, view });
  };
  const val = ref => values?.[ref]?.[0];
  const textOf = ref => values?.[ref]?.[1] ?? "";

  // -- frame --
  const badge = el("span", { className: "plcd-badge" }), stateText = el("span", { className: "plcd-info" });
  const start = el("button", { type: "button", className: "plcd-small", hidden: true });
  start.onclick = () => model.send({ type: "control", action: info?.state === "FAULT" ? "reset" : "run" });
  const error = el("div", { className: "plcd-error", role: "alert" });
  const body = el("div", { className: "plcd-groups" });
  const box = el("section", { className: "plcd", ariaLabel: data.title || "Dashboard" },
    el("header", {}, el("h3", { textContent: data.title || data.plc }), stateText, badge, start), error, body);
  root.append(box);

  // -- helpers for operating elements --
  function enabled(e, control) {
    const ref = e.options.enable;
    updates.push(() => { control.disabled = !!info.lost || (ref !== undefined && !val(ref) && !releases.has(control)); });
  }
  const label = (e, cls, ...kids) => el("label", { className: "plcd-row " + cls }, el("span", { className: "l", textContent: e.text }), ...kids);
  const unit = e => el("span", { className: "u", textContent: e.options.unit ?? "" });

  const build = {
    BUTTON(e, i) {
      const b = el("button", { type: "button", className: "plcd-button " + (e.options.color ?? ""), textContent: e.text });
      const release = () => { if (releases.delete(b)) { b.classList.remove("down"); act(i, false); } };
      const press = () => { if (!b.disabled && !releases.has(b)) { releases.add(b); b.classList.add("down"); act(i, true); } };
      b.onpointerdown = ev => { if (ev.button === 0) press(); };
      b.onkeydown = ev => { if (ev.key === " " || ev.key === "Enter") { ev.preventDefault(); press(); } };
      b.onkeyup = ev => { if (ev.key === " " || ev.key === "Enter") { ev.preventDefault(); release(); } };
      b.onblur = release;
      b.release = release;
      enabled(e, b);
      return b;
    },
    SWITCH(e, i) {
      const b = el("button", { type: "button", className: "plcd-switch" }, el("i")), text = el("span", { className: "s" });
      b.setAttribute("role", "switch");
      b.onclick = () => act(i, b.getAttribute("aria-checked") !== "true");
      enabled(e, b);
      updates.push(() => {
        if (pending.has(i)) return;
        b.setAttribute("aria-checked", String(!!val(e.refs[0])));
        setText(text, val(e.refs[0]) ? "On" : "Off");
      });
      return label(e, "", text, b);
    },
    LAMP(e) {
      const lamp = el("span", { className: "plcd-lamp " + (e.options.color ?? "green") });
      const text = el("span", { className: "s" });
      updates.push(() => { lamp.classList.toggle("on", !!val(e.refs[0])); setText(text, val(e.refs[0]) ? "On" : "Off"); });
      return el("div", { className: "plcd-row" }, lamp, el("span", { className: "l", textContent: e.text }), text);
    },
    VALUE(e) {
      const out = el("output");
      updates.push(() => {
        const v = val(e.refs[0]), t = textOf(e.refs[0]);
        setText(out, typeof v === "number" && e.options.decimals !== undefined && !/^[A-Z_]/i.test(t)
          ? fixed(v, e.options.decimals) : t.replace(/ \(-?\d+\)$/, "").replace(/^'(.*)'$/, "$1"));
      });
      return el("div", { className: "plcd-row" }, el("span", { className: "l", textContent: e.text }), out, unit(e));
    },
    INPUT(e, i) {
      const { min, max } = e.options, input = el("input", { type: "text", autocomplete: "off", spellcheck: false });
      const range = min !== undefined || max !== undefined;
      if (range) { input.inputMode = "decimal"; input.title = `${min ?? "…"} to ${max ?? "…"} ${e.options.unit ?? ""}`; }
      let dirty = false;
      const commit = () => {
        if (!dirty) return;
        dirty = false;
        const text = input.value.trim(), n = Number(text.replace(",", "."));
        if (range && (text === "" || !Number.isFinite(n) || n < (min ?? -Infinity) || n > (max ?? Infinity)))
          return complain(`${e.text}: enter a number from ${min ?? "…"} to ${max ?? "…"}`);
        act(i, range ? text.replace(",", ".") : text);
      };
      input.oninput = () => { dirty = true; };
      input.onblur = commit;
      input.onkeydown = ev => {
        if (ev.key === "Enter") { commit(); input.select(); }
        if (ev.key === "Escape") { dirty = false; show(); }
      };
      const show = () => { if (!dirty && !pending.has(i) && input.value !== textOf(e.refs[0])) input.value = textOf(e.refs[0]); };
      enabled(e, input);
      updates.push(show);
      return label(e, "", input, unit(e));
    },
    SLIDER(e, i) {
      const { min, max } = e.options, input = el("input", { type: "range", min, max, step: niceStep((max - min) / 200) });
      const out = el("output");
      let held = false, timer = 0;
      const send = () => { timer = 0; act(i, input.value); };
      const show = v => { setText(out, String(Number((v ?? 0).toPrecision(5)))); };
      input.oninput = () => { show(Number(input.value)); timer ||= setTimeout(send, 80); };
      input.onpointerdown = () => { held = true; };
      input.onpointerup = input.onpointercancel = input.onblur = () => { held = false; };
      enabled(e, input);
      updates.push(() => {
        if (held || timer || pending.has(i)) return;
        const v = val(e.refs[0]);
        if (Number(input.value) !== v) input.value = v;
        show(v);
      });
      return label(e, "wide", input, out, unit(e));
    },
    AXES: axes, STATES: states, TREND: trend
  };

  // -- one or more linear axes on a common scale --
  function axes(e) {
    const { min, max } = e.options, n = e.names.length, ROW = 78, H = n * ROW + 30, LEFT = 170, RIGHT = 24;
    const pic = svg("svg", { height: H, role: "img", "aria-label": `${e.text} ${e.names.join(", ")}` });
    let W = 0, x = v => v;
    const back = svg("g"), beams = svg("g"), front = svg("g");
    pic.append(back, beams, front);
    const y = k => k * ROW + ROW / 2 + 4;
    const rows = e.names.map((name, k) => {
      const color = `var(${SERIES[k]})`;
      const pos = svg("text", { class: "pos", x: 0, y: y(k) + 8 }), state = svg("text", { class: "dim", x: 0, y: y(k) + 25 });
      const limits = svg("path", { class: "limit" });
      const carriage = svg("g", {}, svg("rect", { x: -31, y: -19, width: 62, height: 38, rx: 5, fill: color }),
        svg("path", { d: "M0,-12V12", stroke: "#fff", "stroke-width": 2 }),
        svg("circle", { cx: -20, cy: 24, r: 5, class: "wheel" }), svg("circle", { cx: 20, cy: 24, r: 5, class: "wheel" }));
      front.append(svg("text", { class: "name", x: 0, y: y(k) - 12 }, name), pos, state, limits, carriage);
      return { pos, state, limits, carriage };
    });
    const links = e.names.slice(1).map(() => {
      const line = svg("line", { class: "beam" });
      beams.append(line);
      return line;
    });
    function scale() {
      back.replaceChildren();
      const { list, digits } = ticks(min, max, clamp((W - LEFT - RIGHT) / 90, 2, 10));
      for (const v of list) {
        back.append(svg("path", { class: "grid", d: `M${x(v)},8V${H - 24}` }),
          svg("text", { class: "tick", x: x(v), y: H - 8, "text-anchor": "middle" }, v.toFixed(digits)));
      }
      back.append(svg("text", { class: "tick", x: 0, y: H - 8 }, e.options.unit ? `Position in ${e.options.unit}` : "Position"));
      rows.forEach((_, k) => back.append(svg("rect", { class: "rail", x: LEFT, y: y(k) + 28, width: W - LEFT - RIGHT, height: 5, rx: 2 })));
    }
    const place = () => {
      const w = pic.clientWidth;
      if (!w || w === W) return;
      W = w;
      x = v => LEFT + (v - min) / (max - min) * (W - LEFT - RIGHT);
      scale();
      kick();
    };
    const seen = new ResizeObserver(place);
    seen.observe(pic);
    observers.push(seen);
    frames.push(at => {
      if (!W) return;
      const points = e.refs.map((r, k) => {
        const [actual, state, limited, low, high] = r, p = at(actual), s = val(state);
        const inside = p >= min && p <= max, px = x(clamp(p ?? min, min, max));
        rows[k].carriage.setAttribute("transform", `translate(${px.toFixed(1)},${y(k)})`);
        rows[k].carriage.setAttribute("class", "car" + (s === ERRORSTOP ? " bad" : "") + (inside ? "" : " outside"));
        setText(rows[k].pos, `${fixed(p ?? 0, 1)} ${e.options.unit ?? ""}`);
        setText(rows[k].state, AXIS_STATES[s] ?? "");
        rows[k].state.classList.toggle("bad", s === ERRORSTOP);
        rows[k].limits.setAttribute("d", val(limited)
          ? [val(low), val(high)].filter(v => v >= min && v <= max).map(v => `M${x(v)},${y(k) - 20}v52`).join("") : "");
        return [px, s];
      });
      links.forEach((line, k) => {                       // a beam joins two axes while one is coupled
        const [a, sa] = points[k], [b, sb] = points[k + 1];
        line.style.display = sa === SYNCHRONIZED || sb === SYNCHRONIZED ? "" : "none";
        set(line, { x1: a, y1: y(k), x2: b, y2: y(k + 1) });
      });
    });
    return el("figure", { className: "plcd-wide" }, ...(e.text ? [el("figcaption", { textContent: e.text })] : []), pic);
  }

  // -- the state diagram of the standard, with the present state marked --
  function states(e) {
    const pic = svg("svg", { viewBox: "0 0 470 336", class: "plcd-states", role: "img" });
    const marker = (id, cls) => svg("marker", { id: uid + id, viewBox: "0 0 8 8", refX: 7, refY: 4, markerWidth: 7, markerHeight: 7,
      orient: "auto-start-reverse", markerUnits: "userSpaceOnUse" }, svg("path", { d: "M0,0L8,4L0,8z", class: cls }));
    pic.append(svg("defs", {}, marker("a", "tip"), marker("b", "tip hot")));
    const lines = EDGES.map(([a, b, both]) => {
      const [x1, y1] = border(a, b), [x2, y2] = border(b, a);
      const l = svg("line", { x1, y1, x2, y2, class: "edge" });
      l.both = both;
      pic.append(l);
      return l;
    });
    const stub = (s, x1) => {
      const [cx, cy] = PLACE[s], l = svg("line", { x1, y1: cy - 46, x2: x1, y2: cy - BOX_H / 2 - 3, class: "edge" });
      pic.append(l);
      return l;
    };
    const stubs = { [STOPPING]: stub(STOPPING, 30), [ERRORSTOP]: stub(ERRORSTOP, 440) };
    pic.append(svg("text", { class: "tick", x: 38, y: 184 }, "MC_Stop"), svg("text", { class: "tick", x: 432, y: 184, "text-anchor": "end" }, "Axis error"));
    const boxes = AXIS_STATES.map((name, s) => {
      const [cx, cy] = PLACE[s];
      const g = svg("g", { class: "state" }, svg("rect", { x: cx - BOX_W / 2, y: cy - BOX_H / 2, width: BOX_W, height: BOX_H, rx: 17 }),
        svg("text", { x: cx, y: cy + 4.5, "text-anchor": "middle" }, name));
      pic.append(g);
      return g;
    });
    const [state, errorId, errorText] = e.refs[0];
    const now = el("strong"), before = el("span", { className: "dim" }), message = el("div", { className: "plcd-axis-error" });
    let shown = null;
    const mark = (l, on, atEnd = true) => {
      l.classList.toggle("hot", on);
      const tip = `url(#${uid}${on ? "b" : "a"})`, both = l.both && !on;
      if (atEnd || both) l.setAttribute("marker-end", tip); else l.removeAttribute("marker-end");
      if (!atEnd || both) l.setAttribute("marker-start", tip); else l.removeAttribute("marker-start");
    };
    [...lines, ...Object.values(stubs)].forEach(l => mark(l, false));
    updates.push(() => {
      const s = val(state), id = val(errorId);
      setText(message, id ? `Error ${id}: ${textOf(errorText).replace(/^'(.*)'$/, "$1")}` : "");
      if (s === shown) return;
      boxes.forEach((g, k) => {
        g.setAttribute("class", "state" + (k !== s ? k === shown ? " was" : "" : k === ERRORSTOP ? " now bad" : k === STOPPING ? " now warn" : " now"));
      });
      lines.forEach((l, k) => {
        const [a, b, both] = EDGES[k];
        const forward = a === shown && b === s, back = !!both && b === shown && a === s;
        mark(l, forward || back, !back);
      });
      for (const [k, l] of Object.entries(stubs)) mark(l, shown !== null && Number(k) === s);
      setText(now, AXIS_STATES[s] ?? String(s));
      setText(before, shown === null ? "" : `before: ${AXIS_STATES[shown]}`);
      pic.setAttribute("aria-label", `PLCopen state diagram of ${e.names[0]}: ${AXIS_STATES[s]}`);
      shown = s;
    });
    return el("figure", { className: "plcd-diagram" }, el("figcaption", {}, `${e.text}  `, now, " ", before), pic, message);
  }

  // -- values over the last seconds --
  function trend(e) {
    const seconds = e.options.seconds ?? 10, H = 170, LEFT = 52, RIGHT = 10, TOP = 8, BOTTOM = 24;
    const pic = svg("svg", { height: H, role: "img", "aria-label": `${e.text} ${e.names.join(", ")}` });
    const grid = svg("g"), cursor = svg("path", { class: "cursor" });
    // Equal signals lie on top of each other: the first line is wider, so both stay visible.
    const lines = e.names.map((_, k) => svg("path", { class: "line", stroke: `var(${SERIES[k]})`,
      "stroke-width": e.names.length > 1 && k === 0 ? 5 : 2 }));
    pic.append(grid, ...lines, cursor);
    const reads = e.names.map(() => el("b"));
    const legend = el("div", { className: "plcd-legend" }, ...e.names.map((n, k) => {
      const s = el("span", {}, el("i"), n + " ", reads[k], e.options.unit ? " " + e.options.unit : "");
      s.style.setProperty("--c", `var(${SERIES[k]})`);
      return s;
    }));
    const when = el("span", { className: "dim" });
    legend.append(when);
    let pointer = null, W = 0, scaled = "", lo = 0, hi = 1;
    pic.onpointermove = ev => { pointer = ev.clientX - pic.getBoundingClientRect().left; kick(); };
    pic.onpointerleave = () => { pointer = null; kick(); };
    const seen = new ResizeObserver(() => { W = pic.clientWidth; kick(); });
    seen.observe(pic);
    observers.push(seen);
    keep = Math.max(keep, seconds * 1000 + 1000);
    frames.push((at, t) => {
      if (!W) return;
      const from = t - seconds * 1000, X = u => LEFT + (u - from) / (seconds * 1000) * (W - LEFT - RIGHT);
      let first = samples.findIndex(s => s.t >= from);
      first = Math.max(0, first - 1);
      const part = samples.slice(first).filter(s => s.t <= t);
      let a = e.options.min ?? Infinity, b = e.options.max ?? -Infinity;
      for (const s of part) for (const r of e.refs) {
        const v = s.v[r][0];
        if (v === null) continue;
        if (e.options.min === undefined && v < a) a = v;
        if (e.options.max === undefined && v > b) b = v;
      }
      if (!Number.isFinite(a)) a = Number.isFinite(b) ? b - 1 : 0;
      if (!Number.isFinite(b)) b = a + 1;
      if (b - a < 1e-6) { a -= 1; b += 1; }
      const step = niceStep((b - a) / 4);
      lo = e.options.min ?? Math.floor(a / step + 1e-9) * step;
      hi = e.options.max ?? Math.ceil(b / step - 1e-9) * step;
      const Y = v => TOP + (hi - v) / (hi - lo) * (H - TOP - BOTTOM);
      const key = [W, lo, hi].join();
      if (key !== scaled) {
        scaled = key;
        const { list, digits } = ticks(lo, hi, 4);
        grid.replaceChildren(...list.flatMap(v => [
          svg("path", { class: Math.abs(v) < 1e-9 ? "grid zero" : "grid", d: `M${LEFT},${Y(v)}H${W - RIGHT}` }),
          svg("text", { class: "tick", x: LEFT - 6, y: Y(v) + 4, "text-anchor": "end" }, v.toFixed(digits))]),
        svg("text", { class: "tick", x: LEFT, y: H - 6 }, `${seconds} s ago`),
        svg("text", { class: "tick", x: W - RIGHT, y: H - 6, "text-anchor": "end" }, "now"));
      }
      e.refs.forEach((r, k) => {
        let d = "", pen = "M";
        const point = (u, v) => {
          if (v === null || v === undefined) { pen = "M"; return; }
          d += `${pen}${Math.max(LEFT, X(u)).toFixed(1)},${clamp(Y(v), TOP - 2, H - BOTTOM + 2).toFixed(1)}`;
          pen = "L";
        };
        for (const s of part) point(s.t, s.v[r][0]);
        point(t, at(r));
        lines[k].setAttribute("d", d);
      });
      let hit = null;
      if (pointer !== null && pointer >= LEFT && part.length) {
        const u = from + (pointer - LEFT) / (W - LEFT - RIGHT) * seconds * 1000;
        hit = part.reduce((p, q) => Math.abs(q.t - u) < Math.abs(p.t - u) ? q : p);
        if (hit.t < from) hit = null;
      }
      cursor.setAttribute("d", hit ? `M${X(hit.t)},${TOP}V${H - BOTTOM}` : "");
      e.refs.forEach((r, k) => { const v = hit ? hit.v[r][0] : at(r); setText(reads[k], v === null || v === undefined ? "–" : fixed(v, 1)); });
      setText(when, hit ? `${((t - hit.t) / 1000).toFixed(1)} s ago` : "");
    });
    return el("figure", { className: "plcd-wide" }, ...(e.text ? [el("figcaption", { textContent: e.text })] : []), legend, pic);
  }

  for (const g of data.groups) {
    const card = el("div", { className: "plcd-group", role: "group", ariaLabel: g.title });
    if (g.title) card.append(el("h4", { textContent: g.title }));
    const kinds = g.elements.map(i => data.elements[i].kind);
    if (kinds.some(k => k === "AXES" || k === "TREND")) card.classList.add("full");
    else if (kinds.includes("STATES")) card.classList.add("half");
    let buttons = null;                                  // neighbouring buttons share a row
    for (const i of g.elements) {
      const e = data.elements[i], node = build[e.kind](e, i);
      if (e.kind === "BUTTON") {
        if (!buttons) card.append(buttons = el("div", { className: "plcd-buttons" }));
        buttons.append(node);
      } else { buttons = null; card.append(node); }
    }
    body.append(card);
  }

  // -- drawing --
  let errTimer = 0;
  function complain(text) {
    clearTimeout(errTimer);
    setText(error, text);
    errTimer = setTimeout(() => setText(error, ""), 6000);
  }

  /** Value of a number at the shown time, between two samples. */
  function lookup(t) {
    let k = samples.length - 1;
    while (k > 0 && samples[k - 1].t >= t) k--;
    const b = samples[k], a = samples[k - 1];
    if (!a || t >= b.t) return r => b.v[r][0];
    const f = clamp((t - a.t) / (b.t - a.t), 0, 1);
    return r => {
      const p = a.v[r][0], q = b.v[r][0];
      return typeof p === "number" && typeof q === "number" ? p + (q - p) * f : q;
    };
  }

  function draw(now) {
    raf = 0;
    if (!samples.length || !box.isConnected) return;
    const newest = samples.at(-1).t, running = info.state === "RUN" && !info.lost;
    const goal = running ? newest - DELAY_MS : newest;
    const dt = last ? Math.min(now - last, 200) : 0;
    last = now;
    played += running ? dt + (goal - played) * 0.08 : (goal - played) * 0.3;
    if (Math.abs(goal - played) > 600 || (!running && goal - played < 1)) played = goal;
    played = Math.min(played, newest);
    const at = lookup(played);
    for (const f of frames) f(at, played);
    if (running || played !== goal) kick(); else last = 0;
  }
  function kick() { if (!raf) raf = requestAnimationFrame(draw); }

  function theme() {
    const jp = document.body.dataset.jpThemeLight;
    box.classList.toggle("dark", jp !== undefined ? jp === "false" : matchMedia("(prefers-color-scheme: dark)").matches);
  }

  function status() {
    const s = info.lost ? "OFFLINE" : info.state;
    setText(badge, s);
    badge.className = "plcd-badge " + s.toLowerCase();
    setText(stateText, `PLC ${data.plc}`);
    start.hidden = info.lost || info.state === "RUN";
    setText(start, info.state === "FAULT" ? "Reset PLC" : "Run PLC");
  }

  function onMessage(msg) {
    if (msg.type === "data") {
      const t = msg.info.time_ms;
      if (samples.length && t < samples.at(-1).t) { samples = []; played = t; }       // the PLC was reset
      values = msg.values;
      info = msg.info;
      if (samples.length && samples.at(-1).t === t) samples.at(-1).v = values;
      else samples.push({ t, v: values });
      if (samples.length === 1) played = t;
      while (samples.length > 2 && samples[1].t < t - keep) samples.shift();
      if (info.fault) { clearTimeout(errTimer); setText(error, `Fault: ${info.fault.message}`); }
      else if (error.textContent.startsWith("Fault: ")) setText(error, "");
      status();
      updates.forEach(f => f());
      kick();
    } else if (msg.type === "written") {
      if (msg.view === view && pending.get(msg.element) === msg.id) pending.delete(msg.element);
    } else if (msg.type === "error") {
      if (msg.lost) {
        clearTimeout(errTimer);
        setText(error, msg.text);
        info = { ...(info ?? { state: "STOP" }), lost: true };
        status();
        if (values) updates.forEach(f => f());
      } else if (msg.text) complain(msg.text);
      else setText(error, "");
    }
  }

  // Wherever the pointer is let go, a pressed button ends.
  const releaseAll = () => { for (const b of [...releases]) b.release(); };
  const hidden = () => { if (document.hidden) releaseAll(); };
  const listen = [[window, "pointerup", releaseAll], [window, "pointercancel", releaseAll], [window, "blur", releaseAll],
    [document, "visibilitychange", hidden]];
  listen.forEach(([o, n, f]) => o.addEventListener(n, f, true));
  const themes = new MutationObserver(theme);
  themes.observe(document.body, { attributes: true, attributeFilter: ["data-jp-theme-light"] });
  model.on("msg:custom", onMessage);
  theme();
  return () => {
    releaseAll();
    listen.forEach(([o, n, f]) => o.removeEventListener(n, f, true));
    observers.forEach(o => o.disconnect());
    themes.disconnect();
    cancelAnimationFrame(raf);
    clearTimeout(errTimer);
    model.off("msg:custom", onMessage);
  };
}

export default { render };
