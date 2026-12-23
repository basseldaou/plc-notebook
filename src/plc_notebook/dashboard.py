"""Dashboard widget: shows the layout of a DASHBOARD cell and passes the operator's actions to the PLC."""
import asyncio
import time
from pathlib import Path

import anywidget
import traitlets

from .engine.library import PRIM_INT
from .layout import KINDS, MEMBERS
from .project import CellError
from .runtime import RuntimeFault

POLL_S = 0.05
MIN_PRESS_S = 0.05                                   # shortest press of a button
SEEN_CYCLES, SEEN_S = 2, 2.0                         # the PLC has seen a press after 2 cycles; longest wait for them
MAX_POINTS = 16
RECIPE_POLLS = 6                                     # recipes are compared less often than values are read
_NUMBERS = {*PRIM_INT, "REAL", "LREAL"}


def _fits(needs, ts):
    if needs == "AXIS_REF":
        return ts == "FB:AXIS_REF"
    if needs == "number":
        return ts in _NUMBERS
    if needs == "motor":
        return ts == "BOOL" or ts in _NUMBERS
    if needs == "BOOL":
        return ts == "BOOL"
    return bool(ts) and not ts.startswith(("FB:", "ITF:", "ARRAY"))


class Dashboard(anywidget.AnyWidget):
    _esm = Path(__file__).parent / "dashboard.js"
    _css = Path(__file__).parent / "dashboard.css"
    layout_data = traitlets.Dict().tag(sync=True)

    def __init__(self, client, plc, layout, find_recipe=None, recipe_book=None):
        self.client, self.plc = client, plc
        self.book = recipe_book                      # where the operator's recipes are saved
        self.recipes = {}                            # RECIPES -> {shown name: (Recipe, where it comes from)}
        self.tasks, self.queue = [], asyncio.Queue()
        self.pressed = {}                            # BUTTON -> time of the press
        self.changed = {}                            # BUTTON -> cycle count at its last change
        self.actions = 0                             # counts writes, to recognize outdated values
        # Raises for wrong variables, before anything is displayed.
        self.paths, index = [], {}

        def ref(path):
            key = path.upper()
            if key not in index:
                index[key] = len(self.paths)
                self.paths.append(path)
            return index[key]

        self.elements = []
        for e in layout.elements:
            out = dict(kind=e["kind"], text=e["text"], names=e["names"], options=dict(e["options"]))
            if e["kind"] == "RECIPES":
                self.recipes[len(self.elements)] = self._find_recipes(e, find_recipe)
                out["recipes"] = self._shown(len(self.elements))
            else:
                self._check(e, e["names"], KINDS[e["kind"]].needs)
            for option, kind in KINDS[e["kind"]].options.items():
                if kind in ("variable", "signal") and option.lower() in out["options"]:
                    path = out["options"][option.lower()]
                    self._check(e, [path], "BOOL" if kind == "variable" else "number")
                    out["options"][option.lower()] = ref(path)
                elif kind == "points" and option.lower() in out["options"]:
                    out["options"][option.lower()] = [[i, ref(p)] for i, p in self._points(e, out["options"][option.lower()])]
            if len(out["options"].get("boxx", ())) != len(out["options"].get("boxz", ())):
                raise RuntimeFault(f"DASHBOARD line {e['line']}: BOXX and BOXZ need the same number of places")
            members = MEMBERS.get(e["kind"])
            out["refs"] = [] if e["kind"] == "RECIPES" else [[ref(f"{n}.{m}") for m in members] if members else ref(n) for n in e["names"]]
            self.elements.append(out)
        ids = iter(range(len(self.elements)))
        groups = [{"title": g["title"], "elements": [next(ids) for _ in g["elements"]]} for g in layout.groups]
        super().__init__(layout_data=dict(title=layout.title, plc=plc, groups=groups, elements=self.elements))
        self.on_msg(self._on_message)

    def _find_recipes(self, e, find):
        """A recipe that does not fit is refused here, not by the operator."""
        found = {}
        for name, version in zip(e["names"], e["versions"]):
            try:
                recipe, origin = self._newest(name) if "edit" in e["options"] and self.book.versions(name) else find(name, version)
            except CellError as err:
                raise RuntimeFault(f"DASHBOARD line {e['line']}: {err}") from None
            rows = self.client.call("compare", name=self.plc, items=recipe.writes())["rows"]
            wrong = [r[2] for r in rows if r[2]]
            if wrong:
                raise RuntimeFault(f"DASHBOARD line {e['line']}: recipe {recipe.name} does not fit PLC {self.plc}:\n    "
                                   + "\n    ".join(wrong))
            found[f"{recipe.name} V{version}" if version else recipe.name] = recipe, origin
        return self._saved(found) if "edit" in e["options"] else found

    def _newest(self, name):
        recipe, version = self.book.load(name)
        return recipe, f"V{version}"

    def _saved(self, shown):
        """The newest saved version of every recipe, and also the recipes made on a dashboard: those with the same variables."""
        if not shown:
            return {}
        same = {i.path.upper() for i in next(iter(shown.values()))[0].items}
        now = dict(shown)
        for name in self.book.names():
            try:
                recipe, origin = self._newest(name)
            except CellError:
                continue                             # a damaged file; the library sidebar names the error
            key = next((k for k in shown if k.upper() == name.upper()), None)
            if key or {i.path.upper() for i in recipe.items} == same:
                now[key or recipe.name] = recipe, origin
        return {k: v for k, v in now.items() if not v[1].startswith("V") or self.book.versions(k)}      # some may be deleted

    def _shown(self, element):
        """What the page needs to show the recipes"""
        return [dict(name=name, origin=origin, items=[[i.path, i.value, i.text] for i in recipe.items])
                for name, (recipe, origin) in self.recipes[element].items()]

    async def _allowed(self, e, option):
        """The page may be a moment behind the PLC, so ask again."""
        ref = e["options"].get(option)
        if ref is not None:
            row = (await asyncio.to_thread(self.client.call, "values", name=self.plc, paths=[self.paths[ref]]))["rows"][0]
            if not row[1]:
                raise RuntimeFault(f"{e['text']}: not possible while {self.paths[ref]} is FALSE")

    async def _edit(self, i, msg):
        """Save the values that the operator has entered: as a new version, or as a new recipe. The PLC keeps its values."""
        e, new = self.elements[i], str(msg["name"]).strip()
        if "edit" not in e["options"]:
            raise ValueError("not an editor")
        await self._allowed(e, "edit")
        recipe, _ = self.recipes[i][msg["base"]]
        values = {str(k).upper(): str(v).strip() for k, v in msg["values"].items()}
        if msg.get("new") and any(k.upper() == new.upper() for k in self.recipes[i]):
            raise CellError(f"There already is a recipe {new}")
        items = [[p.path, values.get(p.path.upper(), p.value)] for p in recipe.items]
        rows = (await asyncio.to_thread(self.client.call, "compare", name=self.plc, items=items))["rows"]
        wrong = [r[2] for r in rows if r[2]]
        if wrong:
            raise CellError("\n".join(wrong))
        name, version, is_new = await asyncio.to_thread(self.book.edit, recipe, new, values)
        await self._send_recipes()
        return name, f"Saved {name} V{version}. Press Load to use it" if is_new else f"{name} V{version} is unchanged"

    def _points(self, e, path):
        """[(index, "Points[1]"), ...] of an array of numbers"""
        try:
            ts, _, text = self.client.call("values", name=self.plc, paths=[path])["rows"][0]
        except RuntimeFault as err:
            raise RuntimeFault(f"DASHBOARD line {e['line']}: {err}") from None
        bounds, _, element = text.partition(" ")
        if ts != "ARRAY" or element not in _NUMBERS:
            raise RuntimeFault(f"DASHBOARD line {e['line']}: {path} must be an ARRAY of numbers")
        first, last = map(int, bounds.split(".."))
        if last - first >= MAX_POINTS:
            raise RuntimeFault(f"DASHBOARD line {e['line']}: {path} has more than {MAX_POINTS} positions")
        return [(i, f"{path}[{i}]") for i in range(first, last + 1)]

    def _check(self, e, names, needs):
        for n in names:
            try:
                ts = self.client.call("values", name=self.plc, paths=[n])["rows"][0][0]
            except RuntimeFault as err:
                raise RuntimeFault(f"DASHBOARD line {e['line']}: {err}") from None
            if not _fits(needs, ts):
                what = {"number": "a number", "value": "a single value, not a block or an array",
                        "motor": "a BOOL or a number"}.get(needs, f"of type {needs}")
                raise RuntimeFault(f"DASHBOARD line {e['line']}: {n} must be {what}, but it is {ts.split(':')[-1]}")

    # -- operator actions --------------------------------------------------------------
    def _on_message(self, _widget, msg, _buffers):
        self.queue.put_nowait(msg)

    async def _work(self):
        """Carry out the operator's actions one after the other."""
        while True:
            msg = await self.queue.get()
            try:
                await self._act(msg)
            except (RuntimeFault, CellError) as err:
                self.send({"type": "error", "text": str(err)})
            except (KeyError, IndexError, TypeError, ValueError):
                continue                             # not a message of our view
            if "id" in msg:
                self.send({"type": "written", "element": msg.get("element"), "id": msg["id"], "view": msg.get("view")})

    async def _act(self, msg):
        if msg["type"] == "control":
            if msg["action"] in ("run", "reset"):
                self.actions += 1
                await asyncio.to_thread(self.client.call, "control", name=self.plc, action=msg["action"])
            return
        i = int(msg["element"])
        e = self.elements[i]
        if msg["type"] == "edit":
            answer = {"type": "edited", "element": i, "view": msg.get("view"), "ok": False}
            try:
                name, text = await self._edit(i, msg)
                answer.update(ok=True, name=name, text=text)
            except (RuntimeFault, CellError, OSError) as err:
                answer["text"] = str(err)
            self.send(answer)
            return
        value = msg["value"]
        if e["kind"] == "RECIPES":
            await self._allowed(e, "enable")
            recipe, _ = self.recipes[i][value]
            self.actions += 1
            await asyncio.to_thread(self.client.call, "write", name=self.plc, items=recipe.writes())
            await self._send_recipes()
            return
        if e["kind"] in ("BUTTON", "SWITCH"):
            text = "TRUE" if value else "FALSE"
        elif e["kind"] in ("INPUT", "SLIDER"):
            text = str(value)
        else:
            raise ValueError("not an operating element")
        if e["kind"] == "BUTTON":
            if value:
                self.pressed[i] = time.monotonic()
            elif i in self.pressed:
                await asyncio.sleep(max(0.0, self.pressed[i] + MIN_PRESS_S - time.monotonic()))
            await self._seen(i)
        self.actions += 1
        await asyncio.to_thread(self.client.call, "write", name=self.plc, items=[[e["names"][0], text]])
        if e["kind"] == "BUTTON":
            self.changed[i] = (await self._info())["cycles"]
            if not value:
                self.pressed.pop(i, None)

    async def _info(self):
        return (await asyncio.to_thread(self.client.call, "values", name=self.plc, paths=[]))["info"]

    async def _seen(self, i):
        """Wait until the program has seen the last change of a button, also when the PLC is late."""
        end = time.monotonic() + SEEN_S
        while i in self.changed and time.monotonic() < end:
            info = await self._info()
            if info["state"] != "RUN" or not 0 <= info["cycles"] - self.changed[i] < SEEN_CYCLES:
                break                                # seen, or a new program counts from 0 again
            await asyncio.sleep(0.01)

    # -- live values -------------------------------------------------------------------
    def start(self):
        loop = asyncio.get_running_loop()
        self.tasks = [loop.create_task(self._poll()), loop.create_task(self._work())]

    async def _send_recipes(self):
        """The recipes, and what the PLC has instead of each: [[present value, same, problem], ...]"""
        for i in self.recipes:
            if "edit" in self.elements[i]["options"]:
                self.recipes[i] = await asyncio.to_thread(self._saved, self.recipes[i])
            states = [(await asyncio.to_thread(self.client.call, "compare", name=self.plc, items=r.writes()))["rows"]
                      for r, _ in list(self.recipes[i].values())]
            self.send({"type": "recipes", "element": i, "recipes": self._shown(i), "states": states})

    async def _poll(self):
        failed, count = False, 0
        while True:
            try:
                actions = self.actions
                data = await asyncio.to_thread(self.client.call, "values", name=self.plc, paths=self.paths)
                if actions == self.actions:          # nothing was written meanwhile
                    self.send({"type": "data", "info": data["info"], "values": [[r[1], r[2]] for r in data["rows"]]})
                if failed:
                    failed = False
                    self.send({"type": "error", "text": ""})
                if count % RECIPE_POLLS == 0:
                    await self._send_recipes()
                count += 1
                await asyncio.sleep(POLL_S)
            except RuntimeFault as err:
                failed = True
                self.send({"type": "error", "text": str(err), "lost": True})
                await asyncio.sleep(1)

    def close(self):
        for t in self.tasks:
            t.cancel()
        for i in self.pressed:                       # never leave a button pressed
            try:
                self.client.call("write", name=self.plc, items=[[self.elements[i]["names"][0], "FALSE"]])
            except RuntimeFault:
                pass
        self.pressed = {}
        super().close()
