import json
import random
import unittest

import helpers
from plc_notebook.engine import STCompileError, VirtualPLC
from plc_notebook.engine.profile import Profile, move, reachable

CYCLE = 0.01


def plc(decl, body, extra=""):
    p = VirtualPLC(f"{extra}\nPROGRAM P\nVAR\n X, Y : AXIS_REF; pwr, pwrY : MC_Power; on : BOOL := TRUE;\n{decl}\n"
                   f"END_VAR\npwr(Axis := X, Enable := on);\npwrY(Axis := Y, Enable := TRUE);\n{body}\nEND_PROGRAM",
                   verbose=False)
    return p


def state(p, axis="X"):
    return p.fmt(axis + ".State").split()[0]


class ProfileMath(unittest.TestCase):
    def test_random_moves_arrive_within_all_limits(self):
        rnd = random.Random(1)
        for n in range(4000):
            vmax, acc, dec = (10 ** rnd.uniform(0, 3) for _ in range(3))
            jerk = rnd.choice([0, 10 ** rnd.uniform(1, 5)])
            v0 = rnd.choice([0, rnd.uniform(-1.5, 1.5) * vmax])
            a0 = rnd.uniform(-1, 1) * min(acc, dec) if jerk and rnd.random() < .5 else 0
            dist = rnd.choice([0, rnd.uniform(-1, 1) * 10 ** rnd.uniform(-3, 4)])
            v_end = reachable(dist, v0, a0, rnd.uniform(-1, 1) * vmax, acc, dec, jerk) if rnd.random() < .5 else 0
            segs = move(dist, v0, a0, v_end, vmax, acc, dec, jerk)
            pr = Profile(0.0, v0, segs)
            with self.subTest(n=n, dist=dist, v0=v0, a0=a0, v_end=v_end, vmax=vmax, acc=acc, dec=dec, jerk=jerk):
                self.assertAlmostEqual(pr.end[0], dist, delta=1e-6 * max(1, abs(dist)))
                self.assertAlmostEqual(pr.end[1], v_end, delta=1e-6 * vmax)
                peak = max([abs(v0) + (a0 * a0 / 2 / jerk if jerk else 0), vmax])
                last = None
                for _, dur, _, v, a, j in pr.nodes:
                    self.assertLessEqual(max(abs(v), abs(v + a * dur + j * dur * dur / 2)), peak * (1 + 1e-6))
                    self.assertLessEqual(abs(a), max(acc, dec) * (1 + 1e-6))
                    self.assertLessEqual(abs(j), jerk * (1 + 1e-9))
                    if jerk and last is not None:   # no step in the acceleration
                        self.assertAlmostEqual(a, last, delta=1e-5 * max(acc, dec))
                    last = a + j * dur

    def test_known_times(self):
        total = lambda *a: sum(s[0] for s in move(*a))
        self.assertAlmostEqual(total(100, 0, 0, 0, 50, 100, 100, 0), 2.5)          # trapezoid
        self.assertAlmostEqual(total(1, 0, 0, 0, 50, 100, 100, 0), 0.2)            # triangle
        self.assertAlmostEqual(total(100, 0, 0, 0, 50, 100, 100, 1000), 2.6)       # + acc / jerk


MOVE = "abs1 : MC_MoveAbsolute; go : BOOL; pos : LREAL := 100.0; mode : MC_BUFFER_MODE; dir : MC_DIRECTION := mcShortestWay;"
CALL = ("abs1(Axis := X, Execute := go, Position := pos, Velocity := 50.0, Acceleration := 100.0, "
        "Deceleration := 100.0, Direction := dir, BufferMode := mode);")


