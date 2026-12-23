"""The built-in part of the library: what every standard and PLCopen block does, with an example."""
from .engine.library import STD_FBS

# name: (group, description, example). Example: declarations | code. X, Y are axes.
BLOCKS = {
    "TON": ("Timers", "On-delay. Q becomes TRUE when IN has been TRUE for the time PT without a break. When IN becomes "
            "FALSE, Q and ET go back at once.",
            "start : BOOL; motor : BOOL; delay : TON; | delay(IN := start, PT := T#3s);\nmotor := delay.Q;"),
    "TOF": ("Timers", "Off-delay. Q becomes TRUE together with IN and stays TRUE for the time PT after IN has become FALSE.",
            "door : BOOL; light : BOOL; after : TOF; | after(IN := door, PT := T#30s);\nlight := after.Q;"),
    "TP": ("Timers", "Pulse. A rising edge of IN makes Q TRUE for exactly the time PT. Changes of IN during the pulse have "
           "no effect.",
           "button : BOOL; horn : BOOL; pulse : TP; | pulse(IN := button, PT := T#1s);\nhorn := pulse.Q;"),
    "BLINK": ("Timers", "Clock signal. While ENABLE is TRUE, OUT alternates between TIMELOW and TIMEHIGH. Not part of "
              "IEC 61131-3: it follows the block in the CODESYS library Util.",
              "fault : BOOL; lamp : BOOL; flash : BLINK; | flash(ENABLE := fault, TIMELOW := T#500ms, TIMEHIGH := T#500ms);"
              "\nlamp := flash.OUT AND fault;"),
    "CTU": ("Counters", "Counts up by 1 at every rising edge of CU. Q is TRUE while CV is at or above PV.",
            "part : BOOL; clear : BOOL; full : BOOL; parts : CTU; | parts(CU := part, RESET := clear, PV := 10);\n"
            "full := parts.Q;"),
    "CTD": ("Counters", "Counts down by 1 at every rising edge of CD. LOAD sets CV to PV. Q is TRUE while CV is 0 or less.",
            "taken : BOOL; refill : BOOL; empty : BOOL; stock : CTD; | stock(CD := taken, LOAD := refill, PV := 20);\n"
            "empty := stock.Q;"),
    "CTUD": ("Counters", "Counts up at every rising edge of CU and down at every rising edge of CD. RESET has priority over "
             "LOAD, and both over counting.",
             "entry : BOOL; leave : BOOL; clear : BOOL; full : BOOL; cars : CTUD; | "
             "cars(CU := entry, CD := leave, RESET := clear, LOAD := FALSE, PV := 50);\nfull := cars.QU;"),
    "R_TRIG": ("Edges", "Rising edge. Q is TRUE for one cycle when CLK changes from FALSE to TRUE.",
               "button : BOOL; presses : INT; edge : R_TRIG; | edge(CLK := button);\nIF edge.Q THEN\n"
               "    presses := presses + 1;\nEND_IF;"),
    "F_TRIG": ("Edges", "Falling edge. Q is TRUE for one cycle when CLK changes from TRUE to FALSE.",
               "sensor : BOOL; passed : INT; edge : F_TRIG; | edge(CLK := sensor);\nIF edge.Q THEN\n"
               "    passed := passed + 1;\nEND_IF;"),
    "SR": ("Flip-flops", "Memory with priority for setting. SET1 makes Q1 TRUE, RESET makes it FALSE. If both are TRUE, Q1 "
           "is TRUE.",
           "level : BOOL; ack : BOOL; alarm : BOOL; memory : SR; | memory(SET1 := level, RESET := ack);\n"
           "alarm := memory.Q1;"),
    "RS": ("Flip-flops", "Memory with priority for resetting. SET makes Q1 TRUE, RESET1 makes it FALSE. If both are TRUE, Q1 "
           "is FALSE. Use this for motors, so that stop always wins.",
           "start : BOOL; stop : BOOL; motor : BOOL; memory : RS; | memory(SET := start, RESET1 := stop);\n"
           "motor := memory.Q1;"),
    "AXIS_REF": ("Axis", "A simulated drive with one axis. All motion blocks work on a variable of this type. Call it once "
                 "to set it up.", "X : AXIS_REF; | X(MaxVelocity := 500.0, SoftLimitEnable := TRUE, SoftLimitNegative := 0.0, "
                 "SoftLimitPositive := 400.0);"),
    "MC_Power": ("Axis", "Switches the drive on and off. No motion is possible without it. Call it in every cycle.",
                 "on : BOOL; X : AXIS_REF; power : MC_Power; | power(Axis := X, Enable := on);"),
    "MC_Reset": ("Axis", "Leaves the state ErrorStop and clears the axis error, after its cause is gone.",
                 "ack : BOOL; X : AXIS_REF; clear : MC_Reset; | clear(Axis := X, Execute := ack);"),
    "MC_Home": ("Axis", "Moves to the reference switch and gives this place the value Position.",
                "go : BOOL; X : AXIS_REF; home : MC_Home; | home(Axis := X, Execute := go, Position := 0.0);"),
    "MC_SetPosition": ("Axis", "Gives the present place a new position value, without motion.",
                       "go : BOOL; X : AXIS_REF; zero : MC_SetPosition; | zero(Axis := X, Execute := go, Position := 0.0);"),
    "MC_SetOverride": ("Axis", "Slows down all motion of the axis: 1.0 is full velocity, 0.5 half, 0.0 standstill.",
                       "slow : BOOL; X : AXIS_REF; override : MC_SetOverride; | "
                       "override(Axis := X, Enable := TRUE, VelFactor := SEL(slow, 1.0, 0.25));"),
    "MC_MoveAbsolute": ("Moves", "Moves to a position.",
                        "go : BOOL; X : AXIS_REF; move : MC_MoveAbsolute; | "
                        "move(Axis := X, Execute := go, Position := 250.0, Velocity := 100.0);"),
    "MC_MoveRelative": ("Moves", "Moves by a distance from the position at the start of the command.",
                        "go : BOOL; X : AXIS_REF; move : MC_MoveRelative; | "
                        "move(Axis := X, Execute := go, Distance := 50.0, Velocity := 100.0);"),
    "MC_MoveAdditive": ("Moves", "Adds a distance to the target of the present move.",
                        "go : BOOL; X : AXIS_REF; more : MC_MoveAdditive; | "
                        "more(Axis := X, Execute := go, Distance := 50.0, Velocity := 100.0);"),
    "MC_MoveVelocity": ("Moves", "Moves endlessly with a velocity, until another command ends it.",
                        "go : BOOL; X : AXIS_REF; run : MC_MoveVelocity; | "
                        "run(Axis := X, Execute := go, Velocity := 100.0);"),
    "MC_Halt": ("Moves", "Brakes to standstill. Another command may take over while it brakes.",
                "pause : BOOL; X : AXIS_REF; halt : MC_Halt; | halt(Axis := X, Execute := pause);"),
    "MC_Stop": ("Moves", "Brakes to standstill and blocks all other motion while Execute is TRUE. This is not an emergency "
                "stop.", "stop : BOOL; X : AXIS_REF; brake : MC_Stop; | brake(Axis := X, Execute := stop);"),
    "MC_GearIn": ("Synchronized motion", "Couples a slave axis to a master axis like a gear. The slave runs with "
                  "RatioNumerator / RatioDenominator times the velocity of the master.",
                  "go : BOOL; X : AXIS_REF; Y : AXIS_REF; gear : MC_GearIn; | gear(Master := X, Slave := Y, Execute := go, "
                  "RatioNumerator := 1, RatioDenominator := 2);"),
    "MC_GearOut": ("Synchronized motion", "Ends the gear. The slave keeps its velocity: stop it with MC_Halt or give it a new "
                   "command.", "go : BOOL; Y : AXIS_REF; leave : MC_GearOut; | leave(Slave := Y, Execute := go);"),
    "MC_CAM_REF": ("Synchronized motion", "Points of a cam: at the master position Master[i], the slave is at Slave[i].",
                   "masterPoints : ARRAY[1..3] OF LREAL := [0.0, 180.0, 360.0]; "
                   "slavePoints : ARRAY[1..3] OF LREAL := [0.0, 50.0, 0.0]; cam : MC_CAM_REF; | "
                   "cam(Master := masterPoints, Slave := slavePoints);"),
    "MC_CamTableSelect": ("Synchronized motion", "Checks a cam table and prepares it for MC_CamIn.",
                          "go : BOOL; X : AXIS_REF; Y : AXIS_REF; cam : MC_CAM_REF; table : MC_CamTableSelect; | "
                          "table(Master := X, Slave := Y, CamTable := cam, Execute := go, Periodic := TRUE);"),
    "MC_CamIn": ("Synchronized motion", "Couples a slave axis to a master axis by a cam table.",
                 "X : AXIS_REF; Y : AXIS_REF; table : MC_CamTableSelect; follow : MC_CamIn; | follow(Master := X, Slave := Y, "
                 "Execute := table.Done, StartMode := mcRampIn, CamTableID := table.CamTableID);"),
    "MC_CamOut": ("Synchronized motion", "Ends the cam. The slave keeps its velocity.",
                  "go : BOOL; Y : AXIS_REF; leave : MC_CamOut; | leave(Slave := Y, Execute := go);"),
    "MC_ReadStatus": ("Reading", "Shows the state of the axis as single BOOL outputs.",
                      "still : BOOL; X : AXIS_REF; status : MC_ReadStatus; | status(Axis := X, Enable := TRUE);\n"
                      "still := status.Standstill;"),
    "MC_ReadActualPosition": ("Reading", "Reads the actual position.",
                              "pos : LREAL; X : AXIS_REF; reader : MC_ReadActualPosition; | reader(Axis := X, Enable := TRUE);\n"
                              "pos := reader.Position;"),
    "MC_ReadActualVelocity": ("Reading", "Reads the actual velocity.",
                              "speed : LREAL; X : AXIS_REF; reader : MC_ReadActualVelocity; | "
                              "reader(Axis := X, Enable := TRUE);\nspeed := reader.Velocity;"),
    "MC_ReadAxisError": ("Reading", "Reads the error number of the axis. 0 means no error.",
                         "code : WORD; X : AXIS_REF; reader : MC_ReadAxisError; | reader(Axis := X, Enable := TRUE);\n"
                         "code := reader.AxisErrorID;"),
}

