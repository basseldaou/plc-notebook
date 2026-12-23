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
  const jumps = new Set(data.elements.flatMap(e => ["position", "feed", "count"].flatMap(o => e.options[o] ?? [])));      // back to the start: no way in between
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
      const b = el("button", { type: "button", className: "plcd-button " + (e.options.color ?? ""), textContent: e.text,
        title: `Button: ${e.names[0]} is TRUE while you press` });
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
      const b = el("button", { type: "button", className: "plcd-switch", title: `Switch: turns ${e.names[0]} on or off` }, el("i")), text = el("span", { className: "s" });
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
      return el("div", { className: "plcd-row", title: `Lamp: lights up while ${e.names[0]} is TRUE` }, lamp, el("span", { className: "l", textContent: e.text }), text);
    },
    VALUE(e) {
      const out = el("output");
      updates.push(() => {
        const v = val(e.refs[0]), t = textOf(e.refs[0]);
        setText(out, typeof v === "number" && e.options.decimals !== undefined && !/^[A-Z_]/i.test(t)
          ? fixed(v, e.options.decimals) : t.replace(/ \(-?\d+\)$/, "").replace(/^'(.*)'$/, "$1"));
      });
      return el("div", { className: "plcd-row", title: `Shows ${e.names[0]}` }, el("span", { className: "l", textContent: e.text }), out, unit(e));
    },
    INPUT(e, i) {
      const { min, max } = e.options, input = el("input", { type: "text", autocomplete: "off", spellcheck: false });
      const range = min !== undefined || max !== undefined;
      input.title = `Changes ${e.names[0]}. Confirm with Enter`;
      if (range) { input.inputMode = "decimal"; input.title += `. ${min ?? "…"} to ${max ?? "…"} ${e.options.unit ?? ""}`; }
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
      const { min, max } = e.options, input = el("input", { type: "range", min, max, step: niceStep((max - min) / 200),
        title: `Slider: changes ${e.names[0]} while you move it` });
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
    AXES: axes, STATES: states, TREND: trend, MOTOR: motor, CONVEYOR: conveyor, PICKPLACE: pickPlace
  };

  // -- one or more linear axes on a common scale --
  function axes(e) {
    const { min, max } = e.options, n = e.names.length, { target, home, points = [] } = e.options;
    const TOP = target === undefined ? 0 : 24, BELOW = home !== undefined ? 46 : points.length ? 30 : 0;
    const ROW = 78, H = n * ROW + 30 + TOP + BELOW, LEFT = 170, RIGHT = 24;
    const pic = svg("svg", { height: H, role: "img", "aria-label": `${e.text} ${e.names.join(", ")}` });
    let W = 0, x = v => v;
    const back = svg("g"), beams = svg("g"), front = svg("g");
    pic.append(back, beams, front);
    const y = k => k * ROW + ROW / 2 + 4 + TOP;
    // Marks: the target above the axis; saved positions and the home position below the rail.
    const mark = (cls, text, ref, d, at) => {
      const g = svg("g", { class: "mark " + cls }, svg("path", { d }), svg("text", { y: at, "text-anchor": "middle" }, text));
      back.after(g);
      return { g, ref };
    };
    const marks = [...points.map(([i, ref]) => mark("point", `P${i}`, ref, "M0,34l6,10h-12z", 58)),
      ...home === undefined ? [] : [mark("home", "Home", home, "M0,34l6,10h-5v18h-2v-18h-5z", 75)],
      ...target === undefined ? [] : [mark("target", "Target", target, "M0,-23l-6,-10h12z", -38)]];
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
      for (const { g, ref } of marks) {
        const v = val(ref), shown = v >= min && v <= max;
        g.style.display = shown ? "" : "none";
        if (shown) g.setAttribute("transform", `translate(${x(v).toFixed(1)},${y(0)})`);
      }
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

  // -- a motor seen from the front: the fan turns as fast as the program says --
  function motor(e) {
    const { speed, max = 100, unit: u = "" } = e.options;
    const pic = svg("svg", { viewBox: "0 0 270 158", class: "plcd-motor", role: "img" });
    const fins = [...Array(24)].map((_, k) => svg("rect", { x: 71, y: 3, width: 8, height: 12, rx: 2, class: "steel", transform: `rotate(${k * 15} 75 74)` }));
    const blades = [...Array(6)].map((_, k) => svg("path", { d: "M75,74C66,58 66,42 77,30C90,32 93,42 88,54C85,62 80,68 75,74z",
      class: k ? "blade" : "blade first", transform: `rotate(${k * 60} 75 74)` }));
    const fan = svg("g", {}, ...blades);
    const state = svg("text", { x: 158, y: 70, class: "name" }), value = svg("text", { x: 158, y: 95, class: "pos" });
    pic.append(svg("path", { d: "M36,150V134L52,118H98L114,134V150z", class: "steel" }), svg("rect", { x: 24, y: 146, width: 102, height: 8, rx: 2, class: "rail" }),
      svg("rect", { x: 118, y: 40, width: 24, height: 34, rx: 3, class: "steel" }), ...fins, svg("circle", { cx: 75, cy: 74, r: 61, class: "steel" }),
      svg("circle", { cx: 75, cy: 74, r: 51, class: "hole" }), fan, svg("circle", { cx: 75, cy: 74, r: 9, class: "hub" }), state, value);
    let angle = 0, pace = 0, before = null;
    frames.push((at, t) => {
      const first = val(e.refs[0]), isNumber = typeof first === "number", ref = speed ?? (isNumber ? e.refs[0] : null);
      const v = ref === null ? null : at(ref), dt = before === null ? 0 : clamp(t - before, 0, 200) / 1000;
      before = t;
      pace = v !== null ? v / max : pace + ((first ? 1 : 0) - pace) * Math.min(1, dt * 1.6);      // without SPEED: soft start
      const turns = Math.abs(pace) > 0.005;
      angle = (angle + clamp(pace, -1.5, 1.5) * dt * 480) % 360;
      fan.setAttribute("transform", `rotate(${angle.toFixed(1)} 75 74)`);
      pic.classList.toggle("turns", turns);
      const now = isNumber ? turns ? "Running" : "Stopped" : first ? "Running" : turns ? "Slowing down" : "Stopped";
      setText(state, now);
      setText(value, v === null ? "" : `${fixed(v, 1)} ${u}`);
      if (pic.getAttribute("aria-label") !== `${e.text}: ${now}`) pic.setAttribute("aria-label", `${e.text}: ${now}`);
    });
    return el("figure", {}, el("figcaption", { textContent: e.text }), pic);
  }

  // -- a carton, seen from the side, in two layers: a gripper can be drawn between them --
  function carton() {
    const back = svg("g"), front = svg("g"), inside = svg("g"), rear = svg("g", {}, back, inside), layers = [rear, front];
    let swap = -1e9, gone = 0, had = null;
    return {
      rear, front, inside,
      /** x, y: lower left corner. lip: height of the front that hides the content. open: things come in from the left */
      shape(x, y, w, h, lip, open) {
        const flap = Math.min(16, w * 0.12), t = 4;
        back.replaceChildren(svg("rect", { x, y: y - h, width: w, height: h, class: "carton-in" }),
          svg("path", { d: `M${x + w},${y - h}l${flap},${flap * 0.7}l-2,3l${-flap + 2},${-flap * 0.6}z`, class: "carton" }),
          ...open ? [] : [svg("path", { d: `M${x},${y - h}l${-flap},${flap * 0.7}l2,3l${flap - 2},${-flap * 0.6}z`, class: "carton" })]);
        front.replaceChildren(svg("rect", { x: x + w - t, y: y - h, width: t, height: h, class: "carton" }),
          ...open ? [] : [svg("rect", { x, y: y - h, width: t, height: h, class: "carton" })],
          svg("rect", { x, y: y - lip, width: w, height: lip, class: "carton" }),
          svg("rect", { x: x + w / 2 - 7, y: y - lip, width: 14, height: lip, class: "tape" }));
      },
      /** The number in the carton. Back to 0: the full one leaves to the right, an empty one comes. Returns what to show. */
      change(n, way, now) {
        if (had > 0 && n === 0) { swap = now; gone = had; }
        if (n > 0) swap = -1e9;
        had = n;
        const u = (now - swap) / 700, ease = v => v * v * (3 - 2 * v);
        if (u < 2) kick();
        const dx = u < 1 ? way * ease(u) : u < 2 ? way * (1 - ease(u - 1)) : 0;
        layers.forEach(g => g.setAttribute("transform", `translate(${dx.toFixed(1)},0)`));
        return u < 1 ? gone : n;
      }
    };
  }
  /** Rollers of a table under a carton. */
  const rollers = (x1, x2, y, r) => {
    const n = Math.max(2, Math.round((x2 - x1) / (r * 3))), out = [svg("rect", { x: x1, y: y + r, width: x2 - x1, height: r * 1.3, class: "steel" })];
    for (let k = 0; k < n; k++) out.push(svg("circle", { cx: x1 + (k + 0.5) * (x2 - x1) / n, cy: y + r, r: r - 0.5, class: "steel" }));
    return out;
  };
  /** Cuts off what leaves the picture at the right edge. */
  function edge(...kids) {
    const id = uid + "e" + nextId++, area = svg("rect", { x: 0, y: -200, height: 1200 });
    return { area, g: svg("g", {}, svg("clipPath", { id }, area), svg("g", { "clip-path": `url(#${id})` }, ...kids)) };
  }

  // -- a belt that brings bottles to a carton --
  function conveyor(e) {
    const { position, count, max = 0 } = e.options, H = 216, BELT = 142, L = 34;
    const pic = svg("svg", { height: H, class: "plcd-belt", role: "img" });
    const BOTTLE = "M-10,0V-26C-10,-33 -4,-34 -4,-40V-46H4V-40C4,-34 10,-33 10,-26V0z";
    const bottle = () => svg("g", { class: "bottle" }, svg("path", { d: BOTTLE }), svg("rect", { x: -10, y: -21, width: 20, height: 10, class: "label" }),
      svg("rect", { x: -5, y: -50, width: 10, height: 5, rx: 1, class: "cap" }), svg("path", { d: "M-6.5,-25V-4", class: "shine" }));
    const back = svg("g"), tread = svg("path", { class: "tread" }), moving = bottle(), front = svg("g"), box = carton();
    const drums = [0, 1].map(() => svg("g", {}, svg("circle", { r: 11, class: "steel" }), svg("path", { d: "M-8,0H8M0,-8V8", class: "spoke" })));
    const lamp = svg("rect", { width: 12, height: 9, rx: 2, class: "eye" }), beam = svg("path", { class: "ray" });
    const drive = svg("text", { class: "name", x: 0, y: 14 }), content = svg("text", { class: "name", y: H - 4, "text-anchor": "middle" });
    const cut = edge(box.rear, box.front);
    pic.append(back, tread, ...drums, beam, moving, ...count === undefined ? [] : [cut.g], front, lamp, drive, content);
    const places = Math.min(24, Math.ceil(max)), bottles = count === undefined ? [] : [...Array(places)].map(bottle);
    box.inside.append(...bottles);
    let W = 0, R = 0, D = 0, left = 0, columns = 1, rows = 1, pitch = 28;
    let pace = 0, phase = 0, before = null, last = null, had = null, flash = -1e9;
    const slides = Array(places).fill(null);               // [start, ms] of a bottle that slides from the belt into the carton
    const place = () => {
      const w = pic.clientWidth;
      if (!w || w === W) return;
      W = w;
      columns = Math.min(places, W < 460 ? 3 : 6) || 1;
      rows = Math.ceil(places / columns) || 1;
      pitch = W < 460 ? 25 : 30;
      const wide = count === undefined ? 0 : columns * pitch + 18;
      left = W - wide - (wide ? W < 460 ? 18 : 40 : 0);
      D = wide ? left - 20 : W - 24;                       // the last drum; the photo-eye stands just before it
      R = D - 8;
      const leg = (x, y) => svg("path", { d: `M${x},${y}V${H - 22}M${x - 7},${H - 22}h14`, class: "leg" });
      back.replaceChildren(svg("path", { d: `M0,${H - 21}H${W}`, class: "grid zero" }), leg(L + 24, BELT + 22), leg(D - 24, BELT + 22),
        svg("rect", { x: L - 11, y: BELT, width: D - L + 22, height: 22, rx: 11, class: "belt" }),
        ...wide ? [leg(left + 12, BELT + 14), leg(W - 12, BELT + 14), ...rollers(left - 4, W, BELT, 6),
          svg("path", { d: `M${D + 6},${BELT + 1.5}H${left}`, class: "plate" })] : []);
      set(tread, { d: `M${L},${BELT + 1.5}H${D}` });
      drums.forEach((d, k) => { d.x = k ? D : L; });
      set(lamp, { x: R - 6, y: BELT - 78 });
      set(beam, { d: `M${R},${BELT - 69}V${BELT - 2}` });
      front.replaceChildren(svg("rect", { x: 0, y: BELT - 66, width: L + 26, height: 66, rx: 3, class: "steel" }),
        svg("path", { d: `M${L + 21},${BELT - 58}v52M10,${BELT - 52}h22M10,${BELT - 45}h22M10,${BELT - 38}h22`, class: "spoke" }));
      if (wide) box.shape(left, BELT, wide, 60 + (rows - 1) * 9, 15, true);
      set(cut.area, { width: W });
      content.setAttribute("x", left + wide / 2);
      kick();
    };
    const seen = new ResizeObserver(place);
    seen.observe(pic);
    observers.push(seen);
    frames.push((at, t) => {
      if (!W) return;
      const on = !!val(e.refs[0]), dt = before === null ? 0 : clamp(t - before, 0, 200) / 1000, now = performance.now();
      before = t;
      const p = position === undefined ? null : at(position), moved = p === null || last === null || !dt ? 0 : p - last;
      last = p;
      // The belt goes as fast as the bottle. Without one, it starts and stops softly.
      const goal = !on ? 0 : moved > 0 ? moved / 100 / dt : 0.45;
      pace += (goal - pace) * Math.min(1, dt * (moved > 0 ? 12 : 2.5));
      phase += pace * dt * (R - L);
      tread.setAttribute("stroke-dashoffset", (-phase % 24).toFixed(1));
      drums.forEach(d => d.setAttribute("transform", `translate(${d.x},${BELT + 11}) rotate(${(phase / 11 * 57.3 % 360).toFixed(1)})`));
      moving.style.display = p === null || p <= 0 ? "none" : "";
      moving.setAttribute("transform", `translate(${(L + clamp(p ?? 0, 0, 100) / 100 * (R - L)).toFixed(1)},${BELT})`);
      if (count !== undefined) {
        const n = Math.max(0, Math.floor((at(count) ?? 0) + 1e-6)), shown = box.change(n, W - left + 20, now);
        // The first one goes to the far end, the back row first: so the way is always free.
        const spot = k => [left + 7 + (columns - k % columns - 0.5) * pitch, BELT - (rows - 1 - Math.floor(k / columns)) * 9];
        if (had !== null && n > had) {
          for (let k = had; k < Math.min(n, places); k++) slides[k] = [now, 2000 * (spot(k)[0] - R) / clamp(pace * (R - L), 180, 600)];
          flash = now;
        }
        had = n;
        bottles.forEach((b, k) => {
          b.style.display = k < shown ? "" : "none";
          const f = slides[k] ? clamp((now - slides[k][0]) / slides[k][1], 0, 1) : 1, [x, y] = spot(k);
          const way = f * (2 - f);                         // from the speed of the belt evenly to rest
          b.setAttribute("transform", `translate(${(R + (x - R) * way).toFixed(1)},${(BELT + (y - BELT) * way).toFixed(1)})`);
          if (k < n && f < 1) kick();
        });
        const full = max > 0 && n >= max;
        setText(content, full ? "Box full" : `${n} of ${max}`);
        pic.classList.toggle("full", full);
      }
      pic.classList.toggle("seen", now - flash < 350);
      pic.classList.toggle("on", on);
      setText(drive, on ? "Belt running" : "Belt stopped");
      const text = `${e.text || "Conveyor"}: ${drive.textContent}${count === undefined ? "" : ", " + content.textContent}`;
      if (pic.getAttribute("aria-label") !== text) pic.setAttribute("aria-label", text);
    });
    return el("figure", { className: "plcd-wide" }, ...(e.text ? [el("figcaption", { textContent: e.text })] : []), pic);
  }

  // -- pick and place: X carries Z, Z carries the gripper. Z = 0 is up, DEPTH is a part standing on the table --
  function pickPlace(e) {
    const { min, max, depth, size, pick, boxx, boxz, gripper, held, feed, count, unit: u = "mm" } = e.options;
    const pic = svg("svg", { class: "plcd-gantry", role: "img" }), [X, Z] = e.refs;
    const part = () => svg("g", { class: "part" }, svg("rect", { class: "side" }), svg("path", { class: "band" }));
    const back = svg("g"), tread = svg("path", { class: "tread" }), coming = part(), carried = part(), front = svg("g"), box = carton(), cuts = [edge(box.rear), edge(box.front)];
    const stored = boxx.map(part);
    box.inside.append(...stored);
    const tube = svg("rect", { class: "steel" }), rod = svg("rect", { class: "rod" }), palm = svg("rect", { class: "palm" });
    const jaws = [svg("path", { class: "jaw" }), svg("path", { class: "jaw" })];
    const carriage = svg("g", { class: "car" }, svg("rect", { rx: 4 }), svg("circle", { class: "wheel" }), svg("circle", { class: "wheel" }));
    const texts = ["start", "middle", "end"].map(a => svg("text", { class: "name", y: 15, "text-anchor": a })), content = svg("text", { class: "name", "text-anchor": "middle" });
    const eye = svg("circle", { r: 4.5, class: "eye" });
    pic.append(back, tread, coming, cuts[0].g, rod, tube, ...jaws, carried, palm, cuts[1].g, front, eye, carriage, ...texts, content);
    const TOP = 28, NAME = 20;
    let W = 0, s = 1, x = v => v, table = 0, beam = 0, way = 0, grip = null, before = null, x0 = 0, stands = [];
    const shape = g => {
      const a = size * s;
      set(g.children[0], { x: -a / 2, y: -a, width: a, height: a, rx: Math.min(3, a / 8) });
      set(g.children[1], { d: `M${-a / 2},${-a * 0.5}h${a}` });
      g.children[1].setAttribute("stroke-width", a * 0.18);
    };
    const move = (g, px, py) => g.setAttribute("transform", `translate(${px.toFixed(1)},${py.toFixed(1)})`);
    /** Everything that depends on the width of the picture and on the places the program has told. */
    const place = () => {
      const w = pic.clientWidth, spots = [val(pick), ...boxx.map(p => val(p[1])), ...boxz.map(p => val(p[1]))];
      if (!w || spots.some(v => typeof v !== "number") || (w === W && spots.join() === stands.join())) return;
      W = w; stands = spots;
      s = Math.min(1.15, (W - 20) / (max - min), 300 / (depth + size));
      const pad = (W - (max - min) * s) / 2, foot = Math.max(26, 44 * s);
      x = v => pad + (v - min) * s;
      beam = TOP + 18 * s;
      table = beam + (depth + size + 58) * s;
      const floor = table + foot, H = floor + NAME + 4, stop = x(spots[0]) + size * s / 2;
      pic.setAttribute("height", H);
      const xs = spots.slice(1, 1 + boxx.length), zs = spots.slice(1 + boxx.length), rows = depth - Math.min(...zs) + size;
      const l = x(Math.min(...xs)) - (size / 2 + 13) * s, r = x(Math.max(...xs)) + (size / 2 + 13) * s;
      x0 = x(min) + 4; way = W - l + 20;
      const leg = (px, y) => svg("path", { d: `M${px},${y}V${floor}M${px - 6},${floor}h12`, class: "leg" }), b = 14 * s + 4;
      const post = px => svg("rect", { x: px - 5, y: beam, width: 10, height: floor - beam, class: "steel" });
      back.replaceChildren(svg("path", { d: `M0,${floor + 1}H${W}`, class: "grid zero" }), post(x(min)), post(x(max)),
        svg("rect", { x: x(min) - 10, y: beam - 7 * s, width: (max - min) * s + 20, height: 14 * s, rx: 2, class: "steel" }),
        svg("path", { d: `M${x(min)},${beam}H${x(max)}`, class: "spoke" }),
        leg(x0 + 16, table + b), leg(stop - 12, table + b), leg(l + 8, table + 12), leg(r - 8, table + 12),
        svg("rect", { x: x0, y: table, width: stop - x0, height: b, rx: b / 2, class: "belt" }),
        svg("path", { d: `M${stop + 2},${table + b}V${table - size * s * 0.35}`, class: "stop" }), ...rollers(l - 8, Math.min(W, r + 24), table, 5));
      set(tread, { d: `M${x0 + b / 2},${table + 1.5}H${stop - b / 2}` });
      const cover = Math.min(46 * s + 6, x(spots[0]) - size * s / 2 - 8 - x0 + 10);
      front.replaceChildren(svg("rect", { x: x0 - 10, y: table - (size + 14) * s, width: cover, height: (size + 14) * s, rx: 3, class: "steel" }),
        svg("path", { d: `M${x0 - 14 + cover},${table - (size + 8) * s}V${table - 4}`, class: "spoke" }));
      set(eye, { cx: stop + 2, cy: table - size * s * 0.35 - 5 });
      box.shape(l, table, r - l, (rows + 6) * s, size * s * 0.42, false);
      cuts.forEach(c => set(c.area, { width: W }));
      set(content, { x: (l + r) / 2, y: H - 3 });
      set(texts[0], { x: 0 }); set(texts[1], { x: W / 2 }); set(texts[2], { x: W });
      [coming, carried, ...stored].forEach(shape);
      const cw = 46 * s;
      set(carriage.children[0], { x: -cw / 2, y: beam - 15 * s, width: cw, height: 30 * s });
      [1, 2].forEach(k => set(carriage.children[k], { cx: (k === 1 ? -1 : 1) * cw * 0.3, cy: beam, r: 4 * s }));
      kick();
    };
    const seen = new ResizeObserver(() => { if (values) place(); });
    seen.observe(pic);
    observers.push(seen);
    updates.push(place);
    frames.push((at, t) => {
      if (!W) return;
      const dt = before === null ? 0 : clamp(t - before, 0, 200) / 1000, closed = !!at(gripper), a = size * s;
      before = t;
      grip = grip === null ? +closed : clamp(grip + (closed ? dt : -dt) / 0.15, 0, 1);
      const px = x(at(X[0]) ?? min), z = at(Z[0]) ?? 0, bottom = table - (depth - z) * s, top = bottom - a, holding = !!at(held);
      carriage.setAttribute("transform", `translate(${px.toFixed(1)},0)`);
      carriage.classList.toggle("bad", val(X[1]) === ERRORSTOP || val(Z[1]) === ERRORSTOP);
      const palmY = top - 18 * s, from = beam + 15 * s, half = Math.max(2, (palmY - from) * 0.5);
      set(tube, { x: px - 9 * s, y: from - 1, width: 18 * s, height: Math.max(half, 6 * s) });
      set(rod, { x: px - 5 * s, y: from, width: 10 * s, height: Math.max(0, palmY - from) });
      const jaw = a / 2 + (1 - grip) * 6 * s, thick = 5 * s;
      set(palm, { x: px - a / 2 - 11 * s, y: palmY, width: a + 22 * s, height: 11 * s, rx: 2 });
      jaws.forEach((j, k) => {
        const d = k ? 1 : -1;
        j.setAttribute("d", `M${px + d * jaw},${bottom - a * 0.4}h${d * thick}V${palmY + 6 * s}h${-d * thick}z`);
      });
      const f = feed === undefined ? null : at(feed);
      coming.style.display = f === null || f <= 0 ? "none" : "";
      move(coming, x0 + (x(val(pick)) - x0) * clamp(f ?? 0, 0, 100) / 100, table);
      tread.setAttribute("stroke-dashoffset", (-(x(val(pick)) - x0) * (f ?? 0) / 100 % 24).toFixed(1));
      eye.classList.toggle("sees", f >= 100);
      carried.style.display = holding ? "" : "none";
      move(carried, px, bottom);
      const n = Math.max(0, Math.floor((at(count) ?? 0) + 1e-6)), full = n >= stored.length, shown = box.change(n, way, performance.now());
      stored.forEach((g, k) => {
        g.style.display = k < shown ? "" : "none";
        move(g, x(val(boxx[k][1])), table - (depth - val(boxz[k][1])) * s);
      });
      setText(content, full ? "Box full" : `${n} of ${stored.length}`);
      setText(texts[0], `X ${fixed(at(X[0]) ?? 0, 0)} ${u}`);
      setText(texts[1], `Z ${fixed(z, 0)} ${u}`);
      setText(texts[2], holding ? "Holds a part" : closed ? "Gripper closed" : "Gripper open");
      const text = `${e.text || "Pick and place"}: ${texts[2].textContent}, ${content.textContent}`;
      if (pic.getAttribute("aria-label") !== text) pic.setAttribute("aria-label", text);
    });
    return el("figure", { className: "plcd-wide" }, ...(e.text ? [el("figcaption", { textContent: e.text })] : []), pic);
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
    if (kinds.some(k => ["AXES", "TREND", "CONVEYOR", "PICKPLACE"].includes(k))) card.classList.add("full");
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
      if (typeof p !== "number" || typeof q !== "number") return q;
      return jumps.has(r) && q < p ? f < 1 ? p : q : p + (q - p) * f;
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
  // Only the window itself: the blur of a button that was used before arrives here as well.
  const left = ev => { if (ev.target === window) releaseAll(); };
  const hidden = () => { if (document.hidden) releaseAll(); };
  const listen = [[window, "pointerup", releaseAll], [window, "pointercancel", releaseAll], [window, "blur", left],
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
