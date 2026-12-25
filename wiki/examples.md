# The examples
What each tab shows, how to operate it, and what you can learn from it.

## Basics

| Example | What it shows | Try this |
|---|---|---|
| [Motor](start:motor) | Start, stop and a speed that follows slowly | Change `0.02` in the program to `0.2`: the motor follows faster |
| [Try it yourself](start:try-it-yourself) | A staircase light, and room for your own code | Change the time |
| [Testing](start:testing) | A block tests another one, see [Test a program](testing) | Make a mistake on purpose and watch the tests |
| [Conveyor](start:conveyor) | A belt fills a box: latch, delay and counter | Let 5 instead of 3 bottles fill the box |
| [Operator](start:operator) | A second screen for the conveyor | Start the belt here and watch it there |
| [Interfaces](start:interfaces) | One program works with two kinds of drive | Enter 60 Hz with both drives |

## Motion

| Example | What it shows | Try this |
|---|---|---|
| [One axis](start:one-axis) | Reference, jog, positions, saved places, errors | Teach P1, move away, and go back to P1 |
| [Two axes in sync](start:two-axes-in-sync) | Two drives move one gantry | **Power**, **Home**, **Couple**, **Start** |
| [Blending](start:blending) | Two moves with and without a stop between them | Compare `mcBuffered` with `mcBlendingHigh` |
| [Gear and cam](start:gear-and-cam) | Axes follow each other | Switch on **Turn shaft** and couple the others |
| [Pick and place](start:pick-and-place) | Two axes and a gripper pack a box | Switch **Parts arrive** off: the gripper waits |

## Plants and networks

| Example | What it shows | Try this |
|---|---|---|
| [Shampoo plant](start:shampoo-plant) | A mixing plant with recipes | Make your own recipe with **New…** |
| [AI Data Center](start:ai-data-center) | Cooling and power of AI computers, see [its own page](ai-data-center) | Let a pump fail, then the grid |
| [PROFINET](start:profinet) | Filler and capper | Unplug the cable while it runs |
| [EtherCAT](start:ethercat) | Winder with two drives | Unplug the first drive, then the second one |
| [CANopen](start:canopen) | Pump and tank on one bus | Unplug the tank while the pump runs |
| [Modbus TCP](start:modbus-tcp) | Solar power, battery and house | Set **Sun** to 0 |

The tabs whose names end in **PLC** are the partners in these networks. They start by themselves.

## Practice tasks

Write the solution yourself first. Use [Try it yourself](start:try-it-yourself) for it.

### 1. Two-hand control

A press may close only while **both** buttons are pressed.

<details><summary>Show a solution</summary>

```st
PROGRAM PLC_PRG
VAR_INPUT
    i_bLeft, i_bRight : BOOL;
END_VAR
VAR_OUTPUT
    q_bPress : BOOL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bLeft  : BOOL;
    t_bRight : BOOL;
END_VAR

// Read the inputs
t_bLeft := i_bLeft;
t_bRight := i_bRight;

// Write the outputs
q_bPress := t_bLeft AND t_bRight;
END_PROGRAM
```

A real two-hand control also checks that both buttons are pressed at nearly the same time. Can you add this with a timer?

</details>

### 2. Traffic light

Red 4 s, green 4 s, yellow 1 s, and again from the beginning.

<details><summary>Show a solution</summary>

```st new
TYPE E_Light : (Red, Green, Yellow); END_TYPE

PROGRAM PLC_PRG
VAR_OUTPUT
    q_bRedLamp, q_bYellowLamp, q_bGreenLamp : BOOL;
END_VAR
VAR
    s_eLight  : E_Light;
    s_fbPhase : TON;
    s_tLength : TIME;
END_VAR

CASE s_eLight OF
    E_Light.Red, E_Light.Green: s_tLength := T#4s;
    E_Light.Yellow:             s_tLength := T#1s;
END_CASE

s_fbPhase(IN := NOT s_fbPhase.Q, PT := s_tLength);
IF s_fbPhase.Q THEN
    CASE s_eLight OF
        E_Light.Red:    s_eLight := E_Light.Green;
        E_Light.Green:  s_eLight := E_Light.Yellow;
        E_Light.Yellow: s_eLight := E_Light.Red;
    END_CASE
END_IF

// Write the outputs
q_bRedLamp := s_eLight = E_Light.Red;
q_bYellowLamp := s_eLight = E_Light.Yellow;
q_bGreenLamp := s_eLight = E_Light.Green;
END_PROGRAM
```

```st
RUN;

DASHBOARD 'Traffic light'
  LAMP 'Red'    : q_bRedLamp    (COLOR := RED);
  LAMP 'Yellow' : q_bYellowLamp (COLOR := YELLOW);
  LAMP 'Green'  : q_bGreenLamp  (COLOR := GREEN);
END_DASHBOARD
```

</details>

### 3. Car park

A car park has 20 places. Sensors at the entrance and at the exit report each car. Show the free places, and a red lamp when it is full.

<details><summary>Show a solution</summary>

```st new
PROGRAM PLC_PRG
VAR_INPUT
    i_bCarIn, i_bCarOut : BOOL;
END_VAR
VAR_OUTPUT
    q_nFree : INT;
    q_bFull : BOOL;
END_VAR
VAR
    s_fbCars : CTUD;

    // Values of the outputs, kept until the next cycle
    s_bFull  : BOOL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_bCarIn  : BOOL;
    t_bCarOut : BOOL;
END_VAR
VAR CONSTANT
    cPlaces : INT := 20;
END_VAR

// Read the inputs
t_bCarIn := i_bCarIn;
t_bCarOut := i_bCarOut;

s_fbCars(CU := t_bCarIn AND NOT s_bFull, CD := t_bCarOut AND s_fbCars.CV > 0, RESET := FALSE, LOAD := FALSE, PV := cPlaces);
s_bFull := s_fbCars.QU;

// Write the outputs
q_bFull := s_bFull;
q_nFree := cPlaces - s_fbCars.CV;
END_PROGRAM
```

```st
RUN;

DASHBOARD 'Car park'
  BUTTON 'Car drives in'  : i_bCarIn;
  BUTTON 'Car drives out' : i_bCarOut;
  VALUE  'Free places'    : q_nFree;
  LAMP   'Full'           : q_bFull (COLOR := RED);
END_DASHBOARD
```

</details>

### 4. Heating with two limits

Heat below 19 °C, stop above 21 °C. Simulate the room: it gets warmer with heating and colder without.

<details><summary>Show a solution</summary>

```st new
PROGRAM PLC_PRG
VAR_OUTPUT
    q_bHeating : BOOL;
END_VAR
VAR
    s_fRoom    : REAL := 15.0;    // °C

    // Values of the outputs, kept until the next cycle
    s_bHeating : BOOL;
END_VAR

IF s_fRoom < 19.0 THEN
    s_bHeating := TRUE;
ELSIF s_fRoom > 21.0 THEN
    s_bHeating := FALSE;
END_IF

// the simulated room
IF s_bHeating THEN
    s_fRoom := s_fRoom + 0.01;
ELSE
    s_fRoom := s_fRoom - 0.005;
END_IF

// Write the outputs
q_bHeating := s_bHeating;
END_PROGRAM
```

```st
RUN;

DASHBOARD 'Heating'
  LAMP  'Heating' : q_bHeating (COLOR := RED);
  VALUE 'Room'    : s_fRoom (UNIT := '°C', DECIMALS := 1);
  TREND 'Temperature' : s_fRoom (SECONDS := 30, MIN := 14, MAX := 23);
END_DASHBOARD
```

</details>
