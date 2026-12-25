# Timers, counters and more
The ready-made standard blocks, and how to write your own.

## How to use a block

A **function block** is a part with a memory, such as a timer. You need three steps:

```st
PROGRAM PLC_PRG
VAR_INPUT
    i_bStartBtn : BOOL;
END_VAR
VAR_OUTPUT
    q_bMotor : BOOL;
END_VAR
VAR
    s_fbDelay : TON;    // 1. declare it: this is one timer
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStartBtn : BOOL;
END_VAR

// Read the inputs
t_bStartBtn := i_bStartBtn;

s_fbDelay(IN := t_bStartBtn, PT := T#3s);  // 2. call it in every cycle

// Write the outputs
q_bMotor := s_fbDelay.Q;                   // 3. read its output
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
    i_bStart : BOOL;
    i_bStop  : BOOL;
END_VAR
VAR_OUTPUT
    q_bRun    : BOOL;
    q_nStarts : DINT;
END_VAR
VAR
    s_fbStarted : R_TRIG;

    // Values of the outputs, kept until the next cycle
    s_bRun      : BOOL;
    s_nStarts   : DINT;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStart : BOOL;
    t_bStop  : BOOL;
END_VAR

// Read the inputs
t_bStart := i_bStart;
t_bStop := i_bStop;

s_bRun := (t_bStart OR s_bRun) AND NOT t_bStop;
s_fbStarted(CLK := s_bRun);
IF s_fbStarted.Q THEN
    s_nStarts := s_nStarts + 1;
END_IF

// Write the outputs
q_bRun := s_bRun;
q_nStarts := s_nStarts;
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR_INPUT
    i_bStart1, i_bStart2, i_bStopAll : BOOL;
END_VAR
VAR
    s_fbPump, s_fbFan : FB_Motor;    // two motors, each with its own memory
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStart1  : BOOL;
    t_bStart2  : BOOL;
    t_bStopAll : BOOL;
END_VAR

// Read the inputs
t_bStart1 := i_bStart1;
t_bStart2 := i_bStart2;
t_bStopAll := i_bStopAll;

s_fbPump(i_bStart := t_bStart1, i_bStop := t_bStopAll);
s_fbFan(i_bStart := t_bStart2, i_bStop := t_bStopAll);
END_PROGRAM
```

- `VAR_INPUT` (`i_`): values that come in. `VAR_OUTPUT` (`q_`): results. `VAR` (`s_`): the memory inside. `VAR_TEMP` (`t_`): values that are needed only during this call.
- The block reads its inputs first and writes each output once at the end. In between it works only with `s_` and `t_` variables. [Names, inputs and outputs](names-and-signals) tells you why.
- `VAR_IN_OUT` (`iq_`) hands over a variable that the block may change directly.

## Build on an existing block

You need a block that can do the same as another one and a little more? Do not copy it. Write `EXTENDS`, and the new block has everything that the old one has:

```st new
FUNCTION_BLOCK FB_Motor
VAR_INPUT
    i_bStart : BOOL;
    i_bStop  : BOOL;
END_VAR
VAR_OUTPUT
    q_bRun : BOOL;
END_VAR
VAR
    s_bRun : BOOL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStart : BOOL;
    t_bStop  : BOOL;
END_VAR

// Read the inputs
t_bStart := i_bStart;
t_bStop := i_bStop;

s_bRun := (t_bStart OR s_bRun) AND NOT t_bStop;

// Write the outputs
q_bRun := s_bRun;
END_FUNCTION_BLOCK

FUNCTION_BLOCK FB_CountedMotor EXTENDS FB_Motor
VAR_OUTPUT
    q_nStarts : DINT;
END_VAR
VAR
    s_fbStarted : R_TRIG;
    s_nStarts   : DINT;
END_VAR

SUPER^();                      // everything that FB_Motor does
s_fbStarted(CLK := s_bRun);    // s_bRun comes from FB_Motor
IF s_fbStarted.Q THEN
    s_nStarts := s_nStarts + 1;
END_IF

// Write the outputs
q_nStarts := s_nStarts;
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR_INPUT
    i_bStart, i_bStop : BOOL;
END_VAR
VAR
    s_fbPump : FB_CountedMotor;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bStart : BOOL;
    t_bStop  : BOOL;
END_VAR

// Read the inputs
t_bStart := i_bStart;
t_bStop := i_bStop;

s_fbPump(i_bStart := t_bStart, i_bStop := t_bStop);
END_PROGRAM
```

