// Tank: the test plays the station.
FUNCTION_BLOCK FB_Tank_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle      : DINT;    // cycles since the start of the test
    s_fIn, s_fOut : REAL;
END_VAR

WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fInflow), Value := s_fIn);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fOutflow), Value := s_fOut);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Level_starts_at_20_and_stays') THEN
    IF s_nCycle = 500 THEN
        AssertEquals_LREAL(Expected := 20.0, Actual := PLC_PRG.q_fLevel, Delta := 0.001, Message := 'Nothing flows');
        AssertFalse(Condition := PLC_PRG.s_bFilling OR PLC_PRG.s_bEmptying, Message := 'Nothing flows');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Pump_fills_the_tank') THEN
    s_fIn := 100.0;
    IF s_nCycle = 501 THEN
        AssertEquals_LREAL(Expected := 60.0, Actual := PLC_PRG.q_fLevel, Delta := 0.2, Message := '8 % in each second');
        AssertTrue(Condition := PLC_PRG.s_bFilling, Message := 'Water flows in');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Level_never_exceeds_100') THEN
    IF s_nCycle = 2000 THEN
        AssertEquals_LREAL(Expected := 100.0, Actual := PLC_PRG.q_fLevel, Delta := 0.001, Message := 'Full is full');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Level_never_falls_below_0') THEN
    s_fIn := 0.0;
    s_fOut := 100.0;
    IF s_nCycle = 100 THEN
        AssertTrue(Condition := PLC_PRG.s_bEmptying, Message := 'Water flows out');
    END_IF
    IF s_nCycle = 3000 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fLevel, Delta := 0.001, Message := 'Empty is empty');
        AssertFalse(Condition := PLC_PRG.s_bEmptying, Message := 'An empty tank gives no water');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbTank_Test : FB_Tank_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
