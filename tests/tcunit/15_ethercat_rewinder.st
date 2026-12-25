// Rewinder: a drive with a ramp. The test plays the master.
FUNCTION_BLOCK FB_Rewinder_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_bEnable : BOOL;
    s_fSet    : REAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bEnable), Value := s_bEnable);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fSetSpeed), Value := s_fSet);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Set_speed_without_Enable_does_nothing') THEN
    s_fSet := 50.0;
    IF s_nCycle = 100 THEN
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'Not enabled');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fActSpeed, Delta := 0.001, Message := 'The drive must stand');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Speed_follows_with_a_ramp') THEN
    s_bEnable := TRUE;
    IF s_nCycle = 13 THEN
        AssertEquals_LREAL(Expected := 24.0, Actual := PLC_PRG.q_fActSpeed, Delta := 2.0, Message := '2 m/min in each cycle');
        AssertTrue(Condition := PLC_PRG.q_bMotor, Message := 'The motor must turn');
    END_IF
    IF s_nCycle = 35 THEN
        AssertEquals_LREAL(Expected := 50.0, Actual := PLC_PRG.q_fActSpeed, Delta := 0.001, Message := 'The set speed must be reached exactly');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Lost_connection_brakes_to_0') THEN
    // a lost connection sets everything received to 0
    s_bEnable := FALSE;
    s_fSet := 0.0;
    IF s_nCycle = 5 THEN
        AssertTrue(Condition := PLC_PRG.q_fActSpeed > 0.0, Message := 'The drive must brake with its ramp');
    END_IF
    IF s_nCycle = 35 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fActSpeed, Delta := 0.001, Message := 'The drive must stand');
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'The motor must be off');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbRewinder_Test : FB_Rewinder_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
