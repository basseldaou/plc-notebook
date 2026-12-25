// The latch of the notebook about testing, and the block there that tests it.
FUNCTION_BLOCK FB_Latch_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle  : DINT;    // cycles since the start of the test
    s_fbLatch : FB_Latch;
    s_bPush   : BOOL;
END_VAR

s_fbLatch(i_bPush := s_bPush);
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('Off_at_the_start') THEN
    AssertFalse(Condition := s_fbLatch.q_bOut, Message := 'Nobody has pressed the button');
    s_bPush := TRUE;
    s_nCycle := 0;
    TEST_FINISHED();
END_IF

IF TEST_ORDERED('Press_switches_on_only_once') THEN
    AssertTrue(Condition := s_fbLatch.q_bOut, Message := 'A held button must not switch again');
    IF s_nCycle = 20 THEN
        s_bPush := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Release_changes_nothing') THEN
    AssertTrue(Condition := s_fbLatch.q_bOut, Message := 'The light must stay on');
    IF s_nCycle = 20 THEN
        s_bPush := TRUE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Next_press_switches_off') THEN
    AssertFalse(Condition := s_fbLatch.q_bOut, Message := 'The second press must switch off');
    IF s_nCycle = 20 THEN
        s_bPush := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('It_stays_off') THEN
    AssertFalse(Condition := s_fbLatch.q_bOut, Message := 'The light must not come back');
    IF s_nCycle = 20 THEN
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

FUNCTION_BLOCK FB_LatchTest_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle      : DINT;    // cycles since the start of the test
    s_fbLatchTest : FB_LatchTest;
    s_bAgain      : BOOL;
END_VAR

s_fbLatchTest(i_bAgain := s_bAgain);
s_nCycle := s_nCycle + 1;

IF TEST_ORDERED('All_five_tests_pass') THEN
    IF s_nCycle = 100 THEN
        AssertFalse(Condition := s_fbLatchTest.q_nPassed = 5, Message := 'The tests need 2.5 s');
    END_IF
    IF s_nCycle = 300 THEN
        AssertEquals_INT(Expected := 5, Actual := s_fbLatchTest.q_nPassed, Message := 'Passed');
        AssertEquals_INT(Expected := 0, Actual := s_fbLatchTest.q_nFailed, Message := 'Failed');
        s_bAgain := TRUE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Test_again_starts_once') THEN
    IF s_nCycle = 5 THEN
        AssertEquals_INT(Expected := 0, Actual := s_fbLatchTest.q_nPassed, Message := 'The old results must be gone');
    END_IF
    IF s_nCycle = 400 THEN
        AssertEquals_INT(Expected := 5, Actual := s_fbLatchTest.q_nPassed, Message := 'Held button: only one more run');
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbLatch_Test     : FB_Latch_Test;
    s_fbLatchTest_Test : FB_LatchTest_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
