// Winder: the test plays both drives. If one is missing, the other one must stop, or the paper tears.
FUNCTION_BLOCK FB_Winder_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle             : DINT;    // cycles since the start of the test
    s_bStart, s_bStop    : BOOL;
    s_bUnwind, s_bRewind : BOOL := TRUE;
    s_fRewindSpeed       : REAL;
    s_fLengthAt          : REAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStart), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStop), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bUnwindOnline), Value := s_bUnwind);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bRewindOnline), Value := s_bRewind);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fRewindSpeed), Value := s_fRewindSpeed);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('No_Start_with_a_missing_drive') THEN
    s_bRewind := FALSE;
    s_bStart := s_nCycle > 2;
    IF s_nCycle = 20 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Started with one drive');
        s_bStart := FALSE;
        s_bRewind := TRUE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Speed_rises_with_a_ramp') THEN
    s_bStart := s_nCycle > 2 AND s_nCycle < 8;
    IF s_nCycle = 104 THEN
        AssertTrue(Condition := PLC_PRG.q_fSetSpeed > 45.0 AND PLC_PRG.q_fSetSpeed < 55.0, Message := 'About 50 m/min after 1 s');
    END_IF
    IF s_nCycle = 300 THEN
        AssertEquals_LREAL(Expected := 100.0, Actual := PLC_PRG.q_fSetSpeed, Delta := 0.001, Message := 'Wanted speed');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Length_is_measured') THEN
    s_fRewindSpeed := 60.0;
    IF s_nCycle = 10 THEN
        s_fLengthAt := PLC_PRG.s_fLength;
    END_IF
    IF s_nCycle = 510 THEN
        AssertEquals_LREAL(Expected := 5.0, Actual := PLC_PRG.s_fLength - s_fLengthAt, Delta := 0.01, Message := '60 m/min are 5 m in 5 s');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Missing_drive_stops_both') THEN
    s_bUnwind := s_nCycle < 10;
    IF s_nCycle = 13 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Both drives must stop at once');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.q_fSetSpeed, Delta := 0.001, Message := 'Speed for both drives');
        AssertTrue(Condition := PLC_PRG.q_bLineFault, Message := 'The fault must be shown');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Line_stays_off_when_the_drive_is_back') THEN
    s_bUnwind := TRUE;
    IF s_nCycle = 100 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Started by itself');
        AssertTrue(Condition := PLC_PRG.q_bLineFault, Message := 'Only a new Start clears the fault');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('New_Start_clears_the_fault') THEN
    s_bStart := s_nCycle < 5;
    IF s_nCycle = 20 THEN
        AssertTrue(Condition := PLC_PRG.q_bEnable, Message := 'The line must start');
        AssertFalse(Condition := PLC_PRG.q_bLineFault, Message := 'The fault must be cleared');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_wins_over_Start') THEN
    s_bStart := TRUE;
    s_bStop := TRUE;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Both buttons pressed: the line must stand');
        s_bStart := FALSE;
        s_bStop := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Held_Start_does_not_restart_after_a_fault') THEN
    // Start is held down, or its contact is stuck. Only a new press may start again
    s_bStart := TRUE;
    s_bRewind := s_nCycle < 50 OR s_nCycle > 100;
    IF s_nCycle = 90 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'The line must stop');
        AssertTrue(Condition := PLC_PRG.q_bLineFault, Message := 'The fault must be shown');
    END_IF
    IF s_nCycle = 150 THEN
        AssertFalse(Condition := PLC_PRG.q_bEnable, Message := 'Started by itself when the device came back');
        AssertTrue(Condition := PLC_PRG.q_bLineFault, Message := 'The fault was cleared without a new Start');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbWinder_Test : FB_Winder_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
