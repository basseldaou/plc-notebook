# Messages and help
What the messages mean, and what to do.

A cell that cannot run shows a message with the line, and a small mark below the place. Often the real mistake is **one line higher**, for example a missing semicolon.

## The program does not load

| Message | Meaning | What to do |
|---|---|---|
| `Unknown identifier 'Moter'` | There is no variable with this name | Check the spelling, or declare it under `VAR` |
| `Expected ';' but found 'fSpeed'` | A semicolon is missing in the line before | Add it |
| `Expected ':=' or '(' after 'bMotor' but found '='` | `=` only compares | Write `:=` |
| `Expected 'THEN' but found 'q_bMotor'` | `THEN` is missing after the condition | `IF s_bReady THEN` |
| `Unexpected keyword 'END_PROGRAM'` | Something before it was not closed | Look for a missing `END_IF`, `END_CASE` or `END_FOR` |
| `Cannot convert type 'REAL' to type 'INT'` | The types do not fit | Convert: `REAL_TO_INT(s_fValue)` |
| `Cannot convert type 'INT' to type 'BOOL'` | A `BOOL` takes no number | Use `TRUE` or `FALSE` |
| `Unknown type 'FB_FOO'` | This block does not exist | Run the cell with the block first, or check the name |
| `'INN' is not an input of 'TON'` | The block has no such input | See [Timers, counters and more](blocks) |
| `Several programs found.` | Two programs in one tab | Remove one, or say with a [CONFIGURATION](how-a-plc-works#set-the-cycle-time) which one runs |

### Warnings

After a warning, the program runs all the same.

| Message | Meaning | What to do |
|---|---|---|
| `The input 'i_nSpeed' is overwritten here` | The program writes to its own input, so the value from outside is lost | Copy the input into a variable (`t_nSpeed := i_nSpeed;`) and change only the copy. [Why](names-and-signals) |
| `has no code of its own, so a call of it does nothing` | The block extends another one but does not run its code | Write `SUPER^();` into it. See [Build on an existing block](blocks#build-on-an-existing-block) |

## The PLC goes into FAULT

| Message | Meaning | What to do |
|---|---|---|
| `Array index 5 out of range [1..3]` | A place outside the list | Limit the number: `LIMIT(1, t_nIndex, 3)` |
| `Division by zero` | You divided by 0 | Check first: `IF s_nNumber <> 0 THEN` |
| `endless loop?` | A loop does not end | The condition must become FALSE inside the loop. Never wait in a loop |

Correct the program and run its cell again. The PLC then starts by itself.

## Commands and dashboards

| Message | Meaning | What to do |
|---|---|---|
| `Not connected to a PLC.` | There is no program in this tab yet | Run the cell with the `PROGRAM` first |
| `Stop the PLC before stepping` | `STEP` only works in STOP | Write `STOP;` before it |
| `No variable 'Moter'` | The dashboard names a variable that does not exist | Check the spelling |
| `must be of type BOOL, but it is LREAL` | The element does not fit the variable | See the [list of elements](elements) |
| `is a CONSTANT` | Constants cannot be written | Declare it under `VAR` |
| `'5' is not a valid BOOL value` | The value does not fit the type | Write `TRUE` or `FALSE` |

## The page

**It stays at "Loading".** The page needs an internet connection the first time. Reload it. In a company network, a firewall may block part of it.

**Everything is slow.** Close other tabs of the browser. Open only the examples that you need: each one runs its own PLC.

**The machine does not move.** Look at the badge: is it green and says RUN? If not, press **Run PLC**. In motion examples, first switch on **Power**, then find the reference.

**I have changed something and nothing works any more.** Press **Start over**. The original comes back.

**My program is gone.** The page does not save anything. Copy your program into a text file before you close it.

## Questions

**Can I control a real machine with it?** No. It is only for learning, simulation and testing.

**Does the page send my program anywhere?** No. It stays in your browser.

**Can I use my programs in a real PLC?** Structured Text is standardized, so most of it can be used after small changes. Commands such as `DASHBOARD`, `TRACE` or `NETWORK` exist only here. Test everything again on the real PLC.

**Does it cost anything?** No.
