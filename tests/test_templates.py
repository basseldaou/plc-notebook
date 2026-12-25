import json
import re
import tempfile
import unittest
from pathlib import Path

import helpers
import plc_notebook
from plc_notebook.__main__ import install_labextension
from plc_notebook.engine import VirtualPLC
from plc_notebook.engine.library import PRIM_ALL
from plc_notebook.engine.parser import RESERVED
from plc_notebook.layout import KINDS
from plc_notebook.project import COMMANDS, split_cell

SOURCE = Path(plc_notebook.__file__).parent / "labextension"
SCHEMA = json.loads((SOURCE / "schemas/plc-notebook/templates.json").read_text(encoding="utf-8"))
TEMPLATES = {t["id"]: t for t in SCHEMA["properties"]["templates"]["default"]}
MAIN = "\nPROGRAM Main\nEND_PROGRAM\n"


def fill(code, name):
    return code.replace("${name}", name)


class Templates(unittest.TestCase):
    def test_every_template_compiles_and_runs_as_inserted(self):
        for t in TEMPLATES.values():
            with self.subTest(t["id"]):
                code = fill(t["code"], t.get("unitName", t["name"]))
                if t["id"] in ("network", "ethercat", "canopen", "modbus"):
                    self.assertEqual(split_cell(code)[0][0].network["name"], "Line")
                    continue
                plc = VirtualPLC(code + ("" if t["id"] == "program" else MAIN), verbose=False)
                plc.scan()
                self.assertEqual(plc.state, "RUN", plc.fault)

    def test_members_fit_together_in_interface_and_block(self):
        members = [TEMPLATES["property"], TEMPLATES["method"]]
        source = ("INTERFACE I_A\n" + "\n".join(fill(t["interfaceCode"], t["name"]) for t in members)
                  + "\nEND_INTERFACE\nFUNCTION_BLOCK FB_A IMPLEMENTS I_A\n"
                  + "\n".join(fill(t["blockCode"], t["name"]) for t in members) + "\nEND_FUNCTION_BLOCK\n"
                  + "PROGRAM Main VAR a : FB_A; i : I_A; ok : BOOL; r : REAL; END_VAR\n"
                    "i := a; ok := i.Execute(); i.fValue := 1.0; r := i.fValue; END_PROGRAM")
        plc = VirtualPLC(source, verbose=False)
        plc.scan()
        self.assertEqual((plc.state, plc.get("ok")), ("RUN", True), plc.fault)

    def test_menu_keys_are_unique(self):
        keys = [t["label"].split("&")[1][0].lower() for t in TEMPLATES.values()]
        self.assertEqual(len(keys), len(set(keys)))

    def test_editor_colours_every_keyword(self):
        code = (SOURCE / "extension.js").read_text(encoding="utf-8")
        body = code[code.index("const KEYWORDS"):code.index("function colourOf")]
        words = set(re.findall(r"[A-Z_]{2,}", body))
        self.assertEqual((RESERVED | PRIM_ALL | set(COMMANDS) | set(KINDS)) - words, set())

    def test_installed_extension_is_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "plc-notebook"
            install_labextension(dest)
            install_labextension(dest)              # a second install replaces the first
            build = json.loads((dest / "package.json").read_text())["jupyterlab"]["_build"]
            self.assertEqual((dest / build["load"]).read_bytes(), (SOURCE / "extension.js").read_bytes())
            self.assertTrue((dest / "schemas/plc-notebook/templates.json").exists())


if __name__ == "__main__":
    unittest.main()
