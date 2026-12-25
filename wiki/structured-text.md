# Structured Text
The programming language: variables, calculations, decisions and loops.

Structured Text is one of the languages of the standard IEC 61131-3. What you learn here also helps you with real PLCs.

## A program

```st
PROGRAM PLC_PRG
VAR_INPUT
    i_fTemperature : REAL := 20.0;    // a number, 20.0 at the start
END_VAR
VAR_OUTPUT
    q_bTooHot : BOOL;    // TRUE or FALSE
END_VAR
VAR
    s_fLimitHigh : REAL := 80.0;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_fTemperature : REAL;
END_VAR

// Read the inputs
t_fTemperature := i_fTemperature;

// Write the outputs
q_bTooHot := t_fTemperature > s_fLimitHigh;
END_PROGRAM
```

- All variables stand at the top, each with a **name**, a **type** and, if you want, a start value.
- The program itself follows below.
- `:=` puts the value on the right into the variable on the left. A single `=` compares.
- Every statement ends with a semicolon.
- `//` starts a comment. Longer comments stand between `(*` and `*)`.
- Capital and small letters make no difference: `q_bMotor` and `Q_BMOTOR` are the same variable.
- The first letters of a name say what kind of variable it is: `i_` input, `q_` output, `s_` static (it keeps its value), `t_` temporary (new in every cycle). Each kind has its own list: `VAR_INPUT`, `VAR_OUTPUT`, `VAR` and `VAR_TEMP`.
- The program reads its inputs first, then calculates, and writes its outputs last. The page [Names, inputs and outputs](names-and-signals) explains why.

## Data types

| Type | Holds | Example |
|---|---|---|
| `BOOL` | yes or no | `TRUE`, `FALSE` |
| `INT` | whole number, -32,768 to 32,767 | `42` |
| `DINT` | whole number, about ±2 billion | `100000` |
| `REAL` | number with decimals, about 7 digits | `3.14` |
| `LREAL` | number with decimals, about 15 digits | `3.14159265` |
| `TIME` | a time | `T#500ms`, `T#2s`, `T#1m30s` |
| `STRING` | text | `'Pump 1'` |
| `BYTE`, `WORD`, `DWORD`, `LWORD` | 8, 16, 32 or 64 bits | `16#FF`, `2#1010` |
| `DATE`, `TIME_OF_DAY`, `DATE_AND_TIME` | day, time of day, both | `D#2026-12-24`, `TOD#06:30:00`, `DT#2026-12-24-06:30:00` |

Also possible: `SINT`, `LINT`, and the types without a sign `USINT`, `UINT`, `UDINT`, `ULINT`.

> **A number that gets too large turns over.** An `INT` at 32,767 becomes -32,768 with the next `+ 1`. For counters that run for a long time, use `DINT`.

**Changing the type:** a `REAL` does not fit into an `INT` without your help. Write `REAL_TO_INT(s_fValue)`. This works for all pairs, for example `INT_TO_REAL` or `TIME_TO_DINT` (in milliseconds).

## Constants and lists

```st new
PROGRAM PLC_PRG
VAR_OUTPUT
    q_fSetSpeed : REAL;
END_VAR
VAR CONSTANT
    cMaxSpeed : REAL := 100.0;    // cannot be changed while running
END_VAR
VAR
    s_aSpeeds : ARRAY[1..4] OF REAL := [10.0, 25.0, 50.0, 100.0];
    s_nStep   : INT := 2;
END_VAR

// Write the outputs
q_fSetSpeed := MIN(s_aSpeeds[s_nStep], cMaxSpeed);
END_PROGRAM
```

`ARRAY[1..4]` is a list with the places 1 to 4. A place outside the list, such as `s_aSpeeds[5]`, puts the PLC into FAULT. If the number can be wrong, limit it first: `LIMIT(1, s_nStep, 4)`.

A list can have more than one dimension, like a table: `s_aHeights : ARRAY[1..3, 1..4] OF REAL;` has 3 rows with 4 places each. `s_aHeights[2, 4]` is the last place in the second row.

## Own names for states

```st new
TYPE E_Light : (Red, Yellow, Green); END_TYPE

PROGRAM PLC_PRG
VAR_OUTPUT
    q_bDrive : BOOL;
END_VAR
VAR
    s_eLight : E_Light := E_Light.Red;
END_VAR

// Write the outputs
q_bDrive := s_eLight = E_Light.Green;
END_PROGRAM
```

This is an **enumeration**. `E_Light.Green` is easier to read than the number 2.

## Structures

A **structure** keeps values together that belong together:

```st new
TYPE ST_Pump :
STRUCT
    sName    : STRING := 'Pump';
    fFlow    : REAL;             // l/min
    bRunning : BOOL;
END_STRUCT
END_TYPE

PROGRAM PLC_PRG
VAR
    s_aPumps : ARRAY[1..2] OF ST_Pump;
END_VAR
VAR_TEMP
    // Intermediate results
    t_fTotal : REAL;
    t_nIndex : INT;
END_VAR

s_aPumps[1].bRunning := TRUE;
s_aPumps[1].fFlow := 12.5;

t_fTotal := 0.0;
FOR t_nIndex := 1 TO 2 DO
    IF s_aPumps[t_nIndex].bRunning THEN
        t_fTotal := t_fTotal + s_aPumps[t_nIndex].fFlow;
    END_IF
END_FOR
END_PROGRAM
```

A dot leads to a value inside: `s_aPumps[1].fFlow`. With `s_stSpare := s_aPumps[1];` you copy the whole structure at once.

You can also give a type a name of your own: `TYPE T_Percent : INT (0..100); END_TYPE`.

## Calculate and compare

