// Motor starter: Start and Stop buttons, Stop has priority.
// Running becomes TRUE when the motor has had time to run up.
FUNCTION_BLOCK FB_MotorStarter
VAR_INPUT
    Start     : BOOL;       // Start button
    Stop      : BOOL;       // Stop button, has priority
    RunUpTime : TIME;       // Time the motor needs to run up
END_VAR
VAR_OUTPUT
    Contactor : BOOL;       // Switches the motor
    Running   : BOOL;       // Motor is up to speed
END_VAR
VAR
    latch     : RS;
    runUp     : TON;
END_VAR

latch(SET := Start, RESET1 := Stop);
Contactor := latch.Q1;
runUp(IN := Contactor, PT := RunUpTime);
Running := runUp.Q;
END_FUNCTION_BLOCK
