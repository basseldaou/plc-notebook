"""Builds the demo page in docs/ from the sources:

    uv run --no-project --python 3.13 demo/build.py

index.html and python.zip are the website: the page is small and appears at once, python.zip follows. In
plc-notebook-demo.html everything is one file, to download and open with a double click.

python.zip holds the package and the part of the Python library that it needs, as Python 3.13 bytecode. Only the Python
interpreter for browsers (Pyodide) comes from a public server when the page is opened. The Python version must be the
one of Pyodide, because the bytecode has to fit.
"""
import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import marshal
import re
import sys
import types
import urllib.request
import zipfile
from pathlib import Path

DEMO = Path(__file__).resolve().parent
sys.path.insert(0, str(DEMO))
import wiki  # noqa: E402

ROOT = DEMO.parent
PACKAGE = ROOT / "src" / "plc_notebook"
DOCS = ROOT / "docs"
WEBSITE, LIBRARY_FILE, SINGLE = DOCS / "index.html", DOCS / "python.zip", DOCS / "plc-notebook-demo.html"
LIBRARY = "https://cdn.jsdelivr.net/pyodide/v0.29.4/pyc/python_stdlib.zip"
LIBRARY_SHA256 = "575fa2d08685efac2c6246a84fdcd038350306cc6ba85150a39d8dc22b8131e6"

# Library modules that are imported but never used in the page: these few names are enough.
STUBS = {
    "html/entities.pyc": "html5 = {}",
    "asyncio/sslproto.pyc": "",
    "subprocess.pyc": "PIPE, STDOUT, DEVNULL = -1, -2, -3\nclass Popen: pass\nclass SubprocessError(Exception): pass",
    "socketserver.pyc": "class StreamRequestHandler: pass\nclass ThreadingTCPServer: pass",
    "zipfile/__init__.pyc": "class ZipFile: pass\nclass BadZipFile(Exception): pass",
}

