"use strict";
const data = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const books = new Map();                 // name -> {data, node, tab, cells}
const models = new Map();                // widget id -> Model
const modules = {};                      // widget file -> its module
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
  "END_IF CASE END_CASE FOR TO BY DO END_FOR WHILE END_WHILE REPEAT UNTIL END_REPEAT EXIT RETURN AND OR XOR NOT MOD TRUE FALSE CONFIGURATION " +
  "END_CONFIGURATION RESOURCE END_RESOURCE ON TASK WITH CONNECT RUN STOP STEP RESET SHOW TRACE DASHBOARD END_DASHBOARD GROUP END_GROUP BUTTON SWITCH LAMP " +
  "VALUE INPUT SLIDER AXES STATES TREND").split(" "));
const highlight = code => code.replace(/(\/\/[^\n]*|\(\*[\s\S]*?(?:\*\)|$))|('(?:\$.|[^'$\n])*'?)|(\bL?T(?:IME)?#[\w.]+|\b\d[\d._]*(?:E[+-]?\d+)?\b)|([A-Za-z_]\w*)|[&<>]/gi,
  (all, com, str, num, word) => com ? `<span class="com">${esc(com)}</span>` : str ? `<span class="str">${esc(str)}</span>`
    : num ? `<span class="num">${num}</span>` : word ? (WORDS.has(word.toUpperCase()) ? `<span class="kw">${word}</span>` : word) : esc(all));

// -- notebooks ------------------------------------------------------------------------------
function codeCell(book, source) {
  const pre = el("pre", { ariaHidden: "true" }), area = el("textarea", { value: source, spellcheck: false, ariaLabel: "Structured Text", autocapitalize: "off" });
  area.setAttribute("autocomplete", "off");
  const count = el("span", { className: "count", textContent: "[ ]" }), out = el("div", { className: "out" });
  const button = el("button", { type: "button", className: "run-cell", textContent: "Run", title: "Shift+Enter", disabled: !plc.ready });
  const cell = { id: `cell-${++nextCell}`, book, area, count, out, button, source, views: [],
    node: el("section", { className: "cell" }, el("div", { className: "head" }, button, count), el("div", { className: "code" }, pre, area), out) };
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
  book.cells = [];
  book.node.replaceChildren(...book.data.cells.map(c => {
    if (c.type !== "code") { book.cells.push(null); return el("div", { className: "text", innerHTML: markdown(c.source) }); }
    const cell = codeCell(book, c.source);
    if (c.outputFirst) { cell.outputFirst = true; cell.node.prepend(cell.out); }
    book.cells.push(cell);
    return cell.node;
  }));
}

function show(name) {
  open = books.get(name);
  if (!open.cells) fillBook(open);
  active = null;
  for (const b of books.values()) {
    b.node.hidden = b !== open;
    if (b === open) b.tab.setAttribute("aria-current", "page"); else b.tab.removeAttribute("aria-current");
  }
}

function run(cell) {
  busy = busy.then(async () => {
    if (!plc.ready || !cell.node.isConnected) return false;
    cell.count.textContent = "[*]";
    if (!cell.picture) cell.out.replaceChildren();
    try {
      const r = await plc.run(cell.book.data.name, cell.id, cell.area.value);
      cell.count.textContent = `[${r.count}]`;
      return r.ok;
    } catch (e) {
      cell.count.textContent = "[ ]";
      cell.out.append(el("pre", { className: "bad", textContent: `The page failed: ${e.message}` }));
      return false;
    }
  });
  return busy;
}

async function runAll(book, scroll) {
  const order = (book.data.order ?? [...book.cells.keys()]).map(i => book.cells[i]).filter(Boolean);
  for (const cell of order) {
    if (!await run(cell)) { if (scroll) cell.node.scrollIntoView({ block: "center" }); return; }
  }
  const board = book.node.querySelector(".plcd") ?? order.at(-1).out;
  if (scroll) board.scrollIntoView({ block: "start" });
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
    Button: () => el("button", { type: "button", className: "control", textContent: v.description, onclick: () => model.send({ type: "click" }) }),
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
  const cell = books.get(data.notebooks[0].name).cells.find(c => c?.outputFirst);
  cell.picture = { node, actions: [] };
  const module = await moduleOf(widget.code);
  if (!cell.picture) return;
  cell.out.append(node);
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
const extra = new Map();                 // cells added with a template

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
    const out = cellOf(m).out;
    if (m.kind === "html") out.append(el("div", { innerHTML: m.html }));
    else if (m.kind === "widget") {
      const place = el("div"), cell = cellOf(m);
      if (cell.picture) { takeOver(cell, m.widget); return; }
      out.append(place);
      view(m.widget).then(n => place.replaceWith(n));
    }
    else out.append(el("pre", { textContent: m.text.trimEnd(), className: m.error ? "bad" : "" }));
  }
}

// -- page -----------------------------------------------------------------------------------
for (const b of data.notebooks) {
  const book = { data: b, node: el("article", { hidden: true }), tab: el("button", { type: "button", textContent: b.title, onclick: () => show(b.name) }) };
  books.set(b.name, book);
  $("tabs").append(book.tab);
  $("books").append(book.node);
}
show(data.notebooks[0].name);

$("all").onclick = () => runAll(open, true);
$("restart").onclick = () => {
  const book = open;
  if (book.cells?.some(c => c && c.area.value !== c.source) && !confirm("Discard your changes to this notebook?")) return;
  busy = busy.then(() => { plc.restart(book.data.name); fillBook(book); });
};

data.templates.forEach((t, i) => $("template").append(el("option", { value: i, textContent: t.label.replace("&", "") })));
$("template").onchange = e => {
  const t = data.templates[e.target.value];
  e.target.value = "";
  if (!t) return;
  const used = new Set([...open.node.querySelectorAll("textarea")].flatMap(a => a.value.toUpperCase().match(/[A-Z_]\w*/g) ?? []));
  let name = t.name;
  for (let i = 2; used.has(name.toUpperCase()); i++) name = t.name + i;
  let cell = active?.book === open ? active : null;
  if (!cell || cell.area.value.trim()) {
    const next = codeCell(open, "");
    extra.set(next.id, next);
    if (cell) cell.node.after(next.node); else open.node.append(next.node);
    cell = next;
  }
  cell.set(t.code.replaceAll("${name}", name));
  cell.area.focus();
  const at = cell.area.value.indexOf(name);
  cell.area.setSelectionRange(at, at + name.length);
};
addEventListener("keydown", e => { if (e.altKey && e.key.toLowerCase() === "t") { e.preventDefault(); $("template").focus(); try { $("template").showPicker(); } catch { /* the list is focused */ } } });

function theme(dark) {
  document.body.dataset.jpThemeLight = String(!dark);
  $("theme").textContent = dark ? "Light" : "Dark";
}
theme(matchMedia("(prefers-color-scheme: dark)").matches);
$("theme").onclick = () => theme(document.body.dataset.jpThemeLight === "true");

async function ready() {
  document.querySelectorAll("button:disabled").forEach(b => { if (b.matches(".run-cell, #all, #restart")) b.disabled = false; });
  const book = books.get(data.notebooks[0].name), order = book.data.order.map(i => book.cells[i]);
  for (const cell of order.slice(0, 3)) await run(cell);          // configuration, program, dashboard
  status(matchMedia("(pointer: coarse)").matches ? "Ready. Change any code and press Run." : "Ready. Change any code and press Run (Shift+Enter).");
  performance.mark("ready");
  for (const cell of order.slice(3)) await run(cell);
}

drawFirstPicture();
