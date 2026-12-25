"""The user's own library: blocks in versions, kept as plain .st files in the folder plc-library beside the notebooks.

plc-library/FB_Motor/V1.st, V2.st, ...   A saved version is never changed. Editing a block adds a version.
If a block needs others, its file begins with a USES line that says which versions.
"""
import os
import re
import time
from pathlib import Path

from .engine import STError, lex, parse_st
from .engine.library import BUILTINS, PRIM_ALL, STD_FBS
from .engine.motion import ENUMS
from .engine.parser import MODIFIERS, RESERVED
from .project import CellError, Chunk, Project, split_cell

FOLDER = "plc-library"
KINDS = ("FUNCTION_BLOCK", "FUNCTION", "INTERFACE", "TYPE")
_NAME = re.compile(r"[A-Za-z_]\w*", re.ASCII)
_FILE = re.compile(r"V([1-9]\d{0,5})\.st", re.I)
_COMMENT = re.compile(r"//[^\n]*|\(\*.*?\*\)", re.S)
_WINDOWS = re.compile(r"CON|PRN|AUX|NUL|COM\d|LPT\d", re.I)      # not possible as names of folders
_TAKEN = RESERVED | set(BUILTINS) | set(STD_FBS) | PRIM_ALL | set(ENUMS) | {"USES"}


def words(source):
    return {t.u for t in lex(source) if t.kind == "id"}


def comment_text(text):
    """What the comments in text say."""
    found = [re.sub(r"^(//+|\(\*+)|\*+\)$", "", c).strip() for c in _COMMENT.findall(text)]
    return "\n".join(line.strip(" *") for c in found for line in c.splitlines()).strip()


def units(source):
    """The declarations in a cell -> [(kind, name, text with the comment above it)]. Raises CellError."""
    chunks = [c for c in split_cell(source)[0] if c.kind != "USES"]
    toks, out, i, start = lex(source), [], 0, 0
    for c in chunks:
        while toks[i].u != c.kind:
            i += 1
        head, end = i, "END_VAR" if c.kind == "VAR_GLOBAL" else "END_" + c.kind
        while toks[i].u != end:
            i += 1
        before = toks[head - 1] if head else None
        if before:                                   # a comment behind the previous statement is not ours
            start = before.pos + len(before.text)
            first = toks[head].pragmas[0][1] if toks[head].pragmas else toks[head].pos
            line_end = source.find("\n", start, first)
            start = first if line_end < 0 else line_end + 1
        head += 1
        while toks[head].u in MODIFIERS and toks[head + 1].kind == "id" and toks[head + 1].u not in RESERVED:
            head += 1                                # FUNCTION_BLOCK ABSTRACT FB_Drive
        name = "" if c.kind in ("VAR_GLOBAL", "CONFIGURATION") else toks[head].text
        out.append((c.kind, name, source[start:toks[i].pos + len(end)].strip()))
    return out


def rename_in(text, old, new):
    for t in reversed(lex(text)):
        if t.kind == "id" and t.u == old.upper():
            text = text[:t.pos] + new + text[t.pos + len(t.text):]
    return text


def uses_line(uses):
    return "USES " + ", ".join(f"{n} V{v}" for n, v in uses) + ";"


def type_text(ty, names=()):
    if ty[0] == "array":
        return f"ARRAY[{ty[1]}..{ty[2]}] OF {type_text(ty[3], names)}"
    known = {n.upper(): n for n in names}
    return STD_FBS[ty[1]]["text"] if ty[1] in STD_FBS else known.get(ty[1], ty[1])


