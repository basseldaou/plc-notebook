// Gear and cam: the roller follows with 1 mm per 2 degrees, the bar follows the table of the cam.
FUNCTION_BLOCK FB_GearAndCam_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle      : DINT;    // cycles since the start of the test
    s_bTurn, s_bGear, s_bCam : BOOL;
    s_fRollerAt   : LREAL;
    s_fWorstRatio : LREAL;
    s_fWorstBar   : LREAL;
    s_fBarAt      : LREAL;
    s_nTurnsAt    : INT;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bTurnOn), Value := s_bTurn);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bGearOn), Value := s_bGear);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bCamOn), Value := s_bCam);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Shaft_turns_with_180_degrees_per_s') THEN
    s_bTurn := TRUE;
    IF s_nCycle = 200 THEN
        AssertEquals_LREAL(Expected := 180.0, Actual := PLC_PRG.s_fbShaft.ActualVelocity, Delta := 0.5, Message := 'Speed of the shaft');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbRoller.ActualVelocity, Delta := 0.001, Message := 'The roller is not coupled yet');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Roller_moves_1_mm_per_2_degrees') THEN
    s_bGear := TRUE;
    IF s_nCycle = 200 THEN
        AssertTrue(Condition := PLC_PRG.s_fbGearIn.InGear, Message := 'Not in gear after 2 s');
        s_fRollerAt := PLC_PRG.s_fbRoller.ActualPosition;
    END_IF
    IF s_nCycle = 400 THEN
        AssertEquals_LREAL(Expected := 180.0, Actual := PLC_PRG.s_fbRoller.ActualPosition - s_fRollerAt, Delta := 0.5, Message := 'One turn in 2 s is 180 mm');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Roller_stops_when_uncoupled') THEN
    s_bGear := FALSE;
    IF s_nCycle = 200 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbRoller.ActualVelocity, Delta := 0.001, Message := 'The roller must stand');
        AssertEquals_LREAL(Expected := 180.0, Actual := PLC_PRG.s_fbShaft.ActualVelocity, Delta := 0.5, Message := 'The shaft must go on');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Bar_stays_at_40_mm_between_120_and_240_degrees') THEN
    s_bCam := TRUE;
    IF s_nCycle = 600 THEN
        AssertTrue(Condition := PLC_PRG.s_fbCamIn.InSync, Message := 'Not on the cam after 6 s');
        s_fWorstBar := 0.0;
        s_nTurnsAt := PLC_PRG.s_nTurns;
    END_IF
    IF PLC_PRG.s_fbShaft.CommandedPosition > 121.0 AND PLC_PRG.s_fbShaft.CommandedPosition < 239.0 THEN
        s_fWorstBar := MAX(s_fWorstBar, ABS(PLC_PRG.s_fbBar.CommandedPosition - 40.0));
    END_IF
    IF s_nCycle = 1601 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := s_fWorstBar, Delta := 0.05, Message := 'The bar left its place');
        AssertTrue(Condition := PLC_PRG.s_nTurns - s_nTurnsAt = 5, Message := '10 s are 5 turns');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Bar_stands_when_the_shaft_stands') THEN
    s_bTurn := FALSE;
    IF s_nCycle = 200 THEN
        s_fBarAt := PLC_PRG.s_fbBar.ActualPosition;
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbShaft.ActualVelocity, Delta := 0.001, Message := 'The shaft must stand');
    END_IF
    IF s_nCycle = 400 THEN
        AssertEquals_LREAL(Expected := s_fBarAt, Actual := PLC_PRG.s_fbBar.ActualPosition, Delta := 0.001, Message := 'The bar must follow the angle, not the time');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbGearAndCam_Test : FB_GearAndCam_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