PINS = {
    "IN": "Starts the timer", "PT": "Time", "Q": "Result", "ET": "Time elapsed", "CU": "Rising edge counts up",
    "CD": "Rising edge counts down", "RESET": "Sets the counter to 0", "LOAD": "Sets the counter to PV",
    "PV": "Limit or start value", "CV": "Count", "QU": "TRUE while CV is at or above PV",
    "QD": "TRUE while CV is 0 or less", "CLK": "Signal to watch", "SET": "Sets Q1", "SET1": "Sets Q1, has priority",
    "RESET1": "Resets Q1, has priority", "Q1": "Memory", "ENABLE": "Switches the clock on", "TIMELOW": "Time FALSE",
    "TIMEHIGH": "Time TRUE", "OUT": "Clock signal",
    "Axis": "The axis", "Master": "The axis that leads", "Slave": "The axis that follows",
    "Enable": "Works while TRUE", "Execute": "Rising edge starts the command", "Position": "Position",
    "Distance": "Distance", "Velocity": "Velocity in u/s", "Acceleration": "0 = MaxAcceleration",
    "Deceleration": "0 = MaxAcceleration", "Jerk": "0 = no jerk limit", "Direction": "Way to go on a rotary axis",
    "BufferMode": "Interrupt the present command, or wait and blend", "Relative": "TRUE: Position is a distance",
    "VelFactor": "0.0 to 1.0", "RatioNumerator": "Gear ratio, upper number", "RatioDenominator": "Gear ratio, lower number",
    "MasterValueSource": "Follow the set value or the actual value", "Periodic": "TRUE: the cam repeats",
    "MasterAbsolute": "TRUE: the table holds master positions, FALSE: distances",
    "SlaveAbsolute": "TRUE: the table holds slave positions, FALSE: distances", "CamTable": "The points of the cam",
    "MasterOffset": "Shifts the cam along the master", "SlaveOffset": "Shifts the cam along the slave",
    "MasterScaling": "Stretches the cam along the master", "SlaveScaling": "Stretches the cam along the slave",
    "StartMode": "How the slave gets onto the cam", "CamTableID": "Number from MC_CamTableSelect",
    "Linear": "TRUE: straight lines between the points", "Status": "The drive is on", "Valid": "The outputs are valid",
    "Done": "Finished", "Busy": "Working", "Active": "Controls the axis now", "Enabled": "The override is in effect",
    "CommandAborted": "Another command took over", "Error": "The command failed", "ErrorID": "Reason, see README",
    "InVelocity": "Velocity reached", "InGear": "The ratio is reached", "InSync": "The slave is on the cam",
    "EndOfProfile": "TRUE at the end of the cam", "AxisErrorID": "Axis error, 0 = none",
    "Modulo": "Length of one turn, 0 = linear axis", "MaxVelocity": "Limit in u/s", "MaxAcceleration": "Limit in u/s²",
    "SoftLimitEnable": "Software limits on", "SoftLimitNegative": "Lower limit", "SoftLimitPositive": "Upper limit",
    "HomingVelocity": "Velocity of MC_Home", "SimHomePosition": "Simulation: place of the reference switch",
    "SimLag": "Simulation: how late the actual values follow", "SimFault": "Simulation: TRUE is a drive fault",
    "ActualPosition": "Actual position", "ActualVelocity": "Actual velocity", "CommandedPosition": "Set position",
    "CommandedVelocity": "Set velocity", "CommandedAcceleration": "Set acceleration", "State": "State of the axis",
    "Homed": "The reference is known", "ErrorText": "Last error in words",
    **{s: f"The axis is in {s}" for s in ("ErrorStop", "Disabled", "Stopping", "Homing", "Standstill", "DiscreteMotion",
                                         "ContinuousMotion", "SynchronizedMotion")},
}
OWN_PINS = {("TON", "Q"): "TRUE after the delay", ("TOF", "Q"): "TRUE until the delay is over",
            ("TP", "Q"): "TRUE during the pulse", ("CTU", "Q"): "TRUE while CV is at or above PV",
            ("CTD", "Q"): "TRUE while CV is 0 or less", ("R_TRIG", "Q"): "TRUE for one cycle",
            ("F_TRIG", "Q"): "TRUE for one cycle", ("SR", "RESET"): "Resets Q1", ("SR", "SET1"): "Sets Q1, has priority",
            ("MC_CAM_REF", "Master"): "Master positions, rising", ("MC_CAM_REF", "Slave"): "Slave positions",
            ("MC_Power", "Enable"): "TRUE switches the drive on"}

