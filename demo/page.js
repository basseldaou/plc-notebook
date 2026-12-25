"use strict";
const data = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const books = new Map();                 // name -> {data, node, tab, cells}
const models = new Map();                // widget id -> Model
const PANEL = { Run: "Starts the PLC. It repeats the program in every cycle.", Stop: "Stops the PLC. All values stay as they are.",
  Step: "Runs exactly one cycle, to follow the program slowly.", Reset: "Sets all variables back to their first values.",
  Write: "Writes the value into the variable at the left." };
const modules = {};                      // widget file -> its module
const slug = title => title.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");      // as in wiki.py
let open = null, active = null, busy = Promise.resolve(), nextCell = 0;

/** The virtual PLC. It runs in a worker, beside the page. */
const plc = {
  ready: false, calls: new Map(), count: 0,
  worker: new Worker(URL.createObjectURL(new Blob([data.worker], { type: "text/javascript" }))),
  load(library, file) {
    if (!library && location.protocol === "file:") { status("Open plc-notebook-demo.html instead: that page contains everything it needs.", true); return; }
    this.worker.postMessage({ op: "start", library, url: new URL(file, location.href).href });
  },
  run(notebook, cell, code) {
    return new Promise((ok, fail) => {
      const id = ++this.count;
      this.calls.set(id, { ok, fail });
      this.worker.postMessage({ op: "run", id, notebook, cell, code });
    });
  },
  send(widget, content) { this.worker.postMessage({ op: "receive", widget, content: JSON.stringify(content) }); },
  restart(notebook) { this.worker.postMessage({ op: "restart", notebook }); }
};
plc.worker.onmessage = ({ data: m }) => {
  if (typeof m === "string") onPython(m);
  else if (m.stage) status(m.stage);
  else if (m.ready) { plc.ready = true; ready(); }
  else if (m.id) {
    const call = plc.calls.get(m.id);
    plc.calls.delete(m.id);
    if ("failed" in m) call.fail(new Error(m.failed)); else call.ok(JSON.parse(m.result));
  } else if (m.op === "start") {
    console.error(m.failed);
    status(`The virtual PLC could not be loaded: ${m.failed}. The page needs an internet connection; reload it to try again.`, true);
  } else console.error(m.failed);
};

function status(text, bad = false) { $("status").textContent = text; $("status").classList.toggle("bad", bad); }

// -- text and code --------------------------------------------------------------------------
const esc = s => s.replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const inline = s => esc(s).split(/(`[^`]*`)/).map(p => p.startsWith("`") ? `<code>${p.slice(1, -1)}</code>`
  : p.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\*(.+?)\*/g, "<i>$1</i>")
    .replace(/\[([^\]]+)\]\((https:[^)\s]+)\)/g, '<a href="$2">$1</a>')).join("");

