"""The demo page: up to date, and its notebooks run in the layer that replaces Jupyter."""
import ast
import hashlib
import json
import subprocess
import sys
import unittest

import helpers

sys.path.insert(0, str(helpers.ROOT / "demo"))
import build  # noqa: E402

RUN = """
import asyncio, json, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import browser
events = []
browser.host = lambda text: events.append(json.loads(text))

async def main():
    report = {}
    for book in json.load(sys.stdin):
        order = book.get("order") or range(len(book["cells"]))
        for i in order:
            cell = book["cells"][i]
            if cell["type"] == "code":
                await browser.run_cell(book["name"], f"{book['name']}-{i}", cell["source"])
        await asyncio.sleep(0.1)
        report[book["name"]] = dict(errors=[e["text"] for e in events if e["kind"] == "text" and e["error"]],
                                    html="".join(e["html"] for e in events if e["kind"] == "html"),
                                    boards=[e["widget"]["id"] for e in events if e["kind"] == "widget" and
                                            e["widget"].get("code") == "dashboard.js"],
                                    messages=sum(e["kind"] == "message" for e in events))
        events.clear()
        if book["name"] == "motor":                 # operate the dashboard as the page does
            board = report["motor"]["boards"][0]
            for value in (True, False):
                browser.receive(board, json.dumps(dict(type="write", element=0, value=value, id=1, view="v")))
            await asyncio.sleep(0.4)
            report["motor"]["running"] = browser.Client("t").call("read", name="MotorDemo", paths=["q_bMotor"])["variables"]
        events.clear()
        if book["name"] == "12_profinet_capper":     # the network of the notebook before now finds its device
            await asyncio.sleep(1.5)
            net = browser.Client("t").call("network", name="Line")
            report[book["name"]]["online"] = net["devices"][0]["online"]
            browser.restart("11_profinet_filler")
        if book["name"] == "15_ethercat_rewinder":
            await asyncio.sleep(1.5)
            net = browser.Client("t").call("network", name="Web")
            report[book["name"]]["online"] = all(d["online"] for d in net["devices"])
            browser.restart("13_ethercat_winder")
            browser.restart("14_ethercat_unwinder")
        if book["name"] == "18_canopen_tank":
            await asyncio.sleep(1.5)
            net = browser.Client("t").call("network", name="Water")
            report[book["name"]]["online"] = all(d["online"] for d in net["devices"])
            browser.restart("16_canopen_station")
            browser.restart("17_canopen_pump")
        if book["name"] == "21_modbus_battery":
            await asyncio.sleep(1.5)
            net = browser.Client("t").call("network", name="Energy")
            report[book["name"]]["online"] = all(d["online"] for d in net["devices"])
            browser.restart("19_modbus_home")
            browser.restart("20_modbus_meter")
        if book["name"] not in ("01_conveyor", "11_profinet_filler", "13_ethercat_winder", "14_ethercat_unwinder", "16_canopen_station", "17_canopen_pump",
                                "19_modbus_home", "20_modbus_meter"):      # the next notebook needs these
            browser.restart(book["name"])
    report["left"] = [p["name"] for p in browser.Client("t").call("list")]
    print(json.dumps(report))
asyncio.run(main())
"""


class DemoPage(unittest.TestCase):
    def test_page_is_up_to_date(self):
        mark = f'<meta name="sources" content="{build.digest()}">'
        for page in (build.WEBSITE, build.SINGLE):
            self.assertIn(mark, page.read_text(encoding="utf-8"), f"{page.name} is outdated. See demo/build.py")
        version = hashlib.sha256(build.LIBRARY_FILE.read_bytes()).hexdigest()[:12]
        self.assertIn(f"python.zip?v={version}", build.WEBSITE.read_text(encoding="utf-8"))

    def test_library_has_every_module(self):
        """The page loads only the modules of the list. On this computer all others exist too, so no other test would notice."""
        listed = {n.removesuffix(".pyc").removesuffix("/__init__").replace("/", ".") for n in build.read(build.DEMO / "python_modules.txt").split()}
        listed |= {"sys", "os", "math", "time", "itertools", "plc_notebook"}                  # already in the page, or the package itself
        elsewhere = {"IPython.display", "anywidget", "ipykernel.ipkernel", "ipywidgets", "jupyter_core.paths", "traitlets", "fcntl", "msvcrt",
                     "plc_notebook.kernel"}                                                   # only used in Jupyter
        for name, source in build.package_files().items():
            used = set()
            for n in ast.walk(ast.parse(source)):
                if isinstance(n, ast.Import):
                    used |= {a.name for a in n.names}
                elif isinstance(n, ast.ImportFrom) and not n.level:
                    used.add(n.module)
            self.assertEqual(used - listed - elsewhere, set(), name)

    def test_all_notebooks_run(self):
        books = build.notebooks()
        p = subprocess.run([sys.executable, "-c", RUN, str(build.DEMO), helpers.SRC], input=json.dumps(books),
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")
        report = json.loads(p.stdout)
        self.assertEqual(report.pop("left"), ["Line1"])
        self.assertEqual(set(report), {b["name"] for b in books})
        for name, r in report.items():
            with self.subTest(name):
                self.assertEqual(r["errors"], [])
                self.assertTrue(r["messages"] or r["html"])
                self.assertTrue(r["boards"], "no dashboard")
        self.assertEqual(report["motor"]["running"][0]["value"], "TRUE")
        self.assertTrue(report["12_profinet_capper"]["online"])
        self.assertTrue(report["15_ethercat_rewinder"]["online"])
        self.assertTrue(report["18_canopen_tank"]["online"])
        self.assertTrue(report["21_modbus_battery"]["online"])
        self.assertIn("T#3s", report["01_conveyor"]["html"])


if __name__ == "__main__":
    unittest.main()
