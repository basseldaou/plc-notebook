"""Jupyter kernel "PLC (Structured Text)": cells hold ST and plain online commands."""
import os
import re
import uuid
from dataclasses import asdict
from pathlib import Path

from ipykernel.ipkernel import IPythonKernel
from IPython.display import display

from . import __version__
from .engine import motion
from .engine.library import BUILTINS, STD_FBS
from .engine.parser import RESERVED
from .blocks import FOLDER, UserLibrary
from .client import Client
from .layout import KINDS
from .project import COMMANDS, CellError, Project, split_cell
from .recipe_book import FOLDER as RECIPE_FOLDER, RecipeBook
from .render import snapshot_text, status_html, table_html
from .runtime import RuntimeFault

_MOTION = {n for cls in motion.BLOCKS for n, _ in cls.SIG["inputs"] + cls.SIG["outputs"]}
_MOTION |= set(motion.ENUMS).union(*motion.ENUMS.values())
_WORDS = sorted(RESERVED | set(BUILTINS) | {s["text"] for s in STD_FBS.values()} | _MOTION | set(COMMANDS) |
                {"CONFIGURATION", "END_CONFIGURATION", "RESOURCE", "END_RESOURCE", "ON", "TASK", "WITH", "INTERVAL",
                 "PRIORITY", "SINGLE", "R_EDGE", "F_EDGE", "DATE", "TOD", "DT", "TIME_OF_DAY", "DATE_AND_TIME", "GET", "SET", "TRUE", "FALSE", "BOOL", "INT", "DINT", "REAL", "LREAL", "TIME", "STRING", "WORD",
                 "DWORD", "LWORD", "SINT", "USINT", "LINT", "ULINT", "BYTE", "UINT", "UDINT", "END_DASHBOARD", "GROUP", "END_GROUP", "COLOR", "ENABLE", "UNIT", "DECIMALS",
                 "SECONDS", "USES", "RECIPE", "END_RECIPE", "NETWORK", "END_NETWORK", "PROFINET", "CONTROLLER", "DEVICE", "END_DEVICE", "UPDATE", "WATCHDOG", "ONLINE",
                 "ETHERCAT", "MASTER", "SLAVE", "END_SLAVE", "CYCLE",
                 "CANOPEN", "MANAGER", "NODE", "END_NODE", "BITRATE", "HEARTBEAT", "ID",
                 "MODBUS", "CLIENT", "SERVER", "END_SERVER", "TIMEOUT"} | set(KINDS))


def _default_name(session):
    name = re.sub(r"\W+", "_", Path(session).stem, flags=re.ASCII).strip("_") if session else "PLC"
    return name if re.match(r"[A-Za-z_]", name) else f"PLC_{name}"


