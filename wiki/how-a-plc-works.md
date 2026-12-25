# How a PLC works
The cycle, inputs and outputs, and the states RUN, STOP and FAULT.

## The cycle

A PLC does the same thing again and again, for example 100 times per second:

1. **Read** all inputs: buttons, sensors.
2. **Run** the program once, from the first line to the last.
3. **Write** all outputs: motors, valves, lamps.

This is one **cycle**. The time from one cycle to the next is the **cycle time**. Here it is normally 10 ms.

Most mistakes of beginners come from forgetting the cycle. Look at this program:

```st
PROGRAM PLC_PRG
VAR_INPUT
    i_bButton : BOOL;
END_VAR
VAR
    s_nCount : INT;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bButton : BOOL;
END_VAR

// Read the inputs
t_bButton := i_bButton;

IF t_bButton THEN
    s_nCount := s_nCount + 1;
END_IF
END_PROGRAM
```

You press the button for half a second. `s_nCount` does not become 1, but about 50: the line runs in every cycle while the button is pressed. To count once for each press, use an [edge](blocks#edges):

```st new
PROGRAM PLC_PRG
VAR_INPUT
    i_bButton : BOOL;
END_VAR
VAR
    s_nCount    : INT;
    s_fbPressed : R_TRIG;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bButton : BOOL;
END_VAR

// Read the inputs
t_bButton := i_bButton;

s_fbPressed(CLK := t_bButton);
IF s_fbPressed.Q THEN
    s_nCount := s_nCount + 1;
END_IF
END_PROGRAM
```

## Three rules that follow from it

- **Never wait in a program.** A loop that waits for a button never ends, because the button is only read at the start of the next cycle. Ask in every cycle: "Is it pressed now?"
- **The last line wins.** If two lines set the same variable, only the second one counts.
- **Static variables remember, temporary ones forget.** What stands under `VAR` (names with `s_`) keeps its value from one cycle to the next. What stands under `VAR_TEMP` (names with `t_`) starts anew in every cycle.

## The most important program: start and stop

```st new
PROGRAM PLC_PRG
VAR_INPUT
    i_bStartBtn : BOOL;
    i_bStopBtn  : BOOL;
END_VAR
VAR_OUTPUT
    q_bMotor : BOOL;
END_VAR
VAR
    // Values of the outputs, kept until the next cycle
    s_bMotor : BOOL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStartBtn : BOOL;
    t_bStopBtn  : BOOL;
END_VAR

// Read the inputs
t_bStartBtn := i_bStartBtn;
t_bStopBtn := i_bStopBtn;

s_bMotor := (t_bStartBtn OR s_bMotor) AND NOT t_bStopBtn;

// Write the outputs
q_bMotor := s_bMotor;
END_PROGRAM
```

Read it like this: the motor runs if start is pressed **or** if it is already running, **and** if stop is not pressed. So it stays on after you let go of the start button. This is called a **latch**. If both buttons are pressed, stop wins.

## RUN, STOP and FAULT

The coloured badge on every dashboard shows the state of the PLC.

| State | Meaning | How to get out |
|---|---|---|
| **RUN** | The program runs cycle by cycle | |
| **STOP** | The PLC waits. All values stay as they are | `RUN;` in a cell, or **Run PLC** on the dashboard |
| **FAULT** | The program did something impossible, for example a division by zero. All outputs are off | Correct the program and run its cell. Or `RESET;` and then `RUN;` |

## What happens to the values

| Action | Values |
|---|---|
| You run a changed program | All variables start again with their initial values |
| You run an unchanged cell | Nothing changes, the machine goes on |
| `STOP;` and then `RUN;` | The program goes on where it was |
| `RESET;` | Initial values, and then STOP |

Variables under `VAR RETAIN` keep their values in all these cases. Use this for saved positions or settings.

```st new
PROGRAM PLC_PRG
VAR
    s_bMotor : BOOL;
END_VAR
VAR RETAIN
    s_fSetSpeed : REAL := 50.0;    // keeps its value at RESET
END_VAR
END_PROGRAM
```

## Set the cycle time

A `CONFIGURATION` gives the PLC a name and a cycle time. Without it, the name comes from the tab and the cycle time is 10 ms.

```st new
CONFIGURATION Line1
  RESOURCE CPU ON VirtualPLC
    TASK Fast (INTERVAL := T#20ms, PRIORITY := 1);
    PROGRAM Main WITH Fast : PLC_PRG;
  END_RESOURCE
END_CONFIGURATION
```

- `Line1` is the name of the PLC.
- `INTERVAL` is the cycle time, at least `T#1ms`.
- `PLC_PRG` is the name of the program that runs.

A PLC can have several tasks, for example a fast one for a drive and a slow one for the temperature:

```st new
CONFIGURATION Line2
  RESOURCE CPU ON VirtualPLC
    TASK Fast (INTERVAL := T#10ms, PRIORITY := 1);
    TASK Slow (INTERVAL := T#100ms, PRIORITY := 5);
    PROGRAM Main WITH Fast : PLC_PRG;
    PROGRAM Climate WITH Slow : PRG_Climate;
  END_RESOURCE
END_CONFIGURATION

PROGRAM PLC_PRG
VAR
    s_nFast : DINT;
END_VAR

s_nFast := s_nFast + 1;
END_PROGRAM

PROGRAM PRG_Climate
VAR
    s_nSlow : DINT;
END_VAR

s_nSlow := s_nSlow + 1;
END_PROGRAM
```

When both are due in the same cycle, the one with the smaller `PRIORITY` runs first.
