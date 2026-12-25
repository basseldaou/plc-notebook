// Motor starter: Start and Stop buttons, Stop has priority.
// Running becomes TRUE when the motor has had time to run up.
FUNCTION_BLOCK FB_MotorStarter
VAR_INPUT
    i_bStart     : BOOL;    // Start button
    i_bStop      : BOOL;    // Stop button, has priority
    i_tRunUpTime : TIME;    // Time the motor needs to run up
END_VAR
VAR_OUTPUT
    q_bContactor : BOOL;    // Switches the motor
    q_bRunning   : BOOL;    // Motor is up to speed
END_VAR
VAR
    s_fbLatch : RS;
    s_fbRunUp : TON;
END_VAR
VAR_TEMP
    // Local copies of the inputs and outputs
    t_bStart     : BOOL;
    t_bStop      : BOOL;
    t_tRunUpTime : TIME;
    t_bContactor : BOOL;
END_VAR

// Read the inputs
t_bStart := i_bStart;
t_bStop := i_bStop;
t_tRunUpTime := i_tRunUpTime;

s_fbLatch(SET := t_bStart, RESET1 := t_bStop);
t_bContactor := s_fbLatch.Q1;
s_fbRunUp(IN := t_bContactor, PT := t_tRunUpTime);

// Write the outputs
q_bContactor := t_bContactor;
q_bRunning := s_fbRunUp.Q;
END_FUNCTION_BLOCK