class SingleAxis(unittest.TestCase):
    def test_absolute_move_and_its_outputs(self):
        p = plc(MOVE, CALL)
        p.scan()
        self.assertEqual(state(p), "STANDSTILL")
        p.set("go", True)
        p.scan()
        t0 = p.rt.now - 10
        self.assertEqual((state(p), p.get("abs1.Busy"), p.get("abs1.Active")), ("DISCRETEMOTION", True, True))
        top = 0
        while not p.get("abs1.Done"):
            p.scan()
            top = max(top, p.get("X.ActualVelocity"))
            self.assertLess(p.rt.now, 10000)
        self.assertEqual(p.rt.now - 10 - t0, 2500)
        self.assertEqual((p.get("X.ActualPosition"), top, state(p)), (100.0, 50.0, "STANDSTILL"))
        self.assertFalse(p.get("abs1.Busy"))
        p.scan()
        self.assertTrue(p.get("abs1.Done"))
        p.set("go", False)
        p.scan()
        self.assertFalse(p.get("abs1.Done"))

    def test_done_is_shown_for_one_cycle_when_execute_is_already_false(self):
        p = plc(MOVE + " n : INT;", CALL + " IF abs1.Done THEN n := n + 1; END_IF")
        p.set("go", True)
        p.scan()
        p.set("go", False)
        for _ in range(400):
            p.scan()
        self.assertEqual((p.get("n"), p.get("X.ActualPosition")), (1, 100.0))

    def test_relative_additive_abort(self):
        p = plc(MOVE + "rel : MC_MoveRelative; add : MC_MoveAdditive; r, a : BOOL;", CALL +
                "rel(Axis := X, Execute := r, Distance := 10.0, Velocity := 50.0);"
                "add(Axis := X, Execute := a, Distance := 10.0, Velocity := 50.0);")
        p.set("go", True)
        for _ in range(100):
            p.scan()
        p.set("a", True)
        p.scan(); p.scan()                                          # abs1 is called before add and sees it next time
        self.assertEqual((p.get("abs1.CommandAborted"), p.get("abs1.Busy"), p.get("add.Active")), (True, False, True))
        for _ in range(300):
            p.scan()
        self.assertEqual(p.get("X.ActualPosition"), 110.0)          # added to the old target
        p.set("r", True)
        for _ in range(300):
            p.scan()
        self.assertAlmostEqual(p.get("X.ActualPosition"), 120.0)

    def test_velocity_halt_stop(self):
        p = plc("vel : MC_MoveVelocity; hlt : MC_Halt; stp : MC_Stop; v, h, s : BOOL; n : INT;",
                "vel(Axis := X, Execute := v, Velocity := 100.0, Acceleration := 1000.0);"
                "hlt(Axis := X, Execute := h, Deceleration := 1000.0); stp(Axis := X, Execute := s, Deceleration := 500.0);")
        p.scan()
        p.set("v", True)
        for _ in range(5):
            p.scan()
        self.assertFalse(p.get("vel.InVelocity"))
        for _ in range(10):
            p.scan()
        self.assertEqual((p.get("vel.InVelocity"), p.get("vel.Busy"), state(p)), (True, True, "CONTINUOUSMOTION"))
        p.set("h", True)
        for _ in range(12):
            p.scan()
        self.assertEqual((p.get("hlt.Done"), p.get("vel.CommandAborted"), state(p)), (True, True, "STANDSTILL"))
        p.set("v", False); p.scan(); p.set("v", True); p.scan()
        p.set("s", True)
        for _ in range(30):
            p.scan()
        self.assertEqual((p.get("stp.Done"), state(p)), (True, "STOPPING"))
        p.set("v", False); p.scan(); p.set("v", True); p.scan()     # refused while stopping
        self.assertEqual((p.get("vel.Error"), p.get("vel.ErrorID")), (True, 3))
        p.set("s", False)
        p.scan()
        self.assertEqual(state(p), "STANDSTILL")

    def two_moves(self, mode, pos2=200.0, v2=20.0):
        p = plc(MOVE + "m2 : MC_MoveAbsolute; low, vp : LREAL := 999.0;", CALL +
                f"m2(Axis := X, Execute := go, Position := {pos2}, Velocity := {v2}, Acceleration := 100.0, "
                f"Deceleration := 100.0, BufferMode := {mode});")
        p.set("go", True)
        p.scan()
        at, last = None, 0
        for _ in range(3000):
            p.scan()
            x = p.get("X.CommandedPosition")
            if at is None and p.get("abs1.Done"):
                at = p.get("X.CommandedVelocity")
            self.assertLessEqual(abs(p.get("X.CommandedVelocity") - last), 1.0 + 1e-6)     # 100 u/s² in 10 ms
            last = p.get("X.CommandedVelocity")
        self.assertTrue(p.get("m2.Done"))
        self.assertAlmostEqual(x, pos2)
        return at

    def test_buffer_modes_set_the_velocity_at_the_first_target(self):
        for mode, v in (("mcBuffered", 0), ("mcBlendingLow", 20), ("mcBlendingPrevious", 50), ("mcBlendingNext", 20),
                        ("mcBlendingHigh", 50)):
            with self.subTest(mode):
                self.assertAlmostEqual(self.two_moves(mode), v, delta=1.01)
        self.assertAlmostEqual(self.two_moves("mcBlendingHigh", 20.0), 0, delta=1.01)      # goes back: no blending
        self.assertLess(self.two_moves("mcBlendingPrevious", 101.0), 15)                   # must stop within 1 u

    def test_modulo_directions(self):
        for start, direction, travelled in ((350, "mcShortestWay", 20), (350, "mcNegativeDirection", -340),
                                            (350, "mcPositiveDirection", 20)):
            with self.subTest(direction):
                p = plc(MOVE + "setp : MC_SetPosition;", "X.Modulo := 360.0; setp(Axis := X, Execute := TRUE, "
                        f"Position := {start}.0);" + CALL)
                p.set("dir", {"mcPositiveDirection": 0, "mcShortestWay": 1, "mcNegativeDirection": 2}[direction])
                p.set("pos", 10.0)
                p.scan()
                p.set("go", True)
                before = p.get("X").p
                for _ in range(1500):
                    p.scan()
                self.assertAlmostEqual(p.get("X").p - before, travelled)
                self.assertAlmostEqual(p.get("X.ActualPosition"), 10.0)

    def test_errors(self):
        p = plc(MOVE + "rst : MC_Reset; r : BOOL;", CALL + "rst(Axis := X, Execute := r);")
        p.set("on", False)
        p.set("go", True)
        p.scan()
        self.assertEqual((p.get("abs1.ErrorID"), state(p)), (1, "DISABLED"))
        p.set("on", True); p.set("go", False); p.scan(); p.set("go", True); p.scan()
        for _ in range(50):
            p.scan()
        p.set("X.SimFault", True)
        p.scan()
        self.assertEqual((state(p), p.get("abs1.Error"), p.get("X.AxisErrorID")), ("ERRORSTOP", True, 30))
        p.set("r", True); p.scan()
        self.assertTrue(p.get("rst.Error"))
        p.set("X.SimFault", False); p.set("r", False); p.scan(); p.set("r", True)
        for _ in range(5):
            p.scan()
        self.assertEqual((p.get("rst.Done"), state(p), p.get("X.AxisErrorID")), (True, "STANDSTILL", 0))

    def test_soft_limits(self):
        p = plc(MOVE + "vel : MC_MoveVelocity; v : BOOL;", CALL + "vel(Axis := X, Execute := v, Velocity := 200.0);")
        p.set("X.SoftLimitEnable", True)
        p.set("X.SoftLimitPositive", 90.0)
        p.set("go", True)
        p.scan()
        self.assertEqual((p.get("abs1.ErrorID"), state(p)), (13, "STANDSTILL"))
        p.set("v", True)
        for _ in range(200):
            p.scan()
        self.assertEqual((state(p), p.get("X.AxisErrorID")), ("ERRORSTOP", 31))
        self.assertLessEqual(p.get("X.ActualPosition"), 90.0 + 1e-6)
        self.assertGreater(p.get("X.ActualPosition"), 87.0)

    def test_power_off_aborts(self):
        p = plc(MOVE, CALL)
        p.set("go", True)
        for _ in range(50):
            p.scan()
        p.set("on", False)
        p.scan(); p.scan()
        self.assertEqual((state(p), p.get("abs1.CommandAborted"), p.get("X.ActualVelocity")), ("DISABLED", True, 0.0))

    def test_home_and_override(self):
        p = plc(MOVE + "hm : MC_Home; ovr : MC_SetOverride; h : BOOL; f : LREAL := 1.0;",
                "X.SimHomePosition := -10.0; hm(Axis := X, Execute := h, Position := 5.0);"
                "ovr(Axis := X, Enable := TRUE, VelFactor := f);" + CALL)
        p.scan(); p.set("h", True); p.scan()
        self.assertEqual(state(p), "HOMING")
        for _ in range(100):
            p.scan()
        self.assertEqual((p.get("hm.Done"), p.get("X.ActualPosition"), p.get("X.Homed")), (True, 5.0, True))
        p.set("go", True)
        for _ in range(100):
            p.scan()
        p.set("f", 0.5)
        for _ in range(50):
            p.scan()
        self.assertAlmostEqual(p.get("X.ActualVelocity"), 25.0)
        p.set("f", 0.0)
        for _ in range(100):
            p.scan()
        self.assertEqual((p.get("X.ActualVelocity"), p.get("abs1.Busy")), (0.0, True))
        p.set("f", 1.0)
        for _ in range(300):
            p.scan()
        self.assertEqual((p.get("abs1.Done"), p.get("X.ActualPosition")), (True, 100.0))

    def test_jerk_limits_the_change_of_acceleration(self):
        p = plc("m : MC_MoveAbsolute; go : BOOL;", "m(Axis := X, Execute := go, Position := 100.0, Velocity := 50.0, "
                "Acceleration := 100.0, Deceleration := 100.0, Jerk := 1000.0);")
        p.set("go", True)
        last, n = 0, 0
        while not p.get("m.Done"):
            p.scan()
            a = p.get("X.CommandedAcceleration")
            self.assertLessEqual(abs(a - last), 1000 * CYCLE + 1e-6)
            last, n = a, n + 1
        self.assertEqual(n, 261)

    def test_set_position_does_not_change_a_running_move(self):
        p = plc(MOVE + "s : MC_SetPosition; e : BOOL;", CALL + "s(Axis := X, Execute := e, Position := 1000.0);")
        p.set("go", True)
        for _ in range(100):
            p.scan()
        x = p.get("X.ActualPosition")
        p.set("e", True)
        for _ in range(300):
            p.scan()
        self.assertAlmostEqual(p.get("X.ActualPosition"), 1000 + 100 - x, delta=0.6)       # set in the next cycle
        self.assertTrue(p.get("abs1.Done"))


