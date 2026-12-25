// Motor starter: Start and Stop buttons, Stop has priority.
// Counts how often the motor was switched on.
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
    q_nStarts    : INT;     // Number of starts
END_VAR
VAR
    s_fbLatch    : RS;
    s_fbRunUp    : TON;
    s_fbSwitchOn : R_TRIG;

    // Values of the outputs, kept until the next cycle
    s_nStarts    : INT;
END_VAR
VAR_TEMP
    // Local copies of the inputs and outputs
    t_bStart     : BOOL;
    t_bStop      : BOOL;
    t_tRunUpTime : TIME;
    t_bContactor : BOOL;
    t_bRunning   : BOOL;
END_VAR

// Read the inputs
t_bStart := i_bStart;
t_bStop := i_bStop;
t_tRunUpTime := i_tRunUpTime;

s_fbLatch(SET := t_bStart, RESET1 := t_bStop);
t_bContactor := s_fbLatch.Q1;
s_fbRunUp(IN := t_bContactor, PT := t_tRunUpTime);
t_bRunning := s_fbRunUp.Q;
s_fbSwitchOn(CLK := t_bContactor);
IF s_fbSwitchOn.Q THEN
    s_nStarts := s_nStarts + 1;
END_IF;

// Write the outputs
q_bContactor := t_bContactor;
q_bRunning := t_bRunning;
q_nStarts := s_nStarts;
END_FUNCTION_BLOCK
