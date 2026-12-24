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
  const keys = new AbortController();
  // JupyterLab must not act on plain keys pressed in here: "d d" would delete the cell. Ctrl+S and Alt+T still work.
  addEventListener("keydown", ev => {
    if (root.contains(ev.target)) ev.target.toggleAttribute("data-lm-suppress-shortcuts", !(ev.ctrlKey || ev.metaKey || ev.altKey));
  }, { capture: true, signal: keys.signal });
  const data = model.get("layout_data"), view = Math.random().toString(36).slice(2), uid = "plcd" + nextId++;
  const updates = [], frames = [];                      // functions run for new values / for every picture
  let values = null, info = null, samples = [], played = 0, last = 0, raf = 0, writes = 0;
  const pending = new Map();                            // element -> number of the write still on its way
  const releases = new Set();                           // buttons pressed at the moment
  const observers = [], listeners = new Map();          // element -> function for its own messages
  const jumps = new Set(data.elements.flatMap(e => ["position", "feed", "count"].flatMap(o => e.options[o] ?? [])));      // back to the start: no way in between
  let keep = 1000;                                      // ms of history that the elements need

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
    RECIPES: recipes, AXES: axes, STATES: states, TREND: trend, MOTOR: motor, CONVEYOR: conveyor, PICKPLACE: pickPlace, MIXER: mixer, ENERGY: energy, COOLING: cooling
  };

  // -- choose a recipe, see what would change, load it; with EDIT also make and change recipes --
  function recipes(e, i) {
    const button = (text, title, onclick, color = "") => el("button", { type: "button", className: "plcd-button " + color, textContent: text, title, onclick });
    const pick = el("select", { title: "Choose a recipe. Nothing changes before you press Load" });
    pick.setAttribute("aria-label", e.text);
    const state = el("div", { className: "plcd-recipe-state", role: "status" }), problem = el("div", { className: "plcd-recipe-problem", role: "alert" });
    const rows = el("tbody"), middle = el("th"), canEdit = e.options.edit !== undefined;
    let list = e.recipes, states = null, first = true, note = "", drawn = "", edit = null;      // edit: { base, new, inputs } while it is changed
    const load = button("Load", "Writes all values of this recipe into the PLC, in one cycle", () => { first = false; note = ""; act(i, pick.value); }, "blue");
    const name = el("input", { type: "text", autocomplete: "off", spellcheck: false, placeholder: "Name, such as Shampoo_Mint" });
    name.setAttribute("aria-label", "Name of the new recipe");
    const save = () => {
      const values = {};
      for (const [path, input] of edit.inputs) values[path] = input.value.trim().replace(/^(-?\d+),(\d+)$/, "$1.$2");
      setText(problem, "");
      model.send({ type: "edit", element: i, base: edit.base, new: edit.new, name: edit.new ? name.value : edit.base, values, view });
    };
    const begin = isNew => { edit = { base: pick.value, new: isNew, inputs: new Map() }; name.value = note = ""; setText(problem, ""); show(); (isNew ? name : [...edit.inputs.values()][0]).focus(); };
    const end = () => { edit = null; setText(problem, ""); show(); };
    const make = button("New…", "A new recipe. It begins with the values of the chosen one", () => begin(true));
    const change = button("Change", "Changes the values of this recipe. The old ones stay as an older version", () => begin(false));
    const keep = button("Save", "Saves the recipe. The PLC keeps its values until you press Load", save, "green"), cancel = button("Cancel", "Back without saving", end);
    const chooser = el("div", { className: "plcd-row" }, el("span", { className: "l", textContent: e.text }), pick, load, ...canEdit ? [make, change] : []);
    const naming = el("div", { className: "plcd-row" }, el("span", { className: "l" }), name, keep, cancel);
    const area = el("div", { className: "plcd-recipe" }, chooser, naming, problem, state,
      el("table", {}, el("thead", {}, el("tr", {}, el("th", { textContent: "Value" }), middle, el("th", { textContent: "PLC now" }))), rows));
    area.onkeydown = ev => {
      if (!edit || ev.target.tagName !== "INPUT") return;
      if (ev.key === "Enter") { ev.preventDefault(); save(); }
      if (ev.key === "Escape") { ev.preventDefault(); end(); change.focus(); }
    };
    const chosen = () => list.find(r => r.name === (edit?.base ?? pick.value)) ?? list[0];

    function show() {
      if (!list.length) { rows.replaceChildren(); pick.replaceChildren(); return setText(state, "There is no recipe"); }
      const names = list.map(r => r.name).join("\n"), before = pick.value;
      if (pick.dataset.names !== names) {
        pick.dataset.names = names;
        pick.replaceChildren(...list.map(r => el("option", { value: r.name, textContent: r.name })));
        if (list.some(r => r.name === before)) pick.value = before;
      }
      const r = chosen(), now = states?.[list.indexOf(r)];
      chooser.hidden = !!edit;
      naming.hidden = !edit;
      name.hidden = !edit?.new;
      setText(naming.firstChild, edit?.new ? "New recipe" : `Change ${r.name}`);
      setText(middle, edit ? "New value" : "Recipe");
      const key = JSON.stringify([edit && [edit.base, edit.new], edit ? 0 : r]);          // while you type, the lines stay as they are
      if (drawn !== key) {
        drawn = key;
        rows.replaceChildren(...r.items.map(([path, value, text]) => {
          const cell = el("td");
          if (edit) {
            const input = el("input", { type: "text", value, autocomplete: "off", spellcheck: false });
            input.setAttribute("aria-label", path);
            edit.inputs.set(path, input);
            cell.append(input);
          } else cell.textContent = value;
          return el("tr", {}, el("td", {}, path, ...text ? [el("small", { textContent: text })] : []), cell, el("td"));
        }));
      }
      [...rows.children].forEach((tr, n) => {
        const x = now?.[n], differs = !!x && !x[1] && !edit;
        tr.className = differs ? "other" : "";
        setText(tr.lastChild, !x ? "" : x[2] ? "?" : (differs ? "≠ " : "") + x[0]);
      });
      const other = now ? now.filter(x => !x[1]).length : 0, active = states?.findIndex(s => s.every(x => x[1])) ?? -1;
      const head = active >= 0 ? `Active: ${list[active].name}` : "No recipe is active";
      setText(state, edit ? "Enter saves, Esc cancels. The PLC keeps its values" : note ? note : !now ? ""
        : other ? `${head}. ${r.name} would change ${other} of ${r.items.length} values` : `Active: ${r.name} (${r.origin})`);
      state.classList.toggle("on", !!now && !other && !edit && !note);
    }
    pick.onchange = () => { first = false; note = ""; show(); };
    enabled(e, load);
    for (const b of [make, change, keep]) enabled({ options: { enable: e.options.edit } }, b);
    listeners.set(i, msg => {
      if (msg.type === "edited") {
        if (msg.view !== view || !edit) return;
        if (!msg.ok) return setText(problem, msg.text);
        edit = null;
        note = msg.text;
        first = false;
        show();
        pick.value = msg.name;
        show();
        return pick.focus();
      }
      ({ recipes: list, states } = msg);
      if (edit && !list.some(r => r.name === edit.base)) end();
      show();
      if (first) { const k = states.findIndex(s => s.every(x => x[1])); if (k >= 0) { pick.value = list[k].name; show(); } first = false; }
    });
    show();
    return area;
  }

  // -- a mixing vessel with its storage tanks, valves, agitator, jacket and drain --
  function mixer(e) {
    const { level, max, unit: u = "", labels, agitator, temperature, heater, cooler, drain } = e.options, H = 408, n = e.refs.length;
    const TOP = 24, TANK = 62, HEADER = 128, VESSEL = 172, WALL = 296, BOTTOM = 330;      // heights
    const pic = svg("svg", { height: H, class: "plcd-mixer", role: "img" }), clip = `${uid}m${e.refs[0]}`;
    const VALVE = "M-9,-7L9,7V-7L-9,7z", UP = "M-7,-9L7,9H-7L7,-9z";
    const tanks = e.refs.map((_, k) => ({ shell: svg("path", { class: "steel" }), store: svg("path", { class: `fluid i${k % 4}` }), pipe: svg("path", { class: "pipe" }),
      flow: svg("path", { class: `flow i${k % 4}` }), valve: svg("path", { d: UP, class: "valve" }), name: svg("text", { class: "dim", "text-anchor": "middle", y: 14 }, labels[k]) }));
    const outPipe = svg("path", { class: "pipe" }), outFlow = svg("path", { class: "flow product" }), outValve = svg("path", { d: VALVE, class: "valve" });
    const outText = svg("text", { class: "dim" }, "Outlet"), arrow = svg("path", { class: "tip" });
    const legs = svg("path", { class: "leg" }), jacket = svg("path", { class: "jacket" }), shell = svg("path", { class: "tank" }), inside = svg("path");
    const liquid = svg("path", { class: "fluid product" });
    const shaft = svg("path", { class: "shaft" }), wings = [0, 1].map(() => svg("path", { class: "wing" })), motor = svg("g", {},
      svg("rect", { x: -17, y: 138, width: 34, height: 22, rx: 3, class: "steel" }), svg("path", { d: "M-9,142v14M-3,142v14M3,142v14M9,142v14", class: "spoke" }), svg("rect", { x: -9, y: 160, width: 18, height: 9, class: "steel" }));
    const outline = svg("path", { class: "outline" });
    const facts = [["Level", level, u], ["Temperature", temperature, "°C"], ["Agitator", agitator, "rpm"]].filter(f => f[1] !== undefined)
      .map(([title, ref, unit], k) => ({ title: svg("text", { class: "dim", y: VESSEL + 18 + k * 46 }, title), value: svg("text", { class: "pos", y: VESSEL + 38 + k * 46 }), ref, unit }));
    const jacketText = svg("text", { class: "name", y: VESSEL + 18 + facts.length * 46 });
    pic.append(svg("clipPath", { id: clip }, inside), legs, ...tanks.flatMap(t => [t.shell, t.store, t.pipe, t.flow]), outPipe, outFlow, jacket, shell,
      svg("g", { "clip-path": `url(#${clip})` }, liquid), shaft, ...wings, outline, motor, ...tanks.flatMap(t => [t.valve, t.name]), outValve, outText, arrow,
      ...facts.flatMap(f => [f.title, f.value]), jacketText);
    let W = 0, cx = 0, half = 0, turn = 0, before = null;
    const place = () => {
      const w = pic.clientWidth;
      if (!w || w === W) return;
      W = w;
      const wide = Math.min(W, 620), pitch = wide / n, tw = Math.min(76, pitch - 10), left = (W - wide) / 2;
      half = W < 420 ? 82 : 100;
      cx = left + (W < 420 ? half + 12 : wide * 0.42);
      const inlet = cx - half * 0.55;
      tanks.forEach((t, k) => {
        const x = left + pitch * (k + 0.5), a = x - tw / 2, b = x + tw / 2, foot = TOP + TANK;
        t.shell.setAttribute("d", `M${a},${TOP + 5}q0,-5 5,-5H${b - 5}q5,0 5,5V${foot - 14}L${x + 5},${foot}H${x - 5}L${a},${foot - 14}z`);
        t.store.setAttribute("d", `M${a + 3},${TOP + 20}H${b - 3}V${foot - 15}L${x + 4},${foot - 2}H${x - 4}L${a + 3},${foot - 15}z`);
        const way = `M${x},${foot}V${HEADER}H${inlet}V${VESSEL}`;
        set(t.pipe, { d: way });
        set(t.flow, { d: way });
        t.x = x;
        t.valve.setAttribute("transform", `translate(${x},${foot + 17})`);
        t.name.setAttribute("x", x);
      });
      const round = (r, low) => `M${cx - r},${VESSEL + 14}Q${cx - r},${VESSEL} ${cx - r + 14},${VESSEL}H${cx + r - 14}Q${cx + r},${VESSEL} ${cx + r},${VESSEL + 14}V${WALL}Q${cx + r * 0.8},${low} ${cx},${low}Q${cx - r * 0.8},${low} ${cx - r},${WALL}z`;
      for (const p of [shell, inside, outline]) p.setAttribute("d", round(half, BOTTOM));
      jacket.setAttribute("d", `M${cx - half - 8},${VESSEL + 44}V${WALL + 2}Q${cx - half * 0.8},${BOTTOM + 9} ${cx},${BOTTOM + 9}Q${cx + half * 0.8},${BOTTOM + 9} ${cx + half + 8},${WALL + 2}V${VESSEL + 44}z`);
      legs.setAttribute("d", `M${cx - half + 6},${WALL + 4}V${H - 8}M${cx + half - 6},${WALL + 4}V${H - 8}M${cx - half - 4},${H - 8}h20M${cx + half - 16},${H - 8}h20`);
      const out = Math.min(W - 14, cx + half + 118), way = `M${cx},${BOTTOM}V${H - 34}H${out - 8}`;
      set(outPipe, { d: way });
      set(outFlow, { d: way });
      outValve.setAttribute("transform", `translate(${cx + 34},${H - 34})`);
      set(outText, { x: cx + half + 16, y: H - 48 });
      arrow.setAttribute("d", `M${out - 10},${H - 42}L${out + 4},${H - 34}L${out - 10},${H - 26}z`);
      shaft.setAttribute("d", `M${cx},${VESSEL - 3}V${BOTTOM - 22}`);
      motor.setAttribute("transform", `translate(${cx},0)`);
      for (const t of [...facts.flatMap(f => [f.title, f.value]), jacketText]) t.setAttribute("x", cx + half + 20);
      kick();
    };
    const seen = new ResizeObserver(place);
    seen.observe(pic);
    observers.push(seen);
    const is = ref => ref !== undefined && !!val(ref);
    frames.push((at, t) => {
      if (!W) return;
      const dt = before === null ? 0 : clamp(t - before, 0, 200) / 1000;
      before = t;
      const amount = at(level) ?? 0, part = clamp(amount / max, 0, 1), y = BOTTOM - part * (BOTTOM - VESSEL - 12), rpm = agitator === undefined ? 0 : at(agitator) ?? 0;
      const drip = (-t / 18 % 20).toFixed(1);
      tanks.forEach((x, k) => {
        const open = is(e.refs[k]);
        x.valve.classList.toggle("open", open);
        x.flow.style.display = open ? "" : "none";
        x.flow.setAttribute("stroke-dashoffset", drip);
      });
      const empties = is(drain) && amount > 0;
      outValve.classList.toggle("open", is(drain));
      outValve.style.display = outPipe.style.display = outText.style.display = arrow.style.display = drain === undefined ? "none" : "";
      outFlow.style.display = empties ? "" : "none";
      outFlow.setAttribute("stroke-dashoffset", drip);
      turn = (turn + clamp(rpm, -180, 180) * dt * 6) % 360;
      // Waves on the surface, as high as the agitator is fast
      const wave = Math.min(5, Math.abs(rpm) / 22), steps = 12;
      let d = `M${cx - half},${y.toFixed(1)}`;
      for (let k = 1; k <= steps; k++) d += `L${(cx - half + 2 * half * k / steps).toFixed(1)},${(y - 1 + wave * Math.sin(k * 1.4 + t / 140)).toFixed(1)}`;
      liquid.setAttribute("d", `${d}V${BOTTOM}H${cx - half}z`);
      liquid.style.display = part > 0.004 ? "" : "none";
      shaft.style.display = motor.style.display = agitator === undefined ? "none" : "";
      wings.forEach((g, k) => {
        const reach = Math.cos((turn + k * 90) * Math.PI / 180) * half * 0.62, h = BOTTOM - 28 - k * 46;
        g.style.display = shaft.style.display;
        g.setAttribute("d", `M${cx - reach},${h - 6}L${cx + reach},${h + 6}V${h - 6}L${cx - reach},${h + 6}z`);
      });
      const hot = is(heater), cold = is(cooler);
      jacket.style.display = heater === undefined && cooler === undefined ? "none" : "";
      jacket.setAttribute("class", "jacket" + (hot ? " hot" : cold ? " cold" : ""));
      setText(jacketText, hot ? "Heating" : cold ? "Cooling" : "");
      facts.forEach(f => setText(f.value, `${fixed(at(f.ref) ?? 0, f.unit === "rpm" ? 0 : 1)} ${f.unit}`));
      const open = labels.filter((_, k) => is(e.refs[k])), text = `${e.text || "Mixing vessel"}: ${fixed(amount, 0)} ${u}` + (open.length ? `, ${open.join(", ")} flows in` : "") + (hot ? ", heating" : cold ? ", cooling" : "") + (empties ? ", emptying" : "");
      if (dt === 0 || t % 1000 < 60) pic.setAttribute("aria-label", text);
    });
    return el("figure", {}, ...(e.text ? [el("figcaption", { textContent: e.text })] : []), pic);
  }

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

  // -- solar panels or a generator, grid, battery, and what needs the power: the dashes run the way the power goes --
  function energy(e) {
    const { level, max = 10, unit: u = "kW", labels = ["Solar", "Grid", "Battery", "House"], failed } = e.options, X = 210, Y = 150;
    const pic = svg("svg", { viewBox: "0 0 420 300", class: "plcd-energy", role: "img" });
    const icons = {
      Solar: ["M-26,16L-17,-14H17L26,16z", "M-21.5,1H21.5M-9,-14L-12,16M9,-14L12,16", "M0,16V24M-12,24H12"],
      Grid: ["M-14,26L-3,-26H3L14,26", "M-22,-12H22M-17,-1H17M-6,-12L9,3M6,-12L-9,3M-9,3L12,20M9,3L-12,20", "M-22,-12V-7M22,-12V-7"],
      Generator: ["M-30,-16H12V18H-30z", "M12,-9H28V18H12M-22,-16V-24H-14V-16", "M-24,24V18M22,24V18M-9,-10L-15,2H-6L-10,12"],
      Computers: ["M-28,-24H-12V24H-28zM-8,-24H8V24H-8zM12,-24H28V24H12z", "M-24,-15H-16M-24,-7H-16M-24,1H-16M-4,-15H4M-4,-7H4M-4,1H4M16,-15H24M16,-7H24M16,1H24"],
      House: ["M-24,24V-4L0,-24L24,-4V24z", "M-6,24V8H6V24", "M-30,1L0,-24L30,1"]
    };
    // name, place of the picture, way to the middle, place of the text and how it is aligned
    const parts = [["Solar", 210, 38, `M210,72V${Y}`, 256, 34, "start"], ["Grid", 46, 150, `M82,150H${X}`, 46, 204, "middle"],
      ["Battery", 374, 150, `M338,150H${X}`, 374, 204, "middle"], ["House", 210, 256, `M210,222V${Y}`, 256, 252, "start"]].map(([usual, x, y, d, tx, ty, anchor], k) => {
      const name = labels[k], picture = icons[k !== 2 && name in icons ? name : usual];
      const flow = svg("path", { d, class: `energy-flow s${k}` }), value = svg("text", { x: tx, y: ty + 20, class: "pos", "text-anchor": anchor }), state = svg("text", { x: tx, y: ty + 37, class: "dim", "text-anchor": anchor });
      const box = svg("g", { transform: `translate(${x},${y})`, class: "energy-icon" });
      if (picture) box.append(...picture.map(d => svg("path", { d })));
      pic.append(svg("path", { d, class: "energy-line" }), flow, box, svg("text", { x: tx, y: ty, class: "dim", "text-anchor": anchor }, name), value, state);
      return { name, flow, value, state, box, run: 0 };
    });
    const fill = svg("rect", { x: -17, width: 34, rx: 1.5, class: "energy-charge" }), charge = svg("text", { x: 374, y: 108, class: "name", "text-anchor": "middle" });
    parts[2].box.append(svg("rect", { x: -7, y: -33, width: 14, height: 6, rx: 1, class: "cap" }), svg("rect", { x: -21, y: -27, width: 42, height: 58, rx: 4 }), fill);
    const cross = svg("path", { d: "M100,138l24,24M124,138l-24,24", class: "energy-cut" });
    pic.append(svg("circle", { cx: X, cy: Y, r: 9, class: "energy-hub" }), charge, cross);
    let before = null, told = 0;
    frames.push((at, t) => {
      const dt = before === null ? 0 : clamp(t - before, 0, 200) / 1000;
      before = t;
      const cut = failed !== undefined && !!val(failed);
      cross.style.display = cut ? "" : "none";
      const powers = parts.map((p, k) => at(e.refs[k]) ?? 0), small = max / 200;
      parts.forEach((p, k) => {
        const v = powers[k], on = Math.abs(v) > small, inward = k < 2 ? v > 0 : v < 0;       // battery and house: positive is outward
        p.run = (p.run + (inward ? -1 : 1) * dt * (12 + 70 * Math.min(1, Math.abs(v) / max))) % 28;
        p.flow.style.display = on ? "" : "none";
        p.flow.setAttribute("stroke-dashoffset", p.run.toFixed(1));
        setText(p.value, `${fixed(Math.abs(v), 1)} ${u}`);
        setText(p.state, k === 1 && cut ? "failed" : k === 1 ? on ? v > 0 ? "buying" : "selling" : "" : k === 2 ? on ? v > 0 ? "charging" : "discharging" : "idle" : "");
      });
      const part = clamp((at(level) ?? 0) / 100, 0, 1), h = 50 * part;
      set(fill, { y: (27 - h).toFixed(1), height: h.toFixed(1) });
      fill.classList.toggle("low", part < 0.15);
      setText(charge, `${fixed(part * 100, 0)} %`);
      if (t - told > 1000) { told = t; pic.setAttribute("aria-label", `${e.text || "Energy"}: ` + parts.map(p => `${p.name} ${p.value.textContent} ${p.state.textContent}`.trim()).join(", ") + `, battery at ${charge.textContent}`); }
    });
    return e.text ? el("figure", {}, el("figcaption", { textContent: e.text }), pic) : pic;
  }

  // -- a hall of computers with its water circuit: two pumps, and fans outside. The colours show how hot it is --
  function cooling(e) {
    const { chip, cold, warm, flow, max, hot = 80, fan, load, fault1, fault2 } = e.options;
    const pic = svg("svg", { viewBox: "0 0 420 346", class: "plcd-cooling", role: "img" });
    const text = (x, y, cls = "dim", anchor = "start", content = "") => svg("text", { x, y, class: cls, "text-anchor": anchor }, content);
    const WARM = "M37,112V84H300M83,112V84M129,112V84", COLD = "M330,146V298M330,218H180M330,298H180M180,218V298M180,284H37V262M83,284V262M129,284V262";
    // The way of the water: the dashes run along these lines
    const ways = [["warm", "M37,112V84H300"], ["warm", "M83,112V84"], ["warm", "M129,112V84"], ["cold", "M37,284V262"], ["cold", "M83,284V262"], ["cold", "M129,284V262"], ["cold", "M180,284H37"]]
      .map(([cls, d]) => svg("path", { d, class: "water " + cls }));
    const branches = [["M330,146V218H180V284", 218], ["M330,146V298H180V284", 298]].map(([d]) => svg("path", { d, class: "water cold" }));
    const racks = [16, 62, 108].map((x, r) => {
      const heat = svg("rect", { x: x + 3, y: 115, width: 36, height: 144, rx: 2, class: "heat" });
      const units = Array.from({ length: 11 }, (_, k) => svg("rect", { x: x + 6, y: 120 + k * 12.4, width: 30, height: 9, rx: 1, class: "unit" }));
      const lights = units.map((_, k) => svg("circle", { cx: x + 31, cy: 124.5 + k * 12.4, r: 2.1, class: "light" }));
      return { g: svg("g", {}, svg("rect", { x, y: 112, width: 42, height: 150, rx: 3, class: "rack" }), heat, ...units, ...lights), heat, lights, r };
    });
    const wheels = [323, 377].map(x => {
      const blades = svg("g", { class: "blade" }, ...[0, 90, 180, 270].map(a => svg("path", { d: "M0,0C3,-7 9,-14 3,-19C-3,-20 -7,-12 0,0", transform: `rotate(${a})` })));
      return { g: svg("g", { transform: `translate(${x},109)` }, svg("circle", { r: 23, class: "hole" }), blades, svg("circle", { r: 3.5, class: "nave" })), blades };
    });
    const pumps = [218, 298].map((y, k) => {
      const wing = svg("path", { d: "M0,-12L10.4,6H-10.4z", class: "impeller" }), body = svg("circle", { r: 18, class: "pump" }), broken = svg("path", { d: "M-9,-9L9,9M9,-9L-9,9", class: "broken" });
      return { g: svg("g", { transform: `translate(255,${y})` }, body, wing, broken), body, wing, broken, state: text(255, y + 34, "name", "middle"), name: text(255, y - 25, "dim", "middle", `Pump ${k + 1}`), turn: 0, fault: [fault1, fault2][k] };
    });
    const chips = text(16, 52, "pos"), warmText = text(172, 72, "name"), flowText = text(172, 132, "pos"), coldText = text(342, 192, "name"), fans = text(350, 66, "name", "middle");
    pic.append(svg("path", { d: WARM, class: "water-pipe" }), svg("path", { d: COLD, class: "water-pipe" }), ...ways, ...branches, ...racks.map(r => r.g),
      svg("rect", { x: 296, y: 78, width: 108, height: 68, rx: 4, class: "steel" }), ...wheels.map(w => w.g), ...pumps.flatMap(p => [p.g, p.name, p.state]),
      text(16, 30, "dim", "start", "Chips"), chips, text(172, 54, "dim", "start", "Warm water"), warmText, text(172, 112, "dim", "start", "Flow"), flowText,
      text(342, 174, "dim", "start", "Cold water"), coldText, text(350, 48, "dim", "middle", "Fans outside"), fans);
    let before = null, told = 0, run = 0, spin = 0;
    frames.push((at, t) => {
      const dt = before === null ? 0 : clamp(t - before, 0, 200) / 1000;
      before = t;
      const T = at(chip) ?? 0, water = at(flow) ?? 0, part = clamp(water / max, 0, 1), air = fan === undefined ? 0 : at(fan) ?? 0, busy = load === undefined ? 100 : at(load) ?? 0;
      run = (run - dt * 90 * part) % 24;
      for (const w of [...ways, ...branches]) { w.setAttribute("stroke-dashoffset", run.toFixed(1)); w.style.display = part > 0.01 ? "" : "none"; }
      // Grey when cold, then orange, and red from HOT on
      const heat = clamp((T - 40) / (hot - 40), 0, 1), state = T >= hot ? "alarm" : "";
      racks.forEach(({ heat: h, lights, r }) => {
        h.setAttribute("opacity", (0.05 + heat * 0.95).toFixed(2));
        h.classList.toggle("alarm", T >= hot);
        // Each light has its own rhythm; the more computing, the more of them are on
        lights.forEach((l, k) => l.classList.toggle("on", busy > 0 && (Math.sin((r * 11 + k) * 12.9 + Math.floor(t / (130 + (k * 37 + r * 53) % 110))) * 0.5 + 0.5) * 100 < busy));
      });
      chips.setAttribute("class", "pos " + state);
      setText(chips, `${fixed(T, 0)} °C${T >= hot ? " hot" : ""}`);
      setText(warmText, `${fixed(at(warm) ?? 0, 1)} °C`);
      setText(coldText, `${fixed(at(cold) ?? 0, 1)} °C`);
      setText(flowText, `${fixed(water, 0)} l/min`);
      setText(fans, fan === undefined ? "" : `${fixed(air, 0)} %`);
      spin = (spin + dt * air * 5) % 360;
      wheels.forEach((w, k) => w.blades.setAttribute("transform", `rotate(${(k ? -spin : spin).toFixed(1)})`));
      pumps.forEach((p, k) => {
        const speed = at(e.refs[k]) ?? 0, bad = p.fault !== undefined && !!val(p.fault), on = speed > 1;
        p.turn = (p.turn - dt * speed * 6) % 360;
        p.wing.setAttribute("transform", `rotate(${(p.turn - 90).toFixed(1)})`);
        p.body.setAttribute("class", "pump" + (bad ? " bad" : on ? " on" : ""));
        p.wing.style.display = bad ? "none" : "";
        p.broken.style.display = bad ? "" : "none";
        if (!on) branches[k].style.display = "none";
        setText(p.state, bad ? "failed" : on ? `${fixed(speed, 0)} %` : "waits");
        p.state.setAttribute("class", "name" + (bad ? " alarm" : ""));
      });
      if (t - told > 1000) { told = t; pic.setAttribute("aria-label", `${e.text || "Cooling"}: chips ${chips.textContent}, flow ${flowText.textContent}, ` + pumps.map((p, k) => `pump ${k + 1} ${p.state.textContent}`).join(", ")); }
    });
    return e.text ? el("figure", {}, el("figcaption", { textContent: e.text }), pic) : pic;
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
    else if (g.elements.some(i => data.elements[i].kind === "COOLING" || data.elements[i].options.labels)) card.classList.add("large");
    else if (kinds.some(k => ["STATES", "MIXER"].includes(k)) || g.elements.some(i => data.elements[i].options.edit !== undefined)) card.classList.add("half");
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
    } else if (msg.type === "recipes" || msg.type === "edited") {
      listeners.get(msg.element)?.(msg);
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
    keys.abort();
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
