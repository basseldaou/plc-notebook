# List of elements
Everything you can put on a dashboard, with all options.

Every line has the form `ELEMENT 'Text' : Variable (OPTION := value);`

## Operate

| Element | Variable | What it does | Options |
|---|---|---|---|
| `BUTTON` | `BOOL` | TRUE while it is pressed | `COLOR`, `ENABLE` |
| `SWITCH` | `BOOL` | Switches between TRUE and FALSE | `ENABLE` |
| `INPUT` | any single value | A field. Enter writes the value | `MIN`, `MAX`, `UNIT`, `ENABLE` |
| `SLIDER` | number | Writes while you move it | `MIN` and `MAX` (both needed), `UNIT`, `ENABLE` |

## Show

| Element | Variable | What it shows | Options |
|---|---|---|---|
| `LAMP` | `BOOL` | Lights up at TRUE | `COLOR` |
| `VALUE` | any single value | The present value | `UNIT`, `DECIMALS` |
| `TREND` | 1 to 3 numbers | Curves over the last seconds | `SECONDS` (normally 10), `MIN`, `MAX`, `UNIT` |

## Pictures of machines

| Element | Variable | What it shows |
|---|---|---|
| `MOTOR` | `BOOL`, or the speed | A motor that turns |
| `CONVEYOR` | `BOOL` of the belt motor | A belt with bottles and a box |
| `MIXER` | 1 to 5 `BOOL`, the inlet valves | A mixing tank with pipes and agitator |
| `ENERGY` | 4 numbers | Power between solar panels, grid, battery and house |
| `COOLING` | 2 numbers, the speeds of two pumps | A hall of computers with its water cooling |
| `AXES` | 1 to 4 axes | Moving axes on a scale |
| `STATES` | an axis | The state diagram of the axis |
| `PICKPLACE` | 2 axes | A gantry with a gripper that packs a box |
| `RECIPES` | names of recipes | Choose, load and change [recipes](recipes) |

## Options that many elements have

| Option | Meaning |
|---|---|
| `COLOR` | `GREEN`, `RED`, `YELLOW`, `BLUE` or `GRAY` |
| `UNIT` | Text behind the value, for example `'mm'` |
| `MIN`, `MAX` | Limits of an input or a scale |
| `ENABLE` | Name of a `BOOL` variable. While it is FALSE, the element is grey |
| `DECIMALS` | Number of decimals, 0 to 9 |
| `EDIT` | Only for `RECIPES`: name of a `BOOL` variable. While it is TRUE, recipes can be changed |

## MOTOR

`MOTOR 'Drive' : q_bMotor (SPEED := s_fSpeed, MAX := 100, UNIT := '%');`

| Option | Meaning |
|---|---|
| `SPEED` | Variable with the actual speed |
| `MAX` | Speed at 100 %, normally 100 |
| `UNIT` | Unit of the speed |

## CONVEYOR

`CONVEYOR 'Line' : q_bMotor (POSITION := s_fBottle, COUNT := s_nBottles, MAX := 6);`

| Option | Meaning |
|---|---|
| `POSITION` | Place of the bottle on the belt, 0 to 100 |
| `COUNT` with `MAX` | Bottles in the box, and how many fill it |

![Conveyor with bottles, photo-eye and box](img/conveyor.png)

## MIXER

`MIXER 'Plant' : q_bWaterValve, q_bSoapValve (LEVEL := s_fLevel, MAX := 1000, UNIT := 'kg', LABELS := 'Water, Soap');`

| Option | Meaning |
|---|---|
| `LEVEL` and `MAX` | Contents of the tank, and when it is full. Both needed |
| `LABELS` | Names of the valves in one text, with commas |
| `AGITATOR` | Speed of the agitator in rpm |
| `TEMPERATURE` | Temperature in °C |
| `HEATER`, `COOLER`, `DRAIN` | `BOOL` variables |

![Mixing plant with four tanks for the ingredients, a mixer and recipes](img/plant.png)

## ENERGY

`ENERGY : s_fSolar, s_fGrid, s_fBattery, s_fHouse (LEVEL := s_fCharge, MAX := 10, UNIT := 'kW');`

The four powers stand in this order. Positive means: the sun gives, power is bought, the battery is charged, the house consumes. `LEVEL` is the charge of the battery in % and is needed. `MAX` is the highest power, normally 10.

![Power flow between solar panels, grid, battery and house](img/energy.png)

| Option | Meaning |
|---|---|
| `LABELS` | Other names, in one text with commas: `'Generator, Grid, Battery, Computers'`. The names `Generator` and `Computers` also change the picture |
| `FAILED` | `BOOL` variable. While it is TRUE, the grid is crossed out |

## COOLING

`COOLING : s_fPump1, s_fPump2 (CHIP := s_fChip, COLD := s_fCold, WARM := s_fWarm, FLOW := s_fFlow, MAX := 1600);`

The speeds of the two pumps are given in %. `CHIP`, `COLD`, `WARM`, `FLOW` and `MAX` are needed.

| Option | Meaning |
|---|---|
| `CHIP` | Temperature of the chips in °C |
| `HOT` | From this temperature on, the computers are shown in red. Normally 80 |
| `COLD`, `WARM` | Temperature of the water to the computers and back, in °C |
| `FLOW` and `MAX` | Water in l/min, and the highest value |
| `FAN` | Speed of the fans outside in % |
| `LOAD` | How much the computers work in %. More lights blink |
| `FAULT1`, `FAULT2` | `BOOL` variables: the pump has failed |

![Hall with computers, two pumps and fans, and the power supply](img/ai-data-center.png)

## AXES

`AXES 'Machine' : s_fbAxisX (MIN := 0, MAX := 500, UNIT := 'mm', TARGET := s_fTarget);`

`MIN` and `MAX` are needed. If there is only one axis, you can also add marks: `TARGET` and `HOME` (number variables) and `POINTS` (a list of numbers, shown as P1, P2 and so on). If two axes move in sync, a beam joins them.

## PICKPLACE

The first axis goes to the side, the second one up and down. All options except `FEED` are needed.

| Option | Meaning |
|---|---|
| `MIN`, `MAX` | Travel of the first axis |
| `DEPTH` | Position of the second axis at the table. 0 is up |
| `SIZE` | Size of a part |
| `PICK` | Position of the end of the belt |
| `BOXX`, `BOXZ` | Lists with the places in the box |
| `GRIPPER`, `HELD` | `BOOL`: gripper closed, part held |
| `COUNT` | Parts in the box |
| `FEED` | Way of the next part on the belt in % |

The example [Pick and place](start:pick-and-place) uses all of them.

## A screen for another PLC

`DASHBOARD 'Second screen' ON Line1` shows the variables of the PLC with the name `Line1`, whichever tab it belongs to.