/** The small part of Markdown that the example notebooks use. */
function markdown(source) {
  return source.split(/\n\s*\n/).map(block => {
    const lines = block.trim().split("\n"), h = /^(#{1,3}) (.*)/.exec(lines[0]);
    if (h) return `<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>` + (lines[1] ? markdown(lines.slice(1).join("\n")) : "");
    if (lines[0].startsWith("|")) {
      const row = (l, t) => "<tr>" + l.replace(/^\||\|$/g, "").split("|").map(c => `<${t}>${inline(c.trim())}</${t}>`).join("") + "</tr>";
      return `<table>${row(lines[0], "th")}${lines.slice(2).map(l => row(l, "td")).join("")}</table>`;
    }
    const list = /^(-|\d+\.) /.exec(lines[0]);
    if (list) {
      const tag = list[1] === "-" ? "ul" : "ol";
      return `<${tag}>${lines.map(l => `<li>${inline(l.replace(/^\s*(-|\d+\.) /, ""))}</li>`).join("")}</${tag}>`;
    }
    return `<p>${inline(lines.join(" "))}</p>`;
  }).join("");
}

const WORDS = new Set(("PROGRAM END_PROGRAM FUNCTION_BLOCK END_FUNCTION_BLOCK FUNCTION END_FUNCTION INTERFACE END_INTERFACE METHOD END_METHOD PROPERTY " +
  "END_PROPERTY GET END_GET SET END_SET IMPLEMENTS TYPE END_TYPE VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_GLOBAL CONSTANT END_VAR AT ARRAY OF IF THEN ELSIF ELSE " +
  "VAR_TEMP VAR_STAT RETAIN PERSISTENT CONTINUE PUBLIC PRIVATE PROTECTED INTERNAL ABSTRACT FINAL OVERRIDE EXTENDS THIS SUPER USES END_IF CASE END_CASE FOR TO BY DO END_FOR WHILE END_WHILE REPEAT UNTIL END_REPEAT EXIT RETURN AND OR XOR NOT MOD TRUE FALSE CONFIGURATION " +
  "END_CONFIGURATION RESOURCE END_RESOURCE ON TASK WITH CONNECT RUN STOP STEP RESET SHOW TRACE DASHBOARD END_DASHBOARD GROUP END_GROUP BUTTON SWITCH LAMP " +
  "VALUE INPUT SLIDER AXES STATES TREND MOTOR CONVEYOR PICKPLACE MIXER ENERGY COOLING RECIPES RECIPE END_RECIPE LOAD NETWORK END_NETWORK CONTROLLER DEVICE END_DEVICE PROFINET ETHERCAT MASTER SLAVE END_SLAVE CANOPEN MANAGER NODE END_NODE MODBUS CLIENT SERVER END_SERVER CAPTURE").split(" "));
const ELEMENTS = new Set("BUTTON SWITCH LAMP VALUE INPUT SLIDER AXES STATES TREND MOTOR CONVEYOR PICKPLACE MIXER ENERGY COOLING RECIPES RECIPE LOAD NETWORK CONTROLLER DEVICE PROFINET ETHERCAT MASTER SLAVE CANOPEN MANAGER NODE MODBUS CLIENT SERVER CAPTURE GROUP RUN STOP STEP RESET SHOW CONNECT".split(" "));   // often names, too
const highlight = code => code.replace(/(\/\/[^\n]*|\(\*[\s\S]*?(?:\*\)|$))|('(?:\$.|[^'$\n])*'?)|(\bL?T(?:IME)?#[\w.]+|\b\d[\d._]*(?:E[+-]?\d+)?\b)|([A-Za-z_]\w*)|[&<>]/gi,
  (all, com, str, num, word) => com ? `<span class="com">${esc(com)}</span>` : str ? `<span class="str">${esc(str)}</span>`
    : num ? `<span class="num">${num}</span>` : word ? (WORDS.has(word.toUpperCase()) && !(ELEMENTS.has(word.toUpperCase()) && word !== word.toUpperCase()) ? `<span class="kw">${word}</span>` : word) : esc(all));

// -- notebooks ------------------------------------------------------------------------------
const cells = new WeakMap();             // node -> cell

function codeCell(book, source) {
  const pre = el("pre", { ariaHidden: "true" }), area = el("textarea", { value: source, spellcheck: false, ariaLabel: "Structured Text", autocapitalize: "off" });
  area.setAttribute("autocomplete", "off");
  const count = el("span", { className: "count", textContent: "[ ]" }), out = el("div", { className: "out" });
  const button = el("button", { type: "button", className: "run-cell", textContent: "▶\uFE0E Run", disabled: !plc.ready });
  const more = el("button", { type: "button", className: "add-below", textContent: "+ Add below" });
  const cell = { id: `cell-${++nextCell}`, book, area, count, out, text: out, button, source,
    node: el("section", { className: "cell" }, el("div", { className: "head" }, button, count, more), el("div", { className: "code" }, pre, area), out) };
  cells.set(cell.node, cell);
  more.onclick = () => addCell(cell.node);
  const paint = () => { pre.innerHTML = highlight(area.value) + "\n"; };
  cell.set = text => { area.value = text; paint(); };
  area.oninput = paint;
  area.onfocus = () => { active = cell; };
  area.onkeydown = e => { if (e.key === "Enter" && (e.shiftKey || e.ctrlKey)) { e.preventDefault(); run(cell); } };
  button.onclick = () => run(cell);
  paint();
  return cell;
}

