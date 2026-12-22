// JupyterLab extension: "Template" menu for notebooks with the PLC (Structured Text) kernel.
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

  async function activate(app, tracker, settingRegistry, palette) {
    const [{ NotebookActions }, { Menu, Widget }] = await Promise.all([use("@jupyterlab/notebook"), use("@lumino/widgets")]);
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
      const menu = new Menu({ commands: app.commands });
      templates().forEach(t => menu.addItem({ command: INSERT, args: { id: t.id } }));
      const before = document.activeElement;
      const button = panel.node.querySelector(".plc-template-button button");
      const visible = button?.getClientRects().length > 0;
      const r = (visible ? button : panel.content.activeCell?.node ?? panel.node).getBoundingClientRect();
      menu.aboutToClose.connect(() => {
        // Escape: give the focus back to the cell. A chosen template sets the focus itself.
        setTimeout(() => { if (document.activeElement === document.body) before?.focus?.(); menu.dispose(); }, 0);
      });
      menu.open(r.left, visible ? r.bottom : r.top);
      menu.activeIndex = 0;
    }

    app.commands.addCommand(OPEN, {
      label: "PLC Templates…",
      caption: "Choose a Structured Text template",
      isEnabled: active,
      execute: () => openMenu(tracker.currentWidget)
    });
    palette?.addItem({ command: OPEN, category: "PLC" });

    function addButton(panel) {
      const node = document.createElement("div");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "jp-ToolbarButtonComponent jp-mod-minimal jp-Button";
      button.setAttribute("aria-haspopup", "menu");
      button.style.cssText = "width:auto;padding:0 8px;color:var(--jp-ui-font-color1);font-size:var(--jp-ui-font-size1)";
      button.textContent = "Template ▾";
      const keys = () => {
        const b = app.commands.keyBindings.find(k => k.command === OPEN);
        return b ? ` (${b.keys.join(", ").replaceAll(" ", "+")})` : "";
      };
      button.onmouseenter = button.onfocus = () => { button.title = "Insert a Structured Text template" + keys(); };
      button.onclick = () => openMenu(panel);
      node.append(button);
      const widget = new Widget({ node });
      widget.addClass("plc-template-button");
      if (!panel.toolbar.insertAfter("cellType", "plcTemplate", widget)) panel.toolbar.addItem("plcTemplate", widget);
      const update = () => { const on = isPlc(panel); widget.setHidden(!on); panel.toggleClass(PANEL_CLASS, on); };
      panel.sessionContext.kernelChanged.connect(update);
      panel.sessionContext.ready.then(update);
      update();
    }
    tracker.forEach(addButton);
    tracker.widgetAdded.connect((_, panel) => addButton(panel));
  }

  window._JUPYTERLAB = window._JUPYTERLAB ?? {};
  window._JUPYTERLAB["plc-notebook"] = {
    init: scope => { shared = scope; },
    get: async module => {
      if (module !== "./extension") throw new Error(`plc-notebook has no module ${module}`);
      const [{ INotebookTracker }, { ISettingRegistry }, { ICommandPalette }] =
        await Promise.all([use("@jupyterlab/notebook"), use("@jupyterlab/settingregistry"), use("@jupyterlab/apputils")]);
      const plugin = { id: ID, description: "Structured Text templates", autoStart: true,
        requires: [INotebookTracker, ISettingRegistry], optional: [ICommandPalette], activate };
      return () => ({ __esModule: true, default: plugin });
    }
  };
})();
