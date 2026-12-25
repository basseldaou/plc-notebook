// One axis: power, reference, moves, jogging, teaching, stop, fault and the end of the travel.
FUNCTION_BLOCK FB_SingleAxis_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle        : DINT;    // cycles since the start of the test
    s_bPower, s_bHome, s_bAbs, s_bRel, s_bVel, s_bStop, s_bReset, s_bLeft, s_bRight, s_bTeachHome, s_bFault : BOOL;
    s_bTeachPoint, s_bGoToPoint : BOOL;
    s_fTarget       : LREAL := 150.0;
    s_fDistance     : LREAL := 50.0;
    s_fBefore       : LREAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bPowerOn), Value := s_bPower);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDoHome), Value := s_bHome);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDoAbs), Value := s_bAbs);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDoRel), Value := s_bRel);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDoVel), Value := s_bVel);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDoStop), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDoReset), Value := s_bReset);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bJogLeft), Value := s_bLeft);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bJogRight), Value := s_bRight);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bTeachHome), Value := s_bTeachHome);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_aTeachPoint[1]), Value := s_bTeachPoint);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_aGoPoint[1]), Value := s_bGoToPoint);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.s_fbAxisX.SimFault), Value := s_bFault);
WRITE_PROTECTED_LREAL(Ptr := ADR(PLC_PRG.i_fDistance), Value := s_fDistance);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Move_without_power_is_refused') THEN
    s_bAbs := TRUE;
    IF s_nCycle = 20 THEN
        AssertTrue(Condition := PLC_PRG.s_fbMoveAbs.Error, Message := 'The move must be refused');
        AssertTrue(Condition := PLC_PRG.s_fbMoveAbs.ErrorID = 1, Message := 'ErrorID must be 1');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.001, Message := 'The axis moved');
        s_bAbs := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Teaching_needs_the_reference') THEN
    s_bPower := TRUE;
    s_bTeachHome := s_nCycle > 10 AND s_nCycle < 15;
    IF s_nCycle = 30 THEN
        AssertEquals_STRING(Expected := 'Not saved. Press Find reference first', Actual := PLC_PRG.s_sMessage, Message := 'The operator must know why');
        AssertEquals_LREAL(Expected := 100.0, Actual := PLC_PRG.s_fHomePos, Delta := 0.001, Message := 'Home was overwritten');
        AssertFalse(Condition := PLC_PRG.s_fbAxisX.Homed, Message := 'Nobody has looked for the reference yet');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Reference_switch_is_at_50_mm') THEN
    s_bHome := TRUE;
    IF PLC_PRG.s_fbHome.Done OR s_nCycle = 1000 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.Homed, Message := 'No reference after 10 s');
        AssertEquals_LREAL(Expected := 50.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.1, Message := 'Place of the reference switch');
        s_bHome := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Move_of_100_mm_takes_1_65_s') THEN
    s_bAbs := TRUE;
    IF PLC_PRG.s_fbMoveAbs.Done OR s_nCycle = 400 THEN
        AssertEquals_LREAL(Expected := 150.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'Target missed');
        AssertEquals_LREAL(Expected := 1.65, Actual := s_nCycle * 0.01, Delta := 0.05, Message := 'Time for 100 mm');
        s_bAbs := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Taught_point_is_found_again') THEN
    IF s_nCycle = 1 THEN
        s_fBefore := PLC_PRG.s_fbAxisX.ActualPosition;
    END_IF
    s_bTeachPoint := s_nCycle > 5 AND s_nCycle < 10;
    s_bLeft := s_nCycle > 20 AND s_nCycle < 120;
    s_bGoToPoint := s_nCycle > 200 AND s_nCycle < 205;
    IF s_nCycle = 190 THEN
        AssertTrue(Condition := ABS(PLC_PRG.s_fbAxisX.ActualPosition - s_fBefore) > 20.0, Message := 'The axis must have left the point');
    END_IF
    IF s_nCycle = 500 THEN
        AssertEquals_LREAL(Expected := s_fBefore, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.1, Message := 'Not back at the taught point');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Jogging_ends_at_the_limit_without_error') THEN
    s_bRight := s_nCycle < 1200;
    IF s_nCycle = 1190 THEN
        AssertEquals_LREAL(Expected := 500.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'Jogging must reach the end');
        AssertFalse(Condition := PLC_PRG.s_bInError, Message := 'The end of the travel is not an error for jogging');
    END_IF
    s_bLeft := s_nCycle > 1210 AND s_nCycle < 1300;
    IF s_nCycle = 1400 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.ActualPosition < 470.0, Message := 'The axis must get away from the end again');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Move_beyond_the_travel_is_refused') THEN
    s_fDistance := 300.0;
    s_bRel := s_nCycle > 2 AND s_nCycle < 10;
    IF s_nCycle = 30 THEN
        AssertEquals_STRING(Expected := 'Move refused: it would end outside the travel', Actual := PLC_PRG.s_sMessage, Message := 'The operator must know why');
        AssertFalse(Condition := PLC_PRG.s_bInError, Message := 'A refused move is no axis error');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_blocks_every_new_command') THEN
    s_bAbs := s_nCycle < 50 OR s_nCycle > 150;
    s_bStop := s_nCycle > 40 AND s_nCycle < 200;
    IF s_nCycle = 170 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.State = MC_AXIS_STATE.Stopping, Message := 'Stop must hold the axis');
        AssertTrue(Condition := PLC_PRG.s_fbMoveAbs.ErrorID = 3, Message := 'The new command must be refused with 3');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxisX.ActualVelocity, Delta := 0.001, Message := 'The axis must stand');
    END_IF
    IF s_nCycle = 230 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.State = MC_AXIS_STATE.Standstill, Message := 'Ready again after Stop is released');
        s_bAbs := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Fault_can_only_be_reset_when_it_is_gone') THEN
    s_bAbs := s_nCycle > 1 AND s_nCycle < 40;
    s_bFault := s_nCycle > 30 AND s_nCycle < 100;
    s_bReset := (s_nCycle > 70 AND s_nCycle < 75) OR (s_nCycle > 120 AND s_nCycle < 125);
    IF s_nCycle = 90 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.State = MC_AXIS_STATE.ErrorStop, Message := 'Reset worked although the fault is still there');
    END_IF
    IF s_nCycle = 110 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.State = MC_AXIS_STATE.ErrorStop, Message := 'The error must wait for the operator');
    END_IF
    IF s_nCycle = 140 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.State = MC_AXIS_STATE.Standstill, Message := 'Reset must clear the error');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Endless_move_stops_before_the_limit') THEN
    s_bVel := TRUE;
    IF PLC_PRG.s_bInError OR s_nCycle = 1000 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.AxisErrorID = 31, Message := 'AxisErrorID must be 31');
        AssertTrue(Condition := PLC_PRG.s_fbAxisX.ActualPosition <= 500.0, Message := 'The limit was passed');
        s_bVel := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbSingleAxis_Test : FB_SingleAxis_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