# name: (tab, what it shows, what to try first)
EXAMPLES = {
    "22_ai_data_center": ("AI Data Center", "A hall of AI computers: water cooling, grid, battery and generator. Make something fail.",
                          "Switch on **Pump 1 fails** and watch pump 2 take over. Then try **Grid fails**: battery and generator keep the computers running."),
    "01_conveyor": ("Conveyor", "A belt fills a box with three bottles. A photo-eye counts them.",
                    "Press **Stop, new box**, then **Start**. After 3 s the bottles come. The third one stops the belt."),
    "02_operator": ("Operator", "A second screen for the conveyor: two notebooks work with the same PLC.",
                    "This screen operates the PLC of the Conveyor example. Press **Stop, new box**, then **Start**."),
    "08_motion_dashboard": ("Two axes in sync", "Two drives move one gantry together.",
                            "Switch on **Power**. Then press **Home**, **Couple** and **Start**, one after the other."),
    "03_interfaces": ("Interfaces", "One program works with two kinds of drive.",
                      "Enter a target and press **Start**: the motor speeds up gradually. Switch **Ramp drive** off and try again: now it jumps."),
    "04_motion_single_axis": ("One axis", "Jog, position and teach a single axis.",
                              "Switch on **Power** and press **Find reference**. Then hold **Jog +**, or press **Go to P1**."),
    "05_motion_blending": ("Blending", "How one move passes into the next.",
                           "Press **Back** and wait. Then press **Start** and watch the curve. Try the mode `mcBlendingHigh` as well."),
    "06_motion_gear_and_cam": ("Gear and cam", "Axes follow each other without a shaft between them.",
                               "Switch on **Turn shaft** and **Couple roller**, then press **Couple bar**."),
    "07_motion_pick_and_place": ("Pick and place", "Two axes and a gripper pack parts into a box.",
                                 "The machine packs by itself. Slow it down with **Speed**, or switch **Parts arrive** off: the gripper waits."),
    "10_shampoo_plant": ("Shampoo plant", "A mixing plant works by recipe. Choose, make and change recipes on the screen.",
                         "Choose a recipe, press **Load**, then **Start**. With **New…** or **Change** you write your own recipe."),
    "11_profinet_filler": ("PROFINET", "Two PLCs work together through a network. Read every telegram.",
                           "Press **Start**. Then press **Unplug cable** and watch what happens. Click a telegram: every byte is explained."),
    "12_profinet_capper": ("Capper PLC", "The second PLC of the PROFINET example.",
                           "This PLC gets its orders from the **PROFINET** tab. Open that one and press **Start**."),
    "13_ethercat_winder": ("EtherCAT", "A master and two drives in a line. One telegram runs through all of them.",
                           "Press **Start** and wait until the rolls turn. Then unplug the cable of the **rewinder**: the master stops both drives, so the paper stays whole."),
    "14_ethercat_unwinder": ("Unwinder PLC", "The first drive of the EtherCAT example.",
                             "This drive gets its orders from the **EtherCAT** tab. Open that one and press **Start**."),
    "15_ethercat_rewinder": ("Rewinder PLC", "The second drive of the EtherCAT example.",
                             "This drive gets its orders from the **EtherCAT** tab. Open that one and press **Start**."),
    "16_canopen_station": ("CANopen", "A pump and a level sensor on one bus. See who may send first, down to the single bit.",
                           "Press **Start** and wait until the tank is filled. Then unplug the cable of the **tank**: the station stops the pump, so nothing overflows."),
    "17_canopen_pump": ("Pump PLC", "The pump of the CANopen example.",
                        "This pump gets its orders from the **CANopen** tab. Open that one and press **Start**."),
    "18_canopen_tank": ("Tank PLC", "The tank and level sensor of the CANopen example.",
                        "This tank is filled from the **CANopen** tab. Open that one and press **Start**."),
    "19_modbus_home": ("Modbus TCP", "Solar power, a battery and a house. A controller asks its devices, telegram by telegram.",
                       "The sun charges the battery. Move **Sun** to 0: now the battery supplies the house. Then unplug the cable of the **battery**."),
    "20_modbus_meter": ("Meter PLC", "The energy meter of the Modbus example.",
                        "This meter is read from the **Modbus TCP** tab. Open that one and move **Sun** or **Consumption**."),
    "21_modbus_battery": ("Battery PLC", "The battery of the Modbus example.",
                          "This battery gets its orders from the **Modbus TCP** tab. Open that one and move **Sun**."),
    "23_testing": ("Testing", "A block tests another one. The simplest example: a light with one button.",
                   "All five tests have passed. Press **Push** and test by hand as well. Then make a mistake on purpose: chapter 7 shows how."),
}

# The rows of tabs at the top of the page.
GROUPS = {
    "Start here": ["motor", "sandbox", "23_testing"],
    "Machines and plants": ["22_ai_data_center", "01_conveyor", "02_operator", "10_shampoo_plant", "07_motion_pick_and_place", "03_interfaces"],
    "Motion": ["04_motion_single_axis", "08_motion_dashboard", "05_motion_blending", "06_motion_gear_and_cam"],
    "Networks": ["11_profinet_filler", "12_profinet_capper", "13_ethercat_winder", "14_ethercat_unwinder", "15_ethercat_rewinder", "16_canopen_station",
                 "17_canopen_pump", "18_canopen_tank", "19_modbus_home", "20_modbus_meter", "21_modbus_battery"],
}

# These work with the PLC of another example, which has to start first.
NEEDS = {"02_operator": ["01_conveyor"], "11_profinet_filler": ["12_profinet_capper"],
         "13_ethercat_winder": ["14_ethercat_unwinder", "15_ethercat_rewinder"],
         "16_canopen_station": ["17_canopen_pump", "18_canopen_tank"],
         "19_modbus_home": ["20_modbus_meter", "21_modbus_battery"]}