| Sign | Meaning | Example |
|---|---|---|
| `+` `-` `*` `/` | calculate | `s_fLevel / 2.0` |
| `MOD` | remainder of a division | `7 MOD 3` is 1 |
| `=` `<>` | equal, not equal | `s_nStep = 3` |
| `<` `>` `<=` `>=` | compare | `s_fLevel >= 90.0` |
| `NOT` `AND` `OR` `XOR` | combine `BOOL` values | `s_bReady AND NOT s_bFault` |

- Multiplication comes before addition, comparison before `AND`, `AND` before `OR`. When in doubt, use brackets.
- A division of two whole numbers cuts off the decimals: `7 / 2` is 3, but `7.0 / 2.0` is 3.5.
- Do not test decimal numbers with `=`. Use `ABS(t_fA - t_fB) < 0.01` instead.

All functions, such as `LIMIT`, `MAX`, `SQRT` or `CONCAT`, are in the [list of functions](functions).

## Decide: IF

```st new
PROGRAM PLC_PRG
VAR_INPUT
    i_fLevel : REAL := 50.0;
END_VAR
VAR_OUTPUT
    q_bPump, q_bAlarm : BOOL;
END_VAR
VAR
    // Values of the outputs, kept until the next cycle
    s_bPump : BOOL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_fLevel : REAL;
END_VAR

// Read the inputs
t_fLevel := i_fLevel;

IF t_fLevel < 20.0 THEN
    s_bPump := TRUE;
ELSIF t_fLevel > 80.0 THEN
    s_bPump := FALSE;
END_IF

// Write the outputs
q_bPump := s_bPump;
q_bAlarm := t_fLevel < 5.0 OR t_fLevel > 95.0;
END_PROGRAM
```

Between 20 and 80 neither condition is true, so the pump keeps its state. This gap is called **hysteresis**: it prevents the pump from switching on and off all the time.

## Choose: CASE

`CASE` is the best way to write a **sequence**, a machine that works step by step:

```st new
TYPE E_Step : (Wait, Fill, Mix, Empty); END_TYPE

PROGRAM PLC_PRG
VAR_INPUT
    i_bStartBtn : BOOL;
END_VAR
VAR_OUTPUT
    q_bInValve, q_bMixer, q_bOutValve : BOOL;
END_VAR
VAR
    s_eStep     : E_Step;
    s_fLevel    : REAL;
    s_fbMixTime : TON;
END_VAR
VAR_TEMP
    // Local copies of the inputs and outputs
    t_bStartBtn : BOOL;
    t_bInValve  : BOOL;
    t_bMixer    : BOOL;
    t_bOutValve : BOOL;
END_VAR

// Read the inputs
t_bStartBtn := i_bStartBtn;

CASE s_eStep OF
    E_Step.Wait:
        IF t_bStartBtn THEN s_eStep := E_Step.Fill; END_IF
    E_Step.Fill:
        IF s_fLevel >= 100.0 THEN s_eStep := E_Step.Mix; END_IF
    E_Step.Mix:
        IF s_fbMixTime.Q THEN s_eStep := E_Step.Empty; END_IF
    E_Step.Empty:
        IF s_fLevel <= 0.0 THEN s_eStep := E_Step.Wait; END_IF
END_CASE

// what is on in which step
t_bInValve  := s_eStep = E_Step.Fill;
t_bMixer    := s_eStep = E_Step.Mix;
t_bOutValve := s_eStep = E_Step.Empty;
s_fbMixTime(IN := t_bMixer, PT := T#3s);

// there is no real tank, so these lines play its part
IF t_bInValve THEN s_fLevel := s_fLevel + 0.5; END_IF
IF t_bOutValve THEN s_fLevel := s_fLevel - 0.5; END_IF

// Write the outputs
q_bInValve := t_bInValve;
q_bMixer := t_bMixer;
q_bOutValve := t_bOutValve;
END_PROGRAM
```

- In each cycle, only the branch of the present step runs.
- `CASE` also works with numbers: `1:`, `2, 3:` or `4..9:`. `ELSE` covers all others.
- Keep two things apart: first decide which step comes next, then switch the outputs. Such programs are easy to read and to test.

With this dashboard you can watch it:

```st
RUN;

DASHBOARD 'Mixing tank'
  GROUP 'Tank'
    MIXER : q_bInValve (LEVEL := s_fLevel, MAX := 100, UNIT := 'l', DRAIN := q_bOutValve);
  END_GROUP
  GROUP 'Operation'
    BUTTON 'Start'  : i_bStartBtn (COLOR := GREEN);
    VALUE  'Step'   : s_eStep;
    LAMP   'Mixing' : q_bMixer;
  END_GROUP
END_DASHBOARD
```

## Repeat: FOR

```st new
PROGRAM PLC_PRG
VAR_OUTPUT
    q_fAverage : REAL;
END_VAR
VAR
    s_aValues : ARRAY[1..5] OF REAL := [3.0, 8.0, 5.0, 9.0, 1.0];
END_VAR
VAR_TEMP
    // Intermediate results
    t_fSum   : REAL;
    t_nIndex : INT;
END_VAR

t_fSum := 0.0;
FOR t_nIndex := 1 TO 5 DO
    t_fSum := t_fSum + s_aValues[t_nIndex];
END_FOR

// Write the outputs
q_fAverage := t_fSum / 5.0;
END_PROGRAM
```

There are also `WHILE condition DO … END_WHILE` and `REPEAT … UNTIL condition END_REPEAT`. `EXIT` leaves a loop, `CONTINUE` goes to the next round.

> **A loop runs completely within one cycle.** It cannot wait for something that happens outside. An endless loop puts the PLC into FAULT.

## What is not available

Pointers and references, inheritance (`EXTENDS`), and the graphical languages.
