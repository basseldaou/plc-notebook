"""Connection panel: choose a PLC, run/stop/step/reset it, watch and write variables."""
import asyncio
from html import escape
from pathlib import Path

import anywidget
import ipywidgets as w
import traitlets

from .render import status_html
from .runtime import RuntimeFault

REFRESH_S = 0.25


class VariableTable(anywidget.AnyWidget):
    _esm = Path(__file__).parent / "table.js"
    _css = Path(__file__).parent / "table.css"
    plc = traitlets.Unicode().tag(sync=True)
    rows = traitlets.List().tag(sync=True)


class Panel:
    def __init__(self, client, name):
        self.client, self.name = client, name
        self.task = None
        self._updating = False
        self.select = w.Dropdown(options=[name], value=name, description="PLC", layout=w.Layout(width="260px"))
        self.select.observe(self._on_select, "value")
        buttons = []
        for text, icon, action in (("Run", "play", "run"), ("Stop", "stop", "stop"),
                                   ("Step", "step-forward", "step"), ("Reset", "refresh", "reset")):
            b = w.Button(description=text, icon=icon, layout=w.Layout(width="90px"))
            b.on_click(lambda _, a=action: self._do("control", action=a))
            buttons.append(b)
        self.status, self.table, self.message = w.HTML(), VariableTable(), w.HTML()
        self.table.on_msg(self._on_table)
        self.actions = 0                             # counts the user's actions, to recognize outdated snapshots
        self.var = w.Combobox(placeholder="Variable", layout=w.Layout(width="220px"))
        self.value = w.Text(placeholder="Value, e.g. TRUE or T#5s", layout=w.Layout(width="200px"))
        write = w.Button(description="Write", icon="pencil", layout=w.Layout(width="90px"))
        write.on_click(lambda _: self._write())
        self.box = w.VBox([w.HBox([self.select, *buttons]), self.status,
                           w.HBox([self.var, self.value, write]), self.message, self.table])
        self._show(client.call("snapshot", name=name), client.call("list"))

    # -- user actions ----------------------------------------------------------------
    def _on_select(self, change):
        if not self._updating and change["new"]:
            self.name = change["new"]
            self.message.value = ""
            self._do("snapshot")

    def _on_table(self, _widget, msg, _buffers):
        """A checkbox was clicked."""
        if msg.get("type") != "write":
            return
        if msg["plc"] == self.name:                  # not when another PLC was chosen meanwhile
            self._do("write", items=[[msg["name"], "TRUE" if msg["value"] else "FALSE"]])
        self.table.send({"type": "written", "name": msg["name"], "view": msg["view"], "id": msg["id"]})

    def _write(self):
        path, text = self.var.value.strip(), self.value.value.strip()
        if not path or not text:
            self._say("Enter a variable and a value")
            return
        self._do("write", items=[[path, text]])

    def _do(self, op, **args):
        self.actions += 1
        try:
            self.client.call(op, name=self.name, **args)
            self._say("")
            self._show(self.client.call("snapshot", name=self.name), None)
        except RuntimeFault as e:
            self._say(str(e))

    def _say(self, text):
        self.message.value = f"<span style='color:#c0272d'>{escape(text)}</span>" if text else ""

    # -- live view -------------------------------------------------------------------
    def _show(self, snap, plcs):
        self.status.value = status_html(snap)
        keys = ("name", "type", "value", "address", "writable", "on")
        with self.table.hold_sync():
            self.table.plc = snap["name"]
            self.table.rows = [{k: r[k] for k in keys if k in r} for r in snap["variables"]]
        names = tuple(r["name"] for r in snap["variables"])
        if self.var.options != names:
            self.var.options = names
        if plcs is not None:
            options = tuple(p["name"] for p in plcs)
            if self.select.options != options and self.name in options:
                self._updating = True
                try:
                    self.select.options = options
                    self.select.value = self.name
                finally:
                    self._updating = False

    def start(self):
        self.task = asyncio.get_running_loop().create_task(self._refresh())

    async def _refresh(self):
        tick = 0
        while True:
            await asyncio.sleep(REFRESH_S)
            tick += 1
            name, actions = self.name, self.actions
            try:
                snap = await asyncio.to_thread(self.client.call, "snapshot", name=name)
                plcs = await asyncio.to_thread(self.client.call, "list") if tick % 8 == 0 else None
                if name == self.name and actions == self.actions:   # nothing written or switched meanwhile
                    self._show(snap, plcs)
            except RuntimeFault as e:
                self._say(str(e))
                await asyncio.sleep(2)

    def close(self):
        if self.task:
            self.task.cancel()
        self.box.close()