# The page of the wiki that belongs to an example.
WIKI = {"motor": "dashboard", "sandbox": "first-steps#change-a-program", "01_conveyor": "how-a-plc-works",
        "02_operator": "commands#connect-to-another-plc", "03_interfaces": "blocks#interfaces-methods-and-properties",
        "04_motion_single_axis": "motion", "05_motion_blending": "motion#two-moves-without-a-stop",
        "06_motion_gear_and_cam": "motion#axes-that-follow-each-other", "07_motion_pick_and_place": "elements#pickplace",
        "08_motion_dashboard": "motion#axes-that-follow-each-other", "10_shampoo_plant": "recipes",
        "11_profinet_filler": "profinet", "12_profinet_capper": "profinet", "13_ethercat_winder": "ethercat",
        "14_ethercat_unwinder": "ethercat", "15_ethercat_rewinder": "ethercat", "16_canopen_station": "canopen",
        "17_canopen_pump": "canopen", "18_canopen_tank": "canopen", "19_modbus_home": "modbus", "20_modbus_meter": "modbus",
        "21_modbus_battery": "modbus", "22_ai_data_center": "ai-data-center", "23_testing": "testing"}


def read(path):
    return path.read_text(encoding="utf-8")


def motor_notebook():
    """The finished motor dashboard of the guide."""
    blocks = re.findall(r"```pascal\n(.*?)```", read(ROOT / "docs" / "create-a-dashboard.md"), re.S)
    text = lambda s: dict(type="markdown", source=s)                                  # noqa: E731
    code = lambda s: dict(type="code", source=s.rstrip())                             # noqa: E731
    return [text("# Motor with a dashboard\n\nEverything on this page is Structured Text, the language of PLCs. It runs in your browser."),
            code(blocks[4]),
            text("## The program behind it\n\nChange something and press **Run**. The motor latches on Start. "
                 "The actual speed follows the set speed."),
            code(blocks[0]), code(blocks[1]),
            text("## Look inside\n\n`TRACE` opens a signal viewer that records every PLC cycle. Point at the diagram to "
                 "read values, click twice to measure a time."),
            code("TRACE i_bStartBtn, q_bMotor, i_fSetSpeed, q_fSpeed;"),
            text("`CONNECT` opens a panel with all variables. Click a checkbox to change a signal."),
            code("CONNECT;")]


def tab_names(text):
    """The page has tabs where Jupyter has files, and shows the dashboard at the top."""
    text = text.replace("**Run all cells** (*Run > Run All Cells*), then operate the machine in the dashboard at the end. It is",
                        "Operate the machine in the dashboard. It is")
    text = text.replace("**Run all cells** (*Run > Run All Cells*), then look at the dashboard at the end", "Look at the dashboard at the top")
    text = re.sub(r"Run (`\d\d_\w+\.ipynb`) first and leave it open\. ", r"\1 is already running. ", text)
    text = re.sub(r"Run (`\d\d_\w+\.ipynb` and `\d\d_\w+\.ipynb`) first and leave them open\. ", r"\1 are already running. ", text)
    text = text.replace("**Run all cells** here, then press", "Press").replace("**Run all cells** (*Run > Run All Cells*) and leave this notebook open. Then open", "Its partner is the tab")
    text = text.replace(" Run the cells from top to bottom, then open", " Afterwards open").replace(" Run the cells from top to bottom.", "")
    return re.sub(r"`(\d\d_\w+)\.ipynb`", lambda m: f"**{EXAMPLES[m[1]][0]}**", text)


