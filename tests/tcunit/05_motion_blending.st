// Blending: how fast the axis passes 100 mm depends on the mode. The override slows it down without losing the move.
FUNCTION_BLOCK FB_Blending_Test EXTENDS TcUnit.FB_TestSuite
VAR
    s_nCycle          : DINT;               // cycles since the start of the test
    s_bStart, s_bBack : BOOL;
    s_eMode           : MC_BUFFER_MODE := mcBuffered;
    s_fOverride       : LREAL := 1.0;
    s_fSlowest        : LREAL := 1000.0;    // mm/s near 100 mm
    s_fFastest        : LREAL;
    s_fHeld           : LREAL;
END_VAR

WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bStart), Value := s_bStart);
WRITE_PROTECTED_BOOL(Ptr := ADR(PLC_PRG.i_bGoBack), Value := s_bBack);
WRITE_PROTECTED_INT(Ptr := ADR(PLC_PRG.i_eMode), Value := s_eMode);
WRITE_PROTECTED_LREAL(Ptr := ADR(PLC_PRG.i_fOverride), Value := s_fOverride);
PLC_PRG();
s_nCycle := s_nCycle + 1;
IF PLC_PRG.s_fbAxisX.ActualPosition > 98.0 AND PLC_PRG.s_fbAxisX.ActualPosition < 102.0 THEN
    s_fSlowest := MIN(s_fSlowest, PLC_PRG.s_fbAxisX.ActualVelocity);
END_IF
s_fFastest := MAX(s_fFastest, PLC_PRG.s_fbAxisX.ActualVelocity);

IF TEST_ORDERED('Buffered_stops_at_100_mm') THEN
    s_eMode := mcBuffered;
    s_bBack := s_nCycle < 200;
    s_bStart := s_nCycle > 210;
    IF s_nCycle = 200 THEN
        s_fSlowest := 1000.0;
    END_IF
    IF PLC_PRG.s_fbAxisX.ActualPosition > 159.99 AND s_nCycle > 210 OR s_nCycle = 1200 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The second target was missed');
        AssertTrue(Condition := s_fSlowest >= 0.0 AND s_fSlowest <= 1.0, Message := 'The axis must stop at 100 mm');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Blending_next_passes_with_40') THEN
    s_eMode := mcBlendingNext;
    s_bBack := s_nCycle < 200;
    s_bStart := s_nCycle > 210;
    IF s_nCycle = 200 THEN
        s_fSlowest := 1000.0;
    END_IF
    IF PLC_PRG.s_fbAxisX.ActualPosition > 159.99 AND s_nCycle > 210 OR s_nCycle = 1200 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The second target was missed');
        AssertTrue(Condition := s_fSlowest >= 39.0 AND s_fSlowest <= 41.0, Message := '40 mm/s, the velocity of the second move');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Blending_low_passes_with_40') THEN
    s_eMode := mcBlendingLow;
    s_bBack := s_nCycle < 200;
    s_bStart := s_nCycle > 210;
    IF s_nCycle = 200 THEN
        s_fSlowest := 1000.0;
    END_IF
    IF PLC_PRG.s_fbAxisX.ActualPosition > 159.99 AND s_nCycle > 210 OR s_nCycle = 1200 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The second target was missed');
        AssertTrue(Condition := s_fSlowest >= 39.0 AND s_fSlowest <= 41.0, Message := '40 mm/s, the lower velocity');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Blending_previous_passes_with_100') THEN
    s_eMode := mcBlendingPrevious;
    s_bBack := s_nCycle < 200;
    s_bStart := s_nCycle > 210;
    IF s_nCycle = 200 THEN
        s_fSlowest := 1000.0;
    END_IF
    IF PLC_PRG.s_fbAxisX.ActualPosition > 159.99 AND s_nCycle > 210 OR s_nCycle = 1200 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The second target was missed');
        AssertTrue(Condition := s_fSlowest >= 85.0 AND s_fSlowest <= 100.0, Message := '100 mm/s, the velocity of the first move');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Blending_high_passes_with_100') THEN
    s_eMode := mcBlendingHigh;
    s_bBack := s_nCycle < 200;
    s_bStart := s_nCycle > 210;
    IF s_nCycle = 200 THEN
        s_fSlowest := 1000.0;
    END_IF
    IF PLC_PRG.s_fbAxisX.ActualPosition > 159.99 AND s_nCycle > 210 OR s_nCycle = 1200 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The second target was missed');
        AssertTrue(Condition := s_fSlowest >= 85.0 AND s_fSlowest <= 100.0, Message := '100 mm/s, the higher velocity');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Override_halves_the_velocity') THEN
    s_fOverride := 0.5;
    s_bBack := s_nCycle < 300;
    s_bStart := s_nCycle > 310;
    IF s_nCycle = 310 THEN
        s_fFastest := 0.0;
    END_IF
    IF PLC_PRG.s_fbAxisX.ActualPosition > 159.99 AND s_nCycle > 310 OR s_nCycle = 1500 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The move was lost');
        AssertEquals_LREAL(Expected := 50.0, Actual := s_fFastest, Delta := 0.5, Message := 'Half of 100 mm/s');
        s_bStart := FALSE;
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF

IF TEST_ORDERED('Override_0_holds_the_axis') THEN
    s_fOverride := SEL(s_nCycle > 250 AND s_nCycle < 500, 1.0, 0.0);
    s_bBack := s_nCycle < 200;
    s_bStart := s_nCycle > 210;
    IF s_nCycle = 350 THEN
        s_fHeld := PLC_PRG.s_fbAxisX.ActualPosition;
    END_IF
    IF s_nCycle = 490 THEN
        AssertEquals_LREAL(Expected := s_fHeld, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.001, Message := 'The axis must stand');
        AssertTrue(Condition := s_fHeld < 150.0, Message := 'The axis must be held on its way');
    END_IF
    IF s_nCycle = 1200 THEN
        AssertEquals_LREAL(Expected := 160.0, Actual := PLC_PRG.s_fbAxisX.ActualPosition, Delta := 0.05, Message := 'The move must go on afterwards');
        s_nCycle := 0;
        TEST_FINISHED();
    END_IF
END_IF
END_FUNCTION_BLOCK

PROGRAM PRG_TEST
VAR
    s_fbBlending_Test : FB_Blending_Test;
END_VAR
TcUnit.RUN();
END_PROGRAM
