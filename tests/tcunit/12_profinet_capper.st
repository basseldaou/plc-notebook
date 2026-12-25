// Capper: the test plays the filler.
FUNCTION_BLOCK FB_Capper_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_bBottle : BOOL;
    s_fSpeed  : REAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bBottleThere), Value := s_bBottle);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fSetSpeed), Value := s_fSpeed);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Spindle_stands_without_a_bottle') THEN
    s_fSpeed := 120.0;
    IF s_nCycle = 100 THEN
        AssertFalse(Condition := PLC_PRG.q_bSpindle, Message := 'No bottle, no turning');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSpeed, Delta := 0.001, Message := 'Speed that is reported');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Cap_is_on_after_4_turns') THEN
    s_bBottle := TRUE;
    IF s_nCycle = 150 THEN
        AssertTrue(Condition := PLC_PRG.q_bSpindle, Message := 'The spindle must turn');
        AssertFalse(Condition := PLC_PRG.q_bDone, Message := 'Too early: 4 turns at 120 rpm take 2 s');
    END_IF
    IF s_nCycle = 210 THEN
        AssertTrue(Condition := PLC_PRG.q_bDone, Message := 'The cap must be on after 2 s');
        AssertFalse(Condition := PLC_PRG.q_bSpindle, Message := 'The spindle must stop');
        AssertEquals_DINT(Expected := 1, Actual := PLC_PRG.q_nTotal, Message := 'One cap');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Done_waits_for_the_filler') THEN
    IF s_nCycle = 300 THEN
        AssertTrue(Condition := PLC_PRG.q_bDone, Message := 'Done must stay until the bottle is gone');
        AssertEquals_DINT(Expected := 1, Actual := PLC_PRG.q_nTotal, Message := 'The same bottle counted again');
        s_bBottle := FALSE;
    END_IF
    IF s_nCycle = 305 THEN
        AssertFalse(Condition := PLC_PRG.q_bDone, Message := 'The bottle is gone');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Lost_connection_starts_the_cap_again') THEN
    // a lost connection sets everything received to 0
    s_bBottle := s_nCycle < 100 OR s_nCycle > 150;
    IF s_nCycle = 120 THEN
        AssertFalse(Condition := PLC_PRG.q_bSpindle, Message := 'The spindle must stop');
    END_IF
    IF s_nCycle = 300 THEN
        AssertFalse(Condition := PLC_PRG.q_bDone, Message := 'The turns from before must not count');
    END_IF
    IF s_nCycle = 380 THEN
        AssertTrue(Condition := PLC_PRG.q_bDone, Message := 'The cap must be on now');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Speed_0_never_reports_Done') THEN
    s_fSpeed := 0.0;
    s_bBottle := s_nCycle > 5;
    IF s_nCycle = 500 THEN
        AssertFalse(Condition := PLC_PRG.q_bDone, Message := 'Done without turning');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbCapper_Test : FB_Capper_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