function fillBook(book) {
  const text = source => el("div", { className: "text", innerHTML: markdown(source) });
  const nodes = [];
  book.cells = book.data.cells.map((c, i) => {
    const cell = c.type === "code" ? codeCell(book, c.source) : null;
    if (!i) {                            // title, then the machine, then everything else
      const at = c.source.indexOf("\n\n", c.source.indexOf("\n\n") + 2), rest = at < 0 ? "" : c.source.slice(at + 2);
      nodes.push(text(at < 0 ? c.source : c.source.slice(0, at)), book.stage = el("section", { className: "stage", ariaLabel: "Machine" }), ...rest ? [text(rest)] : []);
    } else nodes.push(cell?.node ?? text(c.source));
    return cell;
  });
  const main = book.main = book.cells[book.data.stage];
  main.text = el("div", { className: "out" });               // messages stay at the code
  const up = el("button", { type: "button", className: "up", textContent: "↑ The dashboard is at the top" });
  up.onclick = () => book.stage.scrollIntoView({ block: "start" });
  main.out.replaceWith(main.text, up);
  main.out.append(el("p", { className: "wait", textContent: "Starting the machine…" }));
  book.stage.append(el("p", { className: "hint", innerHTML: `<b>Try it:</b> ${inline(book.data.hint)}` },
    " ", el("a", { href: book.data.wiki, target: "plc-wiki", textContent: "Read more in the wiki" })), main.out);
  const add = el("button", { type: "button", className: "add-end", textContent: "+ Add a cell for your own code" });
  add.onclick = () => addCell(null);
  book.node.replaceChildren(...nodes, add);
}

/** An empty cell for the visitor: below a node, or at the end. */
function addCell(below, code = "") {
  const cell = codeCell(open, ""), remove = el("button", { type: "button", className: "remove", textContent: "Delete" });
  cell.own = true;
  cell.area.placeholder = "Write Structured Text here, or choose a Template at the top.\nFor example:  SHOW q_bMotor;";
  remove.onclick = () => {
    if (cell.area.value.trim() && !confirm("Delete this cell?")) return;
    for (const m of [...models.values()]) if (m.node && cell.node.contains(m.node)) { models.delete(m.id); m.cleanup?.(); }
    if (active === cell) active = null;
    cell.node.remove();
  };
  cell.node.querySelector(".head").append(remove);
  extra.set(cell.id, cell);
  if (below) below.after(cell.node); else open.node.querySelector(".add-end").before(cell.node);
  if (code) cell.set(code);
  cell.area.focus({ preventScroll: true });
  cell.node.scrollIntoView({ block: "center" });
  return cell;
}

function show(name) {
  open = books.get(name);
  if (!open.cells) fillBook(open);
  active = null;
  for (const b of books.values()) {
    b.node.hidden = b !== open;
    if (b === open) b.tab.setAttribute("aria-current", "page"); else b.tab.removeAttribute("aria-current");
  }
  if (plc.ready) begin(open);
}

/** The machine of an example starts when its tab is opened for the first time. */
function begin(book) {
  return book.started ??= (async () => {
    for (const name of book.data.needs ?? []) {
      const other = books.get(name);
      if (!other.cells) fillBook(other);
      if (!other.started) status(`Starting the ${other.data.title} example first: this one works with its PLC…`);
      await begin(other);
    }
    status("Starting the machine…");
    await runAll(book);
    status(READY);
  })();
}
const READY = matchMedia("(pointer: coarse)").matches ? "Running. Change any code and press Run." : "Running. Change any code and press Run (Shift+Enter).";

function run(cell) {
  busy = busy.then(async () => {
    if (!plc.ready || !cell.node.isConnected) return false;
    cell.count.textContent = "[*]";
    if (!cell.picture) cell.out.replaceChildren();
    if (cell.text !== cell.out) cell.text.replaceChildren();
    try {
      const r = await plc.run(cell.book.data.name, cell.id, cell.area.value);
      cell.count.textContent = `[${r.count}]`;
      return r.ok;
    } catch (e) {
      cell.count.textContent = "[ ]";
      cell.text.append(el("pre", { className: "bad", textContent: `The page failed: ${e.message}` }));
      return false;
    }
  });
  return busy;
}

