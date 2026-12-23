# Structured Text
The programming language: variables, calculations, decisions and loops.

Structured Text is one of the languages of the standard IEC 61131-3. What you learn here also helps you with real PLCs.

## A program

```st
PROGRAM PLC_PRG
VAR
    Temperature : REAL := 20.0;     // a number, 20.0 at the start
    Limit_High  : REAL := 80.0;
    TooHot      : BOOL;             // TRUE or FALSE
END_VAR

TooHot := Temperature > Limit_High;
END_PROGRAM
```

- All variables stand between `VAR` and `END_VAR`, each with a **name**, a **type** and, if you want, a start value.
- The program itself follows below.
- `:=` puts the value on the right into the variable on the left. A single `=` compares.
- Every statement ends with a semicolon.
- `//` starts a comment. Longer comments stand between `(*` and `*)`.
- Capital and small letters make no difference: `Motor` and `MOTOR` are the same variable.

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

Also possible: `SINT`, `LINT`, and the types without a sign `USINT`, `UINT`, `UDINT`, `ULINT`.

> **A number that gets too large turns over.** An `INT` at 32,767 becomes -32,768 with the next `+ 1`. For counters that run for a long time, use `DINT`.

**Changing the type:** a `REAL` does not fit into an `INT` without your help. Write `REAL_TO_INT(x)`. This works for all pairs, for example `INT_TO_REAL` or `TIME_TO_DINT` (in milliseconds).

## Constants and lists

```st new
PROGRAM PLC_PRG
VAR CONSTANT
    MaxSpeed : REAL := 100.0;           // cannot be changed while running
END_VAR
VAR
    Speeds   : ARRAY[1..4] OF REAL := [10.0, 25.0, 50.0, 100.0];
    Step     : INT := 2;
    SetSpeed : REAL;
END_VAR

SetSpeed := MIN(Speeds[Step], MaxSpeed);
END_PROGRAM
```

`ARRAY[1..4]` is a list with the places 1 to 4. A place outside the list, such as `Speeds[5]`, puts the PLC into FAULT. If the number can be wrong, limit it first: `LIMIT(1, Step, 4)`.

## Own names for states

```st new
TYPE E_Light : (Red, Yellow, Green); END_TYPE

PROGRAM PLC_PRG
VAR
    Light : E_Light := E_Light.Red;
    Drive : BOOL;
END_VAR

Drive := Light = E_Light.Green;
END_PROGRAM
```

This is an **enumeration**. `E_Light.Green` is easier to read than the number 2.

## Calculate and compare

| Sign | Meaning | Example |
|---|---|---|
| `+` `-` `*` `/` | calculate | `Level / 2.0` |
| `MOD` | remainder of a division | `7 MOD 3` is 1 |
| `=` `<>` | equal, not equal | `Step = 3` |
| `<` `>` `<=` `>=` | compare | `Level >= 90.0` |
| `NOT` `AND` `OR` `XOR` | combine `BOOL` values | `Ready AND NOT Fault` |

- Multiplication comes before addition, comparison before `AND`, `AND` before `OR`. When in doubt, use brackets.
- A division of two whole numbers cuts off the decimals: `7 / 2` is 3, but `7.0 / 2.0` is 3.5.
- Do not test decimal numbers with `=`. Use `ABS(a - b) < 0.01` instead.

All functions, such as `LIMIT`, `MAX`, `SQRT` or `CONCAT`, are in the [list of functions](functions).

## Decide: IF

```st new
PROGRAM PLC_PRG
VAR
    Level : REAL := 50.0;
    Pump, Alarm : BOOL;
END_VAR

IF Level < 20.0 THEN
    Pump := TRUE;
ELSIF Level > 80.0 THEN
    Pump := FALSE;
END_IF

Alarm := Level < 5.0 OR Level > 95.0;
END_PROGRAM
```

Between 20 and 80 neither condition is true, so the pump keeps its state. This gap is called **hysteresis**: it prevents the pump from switching on and off all the time.

## Choose: CASE

`CASE` is the best way to write a **sequence**, a machine that works step by step:

```st new
TYPE E_Step : (Wait, Fill, Mix, Empty); END_TYPE

PROGRAM PLC_PRG
VAR
    StartBtn : BOOL;
    Step     : E_Step;
    InValve, Mixer, OutValve : BOOL;
    Level    : REAL;
    mixTime  : TON;
END_VAR

CASE Step OF
    E_Step.Wait:
        IF StartBtn THEN Step := E_Step.Fill; END_IF
    E_Step.Fill:
        IF Level >= 100.0 THEN Step := E_Step.Mix; END_IF
    E_Step.Mix:
        IF mixTime.Q THEN Step := E_Step.Empty; END_IF
    E_Step.Empty:
        IF Level <= 0.0 THEN Step := E_Step.Wait; END_IF
END_CASE

// what is on in which step
InValve  := Step = E_Step.Fill;
Mixer    := Step = E_Step.Mix;
OutValve := Step = E_Step.Empty;
mixTime(IN := Mixer, PT := T#3s);

// there is no real tank, so these lines play its part
IF InValve THEN Level := Level + 0.5; END_IF
IF OutValve THEN Level := Level - 0.5; END_IF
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
    MIXER : InValve (LEVEL := Level, MAX := 100, UNIT := 'l', DRAIN := OutValve);
  END_GROUP
  GROUP 'Operation'
    BUTTON 'Start'  : StartBtn (COLOR := GREEN);
    VALUE  'Step'   : Step;
    LAMP   'Mixing' : Mixer;
  END_GROUP
END_DASHBOARD
```

## Repeat: FOR

```st new
PROGRAM PLC_PRG
VAR
    Values  : ARRAY[1..5] OF REAL := [3.0, 8.0, 5.0, 9.0, 1.0];
    Sum     : REAL;
    Average : REAL;
    i       : INT;
END_VAR

Sum := 0.0;
FOR i := 1 TO 5 DO
    Sum := Sum + Values[i];
END_FOR
Average := Sum / 5.0;
END_PROGRAM
```

There are also `WHILE condition DO … END_WHILE` and `REPEAT … UNTIL condition END_REPEAT`. `EXIT` leaves a loop, `CONTINUE` goes to the next round.

> **A loop runs completely within one cycle.** It cannot wait for something that happens outside. An endless loop puts the PLC into FAULT.

## What is not available

`STRUCT`, lists with more than one dimension, pointers, inheritance (`EXTENDS`), and the graphical languages.
