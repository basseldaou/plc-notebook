// Shampoo plant: a batch follows its recipe, wrong recipes do not start, and the vessel (1000 kg) never overflows.
FUNCTION_BLOCK FB_ShampooPlant_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle      : DINT;    // cycles since the start of the test
    s_bStart, s_bStop, s_bDiscard : BOOL;
    s_fWater      : REAL := 500.0;
    s_fSurfactant : REAL := 100.0;
    s_fMixTemp    : REAL := 50.0;
    s_fMost       : REAL;    // kg, highest level
    s_fHottest    : REAL;
    s_fPerfumeAt  : REAL;    // temperature while perfume flows in
    s_fHeld       : REAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStart), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStop), Value := s_bStop);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bDiscard), Value := s_bDiscard);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.s_fWaterKg), Value := s_fWater);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.s_fSurfactantKg), Value := s_fSurfactant);
WRITE_PROTECTED_REAL(Ptr := ADR(PLC_PRG.s_fMixTemp), Value := s_fMixTemp);
PLC_PRG();
s_nCycle := s_nCycle + 1;
s_fMost := MAX(s_fMost, PLC_PRG.s_fLevel);
s_fHottest := MAX(s_fHottest, PLC_PRG.s_fTemperature);
IF PLC_PRG.q_bPerfumeValve THEN
    s_fPerfumeAt := MAX(s_fPerfumeAt, PLC_PRG.s_fTemperature);
END_IF

IF TEST_ORDERED('More_than_1000_kg_does_not_start') THEN
    s_fWater := 900.0;
    s_bStart := s_nCycle > 2;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.s_bRunning, Message := 'Started with 1025 kg');
        AssertEquals_STRING(Expected := 'More than 1000 kg', Actual := PLC_PRG.s_sMessage, Message := 'The operator must know why');
        s_fWater := 500.0;
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('90_degrees_do_not_start') THEN
    s_fMixTemp := 90.0;
    s_bStart := s_nCycle > 2;
    IF s_nCycle = 10 THEN
        AssertFalse(Condition := PLC_PRG.s_bRunning, Message := 'Started with 90 degrees');
        s_fMixTemp := 50.0;
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Batch_follows_the_recipe') THEN
    s_bStart := s_nCycle > 2 AND s_nCycle < 8;
    IF s_nCycle = 1 THEN
        s_fMost := 0.0;
        s_fHottest := 0.0;
    END_IF
    IF PLC_PRG.s_nBatches = 1 OR s_nCycle = 6000 THEN
        AssertEquals_DINT(Expected := 1, Actual := PLC_PRG.s_nBatches, Message := 'No batch in 60 s');
        AssertEquals_LREAL(Expected := 625.0, Actual := s_fMost, Delta := 0.1, Message := '500 + 100 + 20 + 5 kg');
        AssertEquals_LREAL(Expected := 50.0, Actual := s_fHottest, Delta := 0.2, Message := 'Mixing temperature');
        AssertTrue(Condition := s_fPerfumeAt <= 35.0, Message := 'Perfume evaporates above 35 degrees');
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fLevel, Delta := 0.001, Message := 'The vessel must be empty');
        AssertTrue(Condition := PLC_PRG.s_bCanLoad, Message := 'The next recipe may be loaded');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Stop_closes_everything_and_Start_goes_on') THEN
    s_bStart := (s_nCycle > 2 AND s_nCycle < 8) OR s_nCycle > 300;
    s_bStop := s_nCycle > 100 AND s_nCycle < 105;
    IF s_nCycle = 110 THEN
        s_fHeld := PLC_PRG.s_fLevel;
    END_IF
    IF s_nCycle = 290 THEN
        AssertFalse(Condition := PLC_PRG.q_bWaterValve OR PLC_PRG.q_bSurfactantValve OR PLC_PRG.q_bCareValve OR PLC_PRG.q_bPerfumeValve OR PLC_PRG.q_bDrainValve OR PLC_PRG.q_bHeater OR PLC_PRG.q_bCooler, Message := 'A valve, the heater or the cooler is still on');
        AssertEquals_LREAL(Expected := s_fHeld, Actual := PLC_PRG.s_fLevel, Delta := 0.001, Message := 'The level must not change');
        AssertFalse(Condition := PLC_PRG.s_bCanLoad, Message := 'No other recipe while the vessel is full');
    END_IF
    IF s_nCycle = 320 THEN
        AssertTrue(Condition := PLC_PRG.s_fLevel > s_fHeld, Message := 'Start must go on with the batch');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Discarded_batch_does_not_count') THEN
    s_bStop := s_nCycle < 5;
    s_bDiscard := s_nCycle > 10 AND s_nCycle < 15;
    IF s_nCycle = 600 THEN
        AssertEquals_LREAL(Expected := 0.0, Actual := PLC_PRG.s_fLevel, Delta := 0.001, Message := 'The vessel must be empty');
        AssertEquals_DINT(Expected := 1, Actual := PLC_PRG.s_nBatches, Message := 'A discarded batch must not count');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Changed_recipe_cannot_overflow_the_vessel') THEN
    // Somebody writes 5000 kg into the recipe while the batch is running
    s_bStart := s_nCycle > 2 AND s_nCycle < 8;
    IF s_nCycle = 1 THEN
        s_fMost := 0.0;
    END_IF
    IF s_nCycle = 100 THEN
        s_fSurfactant := 5000.0;
    END_IF
    IF s_nCycle = 3000 THEN
        AssertTrue(Condition := s_fMost > 100.0, Message := 'The batch did not start');
        AssertTrue(Condition := s_fMost <= 1000.0, Message := 'The vessel holds 1000 kg and overflows');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbShampooPlant_Test : FB_ShampooPlant_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
