"""Runs plc-notebook inside a web page with Pyodide.

The PLC, the kernel, the panel, the signal viewer and the dashboard are the original modules. This file only stands
in for what a web page does not have: Jupyter, ipywidgets, sockets and threads.
"""
import asyncio
import contextlib
import itertools
import json
import os
import sys
import time
import traceback
import types
from html import escape

MAX_BATCH_S = 0.012                                  # keep the page responsive
MAX_LAG_S = 1.5                                      # later than this: cycles count as missed

host = None                                          # JavaScript function, receives JSON
kernels, widgets = {}, {}
current = None                                       # (notebook, cell) that is running


def tell(kind, **data):
    host(json.dumps(dict(data, kind=kind)))


def output(kind, **data):
    tell(kind, notebook=current[0], cell=current[1], **data)


# -- widgets -----------------------------------------------------------------------------
class _Trait:
    def __init__(self, default=None):
        self.default = default

    def tag(self, **_):
        return self

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, owner):
        return self if obj is None else obj.values.get(self.name, self.default)

    def __set__(self, obj, value):
        obj.change(self.name, value)


class Widget:
    view = "anywidget"
    ids = itertools.count(1)

    def __init__(self, **values):
        self.id, self.values, self.handlers, self.held = next(self.ids), {}, [], None
        widgets[self.id] = self
        for k, v in values.items():
            setattr(self, k, v)

    def change(self, name, value):
        if name in self.values and self.values[name] == value:
            return
        self.values[name] = value
        if self.held is None:
            tell("change", widget=self.id, values={name: value})
        else:
            self.held[name] = value

    @contextlib.contextmanager
    def hold_sync(self):
        self.held = {}
        try:
            yield
        finally:
            values, self.held = self.held, None
            tell("change", widget=self.id, values=values)

    def on_msg(self, handler):
        self.handlers.append(handler)

    def send(self, content):
        tell("message", widget=self.id, content=content)

    def receive(self, content):
        for h in self.handlers:
            h(self, content, [])

    def describe(self):
        return dict(id=self.id, view=self.view, values=self.values)

    def close(self):
        widgets.pop(self.id, None)
        tell("close", widget=self.id)


class AnyWidget(Widget):
    def describe(self):
        return dict(super().describe(), code=self._esm.name)


class _Control(Widget):
    value, options, description, placeholder = _Trait(""), _Trait(()), _Trait(""), _Trait("")

    def __init__(self, layout=None, icon=None, **values):
        self.observers, self.clicks = [], []
        super().__init__(**values)
        self.values["width"] = (layout or {}).get("width", "")

    def observe(self, handler, _name):
        self.observers.append(handler)

    def on_click(self, handler):
        self.clicks.append(handler)

    def change(self, name, value):
        old = self.values.get(name)
        super().change(name, value)
        if name == "value" and old != value:
            for h in self.observers:
                h({"new": value, "old": old})

    def receive(self, content):
        if content["type"] == "click":
            for h in self.clicks:
                h(self)
        else:
            self.values["value"] = content["value"]  # the page shows it already
            for h in self.observers:
                h({"new": content["value"]})


class _Box(Widget):
    def __init__(self, children):
        super().__init__()
        self.children = children

    def describe(self):
        return dict(super().describe(), children=[c.describe() for c in self.children])

    def close(self):
        for c in self.children:
            c.close()
        super().close()


def _module(name, **content):
    m = types.ModuleType(name)
    m.__dict__.update(content)
    sys.modules[name] = m


def _control(view):
    return type(view, (_Control,), {"view": view})


_module("traitlets", Dict=lambda: _Trait({}), List=lambda: _Trait([]), Unicode=lambda: _Trait(""))
_module("anywidget", AnyWidget=AnyWidget)
_module("ipywidgets", Layout=dict, **{n: _control(n) for n in ("Dropdown", "Button", "HTML", "Combobox", "Text")},
        **{n: type(n, (_Box,), {"view": n}) for n in ("HBox", "VBox")})