async function runAll(book, scroll) {
  const first = (book.data.order ?? []).map(i => book.cells[i]);
  const order = [...first, ...[...book.node.querySelectorAll(".cell")].map(n => cells.get(n)).filter(c => !first.includes(c) && c.area.value.trim())];
  for (const cell of order) {
    if (!await run(cell)) { if (scroll) cell.node.scrollIntoView({ block: "center" }); return; }
  }
  if (scroll) book.stage.scrollIntoView({ block: "start" });
}

// -- widgets --------------------------------------------------------------------------------
class Model {
  constructor(d) { this.id = d.id; this.values = d.values; this.handlers = {}; models.set(d.id, this); }
  get(name) { return this.values[name]; }
  on(event, f) { (this.handlers[event] ??= []).push(f); }
  off(event, f) { this.handlers[event] = (this.handlers[event] ?? []).filter(x => x !== f); }
  emit(event, ...args) { for (const f of [...this.handlers[event] ?? []]) f(...args); }
  send(content) { plc.send(this.id, content); }
}

function control(d, model) {
  const v = d.values, node = {
    HTML: () => el("div", { className: "HTML" }),
    Button: () => el("button", { type: "button", className: "control", textContent: v.description, title: PANEL[v.description] ?? "", onclick: () => model.send({ type: "click" }) }),
    Dropdown: () => el("select", { className: "control", ariaLabel: v.description }),
    Text: () => el("input", { type: "text", className: "control", placeholder: v.placeholder, ariaLabel: "Value" }),
    Combobox: () => el("input", { type: "text", className: "control", placeholder: v.placeholder, ariaLabel: "Variable" })
  }[d.view]();
  if (v.width) node.style.width = v.width;
  let list = null;
  if (d.view === "Combobox") { list = el("datalist", { id: `list-${d.id}` }); node.setAttribute("list", list.id); }
  const update = changed => {
    if ("options" in changed) (list ?? node).replaceChildren(...changed.options.map(o => el("option", { value: o, textContent: list ? "" : o })));
    if ("value" in changed || "options" in changed) {
      if (d.view === "HTML") node.innerHTML = model.get("value") ?? "";
      else if (d.view !== "Button") node.value = model.get("value") ?? "";
    }
  };
  node.oninput = () => { model.values.value = node.value; model.send({ type: "value", value: node.value }); };
  update(v);
  model.on("change", update);
  return list ? el("span", {}, node, list) : node;
}

async function view(d) {
  const model = new Model(d);
  if (d.children) {
    const box = el("div", { className: d.view });
    model.node = box;
    const kids = d.children.map(view);
    box.append(...await Promise.all(kids));
    return box;
  }
  if (d.view !== "anywidget") return model.node = control(d, model);
  const node = model.node = el("div");
  const module = await moduleOf(d.code);
  if (models.has(d.id)) requestAnimationFrame(() => { if (models.has(d.id)) model.cleanup = module.default.render({ model, el: node }); });
  return node;
}

const moduleOf = file => modules[file] ??= import(URL.createObjectURL(new Blob([data.widgets[file]], { type: "text/javascript" })));

// -- first picture: the dashboard is there at once, and what is pressed on it is carried out as soon as the PLC runs --
async function drawFirstPicture() {
  const { widget, data: message } = data.first, handlers = [], node = el("div");
  const cell = books.get(data.notebooks[0].name).main;
  cell.picture = { node, actions: [] };
  const module = await moduleOf(widget.code);
  if (!cell.picture) return;
  cell.out.replaceChildren(node);
  cell.picture.cleanup = module.default.render({ el: node, model: { get: n => widget.values[n], on: (_, f) => handlers.push(f), off() {},
    send(content) {
      if (content.type !== "write") return;
      cell.picture.actions.push(content);
      status("The virtual PLC is still loading. It will do this as soon as it runs.");
    } } });
  for (const f of handlers) f(message);
  Object.assign(node.querySelector(".plcd-badge"), { textContent: "STARTING", className: "plcd-badge" });
}

/** The live dashboard replaces the first picture when it has its first values. */
async function takeOver(cell, d) {
  const { node: old, actions, cleanup } = cell.picture;
  cell.picture = null;
  const node = await view(d), model = models.get(d.id);
  node.hidden = true;
  cell.out.append(node);
  const swap = () => {
    model.off("msg:custom", swap);
    node.hidden = false;
    cleanup?.();
    old.remove();
    for (const a of actions) model.send(a);
  };
  model.on("msg:custom", swap);
}

