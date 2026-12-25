// Station: the test plays pump and tank. Without the level sensor, the pump has to stop.
FUNCTION_BLOCK FB_Station_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle          : DINT;    // cycles since the start of the test
    s_bStart, s_bStop : BOOL;
    s_bTank, s_bPump  : BOOL := TRUE;
    s_fLevel          : REAL := 20.0;
    s_fHighest        : REAL;
    s_bPlant          : BOOL;    // the test simulates the tank
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStart), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStop), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bTankOnline), Value := s_bTank);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bPumpOnline), Value := s_bPump);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fLevel), Value := s_fLevel);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fPumpSpeed), Value := PLC_PRG.q_fSetSpeed);
PLC_PRG();
s_nCycle := s_nCycle + 1;
IF s_bPlant THEN
    s_fLevel := LIMIT(0.0, s_fLevel + (PLC_PRG.q_fSetSpeed - 0.6 * PLC_PRG.i_fConsumption) * 0.0008, 100.0);
END_IF

IF TEST_ORDERED('Pump_stands_before_Start') THEN
    IF s_nCycle = 20 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Started by itself');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetSpeed, Delta := 0.001, Message := 'Speed for the pump');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Empty_tank_gets_full_speed') THEN
    s_bStart := s_nCycle < 5;
    IF s_nCycle = 20 THEN
        AssertEquals_LREAL(Expected := 100.0, Actual := PLC_PRG.q_fSetSpeed, Delta := 0.001, Message := '40 % are missing');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Full_tank_gets_no_water') THEN
    s_fLevel := 80.0;
    IF s_nCycle = 20 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetSpeed, Delta := 0.001, Message := '20 % too much');
        s_fLevel := 20.0;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Level_settles_at_60') THEN
    // simulated tank, as in example 18
    s_bPlant := TRUE;
    s_fHighest := MAX(s_fHighest, s_fLevel);
    IF s_nCycle = 20000 THEN
        AssertEquals_LREAL(Expected := 60.0, Actual := s_fLevel, Delta := 0.5, Message := 'Level after 200 s');
        AssertTrue(Condition := s_fHighest < 70.0, Message := 'The tank gets too full on the way');
        s_bPlant := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Missing_sensor_stops_the_pump') THEN
    s_bTank := FALSE;
    s_fLevel := 0.0;
    IF s_nCycle = 3 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Without the sensor the tank would overflow');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetSpeed, Delta := 0.001, Message := 'Speed for the pump');
        AssertTrue(Condition := PLC_PRG.q_bDeviceFault, Message := 'The fault must be shown');
        s_bTank := TRUE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Station_waits_for_a_new_Start') THEN
    IF s_nCycle = 100 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Started by itself');
        AssertTrue(Condition := PLC_PRG.q_bDeviceFault, Message := 'The fault must stay');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('New_Start_clears_the_fault') THEN
    s_bStart := s_nCycle < 5;
    IF s_nCycle = 20 THEN
        AssertTrue(Condition := PLC_PRG.q_bEnable, Message := 'The pump must work again');
        AssertFalse(Condition := PLC_PRG.q_bDeviceFault, Message := 'The fault must be cleared');
        AssertTrue(Condition := PLC_PRG.s_bPumpRuns, Message := 'The display must show that the pump turns');
        AssertTrue(Condition := PLC_PRG.s_bTapOpen, Message := 'Water is being used');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_stops_the_pump') THEN
    s_bStop := s_nCycle < 5;
    IF s_nCycle = 20 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Stop must stop the pump');
        AssertFalse(Condition := PLC_PRG.q_bDeviceFault, Message := 'Stop is no fault');
        AssertFalse(Condition := PLC_PRG.s_bPumpRuns, Message := 'The display must show that the pump stands');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Held_Start_does_not_restart_after_a_fault') THEN
    // Start is held down, or its contact is stuck. Only a new press may start again
    s_bStart := TRUE;
    s_bTank := s_nCycle < 50 OR s_nCycle > 100;
    IF s_nCycle = 90 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'The pump must stop');
        AssertTrue(Condition := PLC_PRG.q_bDeviceFault, Message := 'The fault must be shown');
    END_IF
    IF s_nCycle = 150 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Started by itself when the device came back');
        AssertTrue(Condition := PLC_PRG.q_bDeviceFault, Message := 'The fault was cleared without a new Start');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbStation_Test : FB_Station_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