def own_notebook():
    text = lambda s: dict(type="markdown", source=s)                                  # noqa: E731
    code = lambda s: dict(type="code", source=s)                                      # noqa: E731
    return [text("# Try it yourself\n\nThis small program is yours: a staircase light. Change it, or add your own cells."),
            text("## 1. Change the time\n\nReplace `T#3s` with `T#10s` and press **Run**. The light now stays on longer."),
            code("PROGRAM PLC_PRG\nVAR_INPUT\n    i_bButton : BOOL;\nEND_VAR\nVAR_OUTPUT\n    q_bLight : BOOL;\nEND_VAR\n"
                 "VAR\n    s_fbTimer : TP;       // a pulse of fixed length\nEND_VAR\nVAR_TEMP\n    t_bButton : BOOL;\nEND_VAR\n\n"
                 "// Read the inputs\nt_bButton := i_bButton;\n\n"
                 "s_fbTimer(IN := t_bButton, PT := T#3s);\n\n"
                 "// Write the outputs\nq_bLight := s_fbTimer.Q;\nEND_PROGRAM"),
            text("## 2. Change the dashboard\n\nReplace `YELLOW` with `BLUE`, or add a line such as "
                 "`LAMP 'Dark' : i_bButton;` before `END_GROUP`. Then press **Run**."),
            code("RUN;\n\nDASHBOARD 'Staircase light'\n  GROUP 'Operation'\n    BUTTON 'Press me'   : i_bButton (COLOR := GREEN);\n  END_GROUP\n\n"
                 "  GROUP 'Staircase'\n    LAMP   'Light'      : q_bLight (COLOR := YELLOW);\n    VALUE  'Time on'    : s_fbTimer.ET;\n  END_GROUP\nEND_DASHBOARD"),
            text("## 3. Add your own cell\n\nPress **Add a cell** below, or choose something from **Template** at the top. "
                 "For a start, type `SHOW q_bLight, s_fbTimer.ET;` and press **Run**.")]


def notebooks():
    """stage: the cell whose dashboard stands at the top. needs: the notebooks that must run before."""
    def book(name, title, tip, hint, cells, **more):
        stage = max(i for i, c in enumerate(cells) if c["type"] == "code" and "END_DASHBOARD" in c["source"])
        return dict(name=name, title=title, tip=tip, hint=hint, cells=cells, stage=stage, wiki=wiki.url(WIKI[name], None), **more)
    out = [book("motor", "Motor", "Start a motor and set its speed.", "Press **Start**. Then move the slider: the motor follows.",
                motor_notebook(), order=[3, 4, 1, 6, 8]),
           book("sandbox", "Try it yourself", "An example to change, and room for your own cells.",
                "Press **Press me**. The light goes on for 3 s.", own_notebook())]
    for name, (title, tip, hint) in EXAMPLES.items():
        cells = json.loads(read(ROOT / "notebooks" / f"{name}.ipynb"))["cells"]
        out.append(book(name, title, tip, hint, [dict(type=c["cell_type"], source=tab_names("".join(c["source"]))) for c in cells],
                        **({"needs": NEEDS[name]} if name in NEEDS else {})))
    books = {b["name"]: b for b in out}
    assert sorted(books) == sorted(n for names in GROUPS.values() for n in names), "every example needs one group"
    return [dict(books[n], group=group) for group, names in GROUPS.items() for n in names]


def package_files():
    files = {f"plc_notebook/{p.relative_to(PACKAGE).as_posix()}": read(p) for p in sorted(PACKAGE.rglob("*.py"))
             if p.name not in ("__main__.py", "client.py", "catalog.py", "librarian.py")}
    return dict(files, **{"browser.py": read(DEMO / "browser.py")})


def page_data():
    schema = json.loads(read(PACKAGE / "labextension" / "schemas" / "plc-notebook" / "templates.json"))
    return dict(notebooks=notebooks(), widgets={p.name: read(p) for p in sorted(PACKAGE.glob("*.js"))},
                worker=read(DEMO / "worker.js"),
                templates=[{k: t[k] for k in ("label", "code")} | {"name": t.get("unitName", t["name"])}
                           for t in schema["properties"]["templates"]["default"]])


def digest():
    """Changes with everything that goes into the page. It stands in the page, so a test can see that it is outdated."""
    parts = [package_files(), page_data(), *(read(DEMO / f) for f in ("build.py", "page.css", "page.html", "page.js",
             "python_modules.txt")), *(read(p) for p in sorted(PACKAGE.glob("*.css")))]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def slim(code):
    """Library code without docstrings and line numbers. This saves a third of the download."""
    consts = [slim(c) if isinstance(c, types.CodeType) else c for c in code.co_consts]
    if code.co_flags & 0x4000000 and isinstance(consts[0], str):                      # CO_HAS_DOCSTRING
        consts[0] = ""
    return code.replace(co_consts=tuple(consts), co_linetable=b"")