const cellOf = m => books.get(m.notebook)?.cells?.find(c => c?.id === m.cell) ?? extra.get(m.cell);
const extra = new Map();                 // cells of the visitor

function onPython(text) {
  const m = JSON.parse(text), model = models.get(m.widget);
  if (m.kind === "message") queueMicrotask(() => model?.emit("msg:custom", m.content, []));
  else if (m.kind === "change") {
    if (!model) return;
    Object.assign(model.values, m.values);
    model.emit("change", m.values);
    for (const name of Object.keys(m.values)) model.emit(`change:${name}`);
  } else if (m.kind === "close") {
    if (!model) return;
    models.delete(m.widget);
    model.cleanup?.();
    model.node?.remove();
  } else {
    const { out, text } = cellOf(m);
    if (m.kind === "html") text.append(el("div", { innerHTML: m.html }));
    else if (m.kind === "widget") {
      const place = el("div"), cell = cellOf(m);
      if (cell.picture) { takeOver(cell, m.widget); return; }
      out.append(place);
      view(m.widget).then(n => place.replaceWith(n));
    }
    else text.append(el("pre", { textContent: m.text.trimEnd(), className: m.error ? "bad" : "" }));
  }
}

// -- page -----------------------------------------------------------------------------------
for (const b of data.notebooks) {
  const book = { data: b, node: el("article", { hidden: true }), tab: el("button", { type: "button", textContent: b.title, title: b.tip, onclick: () => { show(b.name); history.replaceState(null, "", "#" + slug(b.title)); } }) };
  books.set(b.name, book);
  let row = $("tabs").lastElementChild;
  if (row?.ariaLabel !== b.group) $("tabs").append(row = el("div", { role: "group", ariaLabel: b.group }, el("span", { textContent: b.group })));
  row.append(book.tab);
  $("books").append(book.node);
}

$("all").onclick = () => runAll(open, true);
$("restart").onclick = () => {
  const book = open;
  const changed = book.cells?.some(c => c && c.area.value !== c.source) || [...book.node.querySelectorAll(".cell")].some(n => cells.get(n).own && cells.get(n).area.value.trim());
  if (changed && !confirm("Discard your changes and your own cells in this example?")) return;
  busy = busy.then(() => { plc.restart(book.data.name); fillBook(book); });
  book.started = null;
  busy.then(() => begin(book));
};

$("add").onclick = () => addCell(active?.book === open ? active.node : null);

// -- templates ------------------------------------------------------------------------------
const MEANING = { "Program": "The main code. The PLC runs it in every cycle.", "Function block": "A reusable part that remembers its values, like a timer.",
  "Function": "Calculates one result. Remembers nothing.", "Interface": "Says what a function block must offer.",
  "Interface property": "A value that a block offers, with GET and SET.", "Interface method": "An action that a block offers.",
  "PROFINET network": "Connects PLCs, each one directly with the controller.",
  "EtherCAT network": "Connects PLCs in a line: one telegram for all.",
  "CANopen network": "Connects PLCs on one common cable, each one with a number.",
  "Modbus TCP network": "A client asks its servers, one after the other." };

function insertTemplate(t) {
  const used = new Set([...open.node.querySelectorAll("textarea")].flatMap(a => a.value.toUpperCase().match(/[A-Z_]\w*/g) ?? []));
  let name = t.name;
  for (let i = 2; used.has(name.toUpperCase()); i++) name = t.name + i;
  const code = t.code.replaceAll("${name}", name);
  let cell = active?.book === open ? active : null;
  if (cell && !cell.area.value.trim()) { cell.set(code); cell.area.focus(); } else cell = addCell(cell?.node ?? null, code);
  const at = code.indexOf(name);
  cell.area.setSelectionRange(at, at + name.length);
}

