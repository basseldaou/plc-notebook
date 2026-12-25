// Gantry: two axes that must travel together. If one drive fails, the other one has to stop.
FUNCTION_BLOCK FB_Gantry_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle : DINT;     // cycles since the start of the test
    s_bPower, s_bHome, s_bCouple, s_bStart, s_bStop, s_bReset, s_bRight, s_bFault : BOOL;
    s_fWorst : LREAL;    // mm, largest difference while coupled
    s_fAt    : LREAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bPowerOn), Value := s_bPower);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bHomeBtn), Value := s_bHome);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bCoupleBtn), Value := s_bCouple);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStartBtn), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStopBtn), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bResetBtn), Value := s_bReset);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bJogRight), Value := s_bRight);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDriveFault), Value := s_bFault);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Couple_is_refused_before_Home') THEN
    s_bPower := TRUE;
    s_bCouple := s_nCycle > 20 AND s_nCycle < 30;
    IF s_nCycle = 100 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Uncoupled, Message := 'Coupled without a reference');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Home_finds_both_references') THEN
    s_bHome := s_nCycle < 5;
    IF s_nCycle = 1000 THEN
        AssertTrue(Condition := PLC_PRG.s_bHomed, Message := 'Not both axes have their reference');
        AssertEquals_LREAL(Expected := 50.0, Actual := PLC_PRG.s_fbAxis1.ActualPosition, Delta := 0.1, Message := 'Reference of the master');
        AssertEquals_LREAL(Expected := 90.0, Actual := PLC_PRG.s_fbAxis2.ActualPosition, Delta := 0.1, Message := 'Reference of the slave');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Jogging_moves_only_the_slave') THEN
    s_bRight := s_nCycle < 50;
    IF s_nCycle = 100 THEN
        AssertTrue(Condition := PLC_PRG.s_fbAxis2.ActualPosition > 100.0, Message := 'The slave must have moved');
        AssertEquals_LREAL(Expected := 50.0, Actual := PLC_PRG.s_fbAxis1.ActualPosition, Delta := 0.1, Message := 'The master must stay');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxis2.ActualVelocity, Delta := 0.001, Message := 'Released: the slave must stand');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Couple_brings_the_slave_to_the_master') THEN
    s_bCouple := s_nCycle < 5;
    IF s_nCycle = 500 THEN
        AssertTrue(Condition := PLC_PRG.s_bCoupled, Message := 'Not coupled after 5 s');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fDifference, Delta := 0.01, Message := 'The beam is not level');
        s_fWorst := 0.0;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Beam_stays_level_while_travelling') THEN
    s_bStart := s_nCycle < 5;
    s_fWorst := MAX(s_fWorst, ABS(PLC_PRG.s_fDifference));
    IF PLC_PRG.s_nTrips = 1 OR s_nCycle = 2000 THEN
        AssertEquals_INT(Expected := 1, Actual := PLC_PRG.s_nTrips, Message := 'No trip in 20 s');
        AssertTrue(Condition := s_fWorst < 2.5, Message := 'At 200 mm/s and 10 ms the difference is 2 mm');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_halts_both_axes') THEN
    IF s_nCycle = 140 THEN
        AssertTrue(Condition := PLC_PRG.t_bMoving, Message := 'The gantry must be on its way');
    END_IF
    s_bStop := s_nCycle > 150 AND s_nCycle < 155;
    IF s_nCycle = 250 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Ready, Message := 'Ready for a new Start');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxis1.ActualVelocity, Delta := 0.001, Message := 'The master must stand');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fDifference, Delta := 0.01, Message := 'The beam must be level');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_works_on_the_way_back_too') THEN
    s_bStart := s_nCycle < 5;
    IF PLC_PRG.s_eStep = E_Step.MoveLeft AND PLC_PRG.s_fbAxis1.ActualPosition < 300.0 THEN
        s_bStop := TRUE;
    END_IF
    IF PLC_PRG.s_eStep = E_Step.Ready AND s_nCycle > 100 OR s_nCycle = 2000 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Ready, Message := 'Stop did not work');
        AssertTrue(Condition := PLC_PRG.s_fbAxis1.ActualPosition > 200.0, Message := 'The gantry must stop on its way');
        s_bStop := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Fault_of_the_slave_stops_the_master') THEN
    s_bStart := s_nCycle < 5;
    s_bFault := s_nCycle > 100;
    IF s_nCycle = 130 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Fault, Message := 'The fault was not seen');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxis1.ActualVelocity, Delta := 0.001, Message := 'The master must stand 0.3 s after the fault');
        AssertTrue(Condition := PLC_PRG.s_fbAxis1.State = MC_AXIS_STATE.Stopping, Message := 'MC_Stop must hold the master');
        AssertFalse(Condition := PLC_PRG.s_bCoupled, Message := 'The beam is no longer coupled');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Reset_does_not_help_while_the_fault_is_there') THEN
    s_bReset := s_nCycle > 5 AND s_nCycle < 15;
    IF s_nCycle = 50 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Fault, Message := 'Reset worked although the fault is still there');
        AssertTrue(Condition := PLC_PRG.s_fbAxis2.State = MC_AXIS_STATE.ErrorStop, Message := 'The slave must stay in ErrorStop');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('No_movement_after_Reset') THEN
    // Start is still held down, the worst case
    s_bFault := FALSE;
    s_bStart := TRUE;
    s_bReset := s_nCycle > 20 AND s_nCycle < 30;
    IF s_nCycle = 1 THEN
        s_fAt := PLC_PRG.s_fbAxis1.ActualPosition;
    END_IF
    IF s_nCycle = 400 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Uncoupled, Message := 'Reset must lead back to the beginning');
        AssertEquals_LREAL(Expected := s_fAt, Actual := PLC_PRG.s_fbAxis1.ActualPosition, Delta := 0.1, Message := 'The axis moved by itself');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbGantry_Test : FB_Gantry_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
