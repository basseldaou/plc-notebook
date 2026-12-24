# The JupyterLab edition
More comfort for larger projects: files, menus for statements, and your own library.

Everything in this wiki works in the browser. There is also an edition for **JupyterLab**, a program for notebooks. The language, the dashboards and all viewers are the same. If somebody has set it up for you, you have these things in addition:

| | Browser | JupyterLab |
|---|---|---|
| Programs, dashboards, viewers, networks | yes | yes |
| Your work is saved as a file | no | yes |
| Menus **Statement**, **Library** and **Recipe** | no | yes |
| Your own library of blocks, with versions | no | yes |
| Recipes are kept | until you reload the page | yes, with versions |
| Files as many as you like | no, fixed tabs | yes |

To start, open a notebook and choose **PLC (Structured Text)** in the upper right corner. Run a cell with Shift+Enter, or all cells with *Run > Run All Cells*. The examples are the notebooks with the numbers 01 to 22.

## Menus and keys

| Keys | Menu |
|---|---|
| Alt+T | **Template:** program, function block, function, interface, networks |
| Alt+S | **Statement:** `IF`, `CASE`, `FOR`, `WHILE`, `REPEAT` |
| Alt+L | **Library:** timers, counters, functions, motion blocks and your own blocks |
| Alt+R | **Recipe:** load a saved recipe, or make a new one |

Then press the underlined letter. Alt+S and then I inserts an `IF`. In the library, the keys stand beside each block: Alt+L, S, T, T inserts a `TON`, together with its declaration.

## Your own library

The books icon at the left edge opens the library with descriptions and examples.

1. Write a function block in a cell. The comment above it becomes its description.
2. Click into the cell and press **Save block from cell**.
3. In another notebook, choose the block and press **Insert**. The line `USES FB_Motor V1;` is added by itself.

**Versions:** if you change a block and save it again, it becomes version 2. Notebooks that use version 1 keep working as before. **Use V2** changes to the new one.

| Button | What it does |
|---|---|
| **Edit** | Puts the block into a new cell. Change it and save it: this gives a new version |
| **Copy…** | Begins a new block with this one |
| **Rename…** | Also changes the name in your other blocks, but not in notebooks |
| **Delete…** | Deletes all versions for good |

All notebooks in the same folder share the library. It is kept in the folder `plc-library`. Copy this folder to back it up or to pass it on.

## Saved recipes

The part **Recipes** in the same sidebar keeps recipes with versions:

| Button | What it does |
|---|---|
| **New recipe…** | A new cell with all settings of the running PLC |
| **Save recipe from cell** | Saves the recipe of the cell. A changed one becomes a new version |
| **Compare with** | Shows the differences to another version, or to the PLC |
| **Load into PLC** | Loads the version that you see |
| **Read from PLC…** | Saves the present values of the PLC |
| **Restore V1** | The old values become the newest version |

## Several notebooks, several PLCs

- Each notebook has its own PLC. Its name stands behind `CONFIGURATION`, otherwise it is the name of the file.
- A second notebook can work with the same PLC: `CONNECT Line1;`
- For a network, open one notebook for each PLC. It does not matter which one you start first.
- The PLCs go on running for 10 minutes after you have closed the last notebook.