# name: (group, call, description, example)
FUNCTIONS = {
    "LIMIT": ("Selection", "LIMIT(Min, Value, Max)", "Keeps Value between Min and Max.", "r := LIMIT(0.0, r, 100.0);"),
    "MIN": ("Selection", "MIN(A, B)", "The smallest value.", "r := MIN(r, 100.0);"),
    "MAX": ("Selection", "MAX(A, B)", "The largest value.", "r := MAX(r, 0.0);"),
    "SEL": ("Selection", "SEL(G, A, B)", "A if G is FALSE, B if G is TRUE.", "r := SEL(b, 50.0, 200.0);"),
    "MUX": ("Selection", "MUX(K, A, B, C)", "Chooses by number: K = 0 gives A, K = 1 gives B.", "r := MUX(i, 10.0, 20.0, 30.0);"),
    "ABS": ("Mathematics", "ABS(X)", "Value without sign.", "r := ABS(r);"),
    "SQRT": ("Mathematics", "SQRT(X)", "Square root.", "r := SQRT(2.0);"),
    "EXPT": ("Mathematics", "EXPT(X, Y)", "X to the power of Y.", "r := EXPT(2.0, 8.0);"),
    "EXP": ("Mathematics", "EXP(X)", "e to the power of X.", "r := EXP(1.0);"),
    "LN": ("Mathematics", "LN(X)", "Natural logarithm.", "r := LN(10.0);"),
    "LOG": ("Mathematics", "LOG(X)", "Logarithm to base 10.", "r := LOG(1000.0);"),
    "SIN": ("Mathematics", "SIN(X)", "Sine of an angle in radians.", "r := SIN(0.5);"),
    "COS": ("Mathematics", "COS(X)", "Cosine of an angle in radians.", "r := COS(0.5);"),
    "TAN": ("Mathematics", "TAN(X)", "Tangent of an angle in radians.", "r := TAN(0.5);"),
    "ASIN": ("Mathematics", "ASIN(X)", "Angle in radians whose sine is X.", "r := ASIN(0.5);"),
    "ACOS": ("Mathematics", "ACOS(X)", "Angle in radians whose cosine is X.", "r := ACOS(0.5);"),
    "ATAN": ("Mathematics", "ATAN(X)", "Angle in radians whose tangent is X.", "r := ATAN(1.0);"),
    "ATAN2": ("Mathematics", "ATAN2(Y, X)", "Angle in radians of the point X, Y, in all four quadrants.",
              "r := ATAN2(1.0, -1.0);"),
    "TRUNC": ("Rounding and conversion", "TRUNC(X)", "Cuts off the decimals.", "i := TRUNC(3.7);"),
    "FLOOR": ("Rounding and conversion", "FLOOR(X)", "Next whole number below.", "i := FLOOR(3.7);"),
    "CEIL": ("Rounding and conversion", "CEIL(X)", "Next whole number above.", "i := CEIL(3.2);"),
    "INT_TO_REAL": ("Rounding and conversion", "INT_TO_REAL(X)", "Changes the data type. The same works for other types, for "
                    "example REAL_TO_INT, BOOL_TO_INT, TIME_TO_DINT (in ms) or INT_TO_STRING.", "r := INT_TO_REAL(i);"),
    "SHL": ("Bits", "SHL(X, N)", "Shifts the bits N places to the left.", "w := SHL(w, 1);"),
    "SHR": ("Bits", "SHR(X, N)", "Shifts the bits N places to the right.", "w := SHR(w, 1);"),
    "LEN": ("Text", "LEN(S)", "Number of characters.", "i := LEN(s);"),
    "CONCAT": ("Text", "CONCAT(A, B)", "Joins two texts.", "s := CONCAT('Part ', INT_TO_STRING(i));"),
    "LEFT": ("Text", "LEFT(S, N)", "The first N characters.", "s := LEFT(s, 3);"),
    "RIGHT": ("Text", "RIGHT(S, N)", "The last N characters.", "s := RIGHT(s, 3);"),
    "MID": ("Text", "MID(S, N, P)", "N characters from place P on. The first place is 1.", "s := MID(s, 2, 4);"),
    "FIND": ("Text", "FIND(S, T)", "Place of T in S, or 0 if it is not there.", "i := FIND(s, 'OK');"),
    "TIME": ("Time", "TIME()", "Time since the PLC started.", "t := TIME();"),
}
# name: (inputs, result). ANY_NUM: whole or real number, ANY_REAL: REAL or LREAL, ANY_BIT: BYTE, WORD, ...
_X = "X ANY_NUM Value"
_ANGLE = "X ANY_NUM Angle in radians"
_SAME = "ANY_NUM, the larger type of the inputs"
FUNCTION_PINS = {
    "LIMIT": (("Min ANY_NUM Lower limit", "Value ANY_NUM Value to limit", "Max ANY_NUM Upper limit"), _SAME),
    "MIN": (("A ANY_NUM First value", "B ANY_NUM Second value, more are possible"), _SAME),
    "MAX": (("A ANY_NUM First value", "B ANY_NUM Second value, more are possible"), _SAME),
    "SEL": (("G BOOL Chooses", "A ANY Result while G is FALSE", "B ANY Result while G is TRUE"), "Type of A and B"),
    "MUX": (("K ANY_INT Number of the value, from 0", "A ANY Result if K = 0", "B ANY Result if K = 1",
             "C ANY Result if K = 2, more are possible"), "Type of the values"),
    "ABS": ((_X,), "Type of X"),
    **{n: ((_X,), "ANY_REAL") for n in ("SQRT", "EXP", "LN", "LOG", "ATAN")},
    **{n: ((_ANGLE,), "ANY_REAL") for n in ("SIN", "COS", "TAN")},
    **{n: (("X ANY_NUM Value from -1.0 to 1.0",), "ANY_REAL, an angle in radians") for n in ("ASIN", "ACOS")},
    "EXPT": (("X ANY_NUM Base", "Y ANY_NUM Exponent"), "ANY_REAL"),
    "ATAN2": (("Y ANY_NUM Vertical coordinate", "X ANY_NUM Horizontal coordinate"), "ANY_REAL, an angle in radians"),
    **{n: (("X ANY_REAL Value to round",), "ANY_INT") for n in ("TRUNC", "FLOOR", "CEIL")},
    "INT_TO_REAL": (("X INT Value to convert",), "REAL"),
    **{n: (("X ANY_BIT Bits to shift", "N ANY_INT Number of places"), "Type of X") for n in ("SHL", "SHR")},
    "LEN": (("S STRING Text",), "ANY_INT"),
    "CONCAT": (("A STRING First text", "B STRING Text to put behind it"), "STRING"),
    **{n: (("S STRING Text", "N ANY_INT Number of characters"), "STRING") for n in ("LEFT", "RIGHT")},
    "MID": (("S STRING Text", "N ANY_INT Number of characters", "P ANY_INT First place, from 1"), "STRING"),
    "FIND": (("S STRING Text to search in", "T STRING Text to find"), "ANY_INT"),
    "TIME": ((), "TIME"),
}
FUNCTION_VARS = ("b : BOOL;", "i : INT;", "r : REAL;", "w : WORD;", "s : STRING;", "t : TIME;")

