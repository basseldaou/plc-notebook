# plc-notebook

plc-notebook is a virtual PLC for JupyterLab. It lets you develop, simulate and test control programs in
IEC 61131-3 Structured Text directly in a notebook, without PLC hardware and without writing any Python.

- **Programming:** function blocks, interfaces and a block library with versions
- **Recipes:** sets of values in versions, checked and loaded in one PLC cycle
- **Motion control:** simulated axes with function blocks based on PLCopen Motion Control
- **Testing:** live variables, cycle-by-cycle execution and a signal viewer that records every cycle
- **Operation:** dashboards described in the notebook itself
- **Collaboration between notebooks:** several notebooks can connect to the same running PLC

**For simulation, training and testing only.** Do not use it to control a real machine.

**[Try it in your browser](https://basseldaou.github.io/plc-notebook/)**, without Jupyter and without installing anything.
The **[wiki](https://github.com/basseldaou/plc-notebook/wiki)** explains everything for users, step by step.
It also works on a phone. To keep a copy, download the single file
[docs/plc-notebook-demo.html](docs/plc-notebook-demo.html) and open it with a double click. It needs an internet
connection to load Python for the browser.

## Contents

- [Install](#install)
- [What a cell can contain](#what-a-cell-can-contain)
- [Live panel](#live-panel)
- [Dashboard](#dashboard)
- [Templates](#templates)
- [Statements](#statements)
- [Library](#library)
- [Recipes](#recipes)
- [Interfaces, properties and methods](#interfaces-properties-and-methods)
- [Motion control](#motion-control)
- [Network](#network)
  - [PROFINET](#profinet)
  - [EtherCAT](#ethercat)
  - [CANopen](#canopen)
  - [Modbus TCP](#modbus-tcp)
  - [Rules for all networks](#rules-for-all-networks)
  - [Telegram viewer](#telegram-viewer)
  - [What is real and what is simulated](#what-is-real-and-what-is-simulated)
- [Signal viewer](#signal-viewer)
- [Configuration](#configuration)
- [Rules in the examples](#rules-in-the-examples)
- [Behaviour](#behaviour)
- [Limits](#limits)
- [Tests](#tests)
- [Licence and notices](#licence-and-notices)

## Install

Run this in the folder that contains `pyproject.toml`:

```
python -m pip install -e .
python -m plc_notebook install
```

Restart JupyterLab and reload its browser page, then choose the kernel **PLC (Structured Text)**.
Start with `notebooks/01_conveyor.ipynb`, then open `notebooks/02_operator.ipynb` next to it. `notebooks/23_testing.ipynb` shows how one block tests another one.

To remove it: `python -m plc_notebook uninstall`, then `python -m pip uninstall plc-notebook`.

## What a cell can contain

**Declarations:** `PROGRAM`, `FUNCTION_BLOCK`, `FUNCTION`, `INTERFACE`, `TYPE` (enumerations, structures and own type names), `VAR_GLOBAL`, `CONFIGURATION`,
`RECIPE` for [recipes](#recipes), `NETWORK` for [a network between PLCs](#network), and `USES` for blocks from [your library](#library).
All cells of a notebook together form one PLC project. Running a changed cell rebuilds and reloads the PLC with
initial values, except for `VAR RETAIN` in programs and `VAR_GLOBAL RETAIN`. Running an unchanged cell leaves the PLC alone.

**Online commands:**

| Command | Effect |
|---|---|
| `CONNECT Line1;` | Connect to a PLC and open its live panel. Without a name: this notebook's PLC |
| `RUN;` `STOP;` | Start or stop the cyclic task |
| `RESET;` | Initial values, then STOP. Variables in `VAR RETAIN` keep their values |
| `STEP 10;` | Run exactly 10 cycles (in STOP) |
| `i_bStartBtn := TRUE;` | Write a value. Neighbouring writes take effect in the same cycle |
| `LOAD Shampoo_500ml;` | Write all values of a [recipe](#recipes) in the same cycle, or none. With a version: `LOAD Shampoo_500ml V2;` |
| `TRACE q_bMotor, s_fbDelay.ET;` | Open the signal viewer. Without names: the inputs and outputs |
| `CAPTURE Line;` | Open the telegram viewer of a [network](#network). Without a name: this notebook's first network |
| `SHOW q_bMotor, s_fbDelay.ET;` | Print current values. Without names: all variables |

## Live panel

`CONNECT` opens a panel with all variables.

- **BOOL:** click the checkbox to switch between TRUE and FALSE. This works while the PLC runs and while it is stopped.
- **Other types:** enter the variable and the value in the row above the table, then press **Write**.
- Outputs of function blocks and constants are read only, so their checkbox is grey.
- If the program itself assigns a variable in every cycle, your change is overwritten at once and the box jumps back.
  Change the inputs of the program instead.

## Dashboard

A `DASHBOARD` cell describes an operator interface. Run the cell to open it. Every example
notebook has one; the largest is in `notebooks/08_motion_dashboard.ipynb`.
New to this? Follow the step-by-step guide [Create a dashboard](docs/create-a-dashboard.md).

```
DASHBOARD 'Conveyor'
  GROUP 'Operation'
    BUTTON 'Start'    : i_bStartBtn (COLOR := GREEN, ENABLE := s_bReady);
    LAMP   'Running'  : q_bMotor;
    INPUT  'Velocity' : i_fSpeed (MIN := 0, MAX := 400, UNIT := 'mm/s');
  END_GROUP
END_DASHBOARD
```

Every element has the form `ELEMENT 'Text' : Variable (options);`

| Element | Variable | Shows or does | Options |
|---|---|---|---|
| `BUTTON` | `BOOL` | TRUE while pressed | `COLOR`, `ENABLE` |
| `SWITCH` | `BOOL` | Switches between TRUE and FALSE | `ENABLE` |
| `LAMP` | `BOOL` | Lights up at TRUE | `COLOR` |
| `VALUE` | any single value | The present value | `UNIT`, `DECIMALS` |
| `INPUT` | any single value | Field to enter a value, Enter writes it | `MIN`, `MAX`, `UNIT`, `ENABLE` |
| `SLIDER` | number | Writes while it is moved | `MIN`, `MAX` (both needed), `UNIT`, `ENABLE` |
| `AXES` | 1 to 4 `AXIS_REF` | Moving axes on one scale. A beam joins neighbours while one of them is in `SynchronizedMotion` | `MIN`, `MAX` (both needed), `UNIT`. With one axis also marks: `TARGET`, `HOME` (number variables), `POINTS` (array of numbers, shown as P1, P2, ...) |
| `STATES` | `AXIS_REF` | PLCopen state diagram with the present state, the last change and the axis error | |
| `TREND` | 1 to 3 numbers | Lines over the last seconds | `SECONDS` (10), `MIN`, `MAX`, `UNIT` |
| `MOTOR` | `BOOL`, or a number as speed | A motor whose fan turns | `SPEED` (a number variable), `MAX` (speed at 100 %, normally 100), `UNIT` |
| `CONVEYOR` | `BOOL` of the belt motor | A belt with bottles, a photo-eye and a box | `POSITION` (place of the bottle in %), `COUNT` with `MAX` (bottles in the box) |
| `PICKPLACE` | 2 `AXIS_REF`: to the side, up and down | A gantry with gripper, a belt with parts and a box | `MIN`, `MAX` (of the first axis), `DEPTH` (second axis at the table; 0 is up), `SIZE` of a part, `PICK` (position of the belt end), `BOXX` and `BOXZ` (arrays with the places in the box), `GRIPPER`, `HELD` (`BOOL`), `COUNT` (parts in the box). All needed. `FEED` (next part on the belt in %) |
| `RECIPES` | 1 to 12 [recipes](#recipes) instead of a variable, for example `Shampoo_500ml, Soap_250ml V2` | The operator chooses a recipe, sees what differs from the PLC, and loads it. With `EDIT` also makes and changes recipes | `ENABLE`, `EDIT` |
| `MIXER` | 1 to 5 `BOOL`: the inlet valves | A mixing vessel with storage tanks, pipes, agitator and heating jacket | `LEVEL` with `MAX` (required), `UNIT`, `LABELS` (one text for each valve), `AGITATOR` (rpm), `TEMPERATURE`, `HEATER`, `COOLER`, `DRAIN` |
| `ENERGY` | 4 numbers: power of solar panels, grid, battery and house | A house whose power flows can be seen | `LEVEL` (required: charge of the battery in %), `MAX` (highest power, normally 10), `UNIT`, `LABELS` (four names, such as `'Generator, Grid, Battery, Computers'`), `FAILED` (`BOOL`: the grid is out). Positive means: solar gives, grid is bought, battery is charged, house consumes |
| `COOLING` | 2 numbers: speeds of two pumps in % | A hall of computers with its water cooling | `CHIP`, `COLD`, `WARM` (temperatures), `FLOW`, `MAX` (highest flow), all required; `HOT` (normally 80), `FAN` and `LOAD` in %, `FAULT1`, `FAULT2` (`BOOL`) |

- `GROUP 'Title'` ... `END_GROUP` puts elements in one box.
- `COLOR` is `GREEN`, `RED`, `YELLOW`, `BLUE` or `GRAY`.
- `ENABLE` names a `BOOL` variable. While it is FALSE, the element is grey. This only helps the operator: the program must
  check the condition itself.
- `DASHBOARD 'Title' ON Line1` connects to the PLC of another notebook.
- A pressed button is released when you let go, leave the browser window or close the dashboard.
- Values arrive about 20 times per second. For every single cycle use `TRACE`.
- A stop button here is not an emergency stop.

## Templates

Press **Alt+T**, or click **Template** in the notebook toolbar. Then choose with the arrow keys and Enter, or press the
underlined letter:

| Keys | Template |
|---|---|
| Alt+T, P | Program |
| Alt+T, B | Function block |
| Alt+T, F | Function |
| Alt+T, I | Interface |
| Alt+T, R | Interface property |
| Alt+T, M | Interface method |
| Alt+T, N | PROFINET network |
| Alt+T, E | EtherCAT network |
| Alt+T, C | CANopen network |
| Alt+T, D | Modbus TCP network |

- A template goes into the current cell if it is empty, otherwise into a new cell below.
- A property or method goes into the interface or function block that contains the cursor. In a function block it comes
  with a body. Anywhere else it comes with a new interface around it.
- The name is selected everywhere it occurs, so typing renames it. A name already used in the notebook gets a number.
- To change the templates or the keys: *Settings > Settings Editor > PLC Templates* or *Keyboard Shortcuts*.

The menu appears only in notebooks with the PLC kernel, and only in JupyterLab.

## Statements

Press **Alt+S**, or click **Statement** in the notebook toolbar. Then choose with the arrow keys and Enter, or press the
underlined letter:

| Keys | Statement | Use it to |
|---|---|---|
| Alt+S, I | `IF` | do something only if a condition is TRUE |
| Alt+S, E | `IF … ELSE` | choose between two ways |
| Alt+S, L | `IF … ELSIF … ELSE` | choose between several conditions |
| Alt+S, C | `CASE` | choose by a number or an enumeration, for example the step of a sequence |
| Alt+S, F | `FOR` | repeat a known number of times, for example for every element of an array |
| Alt+S, W | `WHILE` | repeat while a condition is TRUE |
| Alt+S, R | `REPEAT` | repeat until a condition is TRUE, but at least once |

- The statement goes into the empty line with the cursor, otherwise below the present statement.
- The condition is selected, so type yours over it. `FOR` declares its counter if there is none.
- A loop runs completely within one PLC cycle. Do not wait for an input in a loop: it does not change during the cycle, and
  the PLC would go into FAULT. Use `IF` or `CASE` with a timer instead.

## Library

Press **Alt+L**, or click **Library** in the notebook toolbar. Choose a block with the mouse, or with the arrow keys and Enter:
its declaration and its call go into the program where the cursor is.

- In a `METHOD` or a property, the block is declared in the function block and called in the method.
- In a `FUNCTION`, it is declared under `VAR_STAT`. A function forgets its `VAR` after every call; `VAR_STAT` keeps its value.
- A function such as `LIMIT` goes where a value is missing or selected. Anywhere else it becomes a new line, `result := …;`.

The menu shows the keys beside every block. Press them one after the other: **Alt+L, S, T, T** inserts a `TON`. The letters
are also underlined. Your own blocks get their letters in the order in which they were made.

The books icon at the left edge of JupyterLab opens the same library as a sidebar, with descriptions, examples and the buttons
to manage your own blocks. The sidebar belongs to the notebook in front, which needs the PLC kernel. `notebooks/09_library.ipynb` shows a complete example.

| Part | Contents |
|---|---|
| **Standard** | Timers, counters, edges, flip-flops and functions |
| **PLCopen** | The axis and the motion blocks |
| **My blocks** | Your own function blocks, functions, interfaces and types |

In the sidebar, click a block to see its description, inputs, outputs and an example. **Insert** writes the declaration and the call into the
`PROGRAM` or `FUNCTION_BLOCK` with the cursor. An axis that is already there is used.

**Save a block:** click into its cell and press **Save block from cell** in the sidebar, or
choose **Library > My blocks > Save Block from Cell**. The comment above the block becomes its
description, the comments behind the inputs and outputs explain them. The block must work without the rest of the notebook. It
may use other blocks of the library.

**Versions:** saving a changed block adds a version. A saved version stays as it is. A notebook says which one it uses:

```
USES FB_MotorStarter V2, FB_Valve V1;
```

**Insert** adds this line for you, and **Use V3** changes it. Without `USES`, a block of the library is not found. If the
notebook declares a block with the same name, that one is used, so you can try a change before you save it.

| Button | Effect |
|---|---|
| **Edit** | Puts the chosen version into a new cell. Change it, run it, save it: this gives a new version. To go back to an old version, edit and save that one |
| **Copy…** | Starts a new block with the chosen version |
| **Rename…** | Also renames it in your other blocks, but not in notebooks |
| **Delete…** | Deletes all versions for good. Not possible while another block of the library uses it |

The blocks are plain text in the folder `plc-library` beside the notebook, for example `plc-library/FB_Valve/V1.st`. All
notebooks in the same folder share them. To back them up or pass them on, copy the folder. The demo page has no library
sidebar.

## Recipes

A recipe is a named set of values for the variables of a program, for example for one product. `notebooks/10_shampoo_plant.ipynb` shows a complete example:
a mixing plant whose operator chooses, makes and changes recipes on the dashboard.

```
// Thick product: slow flow, and time for the foam
RECIPE Shampoo_500ml
  s_fVolume := 500.0;        // ml
  s_tSettle := T#800ms;
  s_eCap    := E_Cap.Pump;
END_RECIPE
```

- Every line gives one variable a fixed value. Also possible: `s_aSlotX[2]` or `s_ipDrive.Limit`. Calculations are not.
- Running the cell checks the recipe against the PLC, but does not load it.
- **`LOAD Shampoo_500ml;`** checks all values first, then writes them between two PLC cycles. If one does not fit, none is written.
  Without a version, a recipe in a cell of the notebook has priority, otherwise the newest saved one is used.
- If the program itself assigns a variable, it overwrites the value of the recipe. A recipe is for variables that the program only reads.
- `RESET` gives the variables their initial values again. To keep the values of the recipe, declare them under `VAR RETAIN`.
- The PLC accepts a recipe at any time. Let the program say when it is allowed, and use this in the dashboard:
  `RECIPES 'Product' : Shampoo_500ml, Soap_250ml (ENABLE := s_bCanLoad);`. `LOAD` and the sidebar do not check it.
- With **`EDIT := i_bEditMode`** the operator can also make and change recipes on the dashboard, while the `BOOL` `i_bEditMode` is TRUE. They are saved in versions
  in the folder `plc-recipes`. The list then shows the newest saved version of every recipe, and all saved recipes with the same variables as the first one.

Press **Alt+R**, or click **Recipe** in the notebook toolbar, to load a saved recipe or to make a new one. The library sidebar (books icon)
has a part **Recipes** to manage them:

| Button | Effect |
|---|---|
| **New recipe…** | A new cell with all settings of the running PLC: the variables that its program only reads |
| **Save recipe from cell** | Keeps the recipe of the current cell. A changed recipe becomes a new version |
| **Compare with** | Marks the differences to another version, or to the values in the PLC now |
| **Load into PLC** | Loads the version you see into the PLC of this notebook |
| **Read from PLC…** | Saves the present values. The same name adds a version, another name makes a new recipe |
| **Restore V1** | The old values become the newest version. The versions in between stay |
| **Edit**, **Copy…**, **Rename…**, **Delete…** | As for blocks. Delete removes all versions for good |

The recipes are plain text in the folder `plc-recipes` beside the notebook, for example `plc-recipes/Shampoo_500ml/V1.st`.
The demo page has recipes in cells and dashboards, but no sidebar. It forgets saved recipes when you reload the page.

## Interfaces, properties and methods

`notebooks/03_interfaces.ipynb` shows a complete example.

- A `FUNCTION_BLOCK` can implement one or more interfaces: `FUNCTION_BLOCK FB_A IMPLEMENTS I_A, I_B`. Missing or different
  members are reported when you run the cell.
- Write methods and properties inside the function block, before or after its code.
- `PUBLIC`, `PRIVATE`, `PROTECTED` and `INTERNAL` are accepted. `INTERNAL` works like `PUBLIC`.
- An interface variable must refer to a block before you use it, otherwise the PLC goes into FAULT. Test with
  `s_ipDrive <> 0`.
- The panel and the signal viewer show variables, not properties. Copy a property to a variable to see it.

## Motion control

Function blocks after [PLCopen Motion Control](https://www.plcopen.org/standards/motion-control/), Part 1 version 2.0,
with a simulated axis. The block, input and output names are those of the standard. Examples:

| Notebook | Shows |
|---|---|
| `notebooks/04_motion_single_axis.ipynb` | Power, reference, jog, absolute and relative moves, home and saved positions (teach), limits, halt, stop, axis error |
| `notebooks/05_motion_blending.ipynb` | Buffered and blended moves, override |
| `notebooks/06_motion_gear_and_cam.ipynb` | Electronic gear and cam on a rotary master axis |
| `notebooks/07_motion_pick_and_place.ipynb` | Two axes and a gripper pack parts into boxes, as a step sequence with `CASE` |
| `notebooks/08_motion_dashboard.ipynb` | Two synchronized axes, operated from a dashboard |

**Blocks:** `MC_Power`, `MC_Reset`, `MC_Home`, `MC_Stop`, `MC_Halt`, `MC_MoveAbsolute`, `MC_MoveRelative`,
`MC_MoveAdditive`, `MC_MoveVelocity`, `MC_SetPosition`, `MC_SetOverride`, `MC_ReadStatus`, `MC_ReadActualPosition`,
`MC_ReadActualVelocity`, `MC_ReadAxisError`, `MC_GearIn`, `MC_GearOut`, `MC_CamTableSelect`, `MC_CamIn`, `MC_CamOut`.

**The axis** is a variable of type `AXIS_REF`. Pass it in every call. The standard leaves its contents to the supplier. Here:

| Member | Meaning |
|---|---|
| `Modulo` | Length of one turn for a rotary axis, for example 360.0. 0 = linear axis |
| `MaxVelocity`, `MaxAcceleration` | Limits, 1000 u/s and 10000 u/s² at first |
| `SoftLimitEnable`, `SoftLimitNegative`, `SoftLimitPositive` | Software limits |
| `HomingVelocity`, `SimHomePosition` | Homing velocity, and where the simulated reference switch is |
| `SimLag` | Time constant with which the actual values follow the set values |
| `SimFault` | TRUE simulates a drive fault |
| `ActualPosition`, `ActualVelocity`, `CommandedPosition`, `CommandedVelocity`, `CommandedAcceleration` | To read, `SHOW` and `TRACE` |
| `State` | State of the standard's state machine, for example `MC_AXIS_STATE.Standstill` |
| `Homed`, `AxisErrorID`, `ErrorText` | Reference known, axis error, last error in words |

Set it up with a call: `s_fbAxisX(Modulo := 360.0, MaxVelocity := 500.0);`

**Cam tables** have the type `MC_CAM_REF`: `s_fbCam(Master := s_aMasterPoints, Slave := s_aSlavePoints);` with two arrays of `LREAL`.
Between two points the slave starts and ends at rest. With `Linear := TRUE` it moves in a straight line.

**ErrorID** (chosen by us, the standard leaves the numbers open):

| ErrorID | Meaning |
|---|---|
| 1 | Axis is not powered: call MC_Power with Enable = TRUE |
| 2 | Axis is in ErrorStop: use MC_Reset |
| 3 | Command is not allowed in this axis state |
| 10 | Velocity is 0 or above MaxVelocity |
| 11 | Acceleration, Deceleration or Jerk is negative or above MaxAcceleration |
| 12 | Position is outside the modulo range |
| 13 | Target is outside the software limits |
| 14 | Input value is not valid |
| 20 | Axis is not synchronized with a master |
| 21 | Master and slave are the same axis |
| 22 | Cam table needs 2 or more points with rising Master values, or CamTableID is not valid |
| 23 | Slave is not at the start position of the cam: use mcRampIn or mcRelative |
| 30 | Drive fault (SimFault) |
| 31 | Software limit |
| 32 | Slave would have to exceed MaxVelocity |
| 33 | Command ended because the axis went to ErrorStop |

**Differences from the standard**

- Values are `LREAL` instead of `REAL`.
- Not available: `ContinuousUpdate`, `EnablePositive`/`EnableNegative`, `ExecutionMode`, `AccFactor`/`JerkFactor`,
  `MasterStartDistance`/`MasterSyncPosition`. Using one is reported when you run the cell.
- Not available from Part 1: superimposed and continuous moves, torque and profile blocks, `MC_GearInPos`, phasing,
  `MC_CombineAxes`, touch probe, digital cam switch, parameters, digital I/O, and reading torque, motion state or
  axis info.
- Parts 4 (coordinated motion), 5 (homing procedures) and 6 (fluid power) are not covered.
- `Acceleration` or `Deceleration` 0 uses `MaxAcceleration`. `Jerk` 0 means no jerk limit.
- If the PLC stops, the axes freeze. A real drive would brake.
- This library is not certified by PLCopen.

## Network

Two or more virtual PLCs can exchange signals through a simulated network: **PROFINET**, **EtherCAT**, **CANopen** or **Modbus TCP**.
Each PLC has its own notebook. Only the notebook of the controller describes the network.

### PROFINET

Example: `11_profinet_filler.ipynb` with `12_profinet_capper.ipynb`.

```
NETWORK Line : PROFINET
  CONTROLLER Filler;
  DEVICE Capper (UPDATE := T#16ms, WATCHDOG := 3)
    Filler.q_bBottleThere => Capper.i_bBottleThere;
    Capper.q_bDone        => Filler.i_bCapDone;
    ONLINE                => Filler.i_bCapperOnline;
  END_DEVICE
END_NETWORK
```

- **UPDATE:** time between two telegrams, a power of two from `T#1ms` to `T#512ms`. Default: `T#16ms`.
- **WATCHDOG:** number of missing telegrams after which the connection counts as lost. Default: 3.

### EtherCAT

Example: `13_ethercat_winder.ipynb` with `14_ethercat_unwinder.ipynb` and `15_ethercat_rewinder.ipynb`.

```
NETWORK Web : ETHERCAT
  MASTER Winder (CYCLE := T#10ms);
  SLAVE Unwinder (WATCHDOG := T#100ms)
    Winder.q_fSetSpeed   => Unwinder.i_fSetSpeed;
    Unwinder.q_fActSpeed => Winder.i_fUnwindSpeed;
    ONLINE               => Winder.i_bUnwindOnline;
  END_SLAVE
END_NETWORK
```

- **Order:** the slaves stand in a line, as written. If a cable breaks or a slave is switched off, all slaves behind it are lost, too.
- **CYCLE:** the master sends one telegram for all slaves in this time, `T#1ms` to `T#100ms`. Default: `T#10ms`.
- **WATCHDOG:** a slave that gets no outputs for this long sets them to 0. Default: `T#100ms`. It must be longer than two cycles.
- **Loss:** the master notices a missing slave in the same cycle, by the working counter.

### CANopen

Example: `16_canopen_station.ipynb` with `17_canopen_pump.ipynb` and `18_canopen_tank.ipynb`.

```
NETWORK Water : CANOPEN
  MANAGER Station (BITRATE := 250, CYCLE := T#50ms, HEARTBEAT := T#200ms);
  NODE Pump (ID := 2)
    Station.q_fSetSpeed => Pump.i_fSetSpeed;
    Pump.q_fActSpeed    => Station.i_fPumpSpeed;
    ONLINE              => Station.i_bPumpOnline;
  END_NODE
END_NETWORK
```

- **Bus:** all nodes hang on one cable. If the cable of a node is unplugged, only this node is lost.
- **ID:** number of the node, 2 to 127. The manager is node 1. Without `ID`, the next free number is used. If several nodes want to send at once, the lowest identifier goes first.
- **BITRATE:** 50, 125, 250, 500, 800 or 1000 kbit/s. Default: 250.
- **CYCLE:** beat in which the signals are exchanged, `T#5ms` to `T#1s`. Default: `T#50ms`. If the bus is too slow for the signals, there is an error message.
- **HEARTBEAT:** time between two signs of life, `T#50ms` to `T#5s`. Default: `T#200ms`. After twice this time without one, the partner counts as lost.
- **Limit:** 4 telegrams of 8 bytes for each node and direction.

### Modbus TCP

Example: `19_modbus_home.ipynb` with `20_modbus_meter.ipynb` and `21_modbus_battery.ipynb`.

```
NETWORK Energy : MODBUS
  CLIENT Home (CYCLE := T#100ms);
  SERVER Battery (TIMEOUT := T#1s)
    Home.q_fSetPower  => Battery.i_fSetPower;
    Battery.q_fCharge => Home.i_fCharge;
    ONLINE            => Home.i_bBatteryOnline;
  END_SERVER
END_NETWORK
```

- **Tables:** `BOOL` to the server goes into coils, numbers into holding registers. `BOOL` from the server comes from discrete inputs, numbers from input registers. All begin at address 0, in the order in which you write them.
- **CYCLE:** in this time the client writes and reads all signals, `T#10ms` to `T#10s`. Default: `T#100ms`.
- **TIMEOUT:** after this time without an answer, the client gives up the connection. A server that gets no orders for this long works with 0. Default: `T#1s`, or three cycles. It must be longer than two cycles.
- **Limit:** 250 bytes for each server and direction, and at most 123 registers.

### Rules for all networks

- **Names:** the names in front of the dots are those behind `CONFIGURATION`. A network has one controller, master, manager or client and up to 8 devices, slaves, nodes or servers.
- **Signals:** `BOOL`, numbers, `TIME` and enumerations. Both sides need the same type. For arrays, name one element: `s_aBuffer[2]`.
- **ONLINE:** TRUE while the partner is connected and its PLC is in RUN.
- **If something fails:** with a lost connection, or if the partner is not in RUN, all received values become 0. A lost
  device is connected again by itself as soon as it can be reached.
- **Order:** it does not matter which notebook starts first. The network waits for the missing PLC.
- **With `STEP`:** the network does not wait for single steps. In STOP it reports the PLC as stopped.

### Telegram viewer

`CAPTURE Line;` shows what is sent, similar to Wireshark:

- **Stations:** the state of every PLC and connection. **Unplug cable** simulates a broken cable.
- **List:** *Start and changes* leaves out the cyclic telegrams that repeat the same values. *All telegrams* shows them too.
- **Explanation:** click a telegram to see what it is for. Click a field or a byte to see what it means.
- **Save for Wireshark:** saves the stored telegrams as a `.pcap` file: the last 5,000 with news and the last 20,000 repetitions.
  For CANopen, choose **Decode As… > CANopen** in Wireshark.

### What is real and what is simulated

The telegrams have the real format, byte for byte. They exist only in the memory of the runtime; nothing reaches a network
card, and real devices cannot be connected. Travel times are assumed values.

| | PROFINET | EtherCAT | CANopen | Modbus TCP |
|---|---|---|---|---|
| Included | DCP, ARP, the connection by DCE/RPC, cyclic data (RT class 1), the alarm when the watchdog expires | Addressing, states INIT to OP, sync managers, FMMUs, watchdog, cyclic data by LRW, working counter | Arbitration, stuff bits, checksum, bus load, NMT, SDO, PDO with SYNC, heartbeat, emergency telegrams, monitoring of the confirmation | ARP, TCP with handshake, sequence numbers, repetition and closing, functions 1 to 6, 15 and 16, refusals |
| Missing | Parameter records, diagnosis alarms, clock synchronization (IRT), neighbour detection (LLDP) | Mailbox (CoE), distributed clocks, ring wiring | Damaged telegrams and error counters, PDOs sent on change, SDOs with more than 4 bytes, electronic data sheets (EDS), CAN FD | Your own addresses for signals, several clients, serial lines (RTU), congestion control of TCP |
| Simplified | Cyclic data starts only when the device is ready. Real stations already send it while they connect | A status byte in front of the signals says whether the PLC of the sender is in RUN. EtherCAT itself has nothing for this | If nobody confirms a telegram, the message appears once instead of endless repetitions. A STOP of the PLC is reported with the error code `0x6200` | A server whose PLC is not in RUN refuses with `device failure`. The `TIMEOUT` in the server is usual, but not part of the standard |
| Vendor ID | `0xFFFF`, belongs to no manufacturer | `0xFFFFFFFF`, belongs to no manufacturer | `0`, belongs to no manufacturer | Modbus has none |

## Signal viewer

`TRACE` draws a timing diagram over PLC time. The runtime records every variable in every cycle, so even a pulse of one
cycle is visible, also when it happened before you opened the viewer.

- **Live / Paused:** follow the newest cycle, or stop to look around. Drag the diagram to move in time.
- **After a test with `STEP`:** if the PLC is stopped, the diagram opens paused. It shows the cycles stepped in the same
  cell, or everything if the cell has no `STEP`. It stays there when later cells run. Press **Paused** to go live again.
- **Zoom:** choose the visible time, use + and −, or turn the mouse wheel with Ctrl or Shift held.
- **Read values:** point at the diagram. The names on the left show every signal's value at that moment.
- **Measure:** click two points. The cursor catches signal changes near the pointer. A third click clears the marks.
- **Keyboard:** arrow keys move by one cycle, with Shift to the next change. Enter sets a mark, Escape clears.
- **Signals:** add or remove them in the viewer. Array elements such as `s_aBuffer[2]` are recorded from the moment you add them.
- **Save CSV:** saves the visible time range, one row per change. TIME values are in ms.

The last 20,000 changes per signal are kept (at least 200 s in a 10 ms task). `RESET` or loading a changed program starts
a new recording. The diagram needs a running kernel: a notebook you reopen later shows it again after you run the cell.

## Configuration

```
CONFIGURATION Line1
  RESOURCE CPU ON VirtualPLC
    TASK Fast (INTERVAL := T#10ms, PRIORITY := 1);
    PROGRAM Main WITH Fast : PLC_PRG;
  END_RESOURCE
END_CONFIGURATION
```

Without a `CONFIGURATION`, the PLC is named after the notebook file and runs every 10 ms.

## Rules in the examples

All examples, templates and library blocks follow the same two rules. The test `tests/test_rules.py` checks them.

- **Names say the kind of a variable**: `i_` input, `q_` output, `iq_` in and out, `s_` static (keeps its value), `t_` temporary (`VAR_TEMP`, new in every cycle), `g_` global, `cMaxSpeed` constant.
- **And its type**, as in the TwinCAT convention: `q_bMotor` (BOOL), `s_nParts` (whole number), `i_fSpeed` (REAL), `i_tDelay` (TIME), `s_fbTimer` (block). Also `FB_Motor`, `F_Percent`, `E_Step`, `ST_Pump`.
- **Inputs are read once** into temporary variables (`t_bStart := i_bStart;`), the code works with these, and **every output is written once at the end** (`q_bMotor := s_bMotor;`). An output is never read.

The wiki explains [why](https://github.com/basseldaou/plc-notebook/wiki/Names-inputs-and-outputs).

## Behaviour

- Each cycle reads inputs, runs the program, then writes outputs. A written input reaches the program in the next cycle.
- A newly loaded PLC starts by itself. If you stopped it, it stays stopped when you reload the program.
- A run-time error (array bounds, division by zero, endless loop) puts the PLC in FAULT and resets its outputs. The
  message names the cell and line. Use `RESET`, or run a corrected program.
- If a cycle comes too late, it is counted as missed. Timers still follow real time.
- PLCs live in a background process, so they keep running when a kernel restarts. It exits 10 minutes after the last
  notebook disconnects. `python -m plc_notebook stop` ends it at once, with all PLCs.
- Two open notebooks cannot load different programs under the same PLC name.

## Limits

- Soft real time: for simulation and testing, not for controlling a real machine.
- Several tasks run one after the other in the order of their `PRIORITY` (0 comes first). A running task is not interrupted.
- Not supported: pointers and references (except `THIS^` and `SUPER^`), ladder and function block diagrams.
- `WSTRING` and `STRING` are the same type. `TIME` has a resolution of 1 ms.

## Tests

```
cd tests
python -m unittest
```

The tests use their own runtime and do not touch your PLCs.
After a change to the package, the notebooks or `demo/`, build the demo page again:

```
uv run --no-project --python 3.13 demo/build.py
```

The texts of the wiki are in `wiki/`. Clone `https://github.com/basseldaou/plc-notebook.wiki.git`, write the pages into it
with `python demo/wiki.py FOLDER`, then commit and push the clone.


To run your own `.st` programs in the tests as well, set `PLC_NOTEBOOK_ST_FILES` to their folder.

## Licence and notices

Copyright (C) 2026 Bassel Daou

Licensed under the [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0-only), without any warranty.
If you distribute this software, or let others use a modified version over a network, you must offer them its source
code under the same licence.

Concept and direction by the project owner; code written with Claude, an AI assistant by Anthropic.

This is an independent project. It is not affiliated with, certified by or endorsed by PLCopen, CODESYS, Beckhoff or
Siemens. These names are trademarks of their owners and only describe the standards and systems referred to. The motion
control blocks follow the names and behaviour of the PLCopen specification, but have not been certified.

The demo page contains parts of the Python library, Copyright (C) Python Software Foundation, under the
[PSF licence](https://docs.python.org/3.13/license.html).
