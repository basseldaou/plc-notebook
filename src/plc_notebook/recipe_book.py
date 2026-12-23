"""The recipes of a folder, in versions: plc-recipes/Shampoo_500ml/V1.st, V2.st, ... beside the notebooks.

A saved version is never changed. Everything that changes a recipe adds a version.
"""
from .blocks import Versions, comment_text, units
from .engine import STError, lex
from .project import CellError
from .recipes import meaning, read_recipe, with_name, with_values

FOLDER = "plc-recipes"


class RecipeBook(Versions):
    noun, place = "recipe", "your recipes"

    def load(self, name, version=None):
        """-> (Recipe, version)"""
        version = version or self.newest(name)
        source = self.source(name, version)
        try:
            recipe = read_recipe(source)
        except STError as e:
            raise CellError(f"Recipe {self.spelling(name)} V{version}, line {e.line}: {e.msg}") from None
        if recipe.name.upper() != name.upper():
            raise CellError(f"The file of recipe {self.spelling(name)} V{version} contains {recipe.name}")
        recipe.source = source
        return recipe, version

    def describe(self, name, version=None):
        version = version or self.newest(name)
        name = self.spelling(name)
        info = dict(name=name, version=version, kind="RECIPE", description="", items=[], source="",
                    versions=self.dates(name))
        try:
            info["source"] = source = self.source(name, version).strip()
            recipe, _ = self.load(name, version)
        except CellError as e:
            return dict(info, error=str(e))
        return dict(info, description=comment_text(source[:lex(source)[0].pos]),
                    items=[dict(name=i.path, value=i.value, text=i.text) for i in recipe.items])

    def compare(self, name, version, other):
        """-> [dict(name, value, other, same)]; None where a version does not have the variable"""
        a, b = ({i.path.upper(): i for i in self.load(name, v)[0].items} for v in (version, other))
        rows = []
        for key in [*a, *(k for k in b if k not in a)]:
            mine, theirs = a.get(key), b.get(key)
            rows.append(dict(name=(mine or theirs).path, value=mine and mine.value, other=theirs and theirs.value,
                             same=bool(mine and theirs) and meaning(mine.value) == meaning(theirs.value)))
        return rows

    # -- changing ----------------------------------------------------------------
    def _add(self, name, text):
        """Another version, if something is different. -> (name, version, is new)"""
        text = text.strip() + "\n"
        old = self.newest(name)
        if not old:
            self.check_new_name(name)
        elif self.source(name, old) == text:
            return self.spelling(name), old, False
        else:
            name = self.spelling(name)
        self._write(name, old + 1, text)
        return name, old + 1, True

    def save(self, source):
        """Save the recipes of a cell. -> [(name, version, is new)]"""
        found = [(name, text) for kind, name, text in units(source) if kind == "RECIPE"]
        if not found:
            raise CellError("This cell has no RECIPE to save")
        for name, _ in found:
            if not self.versions(name):
                self.check_new_name(name)
        return [self._add(name, text) for name, text in found]

    def restore(self, name, version):
        """The content of an old version becomes the newest one."""
        self.load(name, version)
        return self._add(name, self.source(name, version))

    def keep_values(self, name, version, new, values):
        """Like this recipe, but with other values, under the name new. -> (name, version, is new)"""
        return self._add(new, self.changed(self.load(name, version)[0], new, values))

    def changed(self, recipe, new, values):
        """The text of this recipe with other values, under the name new"""
        text = with_values(recipe.source, values)
        if new.upper() != recipe.name.upper():
            self.check_new_name(new)
            text = with_name(text, new)
        try:                                         # a value must not bring in further lines
            fine = [i.path for i in read_recipe(text).items] == [i.path for i in recipe.items]
        except STError as e:
            raise CellError(f"{e.msg}") from None
        if not fine:
            raise CellError("A recipe holds one fixed value for each variable")
        return text

    def edit(self, recipe, new, values):
        """Save a recipe that was changed on a dashboard. -> (name, version, is new)"""
        text = self.changed(recipe, new, values)
        if new.upper() != recipe.name.upper():
            text = text[lex(text)[0].pos:]           # the description belongs to the old one
        elif not self.versions(new):
            self._add(new, recipe.source)            # so far only in a cell: keep the original as V1
        return self._add(new, text)

    def copy(self, name, version, new):
        self.check_new_name(new)
        self.load(name, version)
        self._write(new, 1, with_name(self.source(name, version), new))

    def _rename_files(self, name, new):
        changes = {}
        for v, path in self.versions(name).items():
            self.load(name, v)
            changes[path] = with_name(self.source(name, v), new)
        return changes
