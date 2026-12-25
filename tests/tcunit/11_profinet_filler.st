// Filler: the test plays the capper.
FUNCTION_BLOCK FB_Filler_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_bStart, s_bStop, s_bDone : BOOL;
    s_bOnline : BOOL := TRUE;
    s_nFull   : INT;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStart), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStop), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bCapDone), Value := s_bDone);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bCapperOnline), Value := s_bOnline);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Belt_brings_a_bottle_and_stops') THEN
    s_bStart := s_nCycle < 5;
    IF s_nCycle = 50 THEN
        AssertTrue(Condition := PLC_PRG.q_bBelt, Message := 'The belt must run');
        AssertFalse(Condition := PLC_PRG.q_bAlarm, Message := 'The capper is there');
    END_IF
    IF s_nCycle = 200 THEN
        AssertTrue(Condition := PLC_PRG.q_bBottleThere, Message := 'A bottle needs 1.7 s');
        AssertFalse(Condition := PLC_PRG.q_bBelt, Message := 'The belt must wait for the capper');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Bottle_waits_until_the_cap_is_on') THEN
    IF s_nCycle = 500 THEN
        AssertTrue(Condition := PLC_PRG.q_bBottleThere, Message := 'The bottle left without a cap');
        AssertEquals_INT(Expected := 0, Actual := PLC_PRG.s_nInBox, Message := 'Counted without a cap');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Belt_waits_until_Done_is_gone') THEN
    s_bDone := s_nCycle < 50;
    IF s_nCycle = 40 THEN
        AssertFalse(Condition := PLC_PRG.q_bBottleThere, Message := 'The bottle must leave after Done');
        AssertFalse(Condition := PLC_PRG.q_bBelt, Message := 'Done is still there: no new bottle yet');
        AssertEquals_INT(Expected := 1, Actual := PLC_PRG.s_nInBox, Message := 'One bottle, counted once');
    END_IF
    IF s_nCycle = 60 THEN
        AssertTrue(Condition := PLC_PRG.q_bBelt, Message := 'The next bottle must come');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Alarm_without_the_capper') THEN
    s_bOnline := FALSE;
    IF s_nCycle = 400 THEN
        AssertTrue(Condition := PLC_PRG.q_bAlarm, Message := 'The operator must see it');
        AssertTrue(Condition := PLC_PRG.q_bBottleThere, Message := 'The bottle must wait');
        AssertFalse(Condition := PLC_PRG.q_bBelt, Message := 'The belt must stand');
        s_bOnline := TRUE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Seventh_bottle_goes_into_a_new_box') THEN
    s_bDone := PLC_PRG.q_bBottleThere;
    IF PLC_PRG.s_nInBox = 6 THEN
        s_nFull := 6;
    END_IF
    IF s_nFull = 6 AND PLC_PRG.s_nInBox < 6 OR s_nCycle = 3000 THEN
        AssertEquals_INT(Expected := 6, Actual := s_nFull, Message := 'The box must take six bottles');
        AssertEquals_INT(Expected := 1, Actual := PLC_PRG.s_nInBox, Message := 'The next one is the first in a new box');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_wins_over_Start') THEN
    s_bStart := TRUE;
    s_bStop := TRUE;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.q_bBelt, Message := 'Both buttons pressed: the belt must stand');
        AssertFalse(Condition := PLC_PRG.s_bRunning, Message := 'Stop has priority');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbFiller_Test : FB_Filler_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
