// Energy meter: the test plays the controller.
FUNCTION_BLOCK FB_Meter_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle       : DINT;    // cycles since the start of the test
    s_fSun, s_fUse : REAL;
END_VAR

WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fSun), Value := s_fSun);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fConsumption), Value := s_fUse);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Dark_panels_give_nothing') THEN
    IF s_nCycle = 100 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSolarPower, Delta := 0.001, Message := 'No sun');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('80_percent_sun_gives_4_8_kW') THEN
    s_fSun := 80.0;
    s_fUse := 2.0;
    IF s_nCycle = 5 THEN
        AssertTrue(Condition := PLC_PRG.q_fSolarPower > 0.0 AND PLC_PRG.q_fSolarPower < 1.0, Message := 'The power must change softly');
    END_IF
    IF s_nCycle = 600 THEN
        AssertEquals_LREAL(Expected := 4.8, Actual := PLC_PRG.q_fSolarPower, Delta := 0.01, Message := '80 % of 6 kW');
        AssertEquals_LREAL(Expected := 2.0, Actual := PLC_PRG.q_fHousePower, Delta := 0.01, Message := 'Consumption of the house');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbMeter_Test : FB_Meter_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
