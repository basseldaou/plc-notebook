# Motion control
Switch on, reference and move axes with the standard PLCopen blocks.

An **axis** is a drive that moves something to exact positions: a slide, a gripper, a roller. The blocks here follow PLCopen Motion Control, Part 1. Many real PLCs use the same names. The axis itself is simulated.

## The first axis

```st
PROGRAM PLC_PRG
VAR_INPUT
    i_bPowerOn, i_bHomeBtn, i_bMoveBtn, i_bHaltBtn : BOOL;
    i_fTarget : LREAL := 300.0;    // mm
END_VAR
VAR
    s_fbAxisX  : AXIS_REF;    // the axis
    s_fbPower  : MC_Power;
    s_fbHome   : MC_Home;
    s_fbMove   : MC_MoveAbsolute;
    s_fbStopIt : MC_Halt;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bPowerOn : BOOL;
    t_bHomeBtn : BOOL;
    t_bMoveBtn : BOOL;
    t_bHaltBtn : BOOL;
    t_fTarget  : LREAL;
END_VAR

// Read the inputs
t_bPowerOn := i_bPowerOn;
t_bHomeBtn := i_bHomeBtn;
t_bMoveBtn := i_bMoveBtn;
t_bHaltBtn := i_bHaltBtn;
t_fTarget := i_fTarget;

s_fbPower(Axis := s_fbAxisX, Enable := t_bPowerOn);
s_fbHome(Axis := s_fbAxisX, Execute := t_bHomeBtn, Position := 0.0);
s_fbMove(Axis := s_fbAxisX, Execute := t_bMoveBtn, Position := t_fTarget,
         Velocity := 150.0, Acceleration := 500.0, Deceleration := 500.0);
s_fbStopIt(Axis := s_fbAxisX, Execute := t_bHaltBtn, Deceleration := 500.0);
END_PROGRAM
```

```st
RUN;

DASHBOARD 'My axis'
  GROUP 'Machine'
    AXES : s_fbAxisX (MIN := 0, MAX := 500, UNIT := 'mm', TARGET := i_fTarget);
  END_GROUP
  GROUP 'Operation'
    SWITCH 'Power'     : i_bPowerOn;
    BUTTON 'Reference' : i_bHomeBtn (COLOR := BLUE, ENABLE := s_fbPower.Status);
    INPUT  'Target'    : i_fTarget (MIN := 0, MAX := 500, UNIT := 'mm');
    BUTTON 'Move'      : i_bMoveBtn (COLOR := GREEN, ENABLE := s_fbPower.Status);
    BUTTON 'Halt'      : i_bHaltBtn (COLOR := RED);
  END_GROUP
  GROUP 'State'
    STATES 'Axis X' : s_fbAxisX;
  END_GROUP
END_DASHBOARD
```

1. Switch on **Power**. The state changes from *Disabled* to *Standstill*.
2. Press **Reference**. The axis finds its zero point.
3. Press **Move**. The axis drives to 300 mm and brakes in time.
4. Enter another target and press **Move** again.

The example [One axis](start:one-axis) also shows jogging, saved positions, limits and errors.

![One axis with target, home position and saved positions](img/axis.png)

## How the blocks work

- Call every block in every cycle. `Axis := s_fbAxisX` says which axis is meant.
- A **rising edge** of `Execute` starts a command. Holding it does nothing more.
- The outputs tell you what happens:

| Output | Meaning |
|---|---|
| `Busy` | The command is working |
| `Active` | The command controls the axis now |
| `Done` | Finished |
| `CommandAborted` | Another command took over |
| `Error`, `ErrorID` | Refused or failed, and why. See [error numbers](#error-numbers) |

## States of an axis

| State | Meaning |
|---|---|
| *Disabled* | The drive is off |
| *Standstill* | Ready, no motion |
| *Homing* | Looking for the reference |
| *DiscreteMotion* | On the way to a target |
| *ContinuousMotion* | Moving without an end |
| *SynchronizedMotion* | Follows another axis |
| *Stopping* | `MC_Stop` brakes and blocks the axis |
| *ErrorStop* | An error. Only `MC_Reset` leads out of it |

## Two moves without a stop

Normally a new command interrupts the old one. With `BufferMode` it waits, or the axis passes smoothly from one move into the next:

| BufferMode | What happens |
|---|---|
| `mcAborting` | The new command takes over at once. This is the normal case |
| `mcBuffered` | The axis stops at the first target, then goes on |
| `mcBlendingLow` | Passes the first target at the lower of the two velocities |
| `mcBlendingPrevious` | … at the velocity of the first move |
| `mcBlendingNext` | … at the velocity of the second move |
| `mcBlendingHigh` | … at the higher velocity |

Try it in the example [Blending](start:blending).

## Axes that follow each other

- **Gear** (`MC_GearIn`): the slave follows the master with a fixed ratio, like two gear wheels.
- **Cam** (`MC_CamIn`): the slave follows a curve. For each position of the master there is a position of the slave.

Both are in the example [Gear and cam](start:gear-and-cam). [Two axes in sync](start:two-axes-in-sync) moves a gantry with two drives.

## The axis itself

Set up an axis with a call: `s_fbAxisX(SoftLimitEnable := TRUE, SoftLimitNegative := 0.0, SoftLimitPositive := 500.0);`

| Member | Meaning |
|---|---|
| `Modulo` | Length of one turn for a rotary axis, for example 360.0. 0 means a linear axis |
| `MaxVelocity`, `MaxAcceleration` | Limits. At first 1000 units/s and 10000 units/s² |
| `SoftLimitEnable`, `SoftLimitNegative`, `SoftLimitPositive` | Ends of the travel |
| `HomingVelocity`, `SimHomePosition` | Speed of the reference run, and where the reference switch is |
| `SimLag` | How late the simulated axis follows |
| `SimFault` | TRUE simulates a drive fault |
| `ActualPosition`, `ActualVelocity` | Where the axis is, and how fast |
| `State`, `Homed` | State, and whether the reference is known |
| `AxisErrorID`, `ErrorText` | Number of the error, and what it means in words |

## Blocks for the axis

{{blocks:Axis}}

## Blocks for moves

{{blocks:Moves}}

## Blocks for synchronized motion

{{blocks:Synchronized motion}}

## Blocks for reading

{{blocks:Reading}}

## Error numbers

`s_fbAxisX.ErrorText` tells you the reason in words. The numbers:

| ErrorID | Meaning | What to do |
|---|---|---|
| 1 | The axis is not switched on | Call `MC_Power` with `Enable := TRUE` |
| 2 | The axis is in *ErrorStop* | Remove the cause, then `MC_Reset` |
| 3 | Not allowed in this state | Wait until the axis stands still. Let go of `MC_Stop` |
| 10 | Velocity is 0 or too high | Change `Velocity`, or `MaxVelocity` of the axis |
| 11 | Acceleration is negative or too high | Change it, or `MaxAcceleration` of the axis |
| 12 | Position is outside one turn | Only values from 0 to `Modulo` |
| 13 | Target is outside the travel | Change the target or the software limits |
| 14 | An input value is not valid | Check the inputs of the block |
| 20 | The axis does not follow a master | Couple it first |
| 21 | Master and slave are the same axis | Use two axes |
| 22 | The cam table is not valid | At least 2 points, with rising master values |
| 23 | The slave is not at the start of the cam | Use `mcRampIn` or `mcRelative` |
| 30 | Drive fault | Switch `SimFault` off, then `MC_Reset` |
| 31 | The axis ran into a software limit | `MC_Reset`, then move back |
| 32 | The slave would have to be too fast | Slower master, or a smaller ratio |
| 33 | The command ended because of an axis error | See `AxisErrorID` |

## Differences from the standard

- Values are `LREAL` instead of `REAL`.
- `Acceleration := 0` uses the highest allowed value. `Jerk := 0` means no jerk limit.
- Not available: superimposed moves, torque, phasing, touch probe, digital cam switch, and the parts of the standard for robots and hydraulics.
- If the PLC stops, the axes freeze. A real drive would brake.
- The blocks are not certified by PLCopen.
