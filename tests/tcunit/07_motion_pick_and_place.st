// Pick and place: to the side only while the gripper is up, six parts fill a box.
FUNCTION_BLOCK FB_PickAndPlace_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle      : DINT;    // cycles since the start of the test
    s_bEnable     : BOOL;
    s_bParts      : BOOL := TRUE;
    s_bCrash      : BOOL;    // moved to the side while down
    s_bAir        : BOOL;    // gripper closed away from the belt
    s_bGripBefore : BOOL;
    s_nBefore     : INT;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bEnable), Value := s_bEnable);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bPartsOn), Value := s_bParts);
PLC_PRG();
s_nCycle := s_nCycle + 1;
IF ABS(PLC_PRG.s_fbAxisX.ActualVelocity) > 0.01 AND PLC_PRG.s_fbAxisZ.ActualPosition > 0.01 THEN
    s_bCrash := TRUE;
END_IF
IF PLC_PRG.q_bGripper AND NOT s_bGripBefore AND (ABS(PLC_PRG.s_fbAxisX.ActualPosition - 130.0) > 0.1 OR ABS(PLC_PRG.s_fbAxisZ.ActualPosition - 120.0) > 0.1) THEN
    s_bAir := TRUE;
END_IF
s_bGripBefore := PLC_PRG.q_bGripper;

IF TEST_ORDERED('Waits_until_Automatic_is_on') THEN
    IF s_nCycle = 300 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Waiting, Message := 'Started without Automatic');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.001, Message := 'The axis moved');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Six_parts_fill_a_box') THEN
    s_bEnable := TRUE;
    IF PLC_PRG.s_nBoxes = 1 OR s_nCycle = 9000 THEN
        AssertEquals_INT(Expected := 1, Actual := PLC_PRG.s_nBoxes, Message := 'No full box after 90 s');
        AssertEquals_INT(Expected := 6, Actual := PLC_PRG.s_nParts, Message := 'A box takes six parts');
        AssertEquals_INT(Expected := 0, Actual := PLC_PRG.s_nInBox, Message := 'The new box must be empty');
        AssertFalse(Condition := s_bCrash, Message := 'Moved to the side while the gripper was down');
        AssertFalse(Condition := s_bAir, Message := 'Closed the gripper away from the belt');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Automatic_off_finishes_the_part') THEN
    IF s_nCycle = 1 THEN
        s_nBefore := PLC_PRG.s_nParts;
    END_IF
    IF PLC_PRG.s_bHolding THEN
        s_bEnable := FALSE;
    END_IF
    IF s_nCycle = 1500 THEN
        AssertFalse(Condition := s_bEnable, Message := 'No part came');
        AssertEquals_INT(Expected := s_nBefore + 1, Actual := PLC_PRG.s_nParts, Message := 'Exactly this part must be finished');
        AssertFalse(Condition := PLC_PRG.q_bGripper, Message := 'The gripper must be open');
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.Waiting, Message := 'The machine must wait');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Without_parts_the_gripper_waits_above') THEN
    s_bEnable := TRUE;
    s_bParts := FALSE;
    IF s_nCycle = 2000 THEN
        AssertTrue(Condition := PLC_PRG.s_eStep = E_Step.WaitForPart, Message := 'The machine must wait for a part');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fbAxisZ.ActualPosition, Delta := 0.001, Message := 'The gripper must be up');
        AssertEquals_LREAL(Expected := 130.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.001, Message := 'The gripper must be above the belt');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbPickAndPlace_Test : FB_PickAndPlace_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