const menu = $("menu"), items = data.templates.map(t => {
  const [before, key, after] = /^(.*)&(.)(.*)$/.exec(t.label)?.slice(1) ?? ["", "", t.label], label = before + key + after;
  const item = el("button", { type: "button", tabIndex: -1 }, el("b", {}, before, el("u", { textContent: key }), after), el("span", { textContent: MEANING[label] ?? "" }));
  item.setAttribute("role", "menuitem");
  item.onclick = () => { openMenu(false); insertTemplate(t); };
  item.key = key.toLowerCase();
  return item;
});
menu.append(...items);
function openMenu(on) {
  menu.hidden = !on;
  $("template").setAttribute("aria-expanded", String(on));
  if (on) { hideTip(); items[0].focus(); }
}
$("template").onclick = () => openMenu(menu.hidden);
menu.onkeydown = e => {
  const at = items.indexOf(document.activeElement), go = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: -1 }[e.key];
  if (go !== undefined) items.at(go % items.length).focus();
  else if (e.key === "Escape") { openMenu(false); $("template").focus(); }
  else if (e.key === "Tab") { openMenu(false); return; }
  else if (!e.altKey && !e.ctrlKey && items.some(i => i.key === e.key.toLowerCase())) items.find(i => i.key === e.key.toLowerCase()).click();
  else return;
  e.preventDefault();
};
addEventListener("pointerdown", e => { if (!e.target.closest(".drop")) openMenu(false); });
addEventListener("keydown", e => { if (e.altKey && !e.ctrlKey && e.code === "KeyT") { e.preventDefault(); openMenu(true); } });

// -- explanations ---------------------------------------------------------------------------
const EXPLAIN = [                        // [selector, explanation, name in the help, key]
  [".run-cell", "Runs this cell. A changed program is loaded into the PLC at once.", "▶\uFE0E Run", "Shift+Enter"],
  [".count", "Shows in which order the cells ran. [*] means: running now.", "[ 1 ]"],
  [".add-below", "Adds an empty cell below this one, for your own code.", "+ Add below"],
  [".remove", "Removes this cell. Only your own cells can be removed.", "Delete"],
  [".up", "Goes to the machine at the top.", ""],
  [".add-end", "Adds an empty cell at the end, for your own code.", ""],
  [".plcd-badge", "State of the virtual PLC. RUN: it repeats the program all the time. STOP: it waits. FAULT: the program made an error.", "RUN"]
];
const tip = $("tip");
let tipTimer = 0;
function explanation(node) {
  if (node.title) {                      // one kind of explanation, not the browser's own as well
    if (!node.textContent.trim() && !node.ariaLabel) node.ariaLabel = node.title;
    node.dataset.tip = node.title;
    node.removeAttribute("title");
  }
  const known = EXPLAIN.find(([s]) => node.matches(s));
  return known ? [known[1], known[3]] : [node.dataset.tip, node.dataset.key];
}
const TIPS = ["[title]", "[data-tip]", ...EXPLAIN.map(e => e[0])].join();
function showTip(node) {
  const [text, key] = explanation(node), r = node.getBoundingClientRect();
  if (!text || !node.isConnected || !r.width) return;
  tip.replaceChildren(text, ...key ? [el("kbd", { textContent: key })] : []);
  tip.hidden = false;
  const below = r.bottom + tip.offsetHeight + 12 < innerHeight;
  tip.style.top = `${below ? r.bottom + 8 : r.top - tip.offsetHeight - 8}px`;
  tip.style.left = `${Math.max(8, Math.min(innerWidth - tip.offsetWidth - 8, r.left + r.width / 2 - tip.offsetWidth / 2))}px`;
}
function hideTip() { clearTimeout(tipTimer); tip.hidden = true; }
document.addEventListener("pointerover", e => {
  if (e.pointerType === "touch") return;
  hideTip();
  const node = e.target.closest?.(TIPS);
  if (node) { explanation(node); tipTimer = setTimeout(showTip, 350, node); }
});
document.addEventListener("focusin", e => { const node = e.target.closest?.(TIPS); hideTip(); if (node?.matches(":focus-visible")) showTip(node); });
for (const name of ["focusout", "pointerdown", "keydown"]) document.addEventListener(name, hideTip, true);
addEventListener("scroll", hideTip, { passive: true, capture: true });

$("what").onclick = () => {
  const entry = (name, text, key) => [el("dt", { textContent: name }), el("dd", {}, text, ...key ? [" ", el("kbd", { textContent: key })] : [])];
  $("help").querySelector("dl").replaceChildren(
    ...[...document.querySelectorAll(".bar [data-tip]")].flatMap(b => entry(b.textContent.replace("▾", "").trim(), b.dataset.tip, b.dataset.key)),
    ...EXPLAIN.filter(e => e[2]).flatMap(([, text, name, key]) => entry(name, text, key)));
  $("help").showModal();
};

