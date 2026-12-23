// Telegram viewer: the stations of a network, their telegrams, and the meaning of every byte.
const MAX_ROWS = 1500;

const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids.filter(k => k !== null));
  return e;
};
const setText = (e, t) => { if (e.textContent !== t) e.textContent = t; };
const KIND = { "PN-DCP": "dcp", "ARP": "arp", "PNIO-CM": "cm", "PNIO": "io", "PNIO-AL": "alarm",
  "NMT": "dcp", "SDO": "cm", "PDO": "io", "SYNC": "io", "HB": "arp" };       // colours; EtherCAT has only one protocol, so there the kind of telegram counts
// What the button for the cable does: [unplug, plug in]
const CABLE = {
  PROFINET: ["Simulates a broken cable. The connection is lost after the watchdog time", "The controller finds the device again by its name"],
  ETHERCAT: ["Simulates a broken cable. The slaves behind it are cut off, too", "The master finds the slave again and starts it"],
  CANOPEN: ["Takes only this node off the bus. It counts as lost when its heartbeat is missing for twice the time", "The manager finds the node again, sets it up and starts it"],
  MODBUS: ["Simulates a broken cable. TCP repeats the last order until the TIMEOUT has passed", "The client opens a new connection to the server"] };
const STATE = { wait: "Waiting", search: "Searching", connect: "Starting", data: "Data exchange", error: "Configuration error" };
const WHAT = [["news", "Start and changes"], ["setup", "Only start and alarms"], ["all", "All telegrams"]];

