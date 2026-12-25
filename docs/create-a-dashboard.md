# Create a dashboard in a Jupyter notebook

This guide shows how to build an operator interface for a PLC program, step by step. You need about four cells.

You only write Structured Text and a `DASHBOARD` cell. The [wiki](https://github.com/basseldaou/plc-notebook/wiki) explains the language and lists all elements.

## Part A: a motor with start and stop

### Step 1: Create a notebook

1. Start JupyterLab.
2. Choose *File > New > Notebook*.
3. Select the kernel **PLC (Structured Text)**.

Write each of the following blocks in its own cell. Run a cell with **Shift+Enter**.

### Step 2: Give the PLC a name

```pascal
CONFIGURATION MotorDemo
  RESOURCE CPU ON VirtualPLC
    TASK MainTask (INTERVAL := T#10ms, PRIORITY := 1);
    PROGRAM Main WITH MainTask : PLC_PRG;
  END_RESOURCE
END_CONFIGURATION
```

The cell answers `OK. Waiting for a PROGRAM before a PLC can be started.`

### Step 3: Write the program

A dashboard shows and changes the variables of a program, so the program comes first.

```pascal
PROGRAM PLC_PRG
VAR_INPUT
    i_bStartBtn : BOOL;    // written by the dashboard
    i_bStopBtn  : BOOL;
    i_fSetSpeed : LREAL := 50.0;
END_VAR
VAR_OUTPUT
    q_bMotor    : BOOL;    // shown on the dashboard
    q_bCanStart : BOOL;
    q_fSpeed    : LREAL;
END_VAR
VAR
    // Values of the outputs, kept until the next cycle
    s_bMotor : BOOL;
    s_fSpeed : LREAL;
END_VAR
VAR_TEMP
    // Local copies of the inputs and outputs
    t_bStartBtn : BOOL;
    t_bStopBtn  : BOOL;
    t_fSetSpeed : LREAL;
    t_bCanStart : BOOL;
END_VAR

// Read the inputs
t_bStartBtn := i_bStartBtn;
t_bStopBtn := i_bStopBtn;
t_fSetSpeed := i_fSetSpeed;

s_bMotor := (t_bStartBtn OR s_bMotor) AND NOT t_bStopBtn;
t_bCanStart := NOT s_bMotor;

IF s_bMotor THEN
    s_fSpeed := s_fSpeed + (t_fSetSpeed - s_fSpeed) * 0.02;  // the motor speeds up slowly
ELSE
    s_fSpeed := s_fSpeed - s_fSpeed * 0.02;
END_IF

// Write the outputs
q_bMotor := s_bMotor;
q_bCanStart := t_bCanStart;
q_fSpeed := s_fSpeed;
END_PROGRAM
```

### Step 4: Make the first dashboard

```pascal
RUN;

DASHBOARD 'My motor'
  BUTTON 'Start'   : i_bStartBtn;
  BUTTON 'Stop'    : i_bStopBtn;
  LAMP   'Running' : q_bMotor;
END_DASHBOARD
```

`RUN;` starts the PLC. The dashboard appears below the cell. Press **Start**: the lamp lights up. Press **Stop**: it goes out.

Every line has the same form:

```
ELEMENT 'Text on the screen' : Variable;
```

### Step 5: Add options and groups

Change the cell to this and run it again. The new dashboard replaces the old one.

```pascal
RUN;

DASHBOARD 'My motor'
  GROUP 'Operation'
    BUTTON 'Start'   : i_bStartBtn (COLOR := GREEN, ENABLE := q_bCanStart);
    BUTTON 'Stop'    : i_bStopBtn  (COLOR := RED);
    LAMP   'Running' : q_bMotor;
  END_GROUP

  GROUP 'Speed'
    SLIDER 'Set speed'    : i_fSetSpeed (MIN := 0, MAX := 100, UNIT := '%');
    VALUE  'Actual speed' : q_fSpeed    (UNIT := '%', DECIMALS := 1);
  END_GROUP
END_DASHBOARD
```

- Options stand in brackets after the variable, separated by commas.
- `GROUP` puts elements together in one box.
- `ENABLE := q_bCanStart` makes **Start** grey while the motor runs.

### Step 6: Add a picture and a curve

`MOTOR` shows a motor that turns as fast as `q_fSpeed` says.
`TREND` draws up to three numbers over the last seconds.

```pascal
RUN;

DASHBOARD 'My motor'
  GROUP 'Operation'
    BUTTON 'Start'   : i_bStartBtn (COLOR := GREEN, ENABLE := q_bCanStart);
    BUTTON 'Stop'    : i_bStopBtn  (COLOR := RED);
    LAMP   'Running' : q_bMotor;
  END_GROUP

  GROUP 'Drive'
    MOTOR 'Motor' : q_bMotor (SPEED := q_fSpeed, MAX := 100, UNIT := '%');
  END_GROUP

  GROUP 'Speed'
    SLIDER 'Set speed'    : i_fSetSpeed (MIN := 0, MAX := 100, UNIT := '%');
  END_GROUP

  GROUP 'Curve'
    TREND : i_fSetSpeed, q_fSpeed (UNIT := '%', SECONDS := 20, MIN := 0, MAX := 100);
  END_GROUP
END_DASHBOARD
```

Press **Start** and move the slider. The motor follows the set speed.

![Dashboard with start and stop buttons, a turning motor, a slider and a curve](dashboard-motor.png)

## Part B: a moving axis

`AXES` shows a moving machine, `STATES` shows the PLCopen state machine of an axis. Use a new notebook for this part.

### Step 7: Write a program with an axis

```pascal
CONFIGURATION AxisDemo
  RESOURCE CPU ON VirtualPLC
    TASK MotionTask (INTERVAL := T#10ms, PRIORITY := 1);
    PROGRAM Main WITH MotionTask : PLC_PRG;
  END_RESOURCE
END_CONFIGURATION
```

```pascal
PROGRAM PLC_PRG
VAR_INPUT
    i_bPowerOn : BOOL;    // written by the dashboard
    i_bMoveBtn : BOOL;
    i_fTarget  : LREAL := 300.0;
END_VAR
VAR
    s_fbAxisX : AXIS_REF;    // the axis
    s_fbPower : MC_Power;
    s_fbMove  : MC_MoveAbsolute;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bPowerOn : BOOL;
    t_bMoveBtn : BOOL;
    t_fTarget  : LREAL;
END_VAR

// Read the inputs
t_bPowerOn := i_bPowerOn;
t_bMoveBtn := i_bMoveBtn;
t_fTarget := i_fTarget;

s_fbPower(Axis := s_fbAxisX, Enable := t_bPowerOn);
s_fbMove(Axis := s_fbAxisX, Execute := t_bMoveBtn, Position := t_fTarget,
         Velocity := 150.0, Acceleration := 500.0, Deceleration := 500.0);
END_PROGRAM
```

### Step 8: Show the axis

```pascal
RUN;

DASHBOARD 'My axis'
  GROUP 'Machine'
    AXES : s_fbAxisX (MIN := 0, MAX := 500, UNIT := 'mm');
  END_GROUP

  GROUP 'Operation'
    SWITCH 'Power'  : i_bPowerOn;
    INPUT  'Target' : i_fTarget (MIN := 0, MAX := 500, UNIT := 'mm');
    BUTTON 'Move'   : i_bMoveBtn (COLOR := GREEN, ENABLE := s_fbPower.Status);
  END_GROUP

  GROUP 'State'
    STATES 'Axis X' : s_fbAxisX;
  END_GROUP
END_DASHBOARD
```

1. Switch on **Power**. The state changes from `Disabled` to `Standstill`.
2. Press **Move**. The axis drives to 300 mm, and the state is `DiscreteMotion` on the way.
3. Enter another target, press **Enter**, then press **Move** again.

![Dashboard with a moving axis; the state diagram follows below](dashboard-axis.png)

`s_fbPower.Status` shows that you can also use the outputs of a function block.

A complete example with two synchronized axes is in [08_motion_dashboard.ipynb](../notebooks/08_motion_dashboard.ipynb).

## All elements

| Element | Use it for | Variable |
|---|---|---|
| `BUTTON` | A command. TRUE only while pressed | `BOOL` |
| `SWITCH` | Something that stays on or off | `BOOL` |
| `LAMP` | Showing on or off | `BOOL` |
| `VALUE` | Showing a value | any single value |
| `INPUT` | Entering a value | any single value |
| `SLIDER` | Changing a number while watching | number |
| `TREND` | A curve | 1 to 3 numbers |
| `AXES` | Moving axes | 1 to 4 `AXIS_REF` |
| `STATES` | The PLCopen state diagram | `AXIS_REF` |
| `MOTOR` | A turning motor | `BOOL`, or its speed |
| `CONVEYOR` | A belt that fills a box | `BOOL` of the belt motor |
| `MIXER` | A mixing vessel with tanks, valves and agitator | `BOOL` of each inlet valve |
| `ENERGY` | A house with solar panels, grid and battery | Power of all four |
| `RECIPES` | A choice of recipes with a **Load** button. With `EDIT` also **New…** and **Change** | Names of [recipes](../README.md#recipes) |
| `PICKPLACE` | A gantry with a gripper that packs a box | 2 `AXIS_REF` |

The options of each element are in the [README](../README.md#dashboard).

## If something does not work

| What you see | What to do |
|---|---|
| `Unexpected 'DASHBOARD'` | An old version is still running. Shut JupyterLab down, run `python -m plc_notebook stop`, start it again |
| `Not connected to a PLC` | Run the cell with the `PROGRAM` first |
| `No variable 'Moter'` | The name is not in the program. Check the spelling |
| `... must be of type BOOL, but it is LREAL` | The element does not fit the variable. See the table above |
| `Expected ';'` | A line of the dashboard does not end with `;` |
| The badge shows **STOP** and nothing reacts | Press **Run PLC** at the top of the dashboard |
| A button has no effect | The program must read the variable. Look at it with `SHOW i_bStartBtn;` |
| A switch jumps back | The program itself writes this variable in every cycle. Use a variable that only the dashboard writes |

## Use the dashboard from another notebook

The program and the dashboard can be in different notebooks. Leave the first notebook open and write in the second one:

```
DASHBOARD 'Motor, second screen' ON MotorDemo
  LAMP 'Running' : q_bMotor;
END_DASHBOARD
```
