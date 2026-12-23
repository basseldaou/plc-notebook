# First steps
The start page, its buttons, and your first change to a program.

## Operate a machine

1. Open the [start page](start:motor). The tab **Motor** is open. Wait until the line at the top says **Running**.
2. Press **Start**. The motor turns.
3. Move the slider **Set speed**. The motor follows slowly, as a real one does.
4. Press **Stop**.

Behind the buttons a virtual PLC runs the program that you see further down on the same page.

![The dashboard of the motor example](img/motor.png)

## The page

| Part | What it is |
|---|---|
| **Tabs** at the top | Every tab is another machine with its own program |
| **Machine** | The dashboard: buttons, lamps, sliders, moving pictures and curves |
| **Text** | Explains the program and tells you what to try |
| **Cells** | The grey fields with program code. You can change all of them |

| Button | What it does |
|---|---|
| **Run all** | Runs all cells of this tab from top to bottom. The machine then works with your changes |
| **+ Add cell** | An empty cell for your own code, below the cell you worked in |
| **Template** | Inserts a ready-made pattern, for example a program or a function block. Key: Alt+T |
| **Start over** | Brings back the original and removes your changes in this tab |
| **Help** | Explains every button |
| **▶ Run** at a cell | Runs only this cell. Key: Shift+Enter |
| **+ Add below** | An empty cell below this one |
| **Delete** | Removes a cell. Only at cells that you added yourself |
| **Dark** / **Light** | Changes the colours of the page |

Rest the mouse on a button to see what it does. The **1-minute tour** at the top shows the page step by step.

> **Your changes are not saved.** They are gone when you reload the page. Copy what you want to keep into a text file.

## Change a program

1. Open [Try it yourself](start:try-it-yourself). It is a staircase light: press the button, and the light goes on for 3 seconds.
2. In the program, find `PT := T#3s`. Change it to `PT := T#10s`.
3. Press **▶ Run** above the cell. The cell answers `OK`.
4. Press the button on the dashboard again. The light now stays on for 10 seconds.

If you made a typing mistake, the cell shows a message with the line. The old program keeps running until the new one is correct. More about this in [Messages and help](messages).

## Use the examples of this wiki

Nearly every grey field with code in this wiki works. Copy it with the symbol in its upper right corner. Then:

1. Open [Try it yourself](start:try-it-yourself).
2. Replace the program in the first cell with the new one and press **▶ Run**.
3. If the example has a dashboard, replace the code in the second cell with it and press **▶ Run** there. The new dashboard appears at the top.
4. To see values without a dashboard, add a cell with `SHOW;` or `CONNECT;` and run it.

> **One tab, one program.** Replace the old program instead of adding a second one. Otherwise the PLC does not know which one to run.

## On a phone

The page works on phones and tablets. Swipe the row of tabs sideways to see all of them. For writing longer programs, a keyboard is more comfortable.