# -- Jupyter -----------------------------------------------------------------------------
def display(obj, raw=False):
    if raw:
        output("html", html=obj.get("text/html") or f"<pre>{escape(obj['text/plain'])}</pre>")
    else:
        output("widget", **{"widget": obj.describe()})


class _Kernel:
    iopub_socket = None

    def __init__(self):
        self.shell = types.SimpleNamespace(execution_count=1)
        self.log = types.SimpleNamespace(exception=lambda _text: traceback.print_exc())

    def send_response(self, _socket, kind, content):
        output("text", error=kind == "error", text=content["evalue"] if kind == "error" else content["text"])

    def do_shutdown(self, _restart):
        return {}


_module("ipykernel")
_module("ipykernel.ipkernel", IPythonKernel=_Kernel)
_module("IPython")
_module("IPython.display", display=display)


async def _to_thread(func, /, *args, **kwargs):
    return func(*args, **kwargs)

asyncio.to_thread = _to_thread

# -- PLC runtime -------------------------------------------------------------------------
from plc_notebook import runtime  # noqa: E402


class _CyclicTask:
    """Takes the place of the thread of a PLC or a network."""

    def __init__(self, target, **_):
        self.plc = target.__self__

    def start(self):
        run = self.network() if hasattr(self.plc, "poll") else self.run()
        self.task = asyncio.get_running_loop().create_task(run)

    async def network(self):
        while not self.plc.closed:
            await asyncio.sleep(max(0.004, min(self.plc.poll(), 50) / 1000))

    async def run(self):
        plc, due = self.plc, None
        while True:
            now = time.perf_counter()
            if not plc.running:
                due = None
            else:
                due = now if due is None else due
                period = plc.plc.cycle_ms / 1000
                missed = int((now - due) / period) if now - due > MAX_LAG_S else 0
                if missed:                           # as in PlcInstance._loop: timers follow real time
                    plc.overruns += missed
                    plc.plc.rt.now += missed * plc.plc.cycle_ms
                    due += missed * period
                while plc.running and due <= now and time.perf_counter() - now < MAX_BATCH_S:
                    plc._scan()
                    due += period
            await asyncio.sleep(0.004 if plc.running else 0.03)


from plc_notebook import network  # noqa: E402

runtime.threading = network.threading = types.SimpleNamespace(RLock=contextlib.nullcontext, Event=lambda: types.SimpleNamespace(
    set=lambda: None), Thread=_CyclicTask)
plcs = runtime.Runtime()


class Client:
    def __init__(self, owner):
        self.owner = plcs.clients[id(self)] = owner

    def call(self, op, **args):
        request = json.loads(json.dumps(dict(args, op=op)))
        try:
            return json.loads(json.dumps(plcs.handle(request, self.owner)))
        except runtime.RuntimeFault:
            raise
        except Exception as e:
            traceback.print_exc()
            raise runtime.RuntimeFault(f"Internal runtime error: {type(e).__name__}: {e}") from None

    def close(self):
        plcs.clients.pop(id(self), None)


_module("plc_notebook.client", Client=Client)
from plc_notebook.kernel import PlcKernel  # noqa: E402


# -- called by the page --------------------------------------------------------------------
async def run_cell(notebook, cell, code):
    """-> JSON: {ok, count}"""
    global current
    if notebook not in kernels:
        os.environ["JPY_SESSION_NAME"] = notebook
        kernels[notebook] = PlcKernel()
    current = (notebook, cell)
    try:
        reply = await kernels[notebook].do_execute(code, False, cell_id=cell)
    finally:
        current = None
    return json.dumps(dict(ok=reply["status"] == "ok", count=reply["execution_count"]))


def restart(notebook):
    """Forget the notebook and the PLCs it loaded."""
    if notebook in kernels:
        kernels.pop(notebook).do_shutdown(True)
    for name in [n for n, p in plcs.networks.items() if p.owner == notebook]:
        plcs.networks.pop(name).close()
    for name in [n for n, p in plcs.plcs.items() if p.owner == notebook]:
        plcs.plcs.pop(name).thread.task.cancel()


def receive(widget, content):
    if widget in widgets:
        widgets[widget].receive(json.loads(content))
