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
            text("## The program behind it\n\nChange something and press **Run**. The motor latches on Start. "
                 "The actual speed follows the set speed."),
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


def package_files():
    files = {f"plc_notebook/{p.relative_to(PACKAGE).as_posix()}": read(p) for p in sorted(PACKAGE.rglob("*.py"))
             if p.name not in ("__main__.py", "client.py")}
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
