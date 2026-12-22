"""Shared test setup: a private runtime folder, so tests never touch the user's running PLCs."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / "src")
sys.path.insert(0, SRC)
_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["PLC_NOTEBOOK_RUNTIME_DIR"] = _tmp.name
os.environ["PLC_NOTEBOOK_IDLE_EXIT_S"] = "20"
os.environ["PYTHONPATH"] = SRC

CONVEYOR = """PROGRAM PLC_PRG
VAR
    StartBtn AT %IX0.0 : BOOL;
    StopBtn  AT %IX0.1 : BOOL;
    Motor    AT %QX0.0 : BOOL;
    delay    : TON;
    Speed    : INT := 5;
END_VAR
VAR CONSTANT
    Limit : INT := 7;
END_VAR
Motor := (StartBtn OR Motor) AND NOT StopBtn;
delay(IN := Motor, PT := T#3s);
END_PROGRAM
"""
