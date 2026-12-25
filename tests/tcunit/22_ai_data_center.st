// AI Data Center: cooling and power, and what happens when something fails. One cycle is 20 ms.
FUNCTION_BLOCK FB_DataCenter_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle             : DINT;                                // cycles since the start of the test
    s_bPump1, s_bPump2, s_bGrid, s_bEngine, s_bReset : BOOL;    // failures and the button
    s_fHottest           : REAL;
    s_fGridMin, s_fItMin : REAL := 10000.0;
    s_fGridMax, s_fItMax : REAL;
    s_bWasOff            : BOOL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bPump1Breaks), Value := s_bPump1);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bPump2Breaks), Value := s_bPump2);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bGridBreaks), Value := s_bGrid);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bEngineBreaks), Value := s_bEngine);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bResetBtn), Value := s_bReset);
PLC_PRG();
s_nCycle := s_nCycle + 1;
s_fHottest := MAX(s_fHottest, PLC_PRG.s_fbHall.q_fChip);
s_bWasOff := s_bWasOff OR NOT PLC_PRG.q_bServersOn;

IF TEST_ORDERED('Normal_operation_is_quiet') THEN
    IF s_nCycle > 2000 THEN
        s_fGridMin := MIN(s_fGridMin, PLC_PRG.s_fbPower.q_fGrid);
        s_fGridMax := MAX(s_fGridMax, PLC_PRG.s_fbPower.q_fGrid);
        s_fItMin := MIN(s_fItMin, PLC_PRG.s_fbHall.q_fItPower);
        s_fItMax := MAX(s_fItMax, PLC_PRG.s_fbHall.q_fItPower);
    END_IF
    IF s_nCycle = 3000 THEN
        AssertEquals_STRING(Expected := 'Everything works', Actual := PLC_PRG.q_sMessage, Message := 'Message to the operator');
        AssertEquals_LREAL(Expected := 30.0, Actual := PLC_PRG.s_fbHall.q_fCold, Delta := 1.5, Message := 'Water temperature');
        AssertTrue(Condition := s_fHottest < 72.0, Message := 'The chips get too warm');
        AssertTrue(Condition := s_fItMax - s_fItMin > 500.0, Message := 'The load of the training must jump');
        AssertTrue(Condition := s_fGridMax - s_fGridMin < 200.0, Message := 'The battery must take the jumps');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Second_pump_takes_over') THEN
    IF s_nCycle = 1 THEN
        s_fHottest := 0.0;
    END_IF
    s_bPump1 := TRUE;
    IF s_nCycle = 200 THEN
        AssertTrue(Condition := PLC_PRG.q_bPumpFault1, Message := 'The failure was not seen after 4 s');
        AssertTrue(Condition := PLC_PRG.s_fbHall.q_fFlow > 400.0, Message := 'No water from pump 2');
    END_IF
    IF s_nCycle = 1000 THEN
        AssertTrue(Condition := PLC_PRG.q_bServersOn, Message := 'The computers must stay on');
        AssertTrue(Condition := s_fHottest < 80.0, Message := 'The chips got too hot');
        AssertEquals_STRING(Expected := 'Pump failed, the other one works. Repair, then Reset', Actual := PLC_PRG.q_sMessage, Message := 'Message to the operator');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Reset_after_the_repair') THEN
    s_bPump1 := FALSE;
    s_bReset := s_nCycle > 20 AND s_nCycle < 25;
    IF s_nCycle = 300 THEN
        AssertFalse(Condition := PLC_PRG.q_bPumpFault1, Message := 'The fault must be cleared');
        AssertTrue(Condition := PLC_PRG.s_fbHall.q_fPump1 > 20.0, Message := 'Pump 1 must work again');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Battery_bridges_the_grid_failure') THEN
    s_bGrid := TRUE;
    IF s_nCycle = 5 THEN
        AssertTrue(Condition := PLC_PRG.q_eSource = E_Source.Battery, Message := 'The battery must take over at once');
        AssertTrue(Condition := PLC_PRG.q_bServersOn, Message := 'The computers must stay on');
    END_IF
    IF s_nCycle = 380 THEN
        AssertTrue(Condition := PLC_PRG.q_eSource = E_Source.Battery, Message := 'The generator needs 8 s');
    END_IF
    IF s_nCycle = 420 THEN
        AssertTrue(Condition := PLC_PRG.q_eSource = E_Source.Generator, Message := 'The generator must be ready after 8 s');
        AssertTrue(Condition := PLC_PRG.q_bServersOn, Message := 'The computers must stay on');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Grid_must_be_stable_for_5_s') THEN
    s_bGrid := FALSE;
    IF s_nCycle = 240 THEN
        AssertTrue(Condition := PLC_PRG.q_eSource = E_Source.Generator, Message := 'The grid was trusted too early');
    END_IF
    IF s_nCycle = 270 THEN
        AssertTrue(Condition := PLC_PRG.q_eSource = E_Source.Grid, Message := 'The grid is back for more than 5 s');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Low_battery_saves_the_results') THEN
    s_bGrid := TRUE;
    s_bEngine := TRUE;
    IF PLC_PRG.s_fbPower.q_fCharge < 29.0 OR s_nCycle = 15000 THEN
        AssertTrue(Condition := PLC_PRG.s_fbPower.q_fCharge < 29.0, Message := 'The battery did not get empty');
        AssertTrue(Condition := PLC_PRG.q_fComputing <= 10.0, Message := 'Below 30 % the computers may only save');
        AssertTrue(Condition := PLC_PRG.q_bServersOn, Message := 'Still on, to save the results');
        s_bGrid := FALSE;
        s_bEngine := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Without_water_everything_is_switched_off') THEN
    IF s_nCycle = 1 THEN
        s_fHottest := 0.0;
    END_IF
    s_bPump1 := s_nCycle > 3000;
    s_bPump2 := s_nCycle > 3000;
    IF s_nCycle > 3000 AND NOT PLC_PRG.q_bServersOn OR s_nCycle = 15000 THEN
        AssertFalse(Condition := PLC_PRG.q_bServersOn, Message := 'The computers must be off');
        AssertTrue(Condition := s_fHottest < 96.0, Message := '95 degrees is the limit');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Hot_computers_cannot_be_switched_on') THEN
    s_bPump1 := FALSE;
    s_bPump2 := FALSE;
    s_bReset := s_nCycle < 5;
    IF s_nCycle = 5 THEN
        AssertFalse(Condition := PLC_PRG.q_bServersOn, Message := 'Switched on while the chips are hot');
    END_IF
    IF s_nCycle = 100 THEN
        AssertFalse(Condition := PLC_PRG.q_bServersOn, Message := 'Switched on without a Reset');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Cold_computers_start_with_Reset') THEN
    s_bReset := s_nCycle > 1500 AND s_nCycle < 1505;
    IF s_nCycle = 1490 THEN
        AssertFalse(Condition := PLC_PRG.q_bServersOn, Message := 'Nobody has pressed Reset');
    END_IF
    IF s_nCycle = 1600 THEN
        AssertTrue(Condition := PLC_PRG.q_bServersOn, Message := 'Cooled down and Reset: they must start');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Held_Reset_does_not_block_the_second_pump') THEN
    // Reset is held down, or its contact is stuck, when pump 1 fails
    IF s_nCycle = 2000 THEN
        s_fHottest := 0.0;
        s_bWasOff := FALSE;
    END_IF
    s_bReset := s_nCycle > 2000;
    s_bPump1 := s_nCycle > 2010;
    IF s_nCycle = 3500 THEN
        AssertTrue(Condition := PLC_PRG.s_fbHall.q_fPump2 > 20.0, Message := 'Pump 2 was never started');
        AssertFalse(Condition := s_bWasOff, Message := 'The computers were switched off by the heat');
        AssertTrue(Condition := s_fHottest < 80.0, Message := 'The chips got too hot');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbDataCenter_Test : FB_DataCenter_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
