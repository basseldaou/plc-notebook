import json
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

import helpers
import nbformat
from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.manager import KernelManager
from nbclient import NotebookClient
from plc_notebook.client import Client, stop_runtime

_specs = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
_dir = Path(_specs.name) / "plc-st"
_dir.mkdir()
(_dir / "kernel.json").write_text(json.dumps({"argv": [sys.executable, "-m", "plc_notebook", "-f",
                                                      "{connection_file}"], "display_name": "t", "language": "st"}))


class Notebook:
    """A running kernel, driven like JupyterLab does."""

    def __init__(self):
        self.km = KernelManager(kernel_name="plc-st",
                                kernel_spec_manager=KernelSpecManager(kernel_dirs=[_specs.name]))
        self.km.start_kernel()
        self.kc = self.km.client()
        self.kc.start_channels()
        self.kc.wait_for_ready(timeout=40)

    def run(self, code):
        out = []

        def hook(msg):
            c = msg["content"]
            if msg["msg_type"] == "stream":
                out.append(c["text"])
            elif msg["msg_type"] == "display_data":
                out.append(c["data"].get("text/plain", ""))
                if "application/vnd.jupyter.widget-view+json" in c["data"]:
                    out.append("<widget>")
        reply = self.kc.execute_interactive(code, output_hook=hook, timeout=30)["content"]
        return reply["status"], "".join(out) + reply.get("evalue", ""), reply["execution_count"]

    def window(self, code):
        """The period on which the signal viewer opened by code starts."""
        return self.states(code, "window")[0]

    def states(self, code, key):
        """Values of one property of the widgets that code opens."""
        found = []

        def hook(msg):
            if msg["msg_type"] in ("comm_open", "comm_msg"):        # a new widget, or a change to one
                state = msg["content"]["data"].get("state", {})
                if key in state:
                    found.append(state[key])
        self.kc.execute_interactive(code, output_hook=hook, timeout=30)
        return found

    def close(self):
        self.kc.stop_channels()
        self.km.shutdown_kernel()


class KernelTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        stop_runtime()

    def test_warning_only_below_the_cell_with_the_reason(self):
        a = Notebook()
        self.addCleanup(a.close)
        status, text, _ = a.run("FUNCTION_BLOCK FB_Bad\nVAR_INPUT\n    i_nA : INT;\nEND_VAR\ni_nA := 1;\nEND_FUNCTION_BLOCK")
        self.assertEqual(status, "ok", text)
        self.assertIn("Warning: line 5: The input 'i_nA' is overwritten here", text)
        self.assertIn("    i_nA := 1;", text)
        status, text, _ = a.run("CONFIGURATION C\nRESOURCE Warned ON VirtualPLC\nTASK T (INTERVAL := T#10ms, PRIORITY := 1);\nPROGRAM M WITH T : PLC_PRG;\n"
                                "END_RESOURCE\nEND_CONFIGURATION\nPROGRAM PLC_PRG\nVAR\n    s_fbBad : FB_Bad;\nEND_VAR\ns_fbBad();\nEND_PROGRAM")
        self.assertEqual(status, "ok", text)
        self.assertNotIn("Warning", text)

    def test_two_notebooks(self):
        a, b = Notebook(), Notebook()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        status, out, n = a.run(helpers.CONVEYOR)
        self.assertEqual((status, n), ("ok", 1), out)
        status, out, n = a.run("CONFIGURATION K1 RESOURCE R ON V TASK T1 (INTERVAL := T#10ms);\n"
                               "PROGRAM M WITH T1 : PLC_PRG; END_RESOURCE END_CONFIGURATION")
        self.assertEqual((status, n), ("ok", 2), out)
        self.assertIn("PLC K1 loaded: RUN", out)
        status, out, _ = b.run("CONNECT K1;")
        self.assertEqual(status, "ok", out)
        self.assertIn("<widget>", out)
        self.assertEqual(b.run("STOP; RESET; StartBtn := TRUE; STEP 301;")[0], "ok")
        self.assertIn("delay.Q = TRUE", a.run("SHOW delay.Q;")[1])
        status, out, _ = b.run("TRACE StartBtn, Motor, delay.ET;")
        self.assertEqual(status, "ok", out)
        self.assertIn("<widget>", out)
        self.assertIn("<widget>", a.run("TRACE;")[1])
        self.assertIn("Nope", b.run("TRACE Nope;")[1])
        # the panel shows a checkbox state for BOOL, and an input shows its signal before the next cycle
        rows = b.states("StopBtn := TRUE;\nCONNECT;", "rows")[-1]
        rows = {r["name"]: r for r in rows}
        self.assertEqual((rows["StopBtn"]["on"], rows["StopBtn"]["writable"]), (True, True))
        self.assertEqual((rows["Motor"]["on"], rows["delay.Q"]["writable"]), (True, False))
        self.assertFalse(rows["Limit"]["writable"])
        self.assertNotIn("on", rows["Speed"])
        self.assertEqual(b.run("StopBtn := FALSE;")[0], "ok")
        # a trace of a stopped PLC opens on the cycles stepped in its own cell
        self.assertEqual(b.window("STEP 20;\nTRACE Motor;")[:2], [3010, 3210])
        self.assertEqual(b.window("TRACE Motor;")[:2], [0, 3210])
        self.assertEqual(b.window("RUN;\nTRACE Motor;"), [])
        self.assertEqual(b.run("STOP;")[0], "ok")
        # errors come back as cell errors, and the kernel stays usable
        self.assertEqual(a.run("x = 1")[0], "error")
        self.assertIn("outside the INT range", a.run("Speed := 40000;")[1])
        status, out, _ = a.run("PROGRAM PLC_PRG\nMotor := 1;\nEND_PROGRAM")
        self.assertEqual(status, "error")
        self.assertIn("line 2: Unknown identifier 'Motor'", out)
        self.assertIn("StartBtn", b.kc.complete("Star", 4, reply=True, timeout=10)["content"]["matches"])

    def test_plc_survives_the_notebook_that_started_it(self):
        stop_runtime()
        a = Notebook()
        self.assertEqual(a.run(helpers.CONVEYOR + "CONNECT;")[0], "ok")
        other = Client("other")
        self.addCleanup(other.close)
        before = other.call("list")[0]
        a.close()
        time.sleep(1)
        after = other.call("list")[0]
        self.assertEqual((after["name"], after["state"]), (before["name"], "RUN"))
        self.assertGreater(after["cycles"], before["cycles"])

    def test_dashboard_guide_works_as_written(self):
        text = (helpers.ROOT / "docs" / "create-a-dashboard.md").read_text(encoding="utf-8")
        notebooks = []
        for code in re.findall(r"```pascal\n(.*?)```", text, re.S):
            if code.startswith("CONFIGURATION"):
                notebooks.append([])
            notebooks[-1].append(code)
        self.assertEqual([len(n) for n in notebooks], [5, 3])
        first = None
        for cells in notebooks:
            nb = Notebook()
            self.addCleanup(nb.close)
            first = first or nb
            for code in cells:
                status, out, _ = nb.run(code)
                self.assertEqual(status, "ok", out)
                self.assertEqual("<widget>" in out, "DASHBOARD" in code, out)
        nb.run("i_bPowerOn := TRUE;")
        time.sleep(0.1)
        nb.run("i_bMoveBtn := TRUE;")
        time.sleep(0.5)
        self.assertIn("DISCRETEMOTION", nb.run("SHOW s_fbAxisX.State;")[1])
        time.sleep(2.5)
        self.assertRegex(nb.run("SHOW s_fbAxisX.ActualPosition;")[1], r"= 300\b")
        first.run("i_bStartBtn := TRUE;")
        time.sleep(0.1)
        self.assertRegex(first.run("SHOW q_bMotor, q_bCanStart;")[1], r"q_bMotor +\= TRUE\n +q_bCanStart = FALSE")
        second = re.search(r"```\n(DASHBOARD 'Motor, second.*?)```", text, re.S).group(1)
        status, out, _ = nb.run(second)
        self.assertEqual((status, "<widget>" in out), ("ok", True), out)
        # the messages of the troubleshooting table
        for code, message in (("DASHBOARD 'x'\nLAMP : Moter;\nEND_DASHBOARD", "No variable 'Moter'"),
                              ("DASHBOARD 'x'\nLAMP : q_fSpeed;\nEND_DASHBOARD", "must be of type BOOL, but it is LREAL"),
                              ("DASHBOARD 'x'\nLAMP : q_bMotor\nEND_DASHBOARD", "Expected ';'")):
            self.assertIn(message, first.run(code)[1])

    def test_recipes(self):
        nb = Notebook()
        self.addCleanup(nb.close)
        self.assertIn("Not checked yet", nb.run("RECIPE A\n  Speed := 7;\nEND_RECIPE")[1])
        self.assertIn("Recipe B: 1 value, fits PLC", nb.run(helpers.CONVEYOR + "RECIPE B Speed := 8; END_RECIPE")[1])
        status, out, _ = nb.run("LOAD A;\nSHOW Speed;")
        self.assertEqual(status, "ok", out)
        self.assertRegex(out, r"Loaded recipe A \(from this notebook\).*1 values?\n(.*\n)*.*Speed = 7")
        out = nb.run("RECIPE A\n  Speed := 9;\n  Nope := 1;\nEND_RECIPE")[1]
        self.assertNotIn("PLC B", out)
        self.assertRegex(out, r"does not fit PLC (.*\n)+.*No variable 'Nope'")
        status, out, _ = nb.run("LOAD A;")
        self.assertEqual(status, "error")
        self.assertIn("no value was changed", out)
        self.assertRegex(nb.run("SHOW Speed;")[1], "Speed = 7")
        self.assertIn("Available: A, B", nb.run("LOAD C;")[1])
        self.assertIn("<widget>", nb.run("DASHBOARD 'x'\nRECIPES : B;\nEND_DASHBOARD")[1])
        self.assertIn("recipe A does not fit", nb.run("DASHBOARD 'x'\nRECIPES : A;\nEND_DASHBOARD")[1])

    def test_library_channel(self):
        nb = Notebook()
        self.addCleanup(nb.close)

        def send(kind, **content):
            nb.kc.shell_channel.send(nb.kc.session.msg(kind, dict(content, comm_id="lib")))
        send("comm_open", target_name="plc-library", data={})
        for request, key in ((dict(id=1, op="list"), "result"), (dict(id=2, op="nonsense"), "error")):
            send("comm_msg", data=request)
            while True:
                msg = nb.kc.get_iopub_msg(timeout=20)
                if msg["msg_type"] == "comm_msg":
                    break
            answer = msg["content"]["data"]
            self.assertEqual(answer["id"], request["id"])
            self.assertIn(key, answer)
        self.assertIn("LIMIT", nb.kc.complete("LIM", 3, reply=True, timeout=10)["content"]["matches"])

    def test_example_notebooks_run(self):
        self.run_examples(slice(None, 6))

    def test_other_example_notebooks_run(self):
        self.run_examples(slice(6, 12))

    def test_network_example_notebooks_run(self):
        self.run_examples(slice(12, None))

    def run_examples(self, part):
        """In parts, which can run side by side. 02 needs the PLC of 01."""
        for path in sorted((helpers.ROOT / "notebooks").glob("[0-9]*_*.ipynb"))[part]:
            with self.subTest(path.name):
                nb = nbformat.read(path, as_version=4)
                nbformat.validate(nb)
                km = KernelManager(kernel_name="plc-st",
                                   kernel_spec_manager=KernelSpecManager(kernel_dirs=[_specs.name]))
                try:
                    NotebookClient(nb, km=km, timeout=40, resources={"metadata": {"path": str(path.parent)}}).execute()
                finally:                             # its PLC goes on, but another notebook may take over the name
                    km.shutdown_kernel(now=True)
                shown = "\n".join(o["data"].get("text/plain", "") for c in nb.cells for o in c.get("outputs", [])
                                  if o["output_type"] == "display_data")
                if path.name.startswith("01"):
                    self.assertRegex(shown, r"s_fbDelay\.Q +\= TRUE")
                    self.assertRegex(shown, r"s_fbCounter\.CV = 1\n +q_bFull +\= FALSE")
                if path.name[:2] in ("11", "13", "16", "19"):
                    self.assertIn("Capture", shown)
                if path.name.startswith("10"):
                    self.assertRegex(shown, r"s_nBatches = 1\n +s_fTotal +\= 850\n +s_fLevel +\= 0\n +s_eStep +\= READY.*\n +s_sMessage = 'Recipe is valid'")


if __name__ == "__main__":
    unittest.main()
