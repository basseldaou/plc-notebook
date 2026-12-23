"""Telegram viewer: what the stations of a virtual network send each other, and what every byte means."""
import asyncio
from pathlib import Path

import anywidget
import traitlets

from .runtime import RuntimeFault

POLL_S = 0.2
LIMIT = 300                                          # telegrams in one message


class Capture(anywidget.AnyWidget):
    _esm = Path(__file__).parent / "capture.js"
    _css = Path(__file__).parent / "capture.css"
    network = traitlets.Unicode().tag(sync=True)
    task = None

    def __init__(self, client, name):
        name = client.call("network", name=name)["name"]                   # raises for an unknown network
        super().__init__(network=name)
        self.client = client
        self.since, self.what, self.paused, self.again = 0, "news", False, True
        self.wake = asyncio.Event()
        self.on_msg(self._on_message)

    def _ask(self, op, **args):
        return self.client.call(op, name=self.network, **args)

    def _on_message(self, _widget, msg, _buffers):
        kind = msg.get("type")
        try:
            if kind == "ready":                      # a view was opened: send the telegrams again
                self.again = True
            elif kind == "what" and msg.get("what") in ("all", "news", "setup"):
                self.what, self.again = msg["what"], True
            elif kind == "pause":
                self.paused = bool(msg.get("on"))
            elif kind == "select":
                self.send({"type": "telegram", "view": msg.get("view"), **self._ask("telegram", number=int(msg["number"]))})
            elif kind == "plug":
                self._ask("plug", device=str(msg["device"]), on=bool(msg["on"]))
            elif kind == "save":
                self.send({"type": "file", "view": msg.get("view"), "name": f"{self.network}.pcap", "content": self._ask("pcap")})
        except RuntimeFault as e:
            self.send({"type": "error", "text": str(e)})
        except (KeyError, TypeError, ValueError):
            return                                   # not a message of our view
        self.wake.set()

    def start(self):
        self.task = asyncio.get_running_loop().create_task(self._poll())

    async def _poll(self):
        failed = False
        while True:
            try:
                again, what = self.again, self.what
                self.again = False
                if again:
                    self.since = 0
                since = self.since
                if self.paused and not again:
                    data = dict(rows=[], state=await asyncio.to_thread(self._ask, "network"))
                else:
                    data = await asyncio.to_thread(self._ask, "telegrams", since=since, what=what, limit=LIMIT)
                    if not self.again:
                        self.since = data["last"]
                if not self.again:                   # otherwise a view was opened meanwhile
                    self.send({"type": "data", "again": again, "what": what, "paused": self.paused, "rows": data["rows"], "state": data["state"]})
                if failed:
                    failed = False
                    self.send({"type": "error", "text": ""})
            except RuntimeFault as e:
                failed, self.again = True, True
                self.send({"type": "error", "text": str(e), "lost": True})
                await asyncio.sleep(1)
            try:
                await asyncio.wait_for(self.wake.wait(), POLL_S)
            except TimeoutError:
                pass
            self.wake.clear()

    def close(self):
        if self.task:
            self.task.cancel()
        super().close()