class TwoAxes(unittest.TestCase):
    DRIVE = "vel : MC_MoveVelocity; v : BOOL; speed : LREAL := 90.0;"
    TURN = "vel(Axis := X, Execute := v, Velocity := speed, Acceleration := 500.0);"

    def test_gear(self):
        p = plc(self.DRIVE + "gi : MC_GearIn; go : MC_GearOut; i, o : BOOL; d : LREAL; s : MC_SetPosition; z : BOOL;",
                self.TURN + "s(Axis := X, Execute := z, Position := 7.0);"
                "gi(Master := X, Slave := Y, Execute := i, RatioNumerator := -1, RatioDenominator := 2, Acceleration := 100.0);"
                "go(Slave := Y, Execute := o);")
        p.set("v", True)
        for _ in range(50):
            p.scan()
        p.set("i", True)
        for _ in range(100):
            p.scan()
        self.assertEqual((p.get("gi.InGear"), state(p, "Y"), p.get("Y.ActualVelocity")), (True, "SYNCHRONIZEDMOTION", -45.0))
        d = p.get("Y.ActualPosition") + p.get("X.ActualPosition") / 2
        for _ in range(100):
            p.scan()
        self.assertAlmostEqual(p.get("Y.ActualPosition") + p.get("X.ActualPosition") / 2, d)
        y = p.get("Y.ActualPosition")
        p.set("z", True)                                            # a new master position does not move the slave
        p.scan()
        self.assertAlmostEqual(p.get("Y.ActualPosition"), y - 0.45)
        p.set("o", True)
        p.scan(); p.scan()
        self.assertEqual((state(p, "Y"), p.get("gi.CommandAborted"), p.get("Y.ActualVelocity")),
                         ("CONTINUOUSMOTION", True, -45.0))

    CAM = ("sel : MC_CamTableSelect; ci : MC_CamIn; co : MC_CamOut; cam : MC_CAM_REF; i, o : BOOL; ends : INT;"
           "m : ARRAY[1..4] OF LREAL := [0.0, 120.0, 240.0, 360.0]; s : ARRAY[1..4] OF LREAL := [0.0, 40.0, 40.0, 0.0];"
           "start : MC_START_MODE;")

    def cam(self, extra=""):
        return plc(self.DRIVE + self.CAM, "X.Modulo := 360.0;" + extra + "cam(Master := m, Slave := s);" + self.TURN +
                   "sel(Master := X, Slave := Y, CamTable := cam, Execute := TRUE, Periodic := TRUE, MasterAbsolute := TRUE,"
                   "SlaveAbsolute := TRUE); ci(Master := X, Slave := Y, Execute := i, CamTableID := sel.CamTableID, "
                   "StartMode := start); co(Slave := Y, Execute := o); IF ci.EndOfProfile THEN ends := ends + 1; END_IF")

    def test_cam_follows_its_table(self):
        p = self.cam()
        p.set("i", True)
        p.scan(); p.scan()
        self.assertTrue(p.get("ci.InSync"), p.get("Y.ErrorText"))
        p.set("v", True)
        for _ in range(1000):
            p.scan()
            x, y = p.get("X.ActualPosition"), p.get("Y.ActualPosition")
            if 120 <= x <= 240:
                self.assertAlmostEqual(y, 40)
            elif x < 120:
                u = x / 120
                self.assertAlmostEqual(y, 40 * (10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5))
        self.assertEqual(p.get("ends"), 2)                          # 10 s at 90 °/s: 2.5 turns
        p.set("o", True)
        p.scan(); p.scan()
        self.assertEqual((p.get("co.Done"), state(p, "Y")), (True, "CONTINUOUSMOTION"))

    def test_cam_start_modes(self):
        p = self.cam()
        p.set("v", True)
        for _ in range(150):
            p.scan()                                                # master at about 127°, table wants 40
        p.set("i", True); p.scan()
        self.assertEqual(p.get("ci.ErrorID"), 23)
        p.set("i", False); p.set("start", 2); p.scan(); p.set("i", True)
        last = p.get("Y.ActualPosition")
        for _ in range(100):
            p.scan()
            self.assertLess(abs(p.get("Y.ActualPosition") - last), 5.01)       # half of 1000 u/s
            last = p.get("Y.ActualPosition")
        self.assertTrue(p.get("ci.InSync"))
        self.assertAlmostEqual(last, 40.0)

    def test_bad_table_is_refused(self):
        p = self.cam("m[2] := 0.0;")
        p.scan()
        self.assertEqual((p.get("sel.Error"), p.get("sel.ErrorID")), (True, 22))