class PlcKernel(IPythonKernel):
    implementation = "plc_notebook"
    implementation_version = __version__
    banner = f"Virtual PLC {__version__}: IEC 61131-3 Structured Text"
    # labextension/extension.js colours the code. Without it, Pascal is the closest that JupyterLab has.
    language_info = {"name": "structured-text", "version": "3", "mimetype": "text/x-pascal",
                     "file_extension": ".st", "pygments_lexer": "delphi",
                     "codemirror_mode": {"name": "structured-text", "mime": "text/x-pascal"}}
    help_links = []

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        session = os.environ.get("JPY_SESSION_NAME", "")
        self.library = UserLibrary(FOLDER)           # Jupyter starts a kernel in the folder of the notebook
        self.recipes = RecipeBook(RECIPE_FOLDER)
        self.sent = []                               # networks that the runtime has from this notebook
        self.project = Project(_default_name(session), self.library)
        self.client = Client(session or f"notebook {uuid.uuid4().hex[:8]}")
        self.current = None                          # PLC that RUN, SHOW, ... act on
        self.panels = {}                             # cell id -> open panels and viewers
        if getattr(self, "comm_manager", None):      # not in the demo page
            self.comm_manager.register_target("plc-library", self._library_opened)

    def _library_opened(self, comm, _msg):
        """The library sidebar of JupyterLab asks through this channel."""
        from .librarian import Librarian
        librarian = Librarian(self.library.folder, self.recipes, self._ask_plc)

        def answer(msg):
            request = msg["content"]["data"]
            comm.send(dict(librarian.handle(request), id=request.get("id")))
        comm.on_msg(answer)

    # -- execution -------------------------------------------------------------------
    async def do_execute(self, code, silent, store_history=True, user_expressions=None, allow_stdin=False, **kwargs):
        count = self.shell.execution_count
        reply = {"status": "ok", "execution_count": count, "payload": [], "user_expressions": {}}
        if silent or not code.strip():
            return reply
        if store_history:
            self.shell.execution_count += 1
        cell_id = kwargs.get("cell_id")
        if cell_id in self.panels:
            for p in self.panels.pop(cell_id):
                p.close()
        try:
            chunks, commands = split_cell(code)
            self._declare(chunks, cell_id, f"In [{count}]")
            self.stepped_from = None                 # PLC time at which this cell began to step
            for cmd_group in _group_writes(commands):
                self._command(cmd_group, cell_id)
            names = {c.name for c in commands}
            if names & {"RUN", "STOP", "STEP", "RESET"} and not names & {"SHOW", "CONNECT", "TRACE", "DASHBOARD", "CAPTURE"}:
                info = self.client.call("read", name=self.current, paths=[])
                self._print(f"{info['name']}: {info['state']}, {info['cycles']} cycles")
        except (CellError, RuntimeFault) as e:
            return self._error(reply, "PLC", str(e))
        except Exception as e:
            self.log.exception("Cell failed")
            return self._error(reply, type(e).__name__, f"Internal error: {e}")
        return reply

    def _error(self, reply, name, text):
        content = {"ename": name, "evalue": text, "traceback": [f"\x1b[31m{text}\x1b[0m"]}
        self.send_response(self.iopub_socket, "error", content)
        return dict(reply, status="error", **content)

    def _print(self, text):
        self.send_response(self.iopub_socket, "stream", {"name": "stdout", "text": text + "\n"})

    def _declare(self, chunks, cell_id, label):
        owned = cell_id is not None and any(c.cell_id == cell_id for c in self.project.chunks)
        if not chunks and not owned:
            return
        program = lambda: [c.text for c in self.project.chunks if not c.recipe and not c.network]      # noqa: E731
        before = program()
        moved = self.project.update(chunks, cell_id, label)
        if moved:
            self._print(f"Replaces the declaration from another cell: {', '.join(moved)}")
        if program() == before and all(c.recipe or c.network for c in chunks):
            return self._tell_others(chunks)         # the program is the same as before
        source, origins, cfg = self.project.build()
        for where, text in self.project.warnings:    # only for the cell that was run
            if where == label:
                self._print(f"Warning: {text}")
        if not self.project.has_program():
            self._print("OK. Waiting for a PROGRAM before a PLC can be started.")
            return self._tell_others(chunks)
        info = self.client.call("download", name=cfg.name, source=source, origins=origins, cycle_ms=cfg.cycle_ms,
                                program=cfg.program, tasks=[asdict(t) for t in cfg.tasks])
        self.current = info["name"]
        what = "loaded" if info["changed"] else "unchanged"
        for name, version in self.project.uses.items():
            newest = self.library.newest(name)
            if newest > version and any(c.uses and c.uses[0] == name for c in chunks):
                self._print(f"This notebook uses {name} V{version}. V{newest} is in your library")
        self._print(f"OK. PLC {info['name']} {what}: {info['state']}, program {info['program']}, "
                    f"cycle {info['cycle_ms']} ms")
        self._tell_others(chunks)

    def _tell_others(self, chunks):
        self._tell_recipes(chunks)
        self._networks(chunks)

    # -- networks ------------------------------------------------------------------------
    def _networks(self, chunks):
        """Give the networks of this notebook to the runtime, if they have changed."""
        specs = self.project.networks
        if specs == self.sent and not any(c.network for c in chunks):
            return
        try:
            states = self.client.call("networks", networks=specs)
        except RuntimeFault:
            for c in [c for c in self.project.chunks if c.network and c in chunks]:
                self.project.chunks.remove(c)        # the runtime keeps the networks from before
            raise
        self.sent = specs
        own = {c.network["name"] for c in chunks if c.network}
        for net in (s for s in states if s["name"] in own):
            away = [s["name"] for s in [net["controller"], *net["devices"]] if not s["plc"]]
            self._print(f"OK. Network {net['name']} ({net['title']}): {net['controller']['role'].lower()} {net['controller']['name']}, "
                        f"{net['devices'][0]['role'].lower()}{'s' if len(net['devices']) > 1 else ''} {', '.join(d['name'] for d in net['devices'])}"
                        + (f". Waiting for PLC {', '.join(away)}: run its notebook as well" if away else ""))

    def _capture(self, name, cell_id):
        from .capture import Capture
        if name is None:
            if not self.project.networks:
                raise RuntimeFault("Which network? For example CAPTURE Line;")
            name = self.project.networks[0]["name"]
        viewer = Capture(self.client, name)
        display(viewer)
        viewer.start()
        self._keep(viewer, cell_id)

    # -- recipes -----------------------------------------------------------------------
    def _ask_plc(self, op, **args):
        return self.client.call(op, name=self._target(), **args)

    def _tell_recipes(self, chunks):
        """Say whether the recipes of this cell fit the PLC. It may still be the wrong one, so this is no error."""
        for recipe in (c.recipe for c in chunks if c.recipe):
            text = f"Recipe {recipe.name}: {_count(recipe)}"
            if self.current is None:
                self._print(f"{text}. Not checked yet, because there is no PLC")
                continue
            data = self._ask_plc("compare", items=recipe.writes())
            wrong = [r[2] for r in data["rows"] if r[2]]
            self._print(f"{text}. It does not fit PLC {data['info']['name']}:\n    " + "\n    ".join(wrong) if wrong
                        else f"{text}, fits PLC {data['info']['name']}")

    def _recipe(self, name, version=None):
        """-> (Recipe, where it comes from). Without a version, a recipe in a cell of the notebook has priority."""
        own = self.project.recipes.get(name.upper())
        if own and version is None:
            return own, "from this notebook"
        if version is None and not self.recipes.versions(name):
            have = [r.name for r in self.project.recipes.values()] + self.recipes.names()
            raise CellError(f"There is no recipe '{name}'. Available: {', '.join(dict.fromkeys(have)) or 'none'}")
        recipe, version = self.recipes.load(name, version)
        return recipe, f"V{version}"

    def _load(self, name, version):
        recipe, origin = self._recipe(name, version)
        try:
            self._ask_plc("write", items=recipe.writes())
        except RuntimeFault as e:
            raise RuntimeFault(f"Recipe {recipe.name} is not loaded, and no value was changed:\n{e}") from None
        self._print(f"Loaded recipe {recipe.name} ({origin}) into PLC {self.current}: {_count(recipe)}")

    def _target(self):
        if self.current is None:
            raise RuntimeFault("Not connected to a PLC. Use CONNECT, or run a cell with a PROGRAM first")
        return self.current

    def _command(self, group, cell_id):
        cmd = group[0]
        if cmd.name == "WRITE":
            self.client.call("write", name=self._target(), items=[c.args for c in group])
        elif cmd.name == "LOAD":
            self._load(*cmd.args)
        elif cmd.name == "CONNECT":
            self._connect(cmd.args[0] if cmd.args else None, cell_id)
        elif cmd.name == "CAPTURE":
            self._capture(cmd.args[0] if cmd.args else None, cell_id)
        elif cmd.name == "TRACE":
            self._trace(cmd.args, cell_id)
        elif cmd.name == "DASHBOARD":
            self._dashboard(cmd.args[0], cell_id)
        elif cmd.name == "SHOW":
            op = dict(op="read", paths=cmd.args) if cmd.args else dict(op="snapshot")
            snap = self.client.call(name=self._target(), **op)
            display({"text/plain": snapshot_text(snap),
                     "text/html": status_html(snap) + table_html(snap["variables"])}, raw=True)
        else:
            args = {"count": cmd.args[0]} if cmd.name == "STEP" else {}
            info = self.client.call("control", name=self._target(), action=cmd.name.lower(), **args)
            if cmd.name != "STEP":
                self.stepped_from = None
            elif self.stepped_from is None:
                self.stepped_from = info["time_ms"] - cmd.args[0] * info["cycle_ms"]
            if info["fault"]:
                f = info["fault"]
                raise RuntimeFault(f"PLC {info['name']} is in FAULT, cycle {f['scan']}, {f['where']}: {f['message']}\n"
                                   f"    {f['text']}")

    def _connect(self, name, cell_id):
        from .panel import Panel
        if name is None:
            name = self.current
        if name is None:
            plcs = self.client.call("list")
            if not plcs:
                raise RuntimeFault("There is no PLC yet. Run a cell with a PROGRAM here or in another notebook")
            name = plcs[0]["name"]
        self.current = self.client.call("snapshot", name=name)["name"]
        panel = Panel(self.client, self.current)
        display(panel.box)
        panel.start()
        self._keep(panel, cell_id)

    def _trace(self, names, cell_id):
        from .viewer import SignalViewer, default_signals
        plc = self._target()
        viewer = SignalViewer(self.client, plc, names or default_signals(self.client, plc),
                              self.stepped_from or 0)
        display(viewer)
        viewer.start()
        self._keep(viewer, cell_id)

    def _dashboard(self, layout, cell_id):
        from .dashboard import Dashboard
        if layout.plc:
            self.current = self.client.call("snapshot", name=layout.plc)["name"]
        board = Dashboard(self.client, self._target(), layout, self._recipe, self.recipes)
        display(board)
        board.start()
        self._keep(board, cell_id)

    def _keep(self, widget, cell_id):
        """Remember a live widget, so running its cell again or closing the kernel ends it."""
        self.panels.setdefault(cell_id or uuid.uuid4().hex, []).append(widget)

    # -- editor help -----------------------------------------------------------------
    def do_complete(self, code, cursor_pos):
        m = re.search(r"[A-Za-z_][\w.]*$", code[:cursor_pos])
        start = m.group() if m else ""
        names = set(re.findall(r"[A-Za-z_]\w*", code)) - {start}
        for c in self.project.chunks:
            names |= set(re.findall(r"[A-Za-z_]\w*", c.text))
        names |= set(self.library.names()) | set(self.recipes.names())
        if self.current:
            try:
                names |= {r["name"] for r in self.client.call("snapshot", name=self.current)["variables"]}
            except RuntimeFault:
                pass
        have = {n.upper() for n in names}
        names |= {w for w in _WORDS if w not in have}
        hits = sorted((n for n in names if n.upper().startswith(start.upper())), key=str.upper) if start else []
        return {"status": "ok", "matches": hits, "cursor_start": cursor_pos - len(start), "cursor_end": cursor_pos,
                "metadata": {}}

    def do_inspect(self, code, cursor_pos, detail_level=0, omit_sections=()):
        return {"status": "ok", "found": False, "data": {}, "metadata": {}}

    def do_is_complete(self, code):
        return {"status": "complete"}

    def do_shutdown(self, restart):
        for p in [p for group in self.panels.values() for p in group]:
            p.close()
        self.client.close()
        return super().do_shutdown(restart)


def _count(recipe):
    return f"{len(recipe.items)} value{'s' if len(recipe.items) != 1 else ''}"


def _group_writes(commands):
    """Neighbouring writes take effect together, between the same two PLC cycles."""
    groups = []
    for c in commands:
        if c.name == "WRITE" and groups and groups[-1][0].name == "WRITE":
            groups[-1].append(c)
        else:
            groups.append([c])
    return groups
