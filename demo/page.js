"use strict";
const PYODIDE = "https://cdn.jsdelivr.net/pyodide/v0.29.4/full/";
const PYODIDE_HASH = "sha384-wkkA2EvfjhI/Ka1xso+9XYjVf5am63bStLbKX4X5gkFcHcfY5QLUMsFf7AsnoXCU";
const data = JSON.parse(document.getElementById("data").textContent);
const $ = id => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const books = new Map();                 // name -> {data, node, tab, cells}
const models = new Map();                // widget id -> Model
const modules = {};                      // widget file -> its module
let plc = null, open = null, active = null, busy = Promise.resolve(), nextCell = 0;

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
    if (h) return `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>` + (lines[1] ? markdown(lines.slice(1).join("\n")) : "");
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
  const button = el("button", { type: "button", className: "run-cell", textContent: "Run", title: "Shift+Enter", disabled: !plc });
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
    if (c.outputFirst) cell.node.prepend(cell.out);
    book.cells.push(cell);
    return cell.node;
  }));
}

function show(name) {
  open = books.get(name);
  active = null;
  for (const b of books.values()) {
    b.node.hidden = b !== open;
    if (b === open) b.tab.setAttribute("aria-current", "page"); else b.tab.removeAttribute("aria-current");
  }
}

function run(cell) {
  busy = busy.then(async () => {
    if (!plc || !cell.node.isConnected) return false;
    cell.count.textContent = "[*]";
    cell.out.replaceChildren();
    try {
      const r = JSON.parse(await plc.run_cell(cell.book.data.name, cell.id, cell.area.value));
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
  send(content) { plc.receive(this.id, JSON.stringify(content)); }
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
  modules[d.code] ??= import(URL.createObjectURL(new Blob([data.widgets[d.code]], { type: "text/javascript" })));
  const module = await modules[d.code];
  if (models.has(d.id)) requestAnimationFrame(() => { if (models.has(d.id)) model.cleanup = module.default.render({ model, el: node }); });
  return node;
}

const cellOf = m => books.get(m.notebook)?.cells.find(c => c?.id === m.cell) ?? extra.get(m.cell);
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
    else if (m.kind === "widget") { const place = el("div"); out.append(place); view(m.widget).then(n => place.replaceWith(n)); }
    else out.append(el("pre", { textContent: m.text.trimEnd(), className: m.error ? "bad" : "" }));
  }
}

// -- page -----------------------------------------------------------------------------------
for (const b of data.notebooks) {
  const book = { data: b, node: el("article", { hidden: true }), tab: el("button", { type: "button", textContent: b.title, onclick: () => show(b.name) }) };
  books.set(b.name, book);
  fillBook(book);
  $("tabs").append(book.tab);
  $("books").append(book.node);
}
show(data.notebooks[0].name);

$("all").onclick = () => runAll(open, true);
$("restart").onclick = () => {
  const book = open;
  if (book.cells.some(c => c && c.area.value !== c.source) && !confirm("Discard your changes to this notebook?")) return;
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

async function boot() {
  try {
    await new Promise((ok, fail) => document.head.append(el("script", { src: PYODIDE + "pyodide.js", integrity: PYODIDE_HASH, crossOrigin: "anonymous", onload: ok,
      onerror: () => fail(new Error("no connection to cdn.jsdelivr.net")) })));
    const py = await loadPyodide({ indexURL: PYODIDE });
    for (const [path, text] of Object.entries(data.python)) {
      py.FS.mkdirTree("/plc/" + path.split("/").slice(0, -1).join("/"));
      py.FS.writeFile("/plc/" + path, text);
    }
    py.runPython("import sys; sys.path.insert(0, '/plc')");
    const module = py.pyimport("browser");
    module.host = onPython;
    plc = module;
  } catch (e) {
    console.error(e);
    status(`The virtual PLC could not be loaded: ${e.message}. The page needs an internet connection; reload it to try again.`, true);
    return;
  }
  document.querySelectorAll("button:disabled").forEach(b => { if (b.matches(".run-cell, #all, #restart")) b.disabled = false; });
  await runAll(open, false);
  status("Ready. Change any code and press Run (Shift+Enter).");
}
boot();
