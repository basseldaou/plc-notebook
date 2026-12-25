# Names, inputs and outputs
Three rules that all examples follow: what a name says, where a variable is declared, and when to read inputs and write outputs.

You can run a program that breaks these rules. But it is harder to read, and it hides mistakes that are difficult to find.

## Kinds of variables

The most important question about a variable is: where does its value come from, and how long does it last? The letters in front of the `_` answer it.

| Begins with | Kind | Declared under | Keeps its value? |
|---|---|---|---|
| `i_` | **input** | `VAR_INPUT`, or with `AT %I…` | It comes from outside. The program never changes it |
| `q_` | **output** | `VAR_OUTPUT`, or with `AT %Q…` | It goes to the outside. The program never reads it |
| `iq_` | **in and out** | `VAR_IN_OUT` | It belongs to somebody else, and the block may change it |
| `s_` | **static** | `VAR`, `VAR RETAIN` | Yes, from one cycle to the next |
| `t_` | **temporary** | `VAR_TEMP` | No, it starts anew in every cycle |
| `g_` | **global** | `VAR_GLOBAL` | Yes, and every program can use it |
| `c` | **constant** | `VAR CONSTANT` | Never changes. It has no `_`: `cMaxSpeed` |

**Static or temporary?** Ask: do I need the value of the last cycle? A counter, a step, a timer or a motor that stays on: static. A copy of an input or a result in between: temporary.

> A temporary variable is 0 or FALSE at the start of every cycle. Give it a value before you use it. If you forget this for a counter, it never gets beyond 1.

In a **function** and a **method** there is no `VAR_TEMP`. They forget everything after each call, so what stands under `VAR` is temporary there and begins with `t_`.

## Read, calculate, write

Build every program and every block in three parts:

1. **Read** each input once and copy it into a temporary variable.
2. **Calculate** only with static and temporary variables.
3. **Write** each output once, at the end.

```st
FUNCTION_BLOCK FB_Heater
VAR_INPUT
    i_bEnable      : BOOL;
    i_fTemperature : REAL;    // °C
END_VAR
VAR_OUTPUT
    q_bHeating : BOOL;
    q_nStarts  : DINT;    // how often the heater was switched on
END_VAR
VAR
    s_fbStarted : R_TRIG;
    s_bHeating  : BOOL;    // between 19 and 21 °C it stays as it was
    s_nStarts   : DINT;
END_VAR
VAR_TEMP
    t_bEnable      : BOOL;
    t_fTemperature : REAL;
END_VAR

// Read the inputs
t_bEnable := i_bEnable;
t_fTemperature := i_fTemperature;

// Calculate
IF t_fTemperature < 19.0 THEN
    s_bHeating := TRUE;
ELSIF t_fTemperature > 21.0 THEN
    s_bHeating := FALSE;
END_IF
s_bHeating := s_bHeating AND t_bEnable;

s_fbStarted(CLK := s_bHeating);
IF s_fbStarted.Q THEN
    s_nStarts := s_nStarts + 1;
END_IF

// Write the outputs
q_bHeating := s_bHeating;
q_nStarts := s_nStarts;
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR_INPUT
    i_bOn       : BOOL := TRUE;
    i_fRoom     : REAL := 18.0;
END_VAR
VAR_OUTPUT
    q_bHeaterOn : BOOL;
END_VAR
VAR
    s_fbHeater  : FB_Heater;
END_VAR
VAR_TEMP
    t_bOn       : BOOL;
    t_fRoom     : REAL;
END_VAR

// Read the inputs
t_bOn := i_bOn;
t_fRoom := i_fRoom;

s_fbHeater(i_bEnable := t_bOn, i_fTemperature := t_fRoom);

// Write the outputs
q_bHeaterOn := s_fbHeater.q_bHeating;
END_PROGRAM
```

The part behind the `_` stays the same. So you see at once that `i_bEnable` and `t_bEnable` belong together, as do `s_bHeating` and `q_bHeating`.

Two shorter forms are allowed:

- An output that is written once and never read needs no variable in between: `q_bTooHot := t_fTemperature > 80.0;` at the end.
- A **function** has no memory. It reads its inputs directly and gives its result once, at the end.

## Why it matters

| Mistake | What can happen |
|---|---|
| An output is written in several places | The last line wins. The lamp stays dark although one line switches it on, and you search in the wrong place |
| An output is written in the middle | Another part of the program sees a value that is not finished yet |
| An output is read as memory | Somebody writes to it from outside, and your sequence takes the wrong step |
| An input is changed in the program | The real signal is lost. The signal viewer shows something that the sensor never said |
| An input is read in many places | Its value can come from another place in each line, and it is hard to replace or test |
| A temporary variable is used as memory | The value is gone in the next cycle: a counter does not count, a motor does not stay on |
| Everything is static | Nobody sees which values the program really remembers, and an old value can slip into a calculation |

The two rules for outputs are not our invention. The programming style guide of Siemens (rule DA008) asks you to write output parameters only once in each cycle and not to read your own outputs. The coding guidelines of PLCopen (rule CP12) ask for physical outputs to be written once per cycle.

## The type of a variable

The small letters behind the `_` say the type. Then comes what the variable is for, and each word begins with a capital letter.

| Letters | Type | Example |
|---|---|---|
| `b` | `BOOL` | `q_bMotor` |
| `n` | whole numbers and bits: `INT`, `DINT`, `UINT`, `BYTE`, `WORD` … | `s_nParts` |
| `f` | `REAL`, `LREAL` | `i_fTemperature` |
| `s` | `STRING` | `s_sMessage` |
| `t` | `TIME` | `i_tDelay` |
| `d`, `td`, `dt` | `DATE`, `TIME_OF_DAY`, `DATE_AND_TIME` | `s_dtStarted` |
| `a` | list (`ARRAY`) | `s_aSpeeds` |
| `e` | own names for states | `s_eStep` |
| `st` | structure | `iq_stPump` |
| `fb` | timer, counter, axis and every other block | `s_fbDelay`, `s_fbAxisX` |
| `ip` | interface | `s_ipDrive` |

So `i_tDelay` is an input that holds a time, and `t_bStart` is a temporary yes or no.

Some names have no `_`: the values inside a structure (`iq_stPump.fFlow`), properties (`fSpeed`), and the names on the standard blocks, such as `IN`, `PT` and `Q`, which stay as the standard defines them.

## Names of blocks and types

| Begins with | Kind | Example |
|---|---|---|
| `FB_` | function block | `FB_Motor` |
| `F_` | function | `F_Percent` |
| `I_` | interface | `I_Drive` |
| `E_` | own names for states | `E_Step`, with `E_Step.Fill` |
| `ST_` | structure | `ST_Pump` |
| `T_` | another name for a type | `T_Percent` |
| nothing | program, method | `PLC_PRG`, `Start` |

The letters for types and blocks follow the conventions of Beckhoff TwinCAT, and CODESYS uses similar ones. There is no common standard for the letters in front of the `_`: every maker and every company has its own. In a company, its rules count. What matters most is that all programs of a project use the same ones.

## Check your program

- Can you tell the kind and the type of every variable from its name?
- Does every variable stand in the list that belongs to its kind?
- Does every input appear only once, in the part "Read the inputs"?
- Does every output appear only once, in the part "Write the outputs"?
- Does every temporary variable get its value before it is used?

[Structured Text](structured-text) explains the language, [Timers, counters and more](blocks) how to write your own blocks.
