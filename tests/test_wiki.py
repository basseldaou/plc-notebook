"""The wiki for the users: its programs run, its links lead somewhere, and it says nothing about how the system is made."""
import json
import re
import subprocess
import sys
import unittest

import helpers

sys.path.insert(0, str(helpers.ROOT / "demo"))
import build  # noqa: E402
import wiki  # noqa: E402
from plc_notebook.layout import KINDS  # noqa: E402

RUN = """
import asyncio, json, sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
import browser
events = []
browser.host = lambda text: events.append(json.loads(text))

async def main():
    failed, shown = [], {}
    for name, cells in json.load(sys.stdin):
        for i, code in enumerate(cells):
            events.clear()
            r = json.loads(await browser.run_cell(name, f"{name}-{i}", code))
            texts = [e["text"] for e in events if e["kind"] == "text"]
            if not r["ok"] or any("PLC STOPPED" in t for t in texts):
                failed.append([name, code[:200], " ".join(texts)])
            shown.setdefault(name, []).append(" ".join(texts))
        await asyncio.sleep(0.03)
        for n in list(browser.kernels):
            browser.restart(n)
    print(json.dumps([failed, shown]))
asyncio.run(main())
"""


class Wiki(unittest.TestCase):
    def test_programs_run(self):
        books = [(f"{p}-{k}", cells) for p in wiki.ORDER for k, cells in enumerate(wiki.notebooks(p))]
        self.assertGreater(len(books), 40)
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", RUN, str(helpers.ROOT / "demo"), str(helpers.ROOT / "src")], input=json.dumps(books),
                             capture_output=True, text=True, encoding="utf-8", timeout=100)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        failed, _ = json.loads(out.stdout.splitlines()[-1])
        self.assertEqual(failed, [])

    def test_networks_connect(self):
        """Give every network of the wiki its PLCs: the partners must find each other."""
        books = []
        for page in wiki.ORDER:
            for k, net in enumerate(re.findall(r"^```text\n(NETWORK .*?)^```", wiki.source(page), re.S | re.M)):
                signals = {}
                for left, right in re.findall(r"^\s+(\S+)\s*=>\s*(\S+);", net, re.M):
                    for s in (left, right):
                        if s != "ONLINE":
                            plc, name = s.split(".")
                            signals.setdefault(plc, {})[name] = "BOOL" if left == "ONLINE" or page in ("networks", "profinet") else "REAL"
                leader = re.search(r"(?:CONTROLLER|MASTER|MANAGER|CLIENT) (\w+)", net)[1]
                program = lambda plc: (f"CONFIGURATION {plc} RESOURCE C ON VirtualPLC TASK T (INTERVAL := T#10ms, PRIORITY := 1); PROGRAM M WITH T : PLC_PRG; "      # noqa: E731
                                       "END_RESOURCE END_CONFIGURATION\nPROGRAM PLC_PRG VAR " + " ".join(f"{n} : {t};" for n, t in signals[plc].items()) + " END_VAR END_PROGRAM\nRUN;")
                online = re.search(r"ONLINE\s*=>\s*\w+\.(\w+)", net)[1]
                books.append([page, [program(p) for p in signals if p != leader] + [program(leader), net, f"SHOW {online};"]])
        self.assertEqual(len(books), 5)
        out = subprocess.run([sys.executable, "-X", "utf8", "-c", RUN.replace("await asyncio.sleep(0.03)", "pass").replace(
            "            events.clear()", "            if code.startswith('SHOW'): await asyncio.sleep(1.2)\n            events.clear()").replace(
            'run_cell(name, f', 'run_cell(name + (code.split()[1] if code.startswith("CONF") and i < len(cells) - 3 else ""), f').replace(
            'e["text"] for e in events if e["kind"] == "text"', 'e.get("text") or e.get("html", "") for e in events'),
            str(helpers.ROOT / "demo"), str(helpers.ROOT / "src")], input=json.dumps(books), capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        failed, shown = json.loads(out.stdout.splitlines()[-1])
        self.assertEqual(failed, [])
        for page, answers in shown.items():
            self.assertIn("TRUE", re.sub("<[^>]+>", " ", answers[-1]), page)

    def test_elements_are_complete(self):
        text = wiki.source("elements")
        for name, kind in KINDS.items():
            self.assertIn(f"`{name}`", text)
            for option in kind.options:
                self.assertIn(f"`{option}`", text, name)

    def test_links(self):
        files = wiki.build()
        heads = {}
        for name in wiki.ORDER:
            titles = [wiki.slug(h) for h in re.findall(r"^#{2,3} (.*)", re.sub(r"^```.*?^```$", "", wiki.source(name), flags=re.S | re.M), re.M)]
            self.assertEqual(len(titles), len(set(titles)), name)
            heads[wiki.page(name)] = titles
        tabs = {re.sub(r"[^a-z0-9]+", "-", b["title"].lower()).strip("-") for b in build.notebooks()}        # as in page.js
        links = [(f[:-3], goal) for f, text in files.items() for goal in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"^```.*?^```$", "", text, flags=re.S | re.M))]
        links += [("start page", b["wiki"]) for b in build.notebooks()]
        links += [("start page", u) for u in re.findall(re.escape(wiki.WIKI) + r'[^"]*', (build.DEMO / "page.html").read_text(encoding="utf-8"))]
        self.assertGreater(len(links), 150)
        for here, goal in links:
            with self.subTest(page=here, link=goal):
                where, _, anchor = goal.partition("#")
                if where == wiki.START:
                    self.assertTrue(not anchor or anchor in tabs)
                elif where.startswith(wiki.WIKI + "/img/"):
                    self.assertTrue((wiki.SOURCE / "img" / where.rsplit("/", 1)[1]).exists())
                else:
                    self.assertTrue(where in ("", wiki.WIKI) or where.startswith(wiki.WIKI + "/"))
                    page = here if not where else where[len(wiki.WIKI) + 1:] or "Home"
                    self.assertIn(page, heads)
                    self.assertTrue(not anchor or anchor in heads[page], anchor)

    def test_nothing_about_the_inside(self):
        """The users learn to use the PLC, not how it is made."""
        secret = re.compile(r"python|kernel|runtime|github|javascript|pyodide|source code|\.py\b|\.js\b|architecture|repository|anywidget", re.I)
        for name in wiki.ORDER:
            self.assertEqual(secret.findall(wiki.source(name)), [], name)
        page = (build.DEMO / "page.html").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"github\.com/[^\"]*", page)) - {"github.com/basseldaou/plc-notebook/wiki" + p for p in ("", "/First-steps", "/Messages-and-help")}, set())
        self.assertEqual([secret.findall(c["source"]) for b in build.notebooks() for c in b["cells"] if c["type"] == "markdown" and secret.search(c["source"])], [])

    def test_messages_are_the_real_ones(self):
        table = re.findall(r"^\| `([^`]+)` \|", (wiki.SOURCE / "messages.md").read_text(encoding="utf-8"), re.M)
        source = "\n".join(p.read_text(encoding="utf-8") for p in build.PACKAGE.rglob("*.py"))
        for message in table:
            with self.subTest(message):
                pieces = [p for p in re.split(r"'[^']*'|\d+|\[[^\]]*\]|BOOL|LREAL|of type", message) if len(p.strip()) > 3]
                self.assertTrue(pieces)
                for p in pieces:
                    self.assertIn(p.strip(), source)


if __name__ == "__main__":
    unittest.main()
