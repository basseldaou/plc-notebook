# Commands in a cell
Start and stop the PLC, write values, and test cycle by cycle.

A cell holds either parts of the program or commands. Commands take effect at once.

| Command | What it does |
|---|---|
| `RUN;` | Starts the PLC |
| `STOP;` | Stops it. The values stay |
| `RESET;` | Initial values, then STOP |
| `STEP 10;` | Runs exactly 10 cycles. Only in STOP |
| `s_fSpeed := 50.0;` | Writes a value into a variable |
| `SHOW q_bMotor, s_fSpeed;` | Prints values. Without names: all variables |
| `CONNECT;` | Opens a table with all variables, see [Watch signals](signals#the-table-of-all-variables) |
| `TRACE q_bMotor, s_fSpeed;` | Opens the [signal viewer](signals#signal-viewer) |
| `LOAD Shampoo_500ml;` | Loads a [recipe](recipes) |
| `CAPTURE Line;` | Opens the [telegram viewer](networks#telegram-viewer) of a network |
| `DASHBOARD … END_DASHBOARD` | Shows an [operator screen](dashboard) |

Several commands may stand in one cell. They run from top to bottom. Values written directly after each other reach the program in the same cycle.

## Test a program cycle by cycle

With `STEP` you test a program exactly, without having to be quick. A program with a delay of 3 seconds:

```st
PROGRAM PLC_PRG
VAR_INPUT
    i_bStartBtn : BOOL;
END_VAR
VAR_OUTPUT
    q_bMotor : BOOL;
END_VAR
VAR
    s_fbDelay : TON;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStartBtn : BOOL;
END_VAR

// Read the inputs
t_bStartBtn := i_bStartBtn;

s_fbDelay(IN := t_bStartBtn, PT := T#3s);

// Write the outputs
q_bMotor := s_fbDelay.Q;
END_PROGRAM
```

Now the test, in a second cell:

```st
STOP;
RESET;
i_bStartBtn := TRUE;
STEP 300;
SHOW q_bMotor, s_fbDelay.ET;
STEP 1;
SHOW q_bMotor, s_fbDelay.ET;
```

One cycle takes 10 ms, so 300 cycles are just under the 3 seconds: the timer begins to count in the first cycle. After one more cycle the motor runs. The result is the same every time.

Add `TRACE i_bStartBtn, s_fbDelay.ET, q_bMotor;` to see the test as a diagram.

## Connect to another PLC

`CONNECT Line1;` connects the tab to the PLC with this name. After that, all commands and dashboards of this tab work with it. The example [Operator](start:operator) uses it: it is a second screen for the conveyor.