- `SUPER^();` runs the code of the old block. Without this line it does not run.
- A [method](#interfaces-methods-and-properties) of the old block can be replaced: write one with the same name, inputs and type. `SUPER^.Name()` still calls the old one, `THIS^.Name()` the one of this block.
- The new block can also use all variables of the old one. Do not declare a variable with the same name again. Only a `VAR_TEMP` may have the same name: then the new block works with its own.
- A block can extend only one other block.
- `FUNCTION_BLOCK ABSTRACT` is only a pattern for other blocks. `FUNCTION_BLOCK FINAL` cannot be extended.
- The ready-made blocks such as `TON` cannot be extended. Declare them as a variable.

## Write your own function

A **function** has no memory. It calculates one result from its inputs:

```st new
FUNCTION F_Percent : REAL
VAR_INPUT
    i_fValue, i_fLow, i_fHigh : REAL;
END_VAR
VAR
    t_fResult : REAL;
END_VAR

IF i_fHigh > i_fLow THEN
    t_fResult := LIMIT(0.0, (i_fValue - i_fLow) / (i_fHigh - i_fLow) * 100.0, 100.0);
ELSE
    t_fResult := 0.0;
END_IF

F_Percent := t_fResult;
END_FUNCTION

PROGRAM PLC_PRG
VAR_INPUT
    i_fPressure : REAL := 4.0;    // bar
END_VAR
VAR_OUTPUT
    q_fPercent : REAL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_fPressure : REAL;
END_VAR

// Read the inputs
t_fPressure := i_fPressure;

// Write the outputs
q_fPercent := F_Percent(i_fValue := t_fPressure, i_fLow := 0.0, i_fHigh := 10.0);
END_PROGRAM
```

The result is the value that you give to the name of the function. Because a function forgets everything, its own variables stand under `VAR` and still begin with `t_`.

## Interfaces, methods and properties

For larger programs. An **interface** says what a block must be able to do. The program then works with any block that offers it, for example with two kinds of drive. The example [Interfaces](start:interfaces) shows this step by step.

```st new
INTERFACE I_Drive
    METHOD Start : BOOL
    END_METHOD
    PROPERTY fSpeed : REAL
        GET
        END_GET
    END_PROPERTY
END_INTERFACE

FUNCTION_BLOCK FB_Fan IMPLEMENTS I_Drive
VAR
    s_bOn : BOOL;
END_VAR

METHOD Start : BOOL
    s_bOn := TRUE;
    Start := TRUE;
END_METHOD

PROPERTY fSpeed : REAL
GET
    fSpeed := SEL(s_bOn, 0.0, 50.0);
END_GET
END_PROPERTY
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR_INPUT
    i_bGo : BOOL;
END_VAR
VAR_OUTPUT
    q_bOk    : BOOL;
    q_fSpeed : REAL;
END_VAR
VAR
    s_fbFan   : FB_Fan;
    s_ipDrive : I_Drive;

    // Values of the outputs, kept until the next cycle
    s_bOk     : BOOL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bGo : BOOL;
END_VAR

// Read the inputs
t_bGo := i_bGo;

s_ipDrive := s_fbFan;
IF t_bGo THEN
    s_bOk := s_ipDrive.Start();
END_IF

// Write the outputs
q_bOk := s_bOk;
q_fSpeed := s_ipDrive.fSpeed;
END_PROGRAM
```

- A **method** is an action of a block, a **property** is a value that can be read or written.
- A variable of the type of an interface must refer to a block before you use it. Test with `s_ipDrive <> 0`.
