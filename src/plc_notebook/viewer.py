"""Signal viewer: a live timing diagram fed by the runtime's cycle-exact recording."""
import asyncio
from pathlib import Path

import anywidget
import traitlets

from .runtime import RuntimeFault

POLL_S = 0.15
MAX_DEFAULT = 12


def default_signals(client, plc):
    """Inputs and outputs; for a program without addresses, its first variables."""
    rows = [r for r in client.call("snapshot", name=plc)["variables"] if not r["value"].startswith("[")]
    names = [r["name"] for r in rows if r["address"]] or [r["name"] for r in rows]
    if not names:
        raise RuntimeFault("The program has no variables to show")
    return names[:MAX_DEFAULT]


class SignalViewer(anywidget.AnyWidget):
    _esm = Path(__file__).parent / "viewer.js"
    _css = Path(__file__).parent / "viewer.css"
    plc = traitlets.Unicode().tag(sync=True)
    window = traitlets.List().tag(sync=True)

    def __init__(self, client, plc, names, since=0):
        # Raises for unknown names, before anything is displayed.
        data = client.call("trace", name=plc, signals={n: 0 for n in names})
        info = data["info"]
        # A stopped PLC has a finished test to show. The diagram stays there when the PLC goes on later.
        window = [since, info["time_ms"], data["epoch"]] if info["state"] != "RUN" and info["time_ms"] > since else []
        super().__init__(plc=plc, window=window)
        self.client = client
        self.wanted = dict.fromkeys(names, 0)
        self.epoch = None
        self.task = None
        self.wake = asyncio.Event()
        self.on_msg(self._on_message)

    def _on_message(self, _widget, msg, _buffers):
        kind = msg.get("type")
        if kind == "ready":                          # a view was opened: send the history again
            self.wanted = dict.fromkeys(self.wanted, 0)
            self.epoch = None
            self._send_names()
        elif kind == "add":
            name = str(msg.get("name", "")).strip()
            if name.upper() in {n.upper() for n in self.wanted}:
                return
            try:
                self.client.call("trace", name=self.plc, signals={name: 0})
                self.wanted[name] = -1               # -1: not received yet, so the view starts it afresh
            except RuntimeFault as e:
                self.send({"type": "error", "text": str(e), "brief": True})
        elif kind == "remove":
            self.wanted.pop(msg.get("name"), None)
        self.wake.set()

    def _send_names(self):
        try:
            rows = self.client.call("snapshot", name=self.plc)["variables"]
            self.send({"type": "names", "names": [r["name"] for r in rows if not r["value"].startswith("[")]})
        except RuntimeFault as e:
            self.send({"type": "error", "text": str(e)})

    def start(self):
        self.task = asyncio.get_running_loop().create_task(self._poll())

    async def _poll(self):
        failed = False
        while True:
            try:
                await asyncio.wait_for(self.wake.wait(), POLL_S)
            except TimeoutError:
                pass
            self.wake.clear()
            try:
                more = True
                while more:
                    asked, epoch = dict(self.wanted), self.epoch
                    data = await asyncio.to_thread(self.client.call, "trace", name=self.plc, signals=asked,
                                                   epoch=epoch)
                    if epoch != self.epoch:          # a view was opened meanwhile; ask again from the start
                        continue
                    more, self.epoch = data["more"], data["epoch"]
                    for s in data["signals"]:
                        if self.wanted.get(s["name"]) == asked[s["name"]]:
                            self.wanted[s["name"]] = s["next"]
                    self.send({"type": "data", **data})
                if failed:
                    failed = False
                    self._send_names()
                    self.send({"type": "error", "text": ""})
            except RuntimeFault as e:
                failed = True
                self.send({"type": "error", "text": str(e)})
                await asyncio.sleep(2)

    def close(self):
        if self.task:
            self.task.cancel()
        super().close()
