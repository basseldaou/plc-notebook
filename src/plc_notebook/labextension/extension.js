// JupyterLab extension: "Template" menu and library sidebar for notebooks with the PLC (Structured Text) kernel.
//
// JupyterLab loads extensions as webpack "containers". This file is one, written by hand: it takes the
// libraries it needs from JupyterLab's shared scope, so no build step and no Node.js are needed.
(() => {
  const ID = "plc-notebook:templates";
  const OPEN = "plc-notebook:open-templates";
  const INSERT = "plc-notebook:insert-template";
  const KERNEL = "plc-st";
  const PANEL_CLASS = "plc-notebook-panel";       // the keyboard shortcut is bound to this class
  let shared = null;

  async function use(name) {
    const versions = Object.values(shared[name] ?? {});
    if (!versions.length) throw new Error(`plc-notebook: JupyterLab does not provide ${name}`);
    const entry = versions.find(v => v.loaded) ?? versions[0];
    return (await entry.get())();
  }

  /** Same text with comments and strings blanked out, so that offsets stay valid. */
  const codeOnly = text => text.replace(/\(\*[\s\S]*?\*\)|\/\/[^\n]*|'(?:\$.|[^'$\n])*'/g, m => m.replace(/[^\n]/g, " "));

  /** The INTERFACE or FUNCTION_BLOCK around the cursor, or the only one in the cell. */
  function enclosingBlock(text, offset) {
    const re = /\b(INTERFACE|FUNCTION_BLOCK)\b[\s\S]*?\bEND_\1\b/gi;
    const blocks = [...codeOnly(text).matchAll(re)].map(m => ({ kind: m[1].toUpperCase(), start: m.index, end: m.index + m[0].length }));
    return blocks.find(b => b.start <= offset && offset <= b.end) ?? (blocks.length === 1 ? blocks[0] : null);
  }

  /** "FB_New", or "FB_New2", "FB_New3" ... if the name is already used in text. */
  function freeName(name, text) {
    const used = new Set((codeOnly(text).match(/[A-Za-z_]\w*/g) ?? []).map(w => w.toUpperCase()));
    let n = name;
    for (let i = 2; used.has(n.toUpperCase()); i++) n = name + i;
    return n;
  }

  /** Fill in the name; returns the text and the places where the name stands. */
  function fill(code, name) {
    const parts = code.split("${name}");
    const places = [];
    let text = parts[0];
    for (const p of parts.slice(1)) { places.push([text.length, text.length + name.length]); text += name + p; }
    return { text, places };
  }

  const labelOf = t => {
    const i = t.label.indexOf("&");
    return i < 0 ? { label: t.label, mnemonic: -1 } : { label: t.label.slice(0, i) + t.label.slice(i + 1), mnemonic: i };
  };

  /** A letter for every label, no letter twice -> places in the labels (-1: none left).
   *  Capital letters behind a prefix such as FB_ come first. Labels at the front of the list choose first.
   *  fixed: a later label never changes the letter of an earlier one, even if it then gets none itself. */
  function menuKeys(labels, taken = "", fixed = false) {
    const wishes = labels.map(label => {
      const from = /^(FB|MC|E|I|F|T)_./i.test(label) ? label.indexOf("_") + 1 : 0;
      const all = [...label].map((c, i) => i).filter(i => /[A-Za-z0-9]/.test(label[i]) && !taken.toUpperCase().includes(label[i].toUpperCase()));
      const rank = i => (i < from ? 4 : 0) + (i === from ? 0 : /[A-Z]/.test(label[i]) ? 1 : 2);
      return all.sort((a, b) => rank(a) - rank(b) || a - b);
    });
    const owner = new Map();                         // letter -> number of the label
    const place = (n, tried) => {
      const free = wishes[n].find(i => !owner.has(labels[n][i].toUpperCase()));
      if (free === undefined) return !fixed && wishes[n].some(i => replace(n, i, tried));
      owner.set(labels[n][free].toUpperCase(), [n, free]);
      return true;
    };
    const replace = (n, i, tried) => {
      const c = labels[n][i].toUpperCase();
      if (tried.has(c)) return false;
      tried.add(c);
      if (!place(owner.get(c)[0], tried)) return false;                     // the owner may take another letter
      owner.set(c, [n, i]);
      return true;
    };
    labels.forEach((_, n) => place(n, new Set()));
    const out = labels.map(() => -1);
    for (const [n, i] of owner.values()) out[n] = i;
    return out;
  }

  /** Buttons and menus are not text: Firefox would show a text cursor over them. */
  const NO_TEXT_CURSOR = { userSelect: "none", caretColor: "transparent" };

  /** Makes menus that show beside every item which keys to press, for example Alt+T, P. */
  function menuMaker(app, MenuSvg, command) {
    const texts = new WeakMap();
    const renderer = Object.create(MenuSvg.defaultRenderer, { formatShortcut: { value: data =>
      data.item.keyBinding ? MenuSvg.defaultRenderer.formatShortcut(data) : texts.get(data.item) ?? null } });
    const binding = app.commands.keyBindings.find(k => k.command === command);
    const start = binding?.keys.map(k => k.replaceAll(" ", "+"));
    const letter = (label, i) => label[i].toUpperCase();
    return {
      make(label = "", mnemonic = -1) {
        const m = new MenuSvg({ commands: app.commands, renderer });
        m.title.label = label;
        m.title.mnemonic = mnemonic;
        Object.assign(m.node.style, NO_TEXT_CURSOR, { cursor: "default" });
        return m;
      },
      /** path: the letters of the menus above */
      add(menu, options, path = []) {
        const item = menu.addItem(options);
        if (start && item.type === "command" && item.mnemonic >= 0)
          texts.set(item, [...start, ...path, letter(item.label, item.mnemonic)].join(", "));
        return item;
      },
      letter
    };
  }

  /** Open a menu below its toolbar button, or at the active cell if the button is not visible. */
  function openAt(menu, panel, buttonClass, byMouse, done = () => {}) {
    const before = document.activeElement;
    const button = panel.node.querySelector(`.${buttonClass} button`);
    const visible = button?.getClientRects().length > 0;
    const r = (visible ? button : panel.content.activeCell?.node ?? panel.node).getBoundingClientRect();
    menu.aboutToClose.connect(() => {
      // Escape: give the focus back to the cell. A chosen item sets the focus itself.
      setTimeout(() => { if (document.activeElement === document.body) before?.focus?.(); menu.dispose(); done(); }, 0);
    });
    menu.open(r.left, visible ? r.bottom : r.top);
    if (!byMouse) menu.activeIndex = 0;              // a chosen item would not react to the mouse any more
  }

  /** A button in the notebook toolbar that opens a menu. It is hidden for other kernels. */
  function toolbarButton(app, Widget, panel, { name, after, className, text, title, command, open }) {
    const node = document.createElement("div");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "jp-ToolbarButtonComponent jp-mod-minimal jp-Button";
    button.setAttribute("aria-haspopup", "menu");
    button.style.cssText = "width:auto;padding:0 8px;color:var(--jp-ui-font-color1);font-size:var(--jp-ui-font-size1)";
    Object.assign(button.style, NO_TEXT_CURSOR);
    button.onmousedown = e => e.preventDefault();   // the focus stays in the cell
    const key = document.createElement("u");         // the letter of the shortcut
    key.textContent = text[0];
    key.style.textUnderlineOffset = "2px";
    button.append(key, text.slice(1));
    const keys = () => {
      const b = app.commands.keyBindings.find(k => k.command === command);
      return b ? ` (${b.keys.join(", ").replaceAll(" ", "+")})` : "";
    };
    button.onmouseenter = button.onfocus = () => { button.title = title + keys(); };
    button.onclick = e => open(panel, e.detail > 0);
    node.append(button);
    const widget = new Widget({ node });
    widget.addClass(className);
    // JupyterLab fills its toolbar a little later, so wait for the neighbour.
    const insertAfter = a => [...panel.toolbar.names()].includes(a) && panel.toolbar.insertAfter(a, name, widget);
    const place = tries => {
      if (panel.isDisposed || insertAfter(after[0])) return;
      if (tries) setTimeout(place, 50, tries - 1);
      else if (!after.some(insertAfter)) panel.toolbar.addItem(name, widget);
    };
    place(100);
    const update = () => widget.setHidden(panel.sessionContext.session?.kernel?.name !== KERNEL);
    panel.sessionContext.kernelChanged.connect(update);
    panel.sessionContext.ready.then(update);
    update();
  }

  async function activate(app, tracker, settingRegistry, palette) {
    const [{ NotebookActions }, { Widget }, { MenuSvg }] = await Promise.all([
      use("@jupyterlab/notebook"), use("@lumino/widgets"), use("@jupyterlab/ui-components")]);
    const settings = await settingRegistry.load(ID);
    const templates = () => settings.composite.templates;
    const isPlc = panel => panel?.sessionContext.session?.kernel?.name === KERNEL;
    const active = () => isPlc(tracker.currentWidget) && app.shell.currentWidget === tracker.currentWidget;

    async function insert(panel, t) {
      const nb = panel.content;
      let cell = nb.activeCell;
      const isCode = cell?.model.type === "code" && cell.model.sharedModel.getMetadata("editable") !== false;
      const source = isCode ? cell.model.sharedModel.getSource() : "";
      const all = [...nb.model.cells].filter(c => c.type === "code").map(c => c.sharedModel.getSource()).join("\n");
      let at = 0, result;
      const block = isCode && t.interfaceCode && t.blockCode && cell.editor
        ? enclosingBlock(source, cell.editor.getOffsetAt(cell.editor.getCursorPosition())) : null;
      if (block) {                                  // a member goes to the end of its interface or function block
        const own = source.slice(block.start, block.end);
        const endWord = block.end - ("END_" + block.kind).length;
        at = source.lastIndexOf("\n", endWord - 1) + 1;
        const ownLine = source.slice(at, endWord).trim() === "";
        if (!ownLine) at = endWord;
        const above = source.slice(0, at);           // one blank line in front, but not two
        const before = !ownLine ? "\n" : /\n[ \t]*\n$/.test(above) ? "" : "\n";
        result = fill(before + (block.kind === "INTERFACE" ? t.interfaceCode : t.blockCode) + "\n", freeName(t.name, own));
        cell.model.sharedModel.updateSource(at, at, result.text);
      } else {
        result = fill(t.code, freeName(t.unitName ?? t.name, all));
        if (!isCode || source.trim()) {             // never overwrite what the user wrote
          NotebookActions.insertBelow(nb);
          if (nb.activeCell.model.type !== "code") NotebookActions.changeCellType(nb, "code");
          cell = nb.activeCell;
        }
        cell.model.sharedModel.setSource(result.text);
      }
      await cell.ready;
      nb.mode = "edit";
      const editor = cell.editor;
      editor.focus();
      const ranges = result.places.map(([a, b]) => ({ start: editor.getPositionAt(at + a), end: editor.getPositionAt(at + b) }));
      if (ranges.length) editor.setSelections(ranges);   // typing now renames every place at once
      await nb.scrollToItem(nb.activeCellIndex).catch(() => {});
    }

    app.commands.addCommand(INSERT, {
      label: args => { const t = templates().find(x => x.id === args.id); return t ? labelOf(t).label : "Insert PLC template"; },
      mnemonic: args => { const t = templates().find(x => x.id === args.id); return t ? labelOf(t).mnemonic : -1; },
      caption: "Insert a Structured Text template",
      isEnabled: active,
      execute: args => {
        const t = templates().find(x => x.id === args.id);
        if (!t) throw new Error(`There is no PLC template with the id '${args.id}'`);
        return insert(tracker.currentWidget, t);
      }
    });

    function openMenu(panel) {
      const maker = menuMaker(app, MenuSvg, OPEN), menu = maker.make();
      templates().forEach(t => maker.add(menu, { command: INSERT, args: { id: t.id } }));
      openAt(menu, panel, "plc-template-button", false);
    }

    app.commands.addCommand(OPEN, {
      label: "PLC Templates…",
      caption: "Choose a Structured Text template",
      isEnabled: active,
      execute: () => openMenu(tracker.currentWidget)
    });
    palette?.addItem({ command: OPEN, category: "PLC" });

    function addButton(panel) {
      toolbarButton(app, Widget, panel, { name: "plcTemplate", after: ["cellType"], className: "plc-template-button",
        text: "Template ▾", title: "Insert a Structured Text template", command: OPEN, open: openMenu });
      const update = () => panel.toggleClass(PANEL_CLASS, isPlc(panel));
      panel.sessionContext.kernelChanged.connect(update);
      panel.sessionContext.ready.then(update);
      update();
    }
    tracker.forEach(addButton);
    tracker.widgetAdded.connect((_, panel) => addButton(panel));
  }

  // -- library sidebar -------------------------------------------------------------------------------------------------
  const LIBRARY = "plc-notebook:library";
  const SHOW_LIBRARY = "plc-notebook:show-library";
  const SAVE_BLOCK = "plc-notebook:save-block";
  const LIBRARY_MENU = "plc-notebook:open-library-menu";
  const INSERT_BLOCK = "plc-notebook:insert-block";
  const STATEMENT_MENU = "plc-notebook:open-statement-menu";
  const INSERT_STATEMENT = "plc-notebook:insert-statement";
  const RECIPE_MENU = "plc-notebook:open-recipe-menu";
  const LOAD_RECIPE = "plc-notebook:load-recipe";
  const NEW_RECIPE = "plc-notebook:new-recipe";
  const SAVE_RECIPE = "plc-notebook:save-recipe";
  const ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="16"><g class="jp-icon3" fill="#616161">' +
    '<path d="M4 3h4v18H4zM9.5 3h4v18h-4zM15 4.3l3.8-1 4.2 17.4-3.8 1z"/></g></svg>';
  const STYLE = `
.plc-library { display:flex; flex-direction:column; background:var(--jp-layout-color1); color:var(--jp-ui-font-color1);
  font-size:var(--jp-ui-font-size1); min-width:240px; }
.plc-library header { padding:8px 12px; display:flex; flex-direction:column; gap:8px; border-bottom:1px solid var(--jp-border-color2); }
.plc-library .plc-lib-body { overflow:auto; flex:1; padding-bottom:12px; }
.plc-library input { width:100%; box-sizing:border-box; padding:5px 8px; font:inherit; color:inherit;
  background:var(--jp-layout-color1); border:1px solid var(--jp-border-color1); border-radius:2px; }
.plc-library h2 { margin:0; font-size:inherit; }
.plc-library h2 button { width:100%; display:flex; gap:6px; padding:8px 12px; border:0; font:inherit; font-weight:600; cursor:pointer;
  color:inherit; background:var(--jp-layout-color2); text-align:left; }
.plc-library h2 button span:last-child { margin-left:auto; font-weight:400; color:var(--jp-ui-font-color2); }
.plc-library h3 { margin:0; padding:8px 12px 2px; font-size:var(--jp-ui-font-size0); font-weight:600; color:var(--jp-ui-font-color2); }
.plc-library .plc-lib-item { display:block; width:100%; padding:4px 12px 4px 20px; border:0; background:none; color:inherit;
  text-align:left; cursor:pointer; font-family:var(--jp-code-font-family); font-size:var(--jp-code-font-size); overflow-wrap:anywhere; }
.plc-library .plc-lib-item:hover { background:var(--jp-layout-color2); }
.plc-library .plc-lib-item[aria-expanded=true] { background:var(--jp-brand-color3, var(--jp-layout-color2)); }
.plc-library .plc-lib-item small { color:var(--jp-ui-font-color2); font-family:var(--jp-ui-font-family); }
.plc-library .plc-lib-detail { padding:8px 12px 12px 20px; border-bottom:1px solid var(--jp-border-color2); }
.plc-library p { margin:0 0 8px; line-height:1.45; white-space:pre-line; overflow-wrap:anywhere; }
.plc-library .plc-lib-hint { padding:8px 12px; margin:0; color:var(--jp-ui-font-color2); }
.plc-library table { width:100%; border-collapse:collapse; margin-bottom:8px; }
.plc-library caption { text-align:left; font-weight:600; padding-bottom:2px; }
.plc-library td { padding:2px 8px 2px 0; vertical-align:top; overflow-wrap:break-word; }
.plc-library td:first-child, .plc-library pre { font-family:var(--jp-code-font-family); }
.plc-library td small { display:block; color:var(--jp-ui-font-color2); }
.plc-library .plc-lib-recipe td { font-family:var(--jp-code-font-family); }
.plc-library .plc-lib-recipe td small { font-family:var(--jp-ui-font-family); }
.plc-library th { text-align:left; padding:2px 8px 2px 0; }
.plc-library .plc-other td { font-weight:600; background:var(--jp-warn-color3, var(--jp-layout-color2)); }
.plc-library pre { margin:0 0 8px; padding:8px; overflow:auto; max-height:260px; background:var(--jp-layout-color2);
  font-size:var(--jp-code-font-size); line-height:1.4; }
.plc-library .plc-lib-buttons { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:8px; align-items:center; }
.plc-library .plc-lib-buttons button, .plc-library header button { padding:4px 10px; font:inherit; cursor:pointer; color:inherit;
  background:var(--jp-layout-color2); border:1px solid var(--jp-border-color1); border-radius:2px; }
.plc-library .plc-lib-buttons button.plc-main { background:var(--jp-brand-color1); border-color:var(--jp-brand-color1);
  color:var(--jp-ui-inverse-font-color1, white); }
.plc-library select { font:inherit; color:inherit; background:var(--jp-layout-color1); border:1px solid var(--jp-border-color1); padding:3px; }
.plc-library [role=status] { min-height:1.45em; line-height:1.45; overflow-wrap:anywhere; white-space:pre-line; max-height:200px; overflow:auto; }
.plc-library [role=status].plc-error { color:var(--jp-error-color0, var(--jp-error-color1)); }
.plc-library button:focus-visible { outline:2px solid var(--jp-brand-color1); outline-offset:-2px; }`;

  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter(c => c != null));
    return node;
  }

  /** Questions to the kernel of one notebook, over a channel of its own. */
  class Channel {
    constructor(kernel) { this.kernel = kernel; this.waiting = new Map(); this.next = 1; this.comm = null; }

    open() {
      if (this.comm && !this.comm.isDisposed) return;
      this.comm = this.kernel.createComm("plc-library");
      this.comm.onMsg = msg => {
        const { id, ok, result, error } = msg.content.data;
        const w = this.waiting.get(id);
        this.waiting.delete(id);
        if (w) ok ? w.resolve(result) : w.reject(new Error(error));
      };
      this.comm.onClose = () => this.close();
      this.comm.open({});
    }

    ask(op, args) {
      return new Promise((resolve, reject) => {
        this.open();
        const id = this.next++;
        this.waiting.set(id, { resolve, reject });
        this.comm.send({ ...args, op, id });
      });
    }

    /** restarted: by the user, so it will be back soon */
    close(restarted = false) {
      const waiting = [...this.waiting.values()];
      this.waiting.clear();
      this.comm = null;
      waiting.forEach(w => w.reject(Object.assign(new Error("The kernel does not answer. Restart it, then refresh the library"), { restarted })));
    }
  }

  async function activateLibrary(app, tracker, palette, restorer) {
    const [{ Widget }, { Dialog, showDialog, InputDialog, Notification }, { LabIcon, MenuSvg }] = await Promise.all([
      use("@lumino/widgets"), use("@jupyterlab/apputils"), use("@jupyterlab/ui-components")]);
    const channels = new WeakMap();
    const PARTS = [["standard", "Standard"], ["plcopen", "PLCopen"], ["user", "My blocks"], ["recipes", "Recipes"]];
    const closed = new Set();
    let against = null;                              // what recipes are compared with: null, "plc" or a version
    let data = null, open = null, query = "", loads = 0, busy = false;   // open: {part, name, info}

    document.head.append(el("style", { textContent: STYLE }));
    const search = el("input", { type: "search", placeholder: "Search blocks" });
    search.setAttribute("aria-label", "Search blocks");
    const save = el("button", { type: "button", textContent: "Save block from cell",
      title: "Save the function block, function, interface or type of the current cell to My blocks" });
    const refresh = el("button", { type: "button", textContent: "Refresh" });
    const status = el("div");
    status.setAttribute("role", "status");
    const body = el("div", { className: "plc-lib-body" });
    const widget = new Widget({ node: el("div", {}, el("header", {}, search,
      el("div", { className: "plc-lib-buttons", style: "margin:0" }, save, refresh), status), body) });
    widget.id = "plc-library";
    widget.addClass("plc-library");
    widget.title.icon = new LabIcon({ name: "plc-notebook:library", svgstr: ICON });
    widget.title.caption = "PLC Library";
    app.shell.add(widget, "left", { rank: 650 });
    restorer?.add(widget, "plc-library");

    const say = (text, error = false) => {
      status.textContent = text;
      status.classList.toggle("plc-error", error);
      if (text && !widget.isVisible) error ? Notification.error(text, { autoClose: 8000 }) : Notification.success(text, { autoClose: 4000 });
    };
    const panelNow = () => {
      const p = tracker.currentWidget;
      return p?.sessionContext.session?.kernel?.name === KERNEL ? p : null;
    };

    function ask(panel, op, args = {}) {
      const kernel = panel.sessionContext.session.kernel;
      let c = channels.get(kernel);
      if (!c) {
        c = new Channel(kernel);
        channels.set(kernel, c);
        kernel.statusChanged.connect((_, s) => { if (["restarting", "autorestarting", "dead"].includes(s)) c.close(s === "restarting"); });
      }
      return c.ask(op, args);
    }

    /** What the kernel must know about the notebook. */
    function cellsOf(panel) {
      const nb = panel.content, cell = nb.activeCell;
      const cells = [...nb.model.cells].map(c => ({ code: c.type === "code" && c.sharedModel.getMetadata("editable") !== false,
        source: c.sharedModel.getSource() }));
      const cursor = cell?.model.type === "code" && cell.editor ? cell.editor.getOffsetAt(cell.editor.getCursorPosition()) : 0;
      const s = cell?.model.type === "code" && cell.editor?.getSelection();
      const selected = s ? [s.start, s.end].map(p => cell.editor.getOffsetAt(p)).sort((a, b) => a - b) : [cursor, cursor];
      return { cells, active: nb.activeCellIndex, cursor, selected };
    }

    async function change(panel, r) {
      const nb = panel.content, model = nb.model.sharedModel;
      model.transact(() => {
        r.cells.forEach(c => nb.model.cells.get(c.index).sharedModel.setSource(c.source));
        [...r.added].reverse().forEach(a => model.insertCell(a.at, { cell_type: "code", source: a.source, metadata: {} }));
      });
      if (r.focus == null) return;
      nb.activeCellIndex = r.focus;
      const cell = nb.activeCell;
      await nb.scrollToItem(r.focus).catch(() => {});
      await cell.ready;
      nb.mode = "edit";
      const ranges = r.ranges.map(([a, b]) => ({ start: cell.editor.getPositionAt(a), end: cell.editor.getPositionAt(b) }));
      cell.editor.focus();
      // Typing now renames the block in both places. The first selection is the cursor: it must be in the code and not
      // in the declaration, or the next element would go to another place.
      if (ranges.length) cell.editor.setSelections(ranges.reverse());
    }

    /** One request at a time. Changes are refused if the notebook was edited while the kernel was working. */
    async function act(op, args = {}, editing = false) {
      const panel = panelNow();
      if (!panel) return;
      if (busy) return say("Still working on the last step. Please try again in a moment", true);
      busy = true;
      try {
        const context = cellsOf(panel);
        const slow = setTimeout(() => say("Waiting for the kernel. It may still be running a cell…"), 800);
        const r = await ask(panel, op, { ...args, ...context }).finally(() => clearTimeout(slow));
        if (editing) {
          if (panel.isDisposed || JSON.stringify(cellsOf(panel).cells) !== JSON.stringify(context.cells))
            throw new Error("The notebook has changed in the meantime. Please try again");
          await change(panel, r);
        } else {
          const part = r.part ?? "user";
          if (r.name) open = { part, name: r.name, version: r.version };
          closed.delete(part);
          await load();
        }
        say(r.message);
      } catch (e) {
        say(e.message, true);
      } finally {
        busy = false;
      }
    }

    async function load() {
      const panel = panelNow(), mine = ++loads;
      if (!panel) { data = null; draw(); return; }
      try {
        const d = await ask(panel, "list");
        if (mine !== loads) return;
        data = d;
        if (open && ["user", "recipes"].includes(open.part)) {
          const { part, version } = open, info = d[part].find(b => b.name.toUpperCase() === open.name.toUpperCase());
          open = info ? { part, name: info.name, info } : null;
          if (part === "recipes" && info && !info.error) {
            open.info = await ask(panel, "recipe_describe", { name: info.name, version: version ?? info.version, against }).catch(() => info);
            if (mine !== loads) return;
          }
        }
      } catch (e) {
        if (mine !== loads) return;
        data = null;
        if (e.restarted) setTimeout(() => { if (mine === loads) load(); }, 1500);
        else say(e.message, true);
      }
      draw();
    }

    const button = (text, onclick, main = false) => el("button", { type: "button", textContent: text, onclick, className: main ? "plc-main" : "" });

    function pins(title, list) {
      if (!list?.length) return null;
      return el("table", {}, el("caption", { textContent: title }), ...list.map(p =>
        el("tr", {}, el("td", { textContent: p.name }), el("td", { textContent: p.type }, p.text ? el("small", { textContent: p.text }) : null))));
    }

    async function newName(title, value, label = "Name") {
      const r = await InputDialog.getText({ title, text: value, label, okLabel: "OK" });
      return r.button.accept ? (r.value ?? "").trim() : null;
    }

    /** A recipe: its values, compared with the PLC or another version, and everything that can be done with it. */
    function recipeDetail(b) {
      const box = el("div", { className: "plc-lib-detail" }), name = b.name;
      const show = async version => {
        const panel = panelNow();
        if (!panel) return;
        try {
          const info = await ask(panel, "recipe_describe", { name, version, against });
          if (open?.name === name) { open.info = info; open.version = version; draw(); }
        } catch (e) { against = null; say(e.message, true); draw(); }
      };
      const choose = (label, value, options, change) => {
        const s = el("select", { onchange: async () => { await change(s.value); body.querySelector(`.plc-lib-detail select[aria-label="${label}"]`)?.focus(); } },
          ...options.map(([v, t]) => el("option", { value: v, textContent: t, selected: String(v) === String(value) })));
        s.setAttribute("aria-label", label);
        return s;
      };
      const newest = b.versions[0]?.version;
      box.append(el("div", { className: "plc-lib-buttons" }, choose("Version", b.version, b.versions.map(v => [v.version, `V${v.version}   ${v.date}`]),
        v => { if (String(against) === v) against = null; return show(Number(v)); })));
      if (b.error) box.append(el("p", { textContent: b.error }));
      if (b.description) box.append(el("p", { textContent: b.description }));
      if (!b.error) {
        box.append(el("div", { className: "plc-lib-buttons" }, "Compare with", choose("Compare with", against ?? "",
          [["", "nothing"], ["plc", "the PLC now"], ...b.versions.filter(v => v.version !== b.version).map(v => [v.version, `V${v.version}`])],
          v => { against = v === "plc" ? v : v ? Number(v) : null; return show(b.version); })));
        const rows = b.rows ?? b.items.map(i => ({ ...i, same: true })), text = Object.fromEntries(b.items.map(i => [i.name, i.text]));
        const other = rows.filter(r => !r.same).length;
        const head = b.rows ? el("tr", {}, ...["Variable", `V${b.version}`, b.against].map(t => el("th", { textContent: t }))) : null;
        box.append(el("table", { className: "plc-lib-recipe" }, head, ...rows.map(r => el("tr", { className: r.same ? "" : "plc-other" },
          el("td", {}, r.name, text[r.name] ? el("small", { textContent: text[r.name] }) : null), el("td", { textContent: r.value ?? "–" }),
          b.rows ? el("td", { textContent: (r.same ? "" : "≠ ") + (r.other ?? "–") }, r.problem ? el("small", { textContent: r.problem }) : null) : null))));
        if (b.rows) box.append(el("p", { textContent: other ? `${other} of ${rows.length} values are different` : "All values are the same" }));
      }
      const args = { name, version: b.version }, row = el("div", { className: "plc-lib-buttons" });
      if (!b.error) row.append(button("Load into PLC", () => act("recipe_load", args), true),
        button("Read from PLC…", async () => {
          const n = await newName("Save the present values of the PLC", name, "Recipe. The same name adds a version");
          if (n != null) act("recipe_read", { ...args, new: n });
        }));
      row.append(button("Edit", () => act("recipe_edit", args, true)));
      if (!b.error) {
        if (b.version !== newest) row.append(button(`Restore V${b.version}`, () => act("recipe_restore", args)));
        row.append(button("Copy…", async () => { const n = await newName(`Copy ${name} V${b.version}`, name + "_2"); if (n != null) act("recipe_copy", { ...args, new: n }); }),
          button("Rename…", async () => { const n = await newName(`Rename ${name}`, name); if (n != null && n !== name) act("recipe_rename", { ...args, new: n }); }));
      }
      row.append(button("Delete…", () => confirmDelete(name, b.versions.length, "your recipes", "Notebooks and dashboards that use it will show an error.", "recipe_delete", args)));
      box.append(row);
      return box;
    }

    async function confirmDelete(name, count, place, note, op, args) {
      const r = await showDialog({ title: `Delete ${name}?`,
        body: `This deletes ${count === 1 ? "its only version" : `all ${count} versions`} from ${place} and cannot be undone. ${note}`,
        buttons: [Dialog.cancelButton(), Dialog.warnButton({ label: "Delete" })], defaultButton: 0 });
      if (r.button.accept) act(op, args);
    }

    async function newRecipe() {
      const n = await newName("New recipe with the settings of the PLC", "Recipe_1");
      if (n != null) act("recipe_new", { new: n }, true);
    }

    function detail(part, b) {
      const box = el("div", { className: "plc-lib-detail" });
      const user = part === "user", name = b.name;
      if (user) {
        const versions = el("select", { onchange: async () => {
          const panel = panelNow();
          if (!panel) return;
          try {
            const info = await ask(panel, "describe", { name, version: Number(versions.value) });
            if (open?.name === name) { open.info = info; draw(); body.querySelector(".plc-lib-detail select")?.focus(); }
          } catch (e) { say(e.message, true); }
        } }, ...b.versions.map(v => el("option", { value: v.version, textContent: `V${v.version}   ${v.date}`, selected: v.version === b.version })));
        versions.setAttribute("aria-label", "Version");
        box.append(el("div", { className: "plc-lib-buttons" }, versions));
      }
      if (b.error) box.append(el("p", { textContent: b.error }));
      if (b.description) box.append(el("p", { textContent: b.description }));
      if (b.call) box.append(el("pre", { textContent: b.call }));
      const parts = [pins("Inputs", b.inputs), pins("Inputs and outputs", b.inouts), pins("Outputs", b.outputs)];
      if (b.result) parts.push(el("p", { textContent: "Result: " + b.result }));
      if (b.members?.length) parts.push(el("p", { textContent: (b.kind === "TYPE" ? "Values: " : "Members: ") + b.members.join(", ") }));
      if (b.needs?.length) parts.push(el("p", { textContent: "Uses: " + b.needs.join(", ") }));
      box.append(...parts.filter(Boolean));
      const args = { name, section: part, version: b.version };
      const row = el("div", { className: "plc-lib-buttons" });
      if (!b.error) row.append(button("Insert", () => act("insert", args, true), true));
      if (user) {
        if (!b.error) row.append(button(`Use V${b.version}`, () => act("use", args, true)));
        row.append(button("Edit", () => act("edit", args, true)),
          button("Copy…", async () => { const n = await newName(`Copy ${name} V${b.version}`, name + "_2"); if (n != null) act("copy", { ...args, new: n }); }),
          button("Rename…", async () => { const n = await newName(`Rename ${name}`, name); if (n != null && n !== name) act("rename", { ...args, new: n }); }),
          button("Delete…", () => confirmDelete(name, b.versions.length, "the library", "Notebooks that use it will no longer build.", "delete", args)));
      }
      box.append(row);
      const code = b.example ?? b.source;
      if (code) box.append(el("pre", { textContent: code, tabIndex: 0 }), el("div", { className: "plc-lib-buttons" },
        button(user ? "Copy source" : "Copy example", async () => {
          try { await navigator.clipboard.writeText(code); say("Copied"); } catch { say("The browser does not allow copying here", true); }
        })));
      return box;
    }

    function draw() {
      const focused = body.contains(document.activeElement) ? document.activeElement.dataset.key : null;
      const top = body.scrollTop;
      save.disabled = refresh.disabled = search.disabled = !data;
      if (!data) {
        body.replaceChildren(el("p", { className: "plc-lib-hint", textContent: panelNow() ? "The library could not be read. Run a cell or restart the kernel."
          : "Open a notebook with the kernel PLC (Structured Text)." }));
        if (panelNow()) refresh.disabled = false;
        return;
      }
      const q = query.trim().toUpperCase();
      const nodes = [];
      for (const [part, title] of PARTS) {
        const list = data[part].filter(b => !q || [b.name, b.group ?? "", b.description].some(t => t.toUpperCase().includes(q)));
        const shown = !!q || !closed.has(part);
        const head = el("button", { type: "button", onclick: () => { closed.has(part) ? closed.delete(part) : closed.add(part); draw(); } },
          el("span", { textContent: shown ? "▾" : "▸" }), el("span", { textContent: title }), el("span", { textContent: list.length }));
        head.dataset.key = part;
        head.setAttribute("aria-expanded", shown);
        nodes.push(el("h2", {}, head));
        if (!shown) continue;
        let group = null;
        for (const b of list) {
          if (b.group && b.group !== group) nodes.push(el("h3", { textContent: group = b.group }));
          const own = part === "user" || part === "recipes", isOpen = open?.part === part && open.name === b.name;
          const item = el("button", { type: "button", className: "plc-lib-item",
            onclick: () => { against = null; open = isOpen ? null : { part, name: b.name, info: b }; draw(); } }, b.name,
            own ? el("small", { textContent: b.error ? "  error" : `  V${b.version}` }) : null);
          item.dataset.key = part + "/" + b.name;
          item.setAttribute("aria-expanded", isOpen);
          nodes.push(item);
          if (isOpen) nodes.push(part === "recipes" ? recipeDetail(open.info ?? b) : detail(part, open.info ?? b));
        }
        if (part === "recipes" && !q) nodes.push(el("p", { className: "plc-lib-hint", textContent: list.length ? "Folder: plc-recipes, beside this notebook"
          : "Nothing here yet. New recipe makes a cell with the settings of the running PLC. Save recipe from cell keeps it here." }),
          el("div", { className: "plc-lib-buttons", style: "padding:0 12px" }, button("New recipe…", newRecipe), button("Save recipe from cell", () => act("recipe_save"))));
        if (part === "user" && !q) nodes.push(el("p", { className: "plc-lib-hint", title: data.folder, textContent: list.length
          ? "Folder: plc-library, beside this notebook"
          : "Nothing here yet. Click into a cell with a FUNCTION_BLOCK, FUNCTION, INTERFACE or TYPE, then press Save block from cell." }));
      }
      body.replaceChildren(...nodes);
      body.scrollTop = top;
      if (focused) [...body.querySelectorAll("[data-key]")].find(n => n.dataset.key === focused)?.focus({ preventScroll: true });
    }

    search.oninput = () => { query = search.value; draw(); };
    save.onclick = () => act("save");
    refresh.onclick = () => { say(""); load(); };
    let seen = null;                                 // the kernel whose library is shown
    const follow = () => {
      const kernel = panelNow()?.sessionContext.session.kernel ?? null;
      if (kernel === seen && (data || !kernel)) return;              // also when hidden: the menus use the same data
      seen = kernel;
      say("");
      load();
    };
    widget.onAfterShow = follow;
    const watched = new WeakSet();
    const watch = () => {
      const p = tracker.currentWidget;
      if (p && !watched.has(p)) {
        watched.add(p);
        p.sessionContext.kernelChanged.connect(() => follow());
        p.sessionContext.ready.then(follow, () => {});
      }
      follow();
    };
    tracker.currentChanged.connect(watch);
    watch();
    draw();

    // -- the same blocks as a menu in the notebook toolbar
    app.commands.addCommand(INSERT_BLOCK, {
      label: args => args.version ? `${args.name}   V${args.version}` : args.name ?? "Insert PLC block",
      mnemonic: args => args.key ?? -1,
      isEnabled: () => !!panelNow(),
      execute: args => {
        if (!args.name) throw new Error("Which block? This command needs section and name");
        return act("insert", { section: args.section, name: args.name, version: args.version ?? null }, true);
      }
    });

    /** Make sure that data belongs to this notebook. */
    async function ready(panel) {
      const kernel = panel.sessionContext.session?.kernel;
      if (!kernel) return false;
      if (kernel !== seen || !data) {
        seen = kernel;
        const slow = setTimeout(() => say("Waiting for the kernel. It may still be running a cell…"), 800);
        // Letters typed for the menu must not end up in the cell, but do not block the keyboard for long.
        const hold = e => { e.preventDefault(); e.stopImmediatePropagation(); };
        window.addEventListener("keydown", hold, true);
        const release = () => window.removeEventListener("keydown", hold, true);
        const limit = setTimeout(release, 1000);
        await load();
        release();
        clearTimeout(limit);
        clearTimeout(slow);
      }
      return !!data && panelNow() === panel;
    }

    const labelOfStatement = args => labelOf(data?.statements.find(s => s.id === args.id) ?? { label: "Insert statement" });
    app.commands.addCommand(INSERT_STATEMENT, {
      label: args => labelOfStatement(args).label,
      mnemonic: args => labelOfStatement(args).mnemonic,
      isEnabled: () => !!panelNow(),
      execute: args => {
        if (!args.id) throw new Error("Which statement? This command needs an id, for example if");
        return act("statement", { statement: args.id }, true);
      }
    });

    async function openStatementMenu(panel, byMouse = false) {
      if (!await ready(panel)) return;
      const maker = menuMaker(app, MenuSvg, STATEMENT_MENU), menu = maker.make();
      data.statements.forEach(s => maker.add(menu, { command: INSERT_STATEMENT, args: { id: s.id } }));
      openAt(menu, panel, "plc-statement-button", byMouse);
    }

    async function openLibraryMenu(panel, byMouse = false) {
      if (!await ready(panel)) return;
      const all = [], maker = menuMaker(app, MenuSvg, LIBRARY_MENU);
      const make = (label, key) => { const m = maker.make(label, key); all.push(m); return m; };
      const menu = make("Library", -1);
      for (const [part, title] of PARTS.slice(0, 3)) {
        const sub = make(title, 0), path = [maker.letter(title, 0)];
        if (part === "user") {
          // The oldest block chooses its letter first, so that a new block does not change the keys of the others.
          const blocks = data.user.filter(b => !b.error), age = b => b.versions.at(-1).date + b.name;
          const byAge = [...blocks].sort((x, y) => age(x) < age(y) ? -1 : 1);
          const keys = menuKeys(byAge.map(b => b.name), "a", true);              // a: Save Block from Cell
          blocks.forEach(b => maker.add(sub, { command: INSERT_BLOCK,
            args: { section: part, name: b.name, version: b.version, key: keys[byAge.indexOf(b)] } }, path));
          if (blocks.length) sub.addItem({ type: "separator" });
          maker.add(sub, { command: SAVE_BLOCK }, path);
        } else {
          const groups = [...new Set(data[part].map(b => b.group))], groupKeys = menuKeys(groups);
          groups.forEach((group, g) => {
            const m = make(group, groupKeys[g]), blocks = data[part].filter(b => b.group === group);
            const keys = menuKeys(blocks.map(b => b.name));
            blocks.forEach((b, i) => maker.add(m, { command: INSERT_BLOCK, args: { section: part, name: b.name, key: keys[i] } },
              [...path, maker.letter(group, groupKeys[g])]));
            sub.addItem({ type: "submenu", submenu: m });
          });
        }
        menu.addItem({ type: "submenu", submenu: sub });
      }
      menu.addItem({ type: "separator" });
      maker.add(menu, { command: SHOW_LIBRARY });
      openAt(menu, panel, "plc-library-button", byMouse, () => { all.forEach(m => m.dispose()); load(); });
    }

    // -- recipes as a menu in the notebook toolbar
    app.commands.addCommand(LOAD_RECIPE, { label: args => args.name ? `Load ${args.name}   V${args.version}` : "Load recipe into the PLC",
      mnemonic: args => args.key ?? -1, isEnabled: () => !!panelNow(),
      execute: args => {
        if (!args.name) throw new Error("Which recipe? This command needs a name");
        return act("recipe_load", { name: args.name, version: args.version ?? null });
      } });
    app.commands.addCommand(NEW_RECIPE, { label: "New Recipe…", mnemonic: 0, caption: "A new recipe with the settings of the running PLC",
      isEnabled: () => !!panelNow(), execute: newRecipe });
    app.commands.addCommand(SAVE_RECIPE, { label: "Save Recipe from Cell", mnemonic: 0, caption: "Save the recipe of this cell in the folder plc-recipes",
      isEnabled: () => !!panelNow(), execute: async () => { app.shell.activateById(widget.id); await act("recipe_save"); } });
    async function openRecipeMenu(panel, byMouse = false) {
      if (!await ready(panel)) return;
      const maker = menuMaker(app, MenuSvg, RECIPE_MENU), menu = maker.make();
      const list = data.recipes.filter(b => !b.error), keys = menuKeys(list.map(b => b.name), "nsm");       // n, s, m: the items below
      list.forEach((b, i) => maker.add(menu, { command: LOAD_RECIPE, args: { name: b.name, version: b.version, key: keys[i] < 0 ? -1 : keys[i] + 5 } }));
      if (list.length) menu.addItem({ type: "separator" });
      maker.add(menu, { command: NEW_RECIPE });
      maker.add(menu, { command: SAVE_RECIPE });
      maker.add(menu, { command: SHOW_LIBRARY, args: { recipes: true } });
      openAt(menu, panel, "plc-recipe-button", byMouse, () => load());
    }
    app.commands.addCommand(RECIPE_MENU, { label: "PLC Recipes…", caption: "Load, make or save a recipe",
      isEnabled: () => !!panelNow() && app.shell.currentWidget === tracker.currentWidget,
      execute: () => openRecipeMenu(panelNow()) });

    app.commands.addCommand(LIBRARY_MENU, { label: "Insert PLC Block…", caption: "Choose a block from the library",
      isEnabled: () => !!panelNow() && app.shell.currentWidget === tracker.currentWidget,
      execute: () => openLibraryMenu(panelNow()) });
    app.commands.addCommand(STATEMENT_MENU, { label: "Insert PLC Statement…", caption: "Choose IF, CASE, FOR, WHILE or REPEAT",
      isEnabled: () => !!panelNow() && app.shell.currentWidget === tracker.currentWidget,
      execute: () => openStatementMenu(panelNow()) });
    const addButtons = panel => {
      // In a cell, the editor would take Alt+L for itself (select the line). This works only while the menu has this shortcut.
      panel.node.addEventListener("keydown", e => {
        if (e.code !== "KeyL" || !e.altKey || e.ctrlKey || e.shiftKey || e.metaKey || !panelNow()) return;
        if (e.target.closest?.(".jp-DocumentSearch-overlay")) return;
        if (!app.commands.keyBindings.some(k => k.command === LIBRARY_MENU && k.keys.join() === "Alt L")) return;
        e.preventDefault();
        e.stopImmediatePropagation();
        app.commands.execute(LIBRARY_MENU);
      }, true);
      toolbarButton(app, Widget, panel, { name: "plcStatement", after: ["plcTemplate", "cellType"], className: "plc-statement-button",
        text: "Statement ▾", title: "Insert IF, CASE, FOR, WHILE or REPEAT", command: STATEMENT_MENU, open: openStatementMenu });
      toolbarButton(app, Widget, panel, { name: "plcLibrary", after: ["plcStatement", "plcTemplate", "cellType"],
        className: "plc-library-button", text: "Library ▾", title: "Insert a block from the library", command: LIBRARY_MENU,
        open: openLibraryMenu });
      toolbarButton(app, Widget, panel, { name: "plcRecipe", after: ["plcLibrary", "plcStatement", "plcTemplate", "cellType"],
        className: "plc-recipe-button", text: "Recipe ▾", title: "Load, make or save a recipe", command: RECIPE_MENU, open: openRecipeMenu });
    };
    tracker.forEach(addButtons);
    tracker.widgetAdded.connect((_, panel) => addButtons(panel));

    app.commands.addCommand(SHOW_LIBRARY, { label: args => args.recipes ? "Manage Recipes in Sidebar" : "Show Library Sidebar", mnemonic: args => args.recipes ? 0 : 5,
      caption: "PLC Library: descriptions, examples, your own blocks and recipes",
      execute: args => {
        app.shell.activateById(widget.id);
        search.focus();
        if (!args.recipes) return;
        closed.delete("recipes");
        draw();
        body.querySelector('[data-key="recipes"]')?.scrollIntoView();
      } });
    app.commands.addCommand(SAVE_BLOCK, { label: "Save Block from Cell", mnemonic: 1, caption: "Save the block of this cell to My blocks", isEnabled: () => !!panelNow(),
      execute: async () => { app.shell.activateById(widget.id); await act("save"); } });
    for (const command of [STATEMENT_MENU, LIBRARY_MENU, RECIPE_MENU, SHOW_LIBRARY, SAVE_BLOCK, NEW_RECIPE, SAVE_RECIPE]) palette?.addItem({ command, category: "PLC" });
  }

  // -- colours for Structured Text ---------------------------------------------------------------------------------------
  const wordSet = text => new Set(text.trim().split(/\s+/));
  const KEYWORDS = wordSet(`
    PROGRAM END_PROGRAM FUNCTION_BLOCK END_FUNCTION_BLOCK FUNCTION END_FUNCTION INTERFACE END_INTERFACE METHOD END_METHOD
    PROPERTY END_PROPERTY END_GET END_SET IMPLEMENTS EXTENDS PUBLIC PRIVATE PROTECTED INTERNAL ABSTRACT FINAL OVERRIDE THIS SUPER TYPE END_TYPE STRUCT END_STRUCT
    VAR VAR_INPUT VAR_OUTPUT VAR_IN_OUT VAR_TEMP VAR_STAT VAR_GLOBAL VAR_EXTERNAL END_VAR CONSTANT RETAIN PERSISTENT NON_RETAIN AT ARRAY OF
    IF THEN ELSIF ELSE END_IF CASE END_CASE FOR TO BY DO END_FOR WHILE END_WHILE REPEAT UNTIL END_REPEAT EXIT CONTINUE RETURN
    AND OR XOR NOT MOD CONFIGURATION END_CONFIGURATION END_RESOURCE END_DASHBOARD END_GROUP END_RECIPE END_NETWORK END_DEVICE END_SLAVE END_NODE END_SERVER
    BOOL BYTE WORD DWORD LWORD SINT USINT INT UINT DINT UDINT LINT ULINT REAL LREAL TIME LTIME STRING WSTRING
    DATE TOD DT TIME_OF_DAY DATE_AND_TIME R_EDGE F_EDGE`);
  // These are also allowed as names of variables, so their place decides.
  const COMMANDS = wordSet("CONNECT RUN STOP STEP RESET SHOW TRACE DASHBOARD USES GET SET LOAD RECIPE NETWORK CAPTURE");
  const INSIDE = {
    CONFIGURATION: { any: wordSet("RESOURCE ON TASK WITH INTERVAL PRIORITY SINGLE") },
    NETWORK: { first: wordSet("CONTROLLER DEVICE MASTER SLAVE MANAGER NODE CLIENT SERVER ONLINE"), any: wordSet("PROFINET ETHERCAT CANOPEN MODBUS"), option: wordSet("UPDATE WATCHDOG CYCLE BITRATE HEARTBEAT ID TIMEOUT") },
    DASHBOARD: { first: wordSet("GROUP BUTTON SWITCH LAMP VALUE INPUT SLIDER AXES STATES TREND MOTOR CONVEYOR PICKPLACE MIXER ENERGY COOLING RECIPES"),
      option: wordSet("COLOR ENABLE UNIT DECIMALS MIN MAX SECONDS SPEED POSITION COUNT TARGET HOME POINTS DEPTH SIZE PICK BOXX BOXZ GRIPPER HELD FEED EDIT LEVEL LABELS AGITATOR TEMPERATURE HEATER COOLER DRAIN"), value: wordSet("GREEN RED YELLOW BLUE GRAY") }
  };

  function colourOf(stream, state) {
    if (state.comment || stream.match("(*")) {
      state.comment = !stream.match(/^.*?\*\)/);
      if (state.comment) stream.skipToEnd();
      return "comment";
    }
    if (stream.eatSpace()) return null;
    if (stream.match("//")) { stream.skipToEnd(); return "comment"; }
    if (stream.match(/^\{[^}]*\}?/)) return "meta";
    if (stream.match(/^'(?:\$.|[^'$])*'?/)) return "string";
    if (stream.match(/^(?:LTIME|TIME|LT|T)#-?[\w.]+/i) || stream.match(/^(?:DATE_AND_TIME|TIME_OF_DAY|DATE|TOD|DT|D)#[\d:.-]+/i) || stream.match(/^(?:2|8|16)#[\da-f_]+/i) ||
        stream.match(/^%[IQM][XBWDL]?\d+(?:\.\d+)?/i) || stream.match(/^\d[\d_]*(?:\.\d[\d_]*)?(?:e[+-]?\d+)?/i)) return "number";
    const m = stream.match(/^[A-Za-z_]\w*/);
    if (!m) {
      if (stream.match(/^(?::=|=>|<>|<=|>=|\*\*|[-+*\/=<>&])/)) return "operator";
      stream.next();
      return null;
    }
    const word = m[0].toUpperCase(), before = stream.string.slice(0, stream.start), after = stream.string.slice(stream.pos);
    if (/\.\s*$/.test(before) && !/\.\.\s*$/.test(before)) return "variableName";      // counter.RESET
    if (word === "TRUE" || word === "FALSE") return "bool";
    const first = /(?:^|;)\s*$/.test(before) && !/^\s*(?::|\.|\[|\(|,|=)/.test(after);
    const here = INSIDE[state.region];
    if (KEYWORDS.has(word) || COMMANDS.has(word) && first) {
      if (INSIDE[word]) state.region = word;
      else if (INSIDE[word.slice(4)] && word.startsWith("END_")) state.region = null;
      return "keyword";
    }
    if (here?.any?.has(word) || here?.option?.has(word) && /^\s*:=/.test(after) || here?.value?.has(word) && /:=\s*$/.test(before) ||
        here?.first?.has(word) && /(?:^|;)\s*$/.test(before) || here?.first && word === "ON" && /'\s*$/.test(before)) return "keyword";
    return "variableName";
  }

  function activateColours(app, languages) {
    if (languages.findByName("structured-text")) return;
    languages.addLanguage({ name: "structured-text", displayName: "Structured Text", mime: "text/x-structured-text", extensions: ["st"],
      load: async () => {
        const { StreamLanguage, LanguageSupport } = await use("@codemirror/language");
        return new LanguageSupport(StreamLanguage.define({ name: "structured-text", token: colourOf,
          startState: () => ({ comment: false, region: null }), copyState: s => ({ ...s }),
          languageData: { commentTokens: { line: "//", block: { open: "(*", close: "*)" } } } }));
      } });
  }

  window._JUPYTERLAB = window._JUPYTERLAB ?? {};
  window._JUPYTERLAB["plc-notebook"] = {
    init: scope => { shared = scope; },
    get: async module => {
      if (module !== "./extension") throw new Error(`plc-notebook has no module ${module}`);
      const [{ INotebookTracker }, { ISettingRegistry }, { ICommandPalette }, { ILayoutRestorer },
        { IEditorLanguageRegistry }] = await Promise.all([
        use("@jupyterlab/notebook"), use("@jupyterlab/settingregistry"), use("@jupyterlab/apputils"), use("@jupyterlab/application"),
        use("@jupyterlab/codemirror")]);
      const templates = { id: ID, description: "Structured Text templates", autoStart: true,
        requires: [INotebookTracker, ISettingRegistry], optional: [ICommandPalette], activate };
      const library = { id: LIBRARY, description: "Library of PLC blocks", autoStart: true, requires: [INotebookTracker],
        optional: [ICommandPalette, ILayoutRestorer], activate: activateLibrary };
      const colours = { id: "plc-notebook:colours", description: "Colours for Structured Text", autoStart: true,
        requires: [IEditorLanguageRegistry], activate: activateColours };
      return () => ({ __esModule: true, default: [colours, templates, library] });
    }
  };
})();