# id: (label with & before the menu key, text). ${...} is selected after inserting, ${i} is a loop variable.
STATEMENTS = {
    "if": ("&IF", "IF ${condition} THEN\n    // when TRUE\nEND_IF;"),
    "if-else": ("IF … &ELSE", "IF ${condition} THEN\n    // when TRUE\nELSE\n    // when FALSE\nEND_IF;"),
    "if-elsif": ("IF … E&LSIF … ELSE", "IF ${condition} THEN\n    // first case\nELSIF FALSE THEN    // second condition\n"
                 "    // second case\nELSE\n    // otherwise\nEND_IF;"),
    "case": ("&CASE", "CASE ${number} OF\n    0:\n        ;    // when 0\n    1, 2:\n        ;    // when 1 or 2\n"
             "    3..9:\n        ;    // when 3 to 9\nELSE\n    ;    // otherwise\nEND_CASE;"),
    "for": ("&FOR", "FOR ${i} := 1 TO 10 DO\n    // runs 10 times in one cycle\nEND_FOR;"),
    "while": ("&WHILE", "WHILE ${condition} DO\n    // must make the condition FALSE, or the PLC stops with a fault\nEND_WHILE;"),
    "repeat": ("&REPEAT", "REPEAT\n    // runs at least once, until the condition is TRUE\nUNTIL ${condition}\nEND_REPEAT;"),
}


