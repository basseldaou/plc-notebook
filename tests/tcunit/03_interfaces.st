// Interfaces: two drives with the same interface. The simple one jumps to its speed, the other one uses a ramp.
FUNCTION_BLOCK FB_Drives_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle   : DINT;    // cycles since the start of the test
    s_fbSimple : FB_SimpleDrive;
    s_fbRamp   : FB_RampDrive;
END_VAR
VAR_TEMP
    // Intermediate results
    t_bOk : BOOL;
END_VAR

s_fbRamp();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Simple_drive_is_at_speed_at_once') THEN
    t_bOk := s_fbSimple.Start(i_fTarget := 40.0);
    AssertTrue(Condition := t_bOk, Message := '40 Hz must be accepted');
    AssertEquals_LREAL(Expected := 40.0, Actual := s_fbSimple.fSpeed, Delta := 0.001, Message := 'No ramp in this drive');
    s_nCycle := 0;
    TEST_FINISHED();
END_IF

IF TEST_ORDERED('Simple_drive_refuses_more_than_50') THEN
    t_bOk := s_fbSimple.Start(i_fTarget := 50.1);
    AssertFalse(Condition := t_bOk, Message := '50.1 Hz must be refused');
    AssertEquals_LREAL(Expected := 40.0, Actual := s_fbSimple.fSpeed, Delta := 0.001, Message := 'A refused command must change nothing');
    t_bOk := s_fbSimple.Start(i_fTarget := 50.0);
    AssertTrue(Condition := t_bOk, Message := '50 Hz is allowed');
    s_nCycle := 0;
    TEST_FINISHED();
END_IF

IF TEST_ORDERED('Ramp_drive_needs_80_cycles_to_40') THEN
    IF s_nCycle = 1 THEN
        t_bOk := s_fbRamp.Start(i_fTarget := 40.0);
        AssertTrue(Condition := t_bOk, Message := '40 Hz must be accepted');
    ELSIF s_nCycle = 80 THEN
        AssertEquals_LREAL(Expected := 39.5, Actual := s_fbRamp.fSpeed, Delta := 0.001, Message := '0.5 Hz in each cycle');
    ELSIF s_nCycle = 90 THEN
        AssertEquals_LREAL(Expected := 40.0, Actual := s_fbRamp.fSpeed, Delta := 0.001, Message := 'The ramp must end at the target');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Ramp_drive_refuses_more_than_100') THEN
    t_bOk := s_fbRamp.Start(i_fTarget := 100.5);
    AssertFalse(Condition := t_bOk, Message := '100.5 Hz must be refused');
    s_nCycle := 0;
    TEST_FINISHED();
END_IF

IF TEST_ORDERED('Negative_speed_is_not_accepted') THEN
    // Start says whether the drive accepts the command. Neither drive can turn backwards
    t_bOk := s_fbSimple.Start(i_fTarget := -10.0);
    AssertFalse(Condition := t_bOk, Message := 'Simple drive: says yes to -10 Hz, but stands still');
    t_bOk := s_fbRamp.Start(i_fTarget := -10.0);
    AssertFalse(Condition := t_bOk, Message := 'Ramp drive: says yes to -10 Hz, but stands still');
    s_nCycle := 0;
    TEST_FINISHED();
END_IF
END_FUNCTION_BLOCK

FUNCTION_BLOCK FB_DriveProgram_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_bStart  : BOOL;
    s_bRamp   : BOOL;
    s_fTarget : REAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStartBtn), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bUseRamp), Value := s_bRamp);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.i_fTarget), Value := s_fTarget);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Program_uses_the_chosen_drive') THEN
    s_bStart := s_nCycle < 5;
    s_bRamp := TRUE;
    s_fTarget := 80.0;
    IF s_nCycle = 50 THEN
        AssertTrue(Condition := PLC_PRG.s_fActual > 5.0 AND PLC_PRG.s_fActual < 40.0, Message := 'The ramp drive must still be speeding up');
    END_IF
    IF s_nCycle = 200 THEN
        AssertEquals_LREAL(Expected := 80.0, Actual := PLC_PRG.s_fActual, Delta := 0.001, Message := 'Target of the ramp drive');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Lamp_Accepted_goes_out_when_refused') THEN
    s_bStart := s_nCycle < 5;
    s_bRamp := FALSE;
    s_fTarget := 80.0;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.q_bAccepted, Message := 'The simple drive refuses 80 Hz');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbDrives_Test       : FB_Drives_Test;
    s_fbDriveProgram_Test : FB_DriveProgram_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
