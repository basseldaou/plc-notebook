"""The built-in part of the library: what every standard and PLCopen block does, with an example."""
from .engine.library import STD_FBS

# name: (group, description, example). Example: declarations | code. As everywhere: a name begins with its kind (i_ input,
# q_ output, s_ static, t_ temporary) and its type, inputs are read once, outputs are written once at the end.
BLOCKS = {
    "TON": ("Timers", "On-delay. Q becomes TRUE when IN has been TRUE for the time PT without a break. When IN becomes "
               "FALSE, Q and ET go back at once.",
               "i_bStart : BOOL; q_bMotor : BOOL; s_fbDelay : TON; t_bStart : BOOL; | "
               "t_bStart := i_bStart;\ns_fbDelay(IN := t_bStart, PT := T#3s);\nq_bMotor := s_fbDelay.Q;"),
    "TOF": ("Timers", "Off-delay. Q becomes TRUE together with IN and stays TRUE for the time PT after IN has become FALSE.",
               "i_bDoor : BOOL; q_bLight : BOOL; s_fbAfter : TOF; t_bDoor : BOOL; | "
               "t_bDoor := i_bDoor;\ns_fbAfter(IN := t_bDoor, PT := T#30s);\nq_bLight := s_fbAfter.Q;"),
    "TP": ("Timers", "Pulse. A rising edge of IN makes Q TRUE for exactly the time PT. Changes of IN during the pulse "
               "have no effect.",
               "i_bButton : BOOL; q_bHorn : BOOL; s_fbPulse : TP; t_bButton : BOOL; | "
               "t_bButton := i_bButton;\ns_fbPulse(IN := t_bButton, PT := T#1s);\nq_bHorn := s_fbPulse.Q;"),
    "BLINK": ("Timers", "Clock signal. While ENABLE is TRUE, OUT alternates between TIMELOW and TIMEHIGH. Not part of IEC "
               "61131-3: it follows the block in the CODESYS library Util.",
               "i_bFault : BOOL; q_bLamp : BOOL; s_fbFlash : BLINK; t_bFault : BOOL; | "
               "t_bFault := i_bFault;\ns_fbFlash(ENABLE := t_bFault, TIMELOW := T#500ms, TIMEHIGH := T#500ms);\n"
               "q_bLamp := s_fbFlash.OUT AND t_bFault;"),
    "CTU": ("Counters", "Counts up by 1 at every rising edge of CU. Q is TRUE while CV is at or above PV. For numbers above 32767 there "
               "is CTU_DINT; CTD_DINT and CTUD_DINT work the same way.",
               "i_bPart : BOOL; i_bClear : BOOL; q_bFull : BOOL; s_fbParts : CTU; t_bPart : BOOL; t_bClear : BOOL; | "
               "t_bPart := i_bPart;\nt_bClear := i_bClear;\ns_fbParts(CU := t_bPart, RESET := t_bClear, PV := 10);\n"
               "q_bFull := s_fbParts.Q;"),
    "CTD": ("Counters", "Counts down by 1 at every rising edge of CD. LOAD sets CV to PV. Q is TRUE while CV is 0 or less.",
               "i_bTaken : BOOL; i_bRefill : BOOL; q_bEmpty : BOOL; s_fbStock : CTD; t_bTaken : BOOL; t_bRefill : BOOL; | "
               "t_bTaken := i_bTaken;\nt_bRefill := i_bRefill;\ns_fbStock(CD := t_bTaken, LOAD := t_bRefill, PV := 20);\n"
               "q_bEmpty := s_fbStock.Q;"),
    "CTUD": ("Counters", "Counts up at every rising edge of CU and down at every rising edge of CD. RESET has priority over "
               "LOAD, and both over counting.",
               "i_bEntry : BOOL; i_bLeave : BOOL; i_bClear : BOOL; q_bFull : BOOL; s_fbCars : CTUD; t_bEntry : BOOL; t_bLeave : "
               "BOOL; t_bClear : BOOL; | "
               "t_bEntry := i_bEntry;\nt_bLeave := i_bLeave;\nt_bClear := i_bClear;\n"
               "s_fbCars(CU := t_bEntry, CD := t_bLeave, RESET := t_bClear, LOAD := FALSE, PV := 50);\n"
               "q_bFull := s_fbCars.QU;"),
    "R_TRIG": ("Edges", "Rising edge. Q is TRUE for one cycle when CLK changes from FALSE to TRUE.",
               "i_bButton : BOOL; s_nPresses : INT; s_fbEdge : R_TRIG; t_bButton : BOOL; | "
               "t_bButton := i_bButton;\ns_fbEdge(CLK := t_bButton);\nIF s_fbEdge.Q THEN\n    s_nPresses := s_nPresses + 1;\n"
               "END_IF;"),
    "F_TRIG": ("Edges", "Falling edge. Q is TRUE for one cycle when CLK changes from TRUE to FALSE. As in the standard, also "
               "in the first cycle if CLK is FALSE then.",
               "i_bSensor : BOOL; s_nPassed : INT; s_fbEdge : F_TRIG; t_bSensor : BOOL; | "
               "t_bSensor := i_bSensor;\ns_fbEdge(CLK := t_bSensor);\nIF s_fbEdge.Q THEN\n    s_nPassed := s_nPassed + 1;\nEND_IF;"),
    "SR": ("Flip-flops", "Memory with priority for setting. SET1 makes Q1 TRUE, RESET makes it FALSE. If both are TRUE, Q1 is "
               "TRUE.",
               "i_bLevel : BOOL; i_bAck : BOOL; q_bAlarm : BOOL; s_fbMemory : SR; t_bLevel : BOOL; t_bAck : BOOL; | "
               "t_bLevel := i_bLevel;\nt_bAck := i_bAck;\ns_fbMemory(SET1 := t_bLevel, RESET := t_bAck);\nq_bAlarm := s_fbMemory.Q1;"),
    "RS": ("Flip-flops", "Memory with priority for resetting. SET makes Q1 TRUE, RESET1 makes it FALSE. If both are TRUE, Q1 "
               "is FALSE. Use this for motors, so that stop always wins.",
               "i_bStart : BOOL; i_bStop : BOOL; q_bMotor : BOOL; s_fbMemory : RS; t_bStart : BOOL; t_bStop : BOOL; | "
               "t_bStart := i_bStart;\nt_bStop := i_bStop;\ns_fbMemory(SET := t_bStart, RESET1 := t_bStop);\n"
               "q_bMotor := s_fbMemory.Q1;"),
    "AXIS_REF": ("Axis", "A simulated drive with one axis. All motion blocks work on a variable of this type. Call it once to "
               "set it up.",
               "s_fbAxisX : AXIS_REF; | "
               "s_fbAxisX(MaxVelocity := 500.0, SoftLimitEnable := TRUE, SoftLimitNegative := 0.0, SoftLimitPositive := "
               "400.0);"),
    "MC_Power": ("Axis", "Switches the drive on and off. No motion is possible without it. Call it in every cycle.",
               "i_bOn : BOOL; s_fbAxisX : AXIS_REF; s_fbPower : MC_Power; t_bOn : BOOL; | "
               "t_bOn := i_bOn;\ns_fbPower(Axis := s_fbAxisX, Enable := t_bOn);"),
    "MC_Reset": ("Axis", "Leaves the state ErrorStop and clears the axis error, after its cause is gone.",
               "i_bAck : BOOL; s_fbAxisX : AXIS_REF; s_fbClear : MC_Reset; t_bAck : BOOL; | "
               "t_bAck := i_bAck;\ns_fbClear(Axis := s_fbAxisX, Execute := t_bAck);"),
    "MC_Home": ("Axis", "Moves to the reference switch and gives this place the value Position.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbHome : MC_Home; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbHome(Axis := s_fbAxisX, Execute := t_bGo, Position := 0.0);"),
    "MC_SetPosition": ("Axis", "Gives the present place a new position value, without motion.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbZero : MC_SetPosition; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbZero(Axis := s_fbAxisX, Execute := t_bGo, Position := 0.0);"),
    "MC_SetOverride": ("Axis", "Slows down all motion of the axis: 1.0 is full velocity, 0.5 half, 0.0 standstill.",
               "i_bSlow : BOOL; s_fbAxisX : AXIS_REF; s_fbOverride : MC_SetOverride; t_bSlow : BOOL; | "
               "t_bSlow := i_bSlow;\ns_fbOverride(Axis := s_fbAxisX, Enable := TRUE, VelFactor := SEL(t_bSlow, 1.0, 0.25));"),
    "MC_MoveAbsolute": ("Moves", "Moves to a position.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbMove : MC_MoveAbsolute; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbMove(Axis := s_fbAxisX, Execute := t_bGo, Position := 250.0, Velocity := 100.0);"),
    "MC_MoveRelative": ("Moves", "Moves by a distance from the position at the start of the command.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbMove : MC_MoveRelative; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbMove(Axis := s_fbAxisX, Execute := t_bGo, Distance := 50.0, Velocity := 100.0);"),
    "MC_MoveAdditive": ("Moves", "Adds a distance to the target of the present move.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbMore : MC_MoveAdditive; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbMore(Axis := s_fbAxisX, Execute := t_bGo, Distance := 50.0, Velocity := 100.0);"),
    "MC_MoveVelocity": ("Moves", "Moves endlessly with a velocity, until another command ends it.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbRun : MC_MoveVelocity; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbRun(Axis := s_fbAxisX, Execute := t_bGo, Velocity := 100.0);"),
    "MC_Halt": ("Moves", "Brakes to standstill. Another command may take over while it brakes.",
               "i_bPause : BOOL; s_fbAxisX : AXIS_REF; s_fbHalt : MC_Halt; t_bPause : BOOL; | "
               "t_bPause := i_bPause;\ns_fbHalt(Axis := s_fbAxisX, Execute := t_bPause);"),
    "MC_Stop": ("Moves", "Brakes to standstill and blocks all other motion while Execute is TRUE. This is not an emergency "
               "stop.",
               "i_bStop : BOOL; s_fbAxisX : AXIS_REF; s_fbBrake : MC_Stop; t_bStop : BOOL; | "
               "t_bStop := i_bStop;\ns_fbBrake(Axis := s_fbAxisX, Execute := t_bStop);"),
    "MC_GearIn": ("Synchronized motion", "Couples a slave axis to a master axis like a gear. The slave runs with RatioNumerator / "
               "RatioDenominator times the velocity of the master.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbAxisY : AXIS_REF; s_fbGear : MC_GearIn; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\n"
               "s_fbGear(Master := s_fbAxisX, Slave := s_fbAxisY, Execute := t_bGo, RatioNumerator := 1, RatioDenominator := 2);"),
    "MC_GearOut": ("Synchronized motion", "Ends the gear. The slave keeps its velocity: stop it with MC_Halt or give it a new command.",
               "i_bGo : BOOL; s_fbAxisY : AXIS_REF; s_fbLeave : MC_GearOut; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbLeave(Slave := s_fbAxisY, Execute := t_bGo);"),
    "MC_CAM_REF": ("Synchronized motion", "Points of a cam: at the master position Master[i], the slave is at Slave[i].",
               "s_aMasterPoints : ARRAY[1..3] OF LREAL := [0.0, 180.0, 360.0]; s_aSlavePoints : ARRAY[1..3] OF LREAL := "
               "[0.0, 50.0, 0.0]; s_fbCam : MC_CAM_REF; | "
               "s_fbCam(Master := s_aMasterPoints, Slave := s_aSlavePoints);"),
    "MC_CamTableSelect": ("Synchronized motion", "Checks a cam table and prepares it for MC_CamIn.",
               "i_bGo : BOOL; s_fbAxisX : AXIS_REF; s_fbAxisY : AXIS_REF; s_fbCam : MC_CAM_REF; s_fbTable : MC_CamTableSelect; "
               "t_bGo : BOOL; | "
               "t_bGo := i_bGo;\n"
               "s_fbTable(Master := s_fbAxisX, Slave := s_fbAxisY, CamTable := s_fbCam, Execute := t_bGo, Periodic := TRUE);"),
    "MC_CamIn": ("Synchronized motion", "Couples a slave axis to a master axis by a cam table.",
               "s_fbAxisX : AXIS_REF; s_fbAxisY : AXIS_REF; s_fbTable : MC_CamTableSelect; s_fbFollow : MC_CamIn; | "
               "s_fbFollow(Master := s_fbAxisX, Slave := s_fbAxisY, Execute := s_fbTable.Done, StartMode := mcRampIn, CamTableID "
               ":= s_fbTable.CamTableID);"),
    "MC_CamOut": ("Synchronized motion", "Ends the cam. The slave keeps its velocity.",
               "i_bGo : BOOL; s_fbAxisY : AXIS_REF; s_fbLeave : MC_CamOut; t_bGo : BOOL; | "
               "t_bGo := i_bGo;\ns_fbLeave(Slave := s_fbAxisY, Execute := t_bGo);"),
    "MC_ReadStatus": ("Reading", "Shows the state of the axis as single BOOL outputs.",
               "q_bStill : BOOL; s_fbAxisX : AXIS_REF; s_fbStatus : MC_ReadStatus; | "
               "s_fbStatus(Axis := s_fbAxisX, Enable := TRUE);\nq_bStill := s_fbStatus.Standstill;"),
    "MC_ReadActualPosition": ("Reading", "Reads the actual position.",
               "q_fPos : LREAL; s_fbAxisX : AXIS_REF; s_fbReader : MC_ReadActualPosition; | "
               "s_fbReader(Axis := s_fbAxisX, Enable := TRUE);\nq_fPos := s_fbReader.Position;"),
    "MC_ReadActualVelocity": ("Reading", "Reads the actual velocity.",
               "q_fSpeed : LREAL; s_fbAxisX : AXIS_REF; s_fbReader : MC_ReadActualVelocity; | "
               "s_fbReader(Axis := s_fbAxisX, Enable := TRUE);\nq_fSpeed := s_fbReader.Velocity;"),
    "MC_ReadAxisError": ("Reading", "Reads the error number of the axis. 0 means no error.",
               "q_nCode : WORD; s_fbAxisX : AXIS_REF; s_fbReader : MC_ReadAxisError; | "
               "s_fbReader(Axis := s_fbAxisX, Enable := TRUE);\nq_nCode := s_fbReader.AxisErrorID;"),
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
    "CommandAborted": "Another command took over", "Error": "The command failed", "ErrorID": "Reason as a number",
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
    "LIMIT": ("Selection", "LIMIT(MN, IN, MX)", "Keeps IN between MN and MX.", "s_fValue := LIMIT(0.0, s_fValue, 100.0);"),
    "MIN": ("Selection", "MIN(IN1, IN2)", "The smallest value.", "s_fValue := MIN(s_fValue, 100.0);"),
    "MAX": ("Selection", "MAX(IN1, IN2)", "The largest value.", "s_fValue := MAX(s_fValue, 0.0);"),
    "SEL": ("Selection", "SEL(G, IN0, IN1)", "IN0 if G is FALSE, IN1 if G is TRUE.", "s_fValue := SEL(s_bOn, 50.0, 200.0);"),
    "MUX": ("Selection", "MUX(K, IN0, IN1, IN2)", "Chooses by number: K = 0 gives IN0, K = 1 gives IN1.",
            "s_fValue := MUX(s_nNumber, 10.0, 20.0, 30.0);"),
    "MOVE": ("Selection", "MOVE(IN)", "The same value again. Needed in graphical languages, here you can also write :=.", "s_fValue := MOVE(s_fValue);"),
    "ABS": ("Mathematics", "ABS(IN)", "Value without sign.", "s_fValue := ABS(s_fValue);"),
    "SQRT": ("Mathematics", "SQRT(IN)", "Square root.", "s_fValue := SQRT(2.0);"),
    "EXPT": ("Mathematics", "EXPT(IN1, IN2)", "IN1 to the power of IN2.", "s_fValue := EXPT(2.0, 8.0);"),
    "EXP": ("Mathematics", "EXP(IN)", "e to the power of IN.", "s_fValue := EXP(1.0);"),
    "LN": ("Mathematics", "LN(IN)", "Natural logarithm.", "s_fValue := LN(10.0);"),
    "LOG": ("Mathematics", "LOG(IN)", "Logarithm to base 10.", "s_fValue := LOG(1000.0);"),
    "SIN": ("Mathematics", "SIN(IN)", "Sine of an angle in radians.", "s_fValue := SIN(0.5);"),
    "COS": ("Mathematics", "COS(IN)", "Cosine of an angle in radians.", "s_fValue := COS(0.5);"),
    "TAN": ("Mathematics", "TAN(IN)", "Tangent of an angle in radians.", "s_fValue := TAN(0.5);"),
    "ASIN": ("Mathematics", "ASIN(IN)", "Angle in radians whose sine is IN.", "s_fValue := ASIN(0.5);"),
    "ACOS": ("Mathematics", "ACOS(IN)", "Angle in radians whose cosine is IN.", "s_fValue := ACOS(0.5);"),
    "ATAN": ("Mathematics", "ATAN(IN)", "Angle in radians whose tangent is IN.", "s_fValue := ATAN(1.0);"),
    "ATAN2": ("Mathematics", "ATAN2(Y, X)", "Angle in radians of the point X, Y, in all four quadrants.",
              "s_fValue := ATAN2(1.0, -1.0);"),
    "TRUNC": ("Rounding and conversion", "TRUNC(IN)", "Cuts off the decimals.", "s_nNumber := TRUNC(3.7);"),
    "FLOOR": ("Rounding and conversion", "FLOOR(IN)", "Next whole number below.", "s_nNumber := FLOOR(3.7);"),
    "CEIL": ("Rounding and conversion", "CEIL(IN)", "Next whole number above.", "s_nNumber := CEIL(3.2);"),
    "INT_TO_REAL": ("Rounding and conversion", "INT_TO_REAL(IN)", "Changes the data type. The same works for other types, for "
                    "example REAL_TO_INT, BOOL_TO_INT, TIME_TO_DINT (in ms), INT_TO_STRING or UINT_TO_BCD_WORD.",
                    "s_fValue := INT_TO_REAL(s_nNumber);"),
    "SHL": ("Bits", "SHL(IN, N)", "Shifts the bits N places to the left.", "s_nBits := SHL(s_nBits, 1);"),
    "SHR": ("Bits", "SHR(IN, N)", "Shifts the bits N places to the right.", "s_nBits := SHR(s_nBits, 1);"),
    "ROL": ("Bits", "ROL(IN, N)", "Turns the bits N places to the left. What falls out comes in on the right.", "s_nBits := ROL(s_nBits, 1);"),
    "ROR": ("Bits", "ROR(IN, N)", "Turns the bits N places to the right. What falls out comes in on the left.", "s_nBits := ROR(s_nBits, 1);"),
    "LEN": ("Text", "LEN(IN)", "Number of characters.", "s_nNumber := LEN(s_sText);"),
    "CONCAT": ("Text", "CONCAT(IN1, IN2)", "Joins texts.", "s_sText := CONCAT('Part ', INT_TO_STRING(s_nNumber));"),
    "LEFT": ("Text", "LEFT(IN, L)", "The first L characters.", "s_sText := LEFT(s_sText, 3);"),
    "RIGHT": ("Text", "RIGHT(IN, L)", "The last L characters.", "s_sText := RIGHT(s_sText, 3);"),
    "MID": ("Text", "MID(IN, L, P)", "L characters from place P on. The first place is 1.", "s_sText := MID(s_sText, 2, 4);"),
    "FIND": ("Text", "FIND(IN1, IN2)", "Place of IN2 in IN1, or 0 if it is not there.", "s_nNumber := FIND(s_sText, 'OK');"),
    "INSERT": ("Text", "INSERT(IN1, IN2, P)", "Puts IN2 into IN1, behind place P.", "s_sText := INSERT('Pump on', ' 1', 4);"),
    "DELETE": ("Text", "DELETE(IN, L, P)", "Takes L characters out, from place P on.", "s_sText := DELETE('Pump 1 on', 2, 5);"),
    "REPLACE": ("Text", "REPLACE(IN1, IN2, L, P)", "Puts IN2 in place of L characters of IN1, from place P on.",
                "s_sText := REPLACE('Pump on', 'off', 2, 6);"),
    "TIME": ("Time", "TIME()", "Time since the PLC started.", "s_tNow := TIME();"),
    "CONCAT_DATE_TOD": ("Time", "CONCAT_DATE_TOD(IN1, IN2)", "Joins a date and a time of day.",
                        "s_dtNow := CONCAT_DATE_TOD(D#2026-03-01, TOD#06:30:00);"),
}
# name: (inputs, result). ANY_NUM: whole or real number, ANY_REAL: REAL or LREAL, ANY_BIT: BYTE, WORD, ...
_X = "IN ANY_NUM Value"
_ANGLE = "IN ANY_NUM Angle in radians"
_SAME = "ANY_NUM, the larger type of the inputs"
FUNCTION_PINS = {
    "LIMIT": (("MN ANY_NUM Lower limit", "IN ANY_NUM Value to limit", "MX ANY_NUM Upper limit"), _SAME),
    **{n: (("IN1 ANY_NUM First value", "IN2 ANY_NUM Second value, more are possible"), _SAME) for n in ("MIN", "MAX")},
    "SEL": (("G BOOL Chooses", "IN0 ANY Result while G is FALSE", "IN1 ANY Result while G is TRUE"), "Type of IN0 and IN1"),
    "MUX": (("K ANY_INT Number of the value, from 0", "IN0 ANY Result if K = 0", "IN1 ANY Result if K = 1",
             "IN2 ANY Result if K = 2, more are possible"), "Type of the values"),
    "MOVE": (("IN ANY Value",), "Type of IN"),
    "ABS": ((_X,), "Type of IN"),
    **{n: ((_X,), "ANY_REAL") for n in ("SQRT", "EXP", "LN", "LOG", "ATAN")},
    **{n: ((_ANGLE,), "ANY_REAL") for n in ("SIN", "COS", "TAN")},
    **{n: (("IN ANY_NUM Value from -1.0 to 1.0",), "ANY_REAL, an angle in radians") for n in ("ASIN", "ACOS")},
    "EXPT": (("IN1 ANY_NUM Base", "IN2 ANY_NUM Exponent"), "ANY_REAL"),
    "ATAN2": (("Y ANY_NUM Vertical coordinate", "X ANY_NUM Horizontal coordinate"), "ANY_REAL, an angle in radians"),
    **{n: (("IN ANY_REAL Value to round",), "ANY_INT") for n in ("TRUNC", "FLOOR", "CEIL")},
    "INT_TO_REAL": (("IN INT Value to convert",), "REAL"),
    **{n: (("IN ANY_BIT Bits to move", "N ANY_INT Number of places"), "Type of IN") for n in ("SHL", "SHR", "ROL", "ROR")},
    "LEN": (("IN STRING Text",), "ANY_INT"),
    "CONCAT": (("IN1 STRING First text", "IN2 STRING Text to put behind it, more are possible"), "STRING"),
    **{n: (("IN STRING Text", "L ANY_INT Number of characters"), "STRING") for n in ("LEFT", "RIGHT")},
    "MID": (("IN STRING Text", "L ANY_INT Number of characters", "P ANY_INT First place, from 1"), "STRING"),
    "FIND": (("IN1 STRING Text to search in", "IN2 STRING Text to find"), "ANY_INT"),
    "INSERT": (("IN1 STRING Text", "IN2 STRING Text to put in", "P ANY_INT Place behind which it goes, 0 is the start"), "STRING"),
    "DELETE": (("IN STRING Text", "L ANY_INT Number of characters", "P ANY_INT First place, from 1"), "STRING"),
    "REPLACE": (("IN1 STRING Text", "IN2 STRING New text", "L ANY_INT Number of characters to replace",
                 "P ANY_INT First place, from 1"), "STRING"),
    "TIME": ((), "TIME"),
    "CONCAT_DATE_TOD": (("IN1 DATE Date", "IN2 TOD Time of day"), "DT"),
}
FUNCTION_VARS = ("s_bOn : BOOL;", "s_nNumber : INT;", "s_fValue : REAL;", "s_nBits : WORD;", "s_sText : STRING;", "s_tNow : TIME;", "s_dtNow : DT;")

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
    sections = ""
    for section, kinds in (("VAR_INPUT", "i_"), ("VAR_OUTPUT", "q_"), ("VAR", "s_"), ("VAR_TEMP", "t_")):
        lines = "".join(f"    {v}\n" for v in variables if v.startswith(kinds))
        sections += f"{section}\n{lines}END_VAR\n" if lines else ""
    return f"PROGRAM PLC_PRG\n{sections}\n{body}\n\nEND_PROGRAM"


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
        used = [v for v in FUNCTION_VARS if v.split()[0] in "".join(c if c.isalnum() or c == "_" else " " for c in code).split()]
        out["standard"].append(dict(name=name, group=group, kind="FUNCTION", description=description, call=call,
                                    inputs=[dict(zip(("name", "type", "text"), p.split(" ", 2))) for p in FUNCTION_PINS[name][0]],
                                    outputs=[], result=FUNCTION_PINS[name][1], example=_program(used, code)))
    return out