class Versions:
    """Named texts in versions: folder/Name/V1.st, V2.st, ... A saved version is never changed."""
    noun, place = "block", "your library"            # for messages

    def __init__(self, folder):
        self.folder = Path(folder)

    # -- reading -----------------------------------------------------------------
    def _folders(self):
        try:
            found = [p for p in self.folder.iterdir() if p.is_dir() and _NAME.fullmatch(p.name)]
        except FileNotFoundError:
            return {}
        return {p.name.upper(): p for p in sorted(found, key=lambda p: p.name.upper()) if self._files(p)}

    @staticmethod
    def _files(folder):
        found = ((_FILE.fullmatch(p.name), p) for p in folder.iterdir())
        return dict(sorted((int(m[1]), p) for m, p in found if m))

    def names(self):
        return [p.name for p in self._folders().values()]

    def versions(self, name):
        """-> {version: file}; empty if there is no such block."""
        folder = self._folders().get(name.upper())
        return self._files(folder) if folder else {}

    def newest(self, name):
        return max(self.versions(name), default=0)

    def source(self, name, version):
        files = self.versions(name)
        if not files:
            raise CellError(f"There is no '{name}' in {self.place} ({self.folder})")
        if version not in files:
            raise CellError(f"There is no V{version} of {name} in {self.place}. Available: "
                            + ", ".join(f"V{v}" for v in files))
        try:
            return files[version].read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise CellError(f"Cannot read {files[version]}: {e}") from None

    def spelling(self, name):
        folder = self._folders().get(name.upper())
        return folder.name if folder else name

    def dates(self, name):
        return [dict(version=v, date=time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime)))
                for v, p in reversed(self.versions(name).items())]

    # -- changing ----------------------------------------------------------------
    def _write(self, name, version, text):
        folder = self._folders().get(name.upper()) or self.folder / name
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with open(folder / f"V{version}.st", "x", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except FileExistsError:
            raise CellError(f"{name} V{version} was saved somewhere else just now. Refresh the list and try again") \
                from None

    def check_new_name(self, name, but=""):
        if not _NAME.fullmatch(name) or len(name) > 80:
            raise CellError(f"'{name}' is not a valid name. Use letters, digits and _, and do not begin with a digit")
        if name.upper() in _TAKEN or _WINDOWS.fullmatch(name):
            raise CellError(f"'{name}' is a reserved name")
        if name.upper() != but.upper() and self.versions(name):
            raise CellError(f"There already is a '{self.spelling(name)}' in {self.place}")

    def rename(self, name, new):
        if not self.versions(name):
            raise CellError(f"There is no '{name}' in {self.place}")
        self.check_new_name(new, but=name)
        for path, text in self._rename_files(name, new).items():
            date = path.stat()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8", newline="\n")
            os.replace(tmp, path)
            os.utime(path, (date.st_atime, date.st_mtime))        # the version is as old as before
        folder = self._folders()[name.upper()]
        folder.rename(folder.with_name(new))

    def delete(self, name):
        files = self.versions(name)
        if not files:
            raise CellError(f"There is no '{name}' in {self.place}")
        folder = self._folders()[name.upper()]
        for path in files.values():
            path.unlink()
        try:
            folder.rmdir()
        except OSError:
            pass                                     # it holds files that are not ours

class UserLibrary(Versions):
    def load(self, name, version):
        """-> (chunk to compile, {needed block: version})"""
        source = self.source(name, version)
        try:
            chunks = split_cell(source)[0]
        except CellError as e:
            raise CellError(f"Library {name} V{version}, {e}") from None
        own = [c for c in chunks if c.kind != "USES"]
        if len(own) != 1 or own[0].kind not in KINDS:
            raise CellError(f"{name} V{version} in your library must contain exactly one block")
        if {n for _, n in own[0].keys} != {name.upper()}:
            raise CellError(f"The file of {name} V{version} in your library declares another name")
        own[0].label = f"Library {name} V{version}"
        return own[0], {c.uses[0].upper(): c.uses[1] for c in chunks if c.kind == "USES"}

    def resolve(self, uses, declared):
        """All library blocks that a notebook needs. What the notebook declares or pins itself has priority;
        otherwise the highest version that a block asks for."""
        typed = {n.upper(): n for n in uses}
        want = {n.upper(): v for n, v in uses.items() if n.upper() not in declared}
        pinned, loaded = set(want), {}
        while True:
            for n, v in want.items():
                if loaded.get(n, (0,))[0] != v:
                    loaded[n] = (v, *self.load(self.spelling(typed.get(n, n)), v))
            more = dict(want)
            for n in want:
                for dep, v in loaded[n][2].items():
                    if dep not in declared and dep not in pinned:
                        more[dep] = max(more.get(dep, 0), v)
            if more == want:
                return [loaded[n][1] for n in want]
            want = more

    def dependents(self, name):
        """Blocks of which any version uses this one."""
        return [n for n in self.names() if n.upper() != name.upper()
                and any(name.upper() in self._words(n, v) for v in self.versions(n))]

    def _words(self, name, version):
        try:
            return words(self.source(name, version))
        except (STError, CellError):
            return set()

    def describe(self, name, version=None):
        version = version or self.newest(name)
        name = self.spelling(name)
        info = dict(name=name, version=version, kind="", description="", inputs=[], outputs=[], inouts=[], result="",
                    source="", versions=self.dates(name))
        try:
            info["source"] = self.source(name, version)
            chunk, needs = self.load(name, version)
            kind, _, text = units(info["source"])[0]
        except CellError as e:
            return dict(info, error=str(e))
        info.update(kind=kind, needs=[f"{self.spelling(n)} V{v}" for n, v in needs.items()], source=text,
                    description=comment_text(text[:lex(text)[0].pos]))
        unit = parse_st(chunk.text)
        lines = chunk.text.splitlines()
        if unit["pous"]:
            p = unit["pous"][0]
            names = self.names()
            for d in p.decls:
                if d.section in ("input", "output", "inout"):
                    comment = re.search(r"//(.*)|\(\*(.*?)\*\)", lines[d.line - 1])
                    info[d.section + "s"].append(dict(name=d.text, type=type_text(d.type, names), text=(
                        (comment[1] or comment[2] or "").strip() if comment else "")))
            if p.ret:
                info["result"] = type_text(p.ret, names)
        elif unit["enums"]:
            spelled = {t.u: t.text for t in lex(chunk.text)}
            info["members"] = [spelled[m] for m, _, _ in unit["enums"][0].members]
        elif unit["types"]:
            kind_of = unit["types"][0]
            if hasattr(kind_of, "fields"):
                info["members"] = [f"{f.text} : {type_text(f.type, self.names())}" for f in kind_of.fields]
            else:
                info["members"] = [type_text(kind_of.type, self.names())]
        else:
            info["members"] = [m.text for m in unit["interfaces"][0].members]
        return info

    # -- changing ----------------------------------------------------------------
    def _needs(self, name, text, known):
        """Other library blocks that text mentions -> [(name, version)]."""
        used = words(text) - {name.upper()}
        library = {n.upper(): n for n in self.names()}
        found = {n: known.get(n) or (library[n], self.newest(n)) for n in used & (set(library) | set(known))}
        return sorted(found.values(), key=lambda x: x[0].upper())

    def save(self, source, uses):
        """Save the blocks of a cell. uses: versions the notebook works with. -> [(name, version, is new)]"""
        found = [u for u in units(source) if u[0] in KINDS]
        if not found:
            raise CellError("This cell has no FUNCTION_BLOCK, FUNCTION, INTERFACE or TYPE to save")
        for kind, name, text in found:
            if kind == "TYPE" and sum(len(parse_st(text)[k]) for k in ("enums", "types")) != 1:
                raise CellError("Give every type its own TYPE ... END_TYPE, so that each can be saved by itself")
            if not self.versions(name):
                self.check_new_name(name)
        known = {n.upper(): (self.spelling(n), v) for n, v in uses.items() if self.versions(n)}
        known |= {n.upper(): (n, max(self.newest(n), 1)) for _, n, _ in found}
        new, files = set(), {}
        while True:                                  # a new version of one block can make one of another necessary
            before = len(new)
            for _, n, text in found:
                needs = self._needs(n, text, known)
                files[n] = (uses_line(needs) + "\n\n" if needs else "") + text + "\n"
                old = self.newest(n)
                if n not in new and (not old or self.source(n, old) != files[n]):
                    new.add(n)
                    known[n.upper()] = (n, old + 1)
            if len(new) == before:
                break
        own = {n.upper() for _, n, _ in found}
        needed = {n: v for _, name, text in found for n, v in self._needs(name, text, known) if n.upper() not in own}
        check = Project("Check", self)
        chunks = [c for c in split_cell(source)[0] if c.kind in KINDS]
        check.update(chunks + [uses_chunk(n, v) for n, v in needed.items()], "check", "This cell")
        try:
            check.build()
        except CellError as e:
            raise CellError(f"Not saved. A library block must work without the rest of the notebook.\n{e}") from None
        for _, n, _ in found:
            if n in new:
                self._write(n, known[n.upper()][1], files[n])
        return [(n, known[n.upper()][1], n in new) for _, n, _ in found]

    def copy(self, name, version, new):
        self.check_new_name(new)
        text = self.source(name, version)
        if new.upper() in words(text):
            raise CellError(f"The name '{new}' is already used inside {name}")
        self._write(new, 1, rename_in(text, name, new))


    def _rename_files(self, name, new):
        """Also in the blocks that use it. Notebooks are not changed."""
        changes = {}
        for n in [name, *self.dependents(name)]:
            for v, path in self.versions(n).items():
                text = self.source(n, v)
                try:
                    if new.upper() != name.upper() and new.upper() in words(text):
                        raise CellError(f"The name '{new}' is already used inside {n} V{v}")
                    changes[path] = rename_in(text, name, new)
                except STError:
                    raise CellError(f"{n} V{v} has an error, so the name cannot be changed there") from None
        return changes

    def delete(self, name):
        users = self.dependents(name)
        if users:
            raise CellError(f"{name} is used by {', '.join(users)} in your library, so it cannot be deleted")
        super().delete(name)


def uses_chunk(name, version, line=1):
    return Chunk("", line, {("uses", name.upper())}, "USES", uses=(name, version))