def _pins(name, pins):
    kinds = {"LREALS": "ARRAY OF LREAL"}
    return [dict(name=p, type=STD_FBS[t]["text"] if t in STD_FBS else kinds.get(t, t),
                 text=OWN_PINS.get((name, p)) or PINS[p]) for p, t in pins]


def _program(variables, code):
    body = "\n".join(line.strip() if not line.startswith("    ") else line for line in code.strip().split("\n"))
    return ("PROGRAM PLC_PRG\nVAR\n" + "".join(f"    {v}\n" for v in variables) + f"END_VAR\n\n{body}\n\nEND_PROGRAM")


def catalog():
    """-> {"standard": [...], "plcopen": [...]}"""
    out = dict(standard=[], plcopen=[])
    for name, (group, description, example) in BLOCKS.items():
        variables, code = example.split(" | ")
        variables = [v.strip() + ";" for v in variables.replace("];", "]\0").replace(";", "\0").split("\0") if v.strip()]
        sig = STD_FBS[name.upper()]
        out["plcopen" if group in ("Axis", "Moves", "Synchronized motion", "Reading") else "standard"].append(dict(
            name=name, group=group, kind="FUNCTION_BLOCK", description=description, inputs=_pins(name, sig["inputs"]),
            outputs=_pins(name, sig["outputs"]), example=_program(variables, code)))
    for name, (group, call, description, code) in FUNCTIONS.items():
        used = [v for v in FUNCTION_VARS if v[0] in "".join(c if c.isalnum() or c == "_" else " " for c in code).split()]
        out["standard"].append(dict(name=name, group=group, kind="FUNCTION", description=description, call=call,
                                    inputs=[dict(zip(("name", "type", "text"), p.split(" ", 2))) for p in FUNCTION_PINS[name][0]],
                                    outputs=[], result=FUNCTION_PINS[name][1], example=_program(used, code)))
    return out
