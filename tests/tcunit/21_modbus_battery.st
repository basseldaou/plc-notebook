// Battery: the test plays the controller. The battery protects itself, whatever it is told.
FUNCTION_BLOCK FB_Battery_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_bEnable : BOOL;
    s_fSet    : REAL;
    s_fMost   : REAL;
    s_fLeast  : REAL := 100.0;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bEnable), Value := s_bEnable);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fSetPower), Value := s_fSet);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Nothing_flows_without_Enable') THEN
    s_fSet := 5.0;
    IF s_nCycle = 200 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fActPower, Delta := 0.001, Message := 'Not enabled');
        AssertEquals_LREAL(Expected := 30.0, Actual := PLC_PRG.q_fCharge, Delta := 0.001, Message := 'Charge at the start');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Order_of_50_kW_is_limited_to_5') THEN
    s_bEnable := TRUE;
    s_fSet := 50.0;
    IF s_nCycle = 200 THEN
        AssertEquals_LREAL(Expected := 5.0, Actual := PLC_PRG.q_fActPower, Delta := 0.001, Message := 'Most the inverter can do');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Charging_ends_at_100_percent') THEN
    IF s_nCycle = 3000 THEN
        AssertTrue(Condition := PLC_PRG.q_bFull, Message := 'The battery must be full');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fActPower, Delta := 0.001, Message := 'Still charging');
        AssertTrue(Condition := PLC_PRG.q_fCharge <= 100.0, Message := 'More than full');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Discharging_ends_at_5_percent') THEN
    s_fSet := -5.0;
    s_fLeast := MIN(s_fLeast, PLC_PRG.q_fCharge);
    IF s_nCycle = 4000 THEN
        AssertTrue(Condition := PLC_PRG.q_bEmpty, Message := 'The battery must be empty');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fActPower, Delta := 0.001, Message := 'Still giving power');
        AssertTrue(Condition := s_fLeast > 0.0, Message := 'The cells must never be completely empty');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Empty_battery_can_be_charged_again') THEN
    s_fSet := 5.0;
    IF s_nCycle = 1000 THEN
        AssertFalse(Condition := PLC_PRG.q_bEmpty, Message := 'Charged again: no longer empty');
        AssertTrue(Condition := PLC_PRG.q_fCharge > 20.0, Message := 'The battery must take the power');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Lost_connection_stops_the_power') THEN
    // a lost connection sets everything received to 0
    s_fSet := SEL(s_nCycle < 200, 0.0, 3.0);
    s_bEnable := s_nCycle < 200;
    IF s_nCycle = 190 THEN
        AssertEquals_LREAL(Expected := 3.0, Actual := PLC_PRG.q_fActPower, Delta := 0.001, Message := 'Charging before');
    END_IF
    IF s_nCycle = 300 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fActPower, Delta := 0.001, Message := 'The inverter must stop');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbBattery_Test : FB_Battery_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
