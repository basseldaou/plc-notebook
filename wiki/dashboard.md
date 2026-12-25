# Build a dashboard
Your own operator screen, step by step.

A dashboard is a cell that begins with `DASHBOARD` and ends with `END_DASHBOARD`. In between, each line is one element: a button, a lamp, a curve. You only write what you want to see. The page draws it.

## Step 1: The program

A dashboard shows and changes the variables of a program. So the program comes first:

```st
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

## Step 2: The first buttons

```st
RUN;

DASHBOARD 'My motor'
  BUTTON 'Start'   : i_bStartBtn;
  BUTTON 'Stop'    : i_bStopBtn;
  LAMP   'Running' : q_bMotor;
END_DASHBOARD
```

Every line has the same form: **element**, **text on the screen**, colon, **variable**, semicolon.

## Step 3: Options and groups

```st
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

- Options stand in brackets behind the variable, with commas in between.
- `GROUP` puts elements together in one box.
- `ENABLE := q_bCanStart` makes the button grey while the motor runs.

## Step 4: A picture and a curve

```st
RUN;

DASHBOARD 'My motor'
  GROUP 'Operation'
    BUTTON 'Start'     : i_bStartBtn (COLOR := GREEN, ENABLE := q_bCanStart);
    BUTTON 'Stop'      : i_bStopBtn  (COLOR := RED);
    SLIDER 'Set speed' : i_fSetSpeed (MIN := 0, MAX := 100, UNIT := '%');
  END_GROUP

  GROUP 'Drive'
    MOTOR 'Motor' : q_bMotor (SPEED := q_fSpeed, MAX := 100, UNIT := '%');
  END_GROUP

  GROUP 'Curve'
    TREND : i_fSetSpeed, q_fSpeed (UNIT := '%', SECONDS := 20, MIN := 0, MAX := 100);
  END_GROUP
END_DASHBOARD
```

![The finished dashboard with buttons, slider, motor and curve](img/motor.png)

All elements with their options are in the [list of elements](elements).

## Good screens

- **Let the program decide.** `ENABLE` only helps the operator. Whether the motor may start must be checked in the program as well.
- **Green starts, red stops.** Use yellow for warnings.
- **Say what is missing.** A line such as `VALUE 'Next step' : s_sMessage;` with a text from the program helps more than ten lamps. The example [One axis](start:one-axis) does this.
- **Few elements for each group.** The eye finds things faster.

## Typical problems

| What you see | Reason |
|---|---|
| A switch jumps back at once | The program itself writes this variable in every cycle. Use a variable that only the dashboard writes |
| A button does nothing | The program does not read the variable. Check it with `SHOW i_bStartBtn;` |
| An element is grey | Its `ENABLE` variable is FALSE |
| Nothing reacts, the badge says STOP | The PLC is stopped. Press **Run PLC** |

> **A button is TRUE only while you press it.** For something that stays on, use a `SWITCH`, or a latch in the program as in step 1.