function render({ model, el: root }) {
  const keys = new AbortController();
  // JupyterLab must not act on plain keys pressed in here: "d d" would delete the cell. Ctrl+S and Alt+T still work.
  addEventListener("keydown", ev => {
    if (root.contains(ev.target)) ev.target.toggleAttribute("data-lm-suppress-shortcuts", !(ev.ctrlKey || ev.metaKey || ev.altKey));
  }, { capture: true, signal: keys.signal });
  const view = Math.random().toString(36).slice(2);
  let rows = [], chosen = null, open = null, state = null, stick = true, paused = false, words = "", shut = new Set();

  const title = el("h3"), counter = el("span", { className: "dim" }), error = el("div", { className: "plcn-error", role: "alert" });
  const map = el("div", { className: "plcn-map" });
  const signals = el("tbody"), sigBox = el("details", { className: "plcn-signals" }, el("summary", { textContent: "Signals" }),
    el("div", { className: "plcn-scroll" }, el("table", {}, head("From", "To", "Type", "Received value", "Place"), signals)));
  const what = el("select", { title: "Which telegrams the list shows" }, ...WHAT.map(([value, textContent]) => el("option", { value, textContent })));
  what.setAttribute("aria-label", "Show");
  const find = el("input", { type: "search", placeholder: "Find", spellcheck: false, title: "Shows only telegrams that contain this text" });
  find.setAttribute("aria-label", "Find");
  const pause = el("button", { type: "button", textContent: "Pause", title: "Stops the list. The network goes on" });
  const save = el("button", { type: "button", textContent: "Save for Wireshark", title: "Saves all stored telegrams as a .pcap file, which the program Wireshark can open" });
  const body = el("tbody"), list = el("div", { className: "plcn-list", tabIndex: 0 }, el("table", {}, head("No.", "Time", "From", "To", "Protocol", "Bytes", "Content"), body));
  list.setAttribute("aria-label", "Telegrams");
  const empty = el("p", { className: "dim plcn-empty" });
  const detail = el("div", { className: "plcn-detail" }, el("p", { className: "dim", textContent: "Click a telegram to see what it is for and what every byte means." }));
  const box = el("section", { className: "plcn", ariaLabel: "Telegrams" }, el("header", {}, title, counter), error, map, sigBox,
    el("div", { className: "plcn-tools" }, what, find, pause, save), list, empty, detail);
  root.append(box);

  function head(...names) {
    return el("thead", {}, el("tr", {}, ...names.map(n => el("th", { textContent: n }))));
  }

  // -- stations --
  const cards = new Map();
  function drawMap() {
    const c = state.controller, key = [c.name, ...state.devices.map(d => d.name)].join("\n");
    if (map.dataset.key !== key) {
      map.dataset.key = key;
      cards.clear();
      map.classList.remove("star", "chain", "bus");
      map.classList.add(state.shape);         // EtherCAT: one behind the other. CAN: all on one cable
      find.placeholder = `Find, such as ${state.find} or ${state.devices[0].name}`;
      const station = s => {
        const parts = { plc: el("span", { className: "plcn-plc" }), text: el("div", { className: "plcn-text" }) };
        parts.node = el("div", { className: "plcn-card" }, el("div", { className: "plcn-role", textContent: s.role }), el("b", { textContent: s.name }), parts.plc,
          el("div", { className: "dim", textContent: s.where }), parts.text);
        cards.set(s.name, parts);
        return parts;
      };
      const devices = state.devices.map(d => {
        const p = station(d);
        p.line = el("div", { className: "plcn-line" }, el("i"), el("i"));
        p.plug = el("button", { type: "button", onclick: () => model.send({ type: "plug", device: d.name, on: !p.plugged }) });
        p.node.append(p.plug);
        return el("div", { className: "plcn-branch" }, p.line, p.node);
      });
      const first = station(c);
      if (state.shape === "bus") {
        first.line = el("div", { className: "plcn-line" });
        const end = () => el("span", { textContent: "120 Ω", title: "A resistor at each end of the cable. Without it, the signals would be reflected there" });
        map.replaceChildren(el("div", { className: "plcn-devices" }, el("div", { className: "plcn-branch" }, first.line, first.node), ...devices),
          el("div", { className: "plcn-bus" }, end(), el("i"), end()));
      } else map.replaceChildren(first.node, el("div", { className: "plcn-devices" }, ...devices));
    }
    const plc = (p, s) => { setText(p.plc, s.plc || "OFF"); p.plc.className = "plcn-plc " + (s.plc || "off").toLowerCase(); };
    plc(cards.get(c.name), c);
    for (const d of state.devices) {
      const p = cards.get(d.name);
      plc(p, d);
      p.plugged = d.plugged;
      setText(p.plug, d.plugged ? "Unplug cable" : "Plug in cable");
      p.plug.title = CABLE[state.protocol][d.plugged ? 0 : 1];
      p.line.className = `plcn-line ${d.state}${d.plugged ? "" : " cut"}`;
      setText(p.text, `${d.state === "data" && !d.online ? "Connected, a PLC is in STOP" : STATE[d.state]}${d.text ? ": " + d.text : ""}\n${d.detail}`);
      p.text.classList.toggle("bad", d.state === "error");
    }
    const all = state.devices.flatMap(d => d.signals);
    while (signals.children.length < all.length) signals.append(el("tr", {}, ...[..."12345"].map(() => el("td"))));
    while (signals.children.length > all.length) signals.lastChild.remove();
    all.forEach((s, k) => [0, 1, 2, 3, 4].forEach(i => setText(signals.children[k].children[i], s[i])));
  }

  // -- list --
  const fits = r => !words || r.join(" ").toLowerCase().includes(words);
  function line(r) {
    const [no, t, from, to, protocol, size, info, kind] = r;
    const tr = el("tr", { className: kind === "alarm" ? kind : KIND[protocol] ?? (kind === "setup" ? "cm" : kind) }, ...[no, (t / 1000).toFixed(state.shape === "chain" ? 6 : 4), from, to, protocol, size, info].map(textContent => el("td", { textContent })));
    tr.dataset.no = no;
    tr.classList.toggle("chosen", no === chosen);
    return tr;
  }
  function redraw() {
    body.replaceChildren(...rows.filter(fits).map(line));
    note();
    if (stick) list.scrollTop = list.scrollHeight;
  }
  function note() {
    setText(empty, body.children.length ? "" : rows.length ? "No telegram contains this text." : "No telegrams yet.");
  }
  function add(more) {
    rows.push(...more);
    const extra = rows.length - MAX_ROWS;
    if (extra > 0) rows.splice(0, extra);
    body.append(...more.filter(fits).map(line));
    while (body.children.length > MAX_ROWS) body.firstChild.remove();
    note();
    if (stick) list.scrollTop = list.scrollHeight;
  }
  function choose(no) {
    chosen = no;
    for (const tr of body.children) tr.classList.toggle("chosen", Number(tr.dataset.no) === no);
    model.send({ type: "select", number: no, view });
  }
  list.onscroll = () => { stick = list.scrollHeight - list.scrollTop - list.clientHeight < 30; };
  body.onclick = ev => { const tr = ev.target.closest("tr"); if (tr) { stick = false; choose(Number(tr.dataset.no)); } };
  list.onkeydown = ev => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[ev.key];
    if (!step || !body.children.length) return;
    ev.preventDefault();
    stick = false;
    const now = [...body.children].findIndex(tr => Number(tr.dataset.no) === chosen);
    const tr = body.children[now < 0 ? step > 0 ? 0 : body.children.length - 1 : Math.min(body.children.length - 1, Math.max(0, now + step))];
    const top = tr.offsetTop - 26, bottom = tr.offsetTop + tr.offsetHeight;      // only the list may scroll, not the notebook
    if (top < list.scrollTop) list.scrollTop = top;
    else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
    choose(Number(tr.dataset.no));
  };
  what.onchange = () => { stick = true; model.send({ type: "what", what: what.value }); };
  find.oninput = () => { words = find.value.trim().toLowerCase(); redraw(); };
  pause.onclick = () => model.send({ type: "pause", on: !paused });
  save.onclick = () => model.send({ type: "save", view });

  // -- one telegram --
  function drawTelegram(t) {
    open = t;
    const bytes = t.hex.match(/../g) ?? [], cells = bytes.map(textContent => el("span", { textContent }));
    const dump = el("div", { className: "plcn-hex" });
    for (let i = 0; i < cells.length; i += 16) {
      const text = bytes.slice(i, i + 16).map(b => { const c = parseInt(b, 16); return c > 32 && c < 127 ? String.fromCharCode(c) : "·"; }).join("");
      dump.append(el("div", {}, el("em", { textContent: i.toString(16).padStart(4, "0") }), ...cells.slice(i, i + 16), el("em", { className: "chars", textContent: text })));
    }
    const meaning = el("p", { className: "plcn-meaning" }), leaves = Array(bytes.length);
    let marked = null;
    const mark = (node, field, path) => {
      marked?.classList.remove("chosen");
      marked = node;
      node.classList.add("chosen");
      cells.forEach((c, k) => c.classList.toggle("on", k >= field.at[0] && k < field.at[1]));
      const [a, b] = field.at, n = b - a;
      meaning.replaceChildren(el("b", { textContent: field.n + (field.v ? ": " + field.v : "") }),
        n ? ` (${n === 1 ? `byte ${a}` : `bytes ${a} to ${b - 1}`}) ` : ". ", field.e || (path ? `Part of ${path}.` : ""));
    };
    const tree = (fields, path, depth) => el("ul", {}, ...fields.map(f => {
      const id = `${path}/${f.n}`, label = el("button", { type: "button", className: "plcn-field" }, el("span", { textContent: f.n }), f.v ? el("b", { textContent: f.v }) : null);
      const item = el("li", {});
      if (f.sub.length) {
        const usual = depth === 0 && !f.fold, key = f.fold ? id + "/" : id;      // the upper level is open, unless something more important follows
        const more = el("details", { open: usual !== shut.has(key) });
        more.ontoggle = () => { if (more.open === usual) shut.delete(key); else shut.add(key); };
        more.append(el("summary", {}, label), tree(f.sub, id, depth + 1));
        item.append(more);
        label.onclick = ev => { ev.preventDefault(); mark(label, f, path.split("/").pop()); };
      } else {
        label.onclick = () => mark(label, f, path.split("/").pop());
        for (let k = f.at[0]; k < f.at[1]; k++) (leaves[k] ??= []).push(label);
      }
      return item.append(...item.childNodes.length ? [] : [label]), item;
    }));
    cells.forEach((c, k) => { c.onclick = () => {
      const next = leaves[k]?.[(leaves[k].indexOf(marked) + 1) % leaves[k].length];         // several signals may share a byte
      for (let d = next?.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
      next?.click();
    }; });
    detail.replaceChildren(el("h4", { textContent: `Telegram ${t.no}: ${t.info}` }), el("p", { className: "plcn-about", textContent: t.about }),
      meaning, el("div", { className: "plcn-both" }, el("div", { className: "plcn-tree" }, tree(t.fields, "", 0)), dump));
    setText(meaning, "Click a field or a byte: its meaning appears here.");
  }

  function onMessage(msg) {
    if (msg.type === "data") {
      state = msg.state;
      setText(title, `${state.title} network ${state.name}`);
      setText(counter, `${state.count.toLocaleString("en-US")} telegrams${state.note ? ", " + state.note : ""}`);
      box.classList.remove("lost");
      drawMap();
      if (what.value !== msg.what) what.value = msg.what;
      paused = msg.paused;
      setText(pause, paused ? "Continue" : "Pause");
      pause.classList.toggle("on", paused);
      if (msg.again) { rows = msg.rows; redraw(); } else if (msg.rows.length) add(msg.rows);
    } else if (msg.type === "telegram" && msg.view === view && msg.no === chosen) {
      drawTelegram(msg);
    } else if (msg.type === "file" && msg.view === view) {
      const data = Uint8Array.from(atob(msg.content), c => c.charCodeAt(0)), url = URL.createObjectURL(new Blob([data], { type: "application/vnd.tcpdump.pcap" }));
      el("a", { href: url, download: msg.name }).click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } else if (msg.type === "error") {
      setText(error, msg.text);
      box.classList.toggle("lost", !!msg.lost);
    }
  }
  function theme() {
    const jp = document.body.dataset.jpThemeLight;
    box.classList.toggle("dark", jp !== undefined ? jp === "false" : matchMedia("(prefers-color-scheme: dark)").matches);
  }
  const themes = new MutationObserver(theme);
  themes.observe(document.body, { attributes: true, attributeFilter: ["data-jp-theme-light"] });
  model.on("msg:custom", onMessage);
  theme();
  model.send({ type: "ready" });
  return () => { keys.abort(); themes.disconnect(); model.off("msg:custom", onMessage); };
}

export default { render };
