// Conveyor: the motor latches on Start, the eye counts only after 3 s, three bottles fill the box and stop the motor.
FUNCTION_BLOCK FB_Conveyor_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_bStart  : BOOL;
    s_bStop   : BOOL;
    s_bSensor : BOOL;
    s_bFeed   : BOOL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStartBtn), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStopBtn), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bSensor), Value := s_bSensor);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bFeed), Value := s_bFeed);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Stands_still_without_Start') THEN
    IF s_nCycle = 20 THEN
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'The motor runs without Start');
        AssertTrue(Condition := PLC_PRG.s_bCanStart, Message := 'Start must be possible');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Start_latches_the_motor') THEN
    s_bStart := s_nCycle < 3;
    IF s_nCycle = 10 THEN
        AssertTrue(Condition := PLC_PRG.q_bMotor, Message := 'The motor must run on after Start is released');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Eye_does_not_count_during_the_run_up') THEN
    s_bSensor := s_nCycle > 10 AND s_nCycle < 15;
    IF s_nCycle = 200 THEN
        AssertFalse(Condition := PLC_PRG.s_fbDelay.Q, Message := 'The run-up takes 3 s');
        AssertEquals_INT(Expected := 0, Actual := PLC_PRG.s_fbCounter.CV, Message := 'Counted during the run-up');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Third_bottle_fills_the_box') THEN
    s_bSensor := (s_nCycle > 200 AND s_nCycle < 220) OR (s_nCycle > 230 AND s_nCycle < 250) OR (s_nCycle > 260 AND s_nCycle < 280);
    IF s_nCycle = 255 THEN
        AssertEquals_INT(Expected := 2, Actual := PLC_PRG.s_fbCounter.CV, Message := 'One count for each bottle');
        AssertTrue(Condition := PLC_PRG.q_bMotor, Message := 'Two bottles do not stop the motor');
    END_IF
    IF s_nCycle = 290 THEN
        AssertTrue(Condition := PLC_PRG.q_bFull, Message := 'Three bottles fill the box');
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'A full box stops the motor');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Full_box_refuses_Start') THEN
    s_bStart := s_nCycle < 5;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'Started with a full box');
        AssertFalse(Condition := PLC_PRG.s_bCanStart, Message := 'The Start button must be grey');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_brings_a_new_box') THEN
    s_bStop := s_nCycle < 5;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.q_bFull, Message := 'The box must be empty');
        AssertEquals_INT(Expected := 0, Actual := PLC_PRG.s_fbCounter.CV, Message := 'The counter must be 0');
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'Stop must not start the motor');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_wins_over_Start') THEN
    s_bStart := TRUE;
    s_bStop := TRUE;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'Both buttons pressed: the motor must stand');
        s_bStart := FALSE;
        s_bStop := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Bottles_that_arrive_fill_the_box') THEN
    s_bFeed := TRUE;
    s_bStart := s_nCycle < 5;
    IF PLC_PRG.q_bFull OR s_nCycle = 1200 THEN
        AssertTrue(Condition := PLC_PRG.q_bFull, Message := 'Not full after 12 s');
        AssertTrue(Condition := s_nCycle > 600, Message := 'Too fast: 3 s run-up and three bottles');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbConveyor_Test : FB_Conveyor_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