def bytecode(name, source):
    code = compile(source, name, "exec", dont_inherit=True, optimize=0)
    # Flags 1: identified by a hash that Python does not check, because the source is not there.
    return (importlib.util.MAGIC_NUMBER + (1).to_bytes(4, "little") + importlib.util.source_hash(source.encode()) +
            marshal.dumps(code))


def python_zip():
    """The needed modules of the Python library and the package, all as bytecode."""
    cache = DEMO / ".cache" / "python_stdlib.zip"
    if not cache.exists():
        cache.parent.mkdir(exist_ok=True)
        cache.write_bytes(urllib.request.urlopen(LIBRARY, timeout=60).read())
    if hashlib.sha256(cache.read_bytes()).hexdigest() != LIBRARY_SHA256:
        raise SystemExit(f"{cache} is not the expected file. Delete it and try again")
    out = io.BytesIO()
    with zipfile.ZipFile(cache) as library, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        def add(name, content):
            z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), content, zipfile.ZIP_DEFLATED, 9)
        for name in read(DEMO / "python_modules.txt").split():
            if name in STUBS:
                add(name, bytecode(name, STUBS[name]))
            else:
                old = library.read(name)
                add(name, old[:16] + marshal.dumps(slim(marshal.loads(old[16:]))))
        for name, source in package_files().items():
            add(name + "c", bytecode(name, source))
    return out.getvalue()


def first_picture():
    """What the motor dashboard shows at the start. The page draws it before the PLC has been loaded."""
    sys.path[:0] = [str(DEMO), str(PACKAGE.parent)]
    import browser
    events = []
    browser.host = lambda text: events.append(json.loads(text))
    cells = motor_notebook()

    async def run():
        for i in (3, 4, 1):
            await browser.run_cell("motor", str(i), cells[i]["source"])
        await asyncio.sleep(0.2)
    asyncio.run(run())
    widget = next(e["widget"] for e in events if e["kind"] == "widget")
    data = next(e["content"] for e in events if e["kind"] == "message" and e["content"]["type"] == "data")
    return dict(widget=widget, data=data)


def build():
    """-> (website page, python.zip, single page)"""
    if sys.version_info[:2] != (3, 13):
        raise SystemExit("The page needs bytecode of Python 3.13:\n    uv run --no-project --python 3.13 demo/build.py")
    css = "\n".join(read(p) for p in [DEMO / "page.css", *sorted(PACKAGE.glob("*.css"))])
    page = read(DEMO / "page.html")
    safe = lambda d: json.dumps(d, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")    # noqa: E731
    for mark, text in (("/*DIGEST*/", digest()), ("/*CSS*/", css), ("/*JS*/", read(DEMO / "page.js")),
                       ("/*DATA*/", safe(dict(page_data(), first=first_picture())))):
        assert page.count(mark) == 1 and "</script" not in text, mark
        page = page.replace(mark, text)
    library = python_zip()
    mark = '<script type="text/plain" id="python"></script>\n'
    assert page.count(mark) == 1 and page.count("/*VERSION*/") == 1
    page = page.replace("/*VERSION*/", hashlib.sha256(library).hexdigest()[:12])   # browsers keep no outdated library
    return (page.replace(mark, ""), library,
            page.replace(mark, mark.replace("><", f">{base64.b64encode(library).decode()}<")))


if __name__ == "__main__":
    website, library, single = build()
    WEBSITE.write_text(website, encoding="utf-8", newline="\n")
    LIBRARY_FILE.write_bytes(library)
    SINGLE.write_text(single, encoding="utf-8", newline="\n")
    for path in (WEBSITE, LIBRARY_FILE, SINGLE):
        print(f"{path}: {path.stat().st_size // 1024} KB")
