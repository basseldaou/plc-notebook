# Timers, counters and more
The ready-made standard blocks, and how to write your own.

## How to use a block

A **function block** is a part with a memory, such as a timer. You need three steps:

```st
PROGRAM PLC_PRG
VAR
    StartBtn : BOOL;
    Motor    : BOOL;
    delay    : TON;                          // 1. declare it: this is one timer
END_VAR

delay(IN := StartBtn, PT := T#3s);           // 2. call it in every cycle
Motor := delay.Q;                            // 3. read its output
END_PROGRAM
```

- Each timer needs its own variable. For two delays, declare two `TON`.
- Call the block **in every cycle**, not inside an `IF`. Otherwise its time does not go on correctly.
- Inputs that you leave out keep their last value.

## Timers

{{blocks:Timers}}

## Counters

{{blocks:Counters}}

## Edges

An edge is the moment at which a signal changes.

{{blocks:Edges}}

## Flip-flops

{{blocks:Flip-flops}}

## Write your own function block

If you need the same thing several times, write it once. This block switches a motor and counts how often it was started:

```st new
FUNCTION_BLOCK FB_Motor
VAR_INPUT
    Start : BOOL;
    Stop  : BOOL;
END_VAR
VAR_OUTPUT
    Run    : BOOL;
    Starts : DINT;
END_VAR
VAR
    started : R_TRIG;
END_VAR

Run := (Start OR Run) AND NOT Stop;
started(CLK := Run);
IF started.Q THEN
    Starts := Starts + 1;
END_IF
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR
    Start1, Start2, StopAll : BOOL;
    pump, fan : FB_Motor;                    // two motors, each with its own memory
END_VAR

pump(Start := Start1, Stop := StopAll);
fan(Start := Start2, Stop := StopAll);
END_PROGRAM
```

- `VAR_INPUT`: values that come in. `VAR_OUTPUT`: results. `VAR`: the memory inside.
- `VAR_IN_OUT` hands over a variable that the block may change directly.

## Write your own function

A **function** has no memory. It calculates one result from its inputs:

```st new
FUNCTION F_Percent : REAL
VAR_INPUT
    Value, Low, High : REAL;
END_VAR

IF High > Low THEN
    F_Percent := LIMIT(0.0, (Value - Low) / (High - Low) * 100.0, 100.0);
ELSE
    F_Percent := 0.0;
END_IF
END_FUNCTION

PROGRAM PLC_PRG
VAR
    Pressure : REAL := 4.0;                  // bar
    Percent  : REAL;
END_VAR

Percent := F_Percent(Value := Pressure, Low := 0.0, High := 10.0);
END_PROGRAM
```

The result is the value that you give to the name of the function.

## Interfaces, methods and properties

For larger programs. An **interface** says what a block must be able to do. The program then works with any block that offers it, for example with two kinds of drive. The example [Interfaces](start:interfaces) shows this step by step.

```st new
INTERFACE I_Drive
    METHOD Start : BOOL
    END_METHOD
    PROPERTY Speed : REAL
        GET
        END_GET
    END_PROPERTY
END_INTERFACE

FUNCTION_BLOCK FB_Fan IMPLEMENTS I_Drive
VAR
    on : BOOL;
END_VAR

METHOD Start : BOOL
    on := TRUE;
    Start := TRUE;
END_METHOD

PROPERTY Speed : REAL
GET
    Speed := SEL(on, 0.0, 50.0);
END_GET
END_PROPERTY
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR
    fan   : FB_Fan;
    drive : I_Drive;
    Go    : BOOL;
    Ok    : BOOL;
    Speed : REAL;
END_VAR

drive := fan;
IF Go THEN
    Ok := drive.Start();
END_IF
Speed := drive.Speed;
END_PROGRAM
```

- A **method** is an action of a block, a **property** is a value that can be read or written.
- A variable of the type of an interface must refer to a block before you use it. Test with `drive <> 0`.
