"""Makes the pages of the GitHub wiki, the wiki for the users, from wiki/*.md:

    python demo/wiki.py FOLDER          FOLDER is a clone of https://github.com/basseldaou/plc-notebook.wiki.git

Then commit and push that clone. In wiki/*.md, a few things are written shorter than on GitHub:
    [text](page#heading)      a page of the wiki        [text](start:one-axis)   a tab of the start page
    ```st                     code that a test runs: it goes on with the code above, `st new` begins a new notebook
    ```text                   code that is only shown
    {{blocks:Timers}}         the blocks of a group, from the catalog of the library. Also {{functions:Text}}
"""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "wiki"
sys.path.insert(0, str(ROOT / "src"))
from plc_notebook.catalog import catalog  # noqa: E402

START = "https://basseldaou.github.io/plc-notebook/"
WIKI = "https://github.com/basseldaou/plc-notebook/wiki"
PAGES = {
    "Start": ("index", "first-steps", "how-a-plc-works"),
    "Program": ("structured-text", "names-and-signals", "blocks", "functions", "commands"),
    "Operate and test": ("dashboard", "elements", "signals", "testing", "recipes"),
    "Motion": ("motion",),
    "Networks": ("networks", "profinet", "ethercat", "canopen", "modbus"),
    "Practice and help": ("examples", "ai-data-center", "messages", "glossary", "jupyterlab"),
}
ORDER = [p for pages in PAGES.values() for p in pages]


def slug(title):
    """The address of a heading, as GitHub makes it."""
    return re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")


def _generated(kind, group):
    """Markdown for a group of the library, so that the wiki says the same as the library itself."""
    known = [b for part in catalog().values() for b in part if b["group"] == group and b["kind"] == ("FUNCTION" if kind == "functions" else "FUNCTION_BLOCK")]
    if not known:
        raise SystemExit(f"The library has no group {group}")
    if kind == "functions":
        def code(b):
            return re.search(r"END_VAR\n\n(.*?)\n\nEND_PROGRAM", b["example"], re.S)[1].replace("\n", " ")
        return "\n".join(["| Function | Result | Example |", "|---|---|---|", *(f"| `{b['call']}` | {b['description']} | `{code(b)}` |" for b in known)])
    out = []
    for b in known:
        pins = [(p, "input") for p in b["inputs"]] + [(p, "output") for p in b["outputs"]]
        out += [f"### {b['name']}", "", b["description"], "", "| Name | | Type | Meaning |", "|---|---|---|---|",
                *(f"| `{p['name']}` | {way} | `{p['type']}` | {p['text']} |" for p, way in pins), "",
                "```st new", b["example"], "```", ""]
    return "\n".join(out)


def source(name):
    text = (SOURCE / f"{name}.md").read_text(encoding="utf-8")
    return re.sub(r"\{\{(\w+):([^}]+)\}\}", lambda m: _generated(m[1], m[2]), text)


def title(name):
    return source(name).split("\n", 1)[0].removeprefix("# ")


def page(name):
    """The name of the page on GitHub, which shows it as the title."""
    return "Home" if name == "index" else re.sub(r"[^\w]+", "-", title(name)).strip("-")


def notebooks(name):
    """The programs of a page, for the test -> [[code, code, ...], ...]"""
    out = []
    for new, code in re.findall(r"^```st( new)?\n(.*?)^```", source(name), re.S | re.M):
        if new or not out:
            out.append([])
        out[-1].append(code)
    return out


def url(goal, here):
    if goal.startswith("start:"):
        return START + ("#" + goal[6:] if goal[6:] else "")
    name, _, anchor = goal.partition("#")
    where = "" if not name or name == here else WIKI + ("" if name == "index" else "/" + page(name))
    return where + ("#" + anchor if anchor else "")


def convert(name):
    text = source(name).split("\n", 1)[1].lstrip("\n")                   # GitHub shows the title itself
    out = []
    for part in re.split(r"(^```.*?^```$|`[^`\n]*`)", text, flags=re.S | re.M):
        if part.startswith("```st"):
            part = re.sub(r"^```st( new)?", "```pascal", part)           # GitHub has no colours for Structured Text
        elif not part.startswith("`"):
            part = re.sub(r"!\[([^\]]+)\]\(img/", rf"![\1]({WIKI}/img/", part)
            part = re.sub(r"(?<!!)\[([^\]]+)\]\(([^)]+)\)", lambda m: m[0] if m[2].startswith("https:") else f"[{m[1]}]({url(m[2], name)})", part)
        out.append(part)
    k = ORDER.index(name)
    steps = [f"{word}: [{title(ORDER[n])}]({url(ORDER[n], name)})" for word, n in (("Back", k - 1), ("Next", k + 1)) if 0 <= n < len(ORDER)]
    return "".join(out).rstrip() + "\n\n---\n" + " · ".join(steps) + "\n"


def build():
    """-> {file name: text}"""
    unknown = {p.stem for p in SOURCE.glob("*.md")} - set(ORDER)
    if unknown:
        raise SystemExit(f"Not in PAGES: {', '.join(sorted(unknown))}")
    out = {f"{page(n)}.md": convert(n) for n in ORDER}
    out["_Sidebar.md"] = f"**[Open the virtual PLC]({START})**\n" + "".join(
        f"\n**{group}**\n" + "".join(f"- [{title(n)}]({url(n, None)})\n" for n in names) for group, names in PAGES.items())
    out["_Footer.md"] = f"[Open the virtual PLC]({START}) · Only for learning, simulation and testing, never for a real machine.\n"
    return out


def write(folder):
    files = build()
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.md"):
        if old.name not in files:
            print("Not made by this program, please check:", old.name)
    for name, text in files.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    shutil.copytree(SOURCE / "img", folder / "img", dirs_exist_ok=True)
    print(f"{folder}: {len(files)} pages")


if __name__ == "__main__":
    write(Path(sys.argv[1]))