class Compile(unittest.TestCase):
    def rejects(self, body, message, extra=""):
        with self.assertRaisesRegex(STCompileError, message):
            plc("hm : MC_Home; i : INT; t : TON; rel : MC_MoveRelative;", body, extra)

    def test_messages(self):
        self.rejects("hm(Execute := TRUE);", "'MC_Home' needs AXIS := in every call")
        self.rejects("hm(Axis := i);", "Expected a variable of type AXIS_REF, not INT")
        self.rejects("hm(Axis := t);", "Expected a variable of type AXIS_REF, not TON")
        self.rejects("rel(Axis := X, Position := 1.0);", "'POSITION' is not an input")
        self.rejects("X := Y;", "Cannot assign to a function block")

    def test_axis_goes_through_user_blocks_functions_and_arrays(self):
        p = VirtualPLC("""FUNCTION_BLOCK FB_Station
VAR_IN_OUT Drive : AXIS_REF; END_VAR
VAR_INPUT Go : BOOL; END_VAR
VAR pw : MC_Power; mv : MC_MoveRelative; END_VAR
pw(Axis := Drive, Enable := TRUE);
mv(Axis := Drive, Execute := Go, Distance := 5.0, Velocity := 100.0);
END_FUNCTION_BLOCK
FUNCTION IsStill : BOOL
VAR_INPUT a : AXIS_REF; END_VAR
IsStill := a.State = MC_AXIS_STATE.Standstill;
END_FUNCTION
PROGRAM P VAR axes : ARRAY[1..3] OF AXIS_REF; st : ARRAY[1..3] OF FB_Station; i : INT; still : BOOL; END_VAR
FOR i := 1 TO 3 DO st[i](Drive := axes[i], Go := i <> 2); END_FOR
still := IsStill(axes[2]) AND NOT IsStill(axes[1]);
END_PROGRAM""", verbose=False)
        p.scan(); p.scan()
        self.assertTrue(p.get("still"), p.fault)
        for _ in range(100):
            p.scan()
        self.assertEqual([p.get(f"axes[{i}].ActualPosition") for i in (1, 2, 3)], [5.0, 0.0, 5.0])

    def test_own_enumeration_may_use_the_same_names(self):
        plc("", "", "TYPE MC_DIRECTION : (mcPositiveDirection, mcOther); END_TYPE\nTYPE E : (mcBuffered); END_TYPE")

    def test_one_axis_example_can_do_all_operations(self):
        book = json.loads((helpers.ROOT / "notebooks" / "04_motion_single_axis.ipynb").read_text(encoding="utf-8"))
        source = next(s for s in ("".join(c["source"]) for c in book["cells"]) if s.startswith("PROGRAM"))
        p = VirtualPLC(source, verbose=False)

        def press(name, hold=5, wait=900):
            p.set(name, True)
            for _ in range(hold):
                p.scan()
            p.set(name, False)
            for _ in range(wait):
                p.scan()
            return p.get("s_fbAxisX.ActualPosition")
        p.set("i_bPowerOn", True)
        p.scan()
        self.assertFalse(p.get("s_bCanMove"))
        press("i_bTeachHome", wait=5)
        self.assertEqual((p.get("s_fHomePos"), p.get("s_sMessage")), (100.0, "Not saved. Press Find reference first"))
        press("i_bDoHome")
        self.assertEqual((p.get("s_fbAxisX.ActualPosition"), p.get("s_bCanMove")), (50.0, True))
        # teach while the axis still brakes after jogging: saved where it comes to rest
        for name, target, text in (("i_bTeachHome", "s_fHomePos", "Home saved: "), ("i_aTeachPoint[3]", "s_aPoints[3]", "P3 saved: ")):
            press("i_bJogRight", hold=50, wait=2)
            self.assertNotEqual(p.get("s_fbAxisX.ActualVelocity"), 0.0)
            press(name, wait=30)
            self.assertAlmostEqual(p.get(target), p.get("s_fbAxisX.ActualPosition"), 1)
            self.assertTrue(p.get("s_sMessage").startswith(text), p.get("s_sMessage"))
        for _ in range(400):
            p.scan()
        self.assertEqual(p.get("s_sMessage"), "Ready")
        press("i_bDoAbs", wait=20)                      # not during a move to a position
        before = p.get("s_fHomePos")
        press("i_bTeachHome", wait=5)
        self.assertEqual((p.get("s_fHomePos"), p.get("s_sMessage")), (before, "Not saved. Wait until the axis stands still"))
        press("i_bDoHome")
        press("i_bDoHome")
        # jog in both directions, and out of both ends without an error
        self.assertAlmostEqual(press("i_bJogRight", hold=100), 100.0)
        self.assertAlmostEqual(press("i_bJogLeft", hold=50), 75.0)
        press("i_aTeachPoint[2]", wait=5)
        press("i_bTeachHome", wait=5)
        self.assertEqual((p.get("s_aPoints[2]"), p.get("s_fHomePos")), (75.0, 75.0))
        self.assertEqual(press("i_bJogRight", hold=1000), 500.0)
        self.assertIn("Right end", p.get("s_sMessage"))
        self.assertLess(press("i_bJogLeft", hold=100), 460.0)
        self.assertEqual(press("i_bJogLeft", hold=1100), 0.0)
        self.assertGreater(press("i_bJogRight", hold=100), 40.0)
        # absolute, relative, saved positions
        self.assertEqual(press("i_bDoAbs"), 150.0)
        self.assertEqual(press("i_bDoRel"), 200.0)
        self.assertEqual(press("i_bDoRelBack"), 150.0)
        self.assertEqual((press("i_aGoPoint[2]"), p.get("s_fTarget")), (75.0, 75.0))
        self.assertEqual((press("i_aGoPoint[4]"), p.get("s_fTarget")), (480.0, 480.0))
        press("i_bDoRel")
        self.assertIn("refused", p.get("s_sMessage"))
        self.assertEqual(press("i_bGoHome"), 75.0)
        # into the limit, and back
        press("i_bDoVel")
        self.assertEqual((state(p, "s_fbAxisX"), p.get("s_bInError")), ("ERRORSTOP", True))
        press("i_bDoReset")
        self.assertEqual(press("i_bDoHome"), 50.0)

    def test_pick_and_place_example_fills_boxes_without_collision(self):
        book = json.loads((helpers.ROOT / "notebooks" / "07_motion_pick_and_place.ipynb").read_text(encoding="utf-8"))
        source = "\n".join(s for s in ("".join(c["source"]) for c in book["cells"]) if s.startswith(("TYPE", "PROGRAM")))
        p = VirtualPLC(source, verbose=False)
        p.set("i_bEnable", True)
        closed, picks, places, last = False, [], [], 0.0
        for _ in range(4500):
            p.scan()
            x, z = p.get("s_fbAxisX.ActualPosition"), p.get("s_fbAxisZ.ActualPosition")
            if abs(x - last) > 1e-9:
                self.assertAlmostEqual(z, 0.0)       # to the side only while the gripper is up
            last = x
            if p.get("q_bGripper") != closed:
                closed = not closed
                (picks if closed else places).append((round(x, 3), round(z, 3)))
                self.assertEqual(p.get("s_bHolding"), closed)
        self.assertGreaterEqual(p.get("s_nBoxes"), 1)
        self.assertEqual(p.get("s_nParts"), len(places))
        self.assertEqual(set(picks), {(130.0, 120.0)})
        slots = [(x, z) for z in (120.0, 80.0) for x in (400.0, 464.0, 528.0)]
        self.assertEqual(places[:7], slots + slots[:1])


if __name__ == "__main__":
    unittest.main()
