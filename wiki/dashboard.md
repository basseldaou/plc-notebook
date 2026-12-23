# Build a dashboard
Your own operator screen, step by step.

A dashboard is a cell that begins with `DASHBOARD` and ends with `END_DASHBOARD`. In between, each line is one element: a button, a lamp, a curve. You only write what you want to see. The page draws it.

## Step 1: The program

A dashboard shows and changes the variables of a program. So the program comes first:

```st
PROGRAM PLC_PRG
VAR
    StartBtn : BOOL;                // written by the dashboard
    StopBtn  : BOOL;
    SetSpeed : LREAL := 50.0;

    Motor    : BOOL;                // shown on the dashboard
    CanStart : BOOL;
    Speed    : LREAL;
END_VAR

Motor := (StartBtn OR Motor) AND NOT StopBtn;
CanStart := NOT Motor;

IF Motor THEN
    Speed := Speed + (SetSpeed - Speed) * 0.02;     // the motor speeds up slowly
ELSE
    Speed := Speed - Speed * 0.02;
END_IF
END_PROGRAM
```

## Step 2: The first buttons

```st
RUN;

DASHBOARD 'My motor'
  BUTTON 'Start'   : StartBtn;
  BUTTON 'Stop'    : StopBtn;
  LAMP   'Running' : Motor;
END_DASHBOARD
```

Every line has the same form: **element**, **text on the screen**, colon, **variable**, semicolon.

## Step 3: Options and groups

```st
RUN;

DASHBOARD 'My motor'
  GROUP 'Operation'
    BUTTON 'Start'   : StartBtn (COLOR := GREEN, ENABLE := CanStart);
    BUTTON 'Stop'    : StopBtn  (COLOR := RED);
    LAMP   'Running' : Motor;
  END_GROUP

  GROUP 'Speed'
    SLIDER 'Set speed'    : SetSpeed (MIN := 0, MAX := 100, UNIT := '%');
    VALUE  'Actual speed' : Speed    (UNIT := '%', DECIMALS := 1);
  END_GROUP
END_DASHBOARD
```

- Options stand in brackets behind the variable, with commas in between.
- `GROUP` puts elements together in one box.
- `ENABLE := CanStart` makes the button grey while the motor runs.

## Step 4: A picture and a curve

```st
RUN;

DASHBOARD 'My motor'
  GROUP 'Operation'
    BUTTON 'Start'     : StartBtn (COLOR := GREEN, ENABLE := CanStart);
    BUTTON 'Stop'      : StopBtn  (COLOR := RED);
    SLIDER 'Set speed' : SetSpeed (MIN := 0, MAX := 100, UNIT := '%');
  END_GROUP

  GROUP 'Drive'
    MOTOR 'Motor' : Motor (SPEED := Speed, MAX := 100, UNIT := '%');
  END_GROUP

  GROUP 'Curve'
    TREND : SetSpeed, Speed (UNIT := '%', SECONDS := 20, MIN := 0, MAX := 100);
  END_GROUP
END_DASHBOARD
```

![The finished dashboard with buttons, slider, motor and curve](img/motor.png)

All elements with their options are in the [list of elements](elements).

## Good screens

- **Let the program decide.** `ENABLE` only helps the operator. Whether the motor may start must be checked in the program as well.
- **Green starts, red stops.** Use yellow for warnings.
- **Say what is missing.** A line such as `VALUE 'Next step' : Message;` with a text from the program helps more than ten lamps. The example [One axis](start:one-axis) does this.
- **Few elements for each group.** The eye finds things faster.

## Typical problems

| What you see | Reason |
|---|---|
| A switch jumps back at once | The program itself writes this variable in every cycle. Use a variable that only the dashboard writes |
| A button does nothing | The program does not read the variable. Check it with `SHOW StartBtn;` |
| An element is grey | Its `ENABLE` variable is FALSE |
| Nothing reacts, the badge says STOP | The PLC is stopped. Press **Run PLC** |

> **A button is TRUE only while you press it.** For something that stays on, use a `SWITCH`, or a latch in the program as in step 1.
