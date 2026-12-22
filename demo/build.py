"""Builds docs/index.html, the demo page, from the sources:  python demo/build.py

The page is one file. It holds the Python package, the example notebooks and the widgets. Only the Python interpreter
for browsers (Pyodide) comes from a public server when the page is opened.
"""
import json
import re
from pathlib import Path

DEMO = Path(__file__).resolve().parent
ROOT = DEMO.parent
PACKAGE = ROOT / "src" / "plc_notebook"
OUTPUT = ROOT / "docs" / "index.html"

TITLES = {"08_motion_dashboard": "Two axes in sync", "01_conveyor": "Conveyor",
          "02_operator": "Operator", "03_interfaces": "Interfaces",
          "04_motion_single_axis": "One axis", "05_motion_blending": "Blending", "06_motion_gear_and_cam": "Gear and cam",
          "07_motion_pick_and_place": "Pick and place"}


def read(path):
    return path.read_text(encoding="utf-8")


def motor_notebook():
    """The finished motor dashboard of the guide."""
    blocks = re.findall(r"```pascal\n(.*?)```", read(ROOT / "docs" / "create-a-dashboard.md"), re.S)
    text = lambda s: dict(type="markdown", source=s)                                  # noqa: E731
    code = lambda s: dict(type="code", source=s.rstrip())                             # noqa: E731
    return [text("# Motor with a dashboard\n\nEverything below is Structured Text and runs in your browser. "
                 "Press **Start**, then move the slider."),
            dict(code(blocks[4]), outputFirst=True),
            text("## The program behind it\n\nChange something and press **Run**. The motor latches on Start. The actual speed follows the set speed."),
            code(blocks[0]), code(blocks[1]),
            text("## Look inside\n\n`TRACE` opens a signal viewer that records every PLC cycle. Point at the diagram to "
                 "read values, click twice to measure a time."),
            code("TRACE StartBtn, Motor, SetSpeed, Speed;"),
            text("`CONNECT` opens a panel with all variables. Click a checkbox to change a signal."),
            code("CONNECT;")]


def tab_names(text):
    """The page has tabs where Jupyter has files."""
    return re.sub(r"`(\d\d_\w+)\.ipynb`", lambda m: f"**{TITLES[m[1]]}**", text)


def notebooks():
    out = [dict(name="motor", title="Motor", cells=motor_notebook(), order=[3, 4, 1, 6, 8])]
    for name, title in TITLES.items():
        cells = json.loads(read(ROOT / "notebooks" / f"{name}.ipynb"))["cells"]
        out.append(dict(name=name, title=title, cells=[dict(type=c["cell_type"], source=tab_names("".join(c["source"])))
                                                       for c in cells]))
    return out


def build():
    python = {f"plc_notebook/{p.relative_to(PACKAGE).as_posix()}": read(p) for p in sorted(PACKAGE.rglob("*.py"))
              if p.name not in ("__main__.py", "client.py")}
    schema = json.loads(read(PACKAGE / "labextension" / "schemas" / "plc-notebook" / "templates.json"))
    data = dict(python=dict(python, **{"browser.py": read(DEMO / "browser.py")}), notebooks=notebooks(),
                widgets={p.name: read(p) for p in sorted(PACKAGE.glob("*.js"))},
                templates=[{k: t[k] for k in ("label", "name", "code")} | {"name": t.get("unitName", t["name"])}
                           for t in schema["properties"]["templates"]["default"]])
    css = "\n".join(read(p) for p in [DEMO / "page.css", *sorted(PACKAGE.glob("*.css"))])
    page = read(DEMO / "page.html")
    for mark, text in (("/*CSS*/", css), ("/*JS*/", read(DEMO / "page.js")),
                       ("/*DATA*/", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c"))):
        assert page.count(mark) == 1 and "</script" not in text
        page = page.replace(mark, text)
    return page


if __name__ == "__main__":
    OUTPUT.write_text(build(), encoding="utf-8", newline="\n")
    print(f"{OUTPUT}: {OUTPUT.stat().st_size // 1024} KB")
