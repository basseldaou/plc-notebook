// Home: the test plays meter and battery.
FUNCTION_BLOCK FB_Home_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle          : DINT;    // cycles since the start of the test
    s_fSolar, s_fHouse, s_fBattery : REAL;
    s_bFull, s_bEmpty : BOOL;
    s_bMeter, s_bBattery, s_bAuto : BOOL := TRUE;
END_VAR

WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fSolar), Value := s_fSolar);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fHouse), Value := s_fHouse);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fBatteryPower), Value := s_fBattery);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bBatteryFull), Value := s_bFull);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bBatteryEmpty), Value := s_bEmpty);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bMeterOnline), Value := s_bMeter);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bBatteryOnline), Value := s_bBattery);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bAutomatic), Value := s_bAuto);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Surplus_charges_the_battery') THEN
    s_fSolar := 4.8;
    s_fHouse := 2.0;
    s_fBattery := 1.0;
    IF s_nCycle = 5 THEN
        AssertEquals_LREAL(Expected := -1.8, Actual := PLC_PRG.s_fGrid, Delta := 0.001, Message := 'What is left over is sold');
        AssertEquals_LREAL(Expected := 2.8, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'Sun minus house');
        AssertTrue(Condition := PLC_PRG.q_bEnable, Message := 'The battery must work');
        AssertFalse(Condition := PLC_PRG.q_bDeviceFault, Message := 'Both devices are there');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Battery_never_gets_more_than_5_kW') THEN
    s_fSolar := 9.0;
    s_fHouse := 1.0;
    s_fBattery := 0.0;
    IF s_nCycle = 5 THEN
        AssertEquals_LREAL(Expected := 5.0, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'Most the battery can take');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Full_battery_is_not_charged') THEN
    s_bFull := TRUE;
    IF s_nCycle = 5 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'The rest goes to the grid');
        s_bFull := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Night_uses_the_battery') THEN
    s_fSolar := 0.0;
    s_fHouse := 2.0;
    s_fBattery := -2.0;
    IF s_nCycle = 5 THEN
        AssertEquals_LREAL(Expected := -2.0, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'The battery supplies the house');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fGrid, Delta := 0.001, Message := 'Nothing has to be bought');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Empty_battery_leaves_it_to_the_grid') THEN
    s_bEmpty := TRUE;
    s_fBattery := 0.0;
    IF s_nCycle = 5 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'Nothing left to give');
        AssertEquals_LREAL(Expected := 2.0, Actual := PLC_PRG.s_fGrid, Delta := 0.001, Message := 'The grid supplies the house');
        s_bEmpty := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Without_the_meter_the_battery_rests') THEN
    s_bMeter := FALSE;
    s_fSolar := 4.8;
    IF s_nCycle = 5 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Nobody knows what is left over');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'Order to the battery');
        AssertTrue(Condition := PLC_PRG.q_bDeviceFault, Message := 'The fault must be shown');
        s_bMeter := TRUE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Automatic_off_stops_the_battery') THEN
    s_bAuto := FALSE;
    IF s_nCycle = 5 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Switched off by hand');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetPower, Delta := 0.001, Message := 'Order to the battery');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbHome_Test : FB_Home_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
