# Watch signals
See what happens inside: values, the table of all variables, and the signal viewer.

| You want to … | Use |
|---|---|
| see a value once | `SHOW q_bMotor, s_fSpeed;` |
| see and change all variables live | `CONNECT;` |
| see how signals change over time | `TRACE q_bMotor, s_fSpeed;` |
| see a curve on the dashboard | the element `TREND` |

## The table of all variables

Run a cell with `CONNECT;`.

- **Checkbox:** click it to switch a `BOOL` between TRUE and FALSE.
- **Other values:** choose the variable in the row above the table, enter the value, and press **Write**.
- **Run**, **Stop**, **Step** and **Reset** control the PLC.
- **Grey checkboxes** cannot be changed, for example outputs of timers and constants.

If a value jumps back at once, the program writes it in every cycle. Change the inputs of the program instead.

## Signal viewer

`TRACE` draws a timing diagram. The PLC records every variable in every cycle, so nothing is too short to be seen, even if it happened before you opened the viewer.

![Signal viewer with switching signals above and curves below](img/signals.png)

`BOOL` signals are drawn as steps, numbers and times as curves.

| You want to … | Do this |
|---|---|
| read values at a moment | Point at the diagram. The values appear on the left |
| measure a time | Click the first place, then the second one. A third click removes the marks |
| look at something in peace | Press **Live**. It changes to **Paused**. Then drag the diagram |
| see more or less time | Choose the time at the top, use **+** and **−**, or the mouse wheel with Ctrl held |
| go exactly to the next change | Click the diagram, then Shift and an arrow key |
| move by one cycle | Arrow keys |
| add or remove a signal | Use the field for signals, and the cross beside the name |
| work on with the values elsewhere | **Save CSV** saves the visible part as a table |

The last 20,000 changes of each signal are kept. `RESET` and a changed program start a new recording.

## Find a mistake: a method

1. **Describe it exactly.** "The motor does not start when I press Start."
2. **Follow the way of the signal:** button, conditions, output. Write all of these variables into one `TRACE`.
3. **Do it once** and press **Live** to hold the diagram.
4. **Look for the first signal that is not as you expect.** The mistake is in the line that writes this signal.
5. Change one thing at a time, and try again.

> **Test with `STEP`.** For short events, stop the PLC and run single cycles. [Test a program cycle by cycle](commands#test-a-program-cycle-by-cycle) shows how.
