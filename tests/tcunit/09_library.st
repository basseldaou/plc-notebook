// Library: the block FB_MotorStarter, version 2, and the program that uses it.
FUNCTION_BLOCK FB_MotorStarter_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle          : DINT;    // cycles since the start of the test
    s_fbStarter       : FB_MotorStarter;
    s_bStart, s_bStop : BOOL;
END_VAR

s_fbStarter(i_bStart := s_bStart, i_bStop := s_bStop, i_tRunUpTime := T#2s);
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Start_latches') THEN
    s_bStart := s_nCycle < 3;
    IF s_nCycle = 10 THEN
        AssertTrue(Condition := s_fbStarter.q_bContactor, Message := 'The motor must run on');
        AssertFalse(Condition := s_fbStarter.q_bRunning, Message := 'The run-up is not over');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Running_comes_after_the_run_up') THEN
    IF s_nCycle = 180 THEN
        AssertFalse(Condition := s_fbStarter.q_bRunning, Message := 'Too early: the run-up takes 2 s');
    END_IF
    IF s_nCycle = 200 THEN
        AssertTrue(Condition := s_fbStarter.q_bRunning, Message := 'The motor has had 2 s');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_wins_over_Start') THEN
    s_bStart := TRUE;
    s_bStop := TRUE;
    IF s_nCycle = 5 THEN
        AssertFalse(Condition := s_fbStarter.q_bContactor, Message := 'Stop has priority');
        AssertFalse(Condition := s_fbStarter.q_bRunning, Message := 'A motor that is off is not running');
        s_bStart := FALSE;
        s_bStop := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Every_start_counts_once') THEN
    s_bStart := (s_nCycle > 2 AND s_nCycle < 10) OR (s_nCycle > 20 AND s_nCycle < 30);
    s_bStop := s_nCycle > 40 AND s_nCycle < 45;
    IF s_nCycle = 50 THEN
        AssertEquals_INT(Expected := 2, Actual := s_fbStarter.q_nStarts, Message := 'Start of a running motor must not count');
        AssertFalse(Condition := s_fbStarter.q_bContactor, Message := 'The motor must be off');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

FUNCTION_BLOCK FB_StarterProgram_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle          : DINT;    // cycles since the start of the test
    s_bStart, s_bStop : BOOL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStartBtn), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStopBtn), Value := s_bStop);
PLC_PRG();
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Buttons_switch_the_motor') THEN
    s_bStart := s_nCycle < 5;
    s_bStop := s_nCycle > 20;
    IF s_nCycle = 15 THEN
        AssertTrue(Condition := PLC_PRG.q_bMotor, Message := 'Start');
    END_IF
    IF s_nCycle = 25 THEN
        AssertFalse(Condition := PLC_PRG.q_bMotor, Message := 'Stop');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbMotorStarter_Test : FB_MotorStarter_Test;
    s_fbStarterProgram_Test : FB_StarterProgram_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
