# Test a program
Find out whether a program does what it should, and find out again after every change.

A program that runs is not yet a program that is right. If you test by hand, you press a few buttons and look. That is a good beginning, but after the next change you would have to do everything again. So let a program do it.

The example [Testing](start:testing) shows it with the simplest block there is: a **latch**, a light with one button. The first press switches it on, the next one off.

## 1. Write down what you expect

Do this **before** you test. Every line is one test:

| Test | Button | Light must be |
|---|---|---|
| 1. Off at the start | not pressed | off |
| 2. Press switches on | pressed and held | on |
| 3. Release changes nothing | released | on |
| 4. Next press switches off | pressed and held | off |
| 5. It stays off | released | off |

## 2. Test by hand, cycle by cycle

```st
FUNCTION_BLOCK FB_Latch
VAR_INPUT
    i_bPush : BOOL;
END_VAR
VAR_OUTPUT
    q_bOut : BOOL;
END_VAR
VAR
    s_bOldPush : BOOL;    // the button in the last cycle
    s_bOut     : BOOL;
END_VAR
VAR_TEMP
    t_bPush : BOOL;
END_VAR

// Read the inputs
t_bPush := i_bPush;

IF t_bPush AND NOT s_bOldPush THEN
    s_bOut := NOT s_bOut;
END_IF
s_bOldPush := t_bPush;

// Write the outputs
q_bOut := s_bOut;
END_FUNCTION_BLOCK

PROGRAM PLC_PRG
VAR_INPUT
    i_bPush : BOOL;
END_VAR
VAR_OUTPUT
    q_bLight : BOOL;
END_VAR
VAR
    s_fbLatch : FB_Latch;
END_VAR
VAR_TEMP
    t_bPush : BOOL;
END_VAR

// Read the inputs
t_bPush := i_bPush;

s_fbLatch(i_bPush := t_bPush);

// Write the outputs
q_bLight := s_fbLatch.q_bOut;
END_PROGRAM
```

```st
STOP;
RESET;
i_bPush := TRUE;
STEP 1;
SHOW q_bLight;
STEP 21;
SHOW q_bLight;
i_bPush := FALSE;
STEP 10;
SHOW q_bLight;
```

The light must be TRUE all three times. More about `STEP` is in [Commands in a cell](commands#test-a-program-cycle-by-cycle).

## 3. Let a block do it

A test block does the same as you, only faster and always in the same way. For each line of the table it

1. **does** something: it sets the inputs of the block,
2. **compares** the outputs with what you expect, in every cycle,
3. **writes down** the result: Passed or Failed.

In the example, the table stands in two lists. The complete code is in the tab [Testing](start:testing):

```text
cPush     : ARRAY[1..5] OF BOOL := [FALSE, TRUE, FALSE, TRUE, FALSE];
cExpected : ARRAY[1..5] OF BOOL := [FALSE, TRUE, TRUE, FALSE, FALSE];
```

## A test is red. What now?

**A red test is not a fault of the test.** It says that the block does something else than you expect.

1. Read which test failed. In the table you see what was done and what should have happened.
2. Look at the signals in the [signal viewer](signals#signal-viewer).
3. Correct the **block**, not the test. Change the test only if you expected the wrong thing.
4. Run **all** tests again. A repair in one place often breaks something in another.

Try it: make a mistake on purpose, as in chapter 7 of the example. A test that never gets red is worth nothing.

## What you should test

| Question | Example |
|---|---|
| Is everything off at the start? | No motor may run after switching on |
| What if a button is **held**? | After a fault, the machine must not start by itself |
| What if two buttons are pressed at the same time? | Stop must win over Start |
| What about the limits? | 0, the largest value, one more than that, a negative number |
| What if a value changes in the middle? | A new recipe while a batch is running |
| What if a signal is missing? | The cable of a sensor is unplugged |

> Tests in the simulation do not replace the acceptance of a real machine. Safety functions need their own proof.
