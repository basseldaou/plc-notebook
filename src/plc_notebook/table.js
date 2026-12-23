// Variable table of the connection panel. BOOL variables have a checkbox that writes to the PLC.
function el(tag, props = {}, ...children) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children);
  return e;
}

function render({ model, el: root }) {
  const keys = new AbortController();
  // JupyterLab must not act on plain keys pressed in here: "d d" would delete the cell. Ctrl+S and Alt+T still work.
  addEventListener("keydown", ev => {
    if (root.contains(ev.target)) ev.target.toggleAttribute("data-lm-suppress-shortcuts", !(ev.ctrlKey || ev.metaKey || ev.altKey));
  }, { capture: true, signal: keys.signal });
  const view = Math.random().toString(36).slice(2);     // tells several views of one panel apart
  const pending = new Map();                            // name -> number of the write still on its way
  let count = 0, layout = "", cells = [];
  const table = el("table", { className: "plct" });
  root.append(table);

  function build(rows) {
    const address = rows.some(r => r.address);
    const titles = ["Variable", "Type", "Value", ...(address ? ["Address"] : [])];
    cells = [];
    const body = rows.map(r => {
      const text = el("span"), value = el("td");
      let box = null;
      if (r.type === "BOOL") {
        box = el("input", { type: "checkbox", disabled: !r.writable, ariaLabel: r.name });
        box.onchange = () => {
          pending.set(r.name, ++count);
          text.textContent = box.checked ? "TRUE" : "FALSE";
          model.send({ type: "write", plc: model.get("plc"), name: r.name, value: box.checked, view, id: count });
        };
        const label = el("label", { title: r.writable ? "Click to change" : "Read only" }, box, text);
        value.append(label);
      } else value.append(text);
      cells.push({ box, text });
      return el("tr", {}, el("td", { textContent: r.name }), el("td", { textContent: r.type }), value,
        ...(address ? [el("td", { textContent: r.address })] : []));
    });
    table.replaceChildren(el("tr", {}, ...titles.map(t => el("th", { textContent: t }))), ...body);
  }

  function update() {
    const rows = model.get("rows");
    const now = JSON.stringify([model.get("plc"), rows.map(r => [r.name, r.type, r.address, r.writable])]);
    if (now !== layout) { layout = now; pending.clear(); build(rows); }
    rows.forEach((r, i) => {
      if (pending.has(r.name)) return;                  // keep what the user just clicked
      const { box, text } = cells[i], shown = box ? (r.on ? "TRUE" : "FALSE") : r.value;
      if (box && box.checked !== r.on) box.checked = r.on;
      if (text.textContent !== shown) text.textContent = shown;
      text.classList.toggle("on", shown === "TRUE");
    });
  }

  function onMessage(msg) {
    if (msg.type !== "written" || msg.view !== view) return;
    if (pending.get(msg.name) === msg.id) pending.delete(msg.name);
    update();
  }
  model.on("change:rows", update);
  model.on("msg:custom", onMessage);
  update();
  return () => { keys.abort(); model.off("change:rows", update); model.off("msg:custom", onMessage); };
}

export default { render };