// -- tour -----------------------------------------------------------------------------------
const TOUR = [
  [() => open.stage, "**This is the machine.** Press its buttons: a virtual PLC runs behind them, here in your browser."],
  [() => (open.cells.find(c => c?.area.value.startsWith("PROGRAM")) ?? open.main).node, "**This is its program.** Change something, for example a number, then press **Run** above the code. The machine changes at once."],
  [() => $("all"), "**Run all** runs every cell of the example again, from top to bottom. **Start over** brings back the original."],
  [() => $("add"), "**Add cell** gives you an empty cell for your own code. **Template** fills it with a ready-made pattern."],
  [() => $("tabs"), "**Every tab is another machine:** a conveyor, two axes that move together, a gripper and more. **Try it yourself** is your playground."],
  [() => $("what"), "**Help** explains every button, and the **Wiki** at the top explains everything else step by step. Have fun!"]
];
let stop = -1;
function moveRing() {
  if (stop < 0) return;
  const r = TOUR[stop][0]().getBoundingClientRect(), s = $("ring").style;
  Object.assign(s, { left: `${r.left - 6}px`, top: `${r.top - 6}px`, width: `${r.width + 12}px`, height: `${r.height + 12}px` });
}
function tour(n) {
  stop = n >= 0 && n < TOUR.length ? n : -1;
  $("ring").hidden = $("guide").hidden = stop < 0;
  if (stop < 0) { $("tour").focus({ preventScroll: true }); return; }
  const [target, text] = TOUR[stop], node = target();
  if (getComputedStyle(node.parentElement).position !== "sticky") {
    const top = node.getBoundingClientRect().top + scrollY - (getComputedStyle(document.querySelector(".bar")).position === "sticky" && node !== $("tabs") ? 90 : 40);
    scrollTo({ top });
  }
  $("guide").querySelector("p").innerHTML = inline(text);
  $("guide").querySelector("span").textContent = `${stop + 1} of ${TOUR.length}`;
  $("back").disabled = !stop;
  $("next").textContent = stop === TOUR.length - 1 ? "Done" : "Next";
  moveRing();
  $("next").focus({ preventScroll: true });
}
$("tour").onclick = () => tour(0);
$("next").onclick = () => tour(stop + 1);
$("back").onclick = () => tour(stop - 1);
$("end").onclick = () => tour(-1);
addEventListener("keydown", e => { if (e.key === "Escape" && stop >= 0) tour(-1); });
addEventListener("scroll", moveRing, { passive: true });
addEventListener("resize", moveRing);

function theme(dark) {
  document.body.dataset.jpThemeLight = String(!dark);
  $("theme").textContent = dark ? "Light" : "Dark";
}
const remember = v => { try { if (v) localStorage.setItem("plc-theme", v); return localStorage.getItem("plc-theme"); } catch { return null; } };
theme((remember() ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark");
$("theme").onclick = () => { const dark = document.body.dataset.jpThemeLight === "true"; theme(dark); remember(dark ? "dark" : "light"); };

async function ready() {
  document.querySelectorAll("button:disabled").forEach(b => { if (b.matches(".run-cell, #all, #restart")) b.disabled = false; });
  const book = books.get(data.notebooks[0].name), order = book.data.order.map(i => book.cells[i]);
  book.started = (async () => {
    for (const cell of order.slice(0, 3)) await run(cell);        // configuration, program, dashboard
    status(READY);
    performance.mark("ready");
    for (const cell of order.slice(3)) await run(cell);
  })();
  if (open !== book) begin(open);
}

/** A link such as #one-axis opens that example. */
function followLink() {
  const name = decodeURIComponent(location.hash.slice(1)), book = [...books.values()].find(b => slug(b.data.title) === name);
  if (!book || book === open) return;
  show(book.data.name);
  book.tab.scrollIntoView({ block: "nearest", inline: "center" });
}
addEventListener("hashchange", followLink);

show(data.notebooks[0].name);
drawFirstPicture();
followLink();
