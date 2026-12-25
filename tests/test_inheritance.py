"""Inheritance of function blocks and interfaces, the warning about overwritten inputs, and smaller elements of the language."""
import tempfile
import unittest

import helpers
from plc_notebook.blocks import UserLibrary
from plc_notebook.engine import STCompileError, VirtualPLC

assert helpers.SRC

A = """FUNCTION_BLOCK FB_A
VAR_INPUT i_n : INT; END_VAR VAR_OUTPUT q_n : INT; END_VAR VAR s_n : INT; END_VAR VAR_TEMP t_n : INT; END_VAR
t_n := i_n; s_n := s_n + t_n; q_n := s_n * Factor();
METHOD Factor : INT Factor := 1; END_METHOD
METHOD PROTECTED Inner : INT Inner := 5; END_METHOD
METHOD PRIVATE Own : INT Own := 6; END_METHOD
PROPERTY P : INT GET P := s_n; END_GET SET s_n := P; END_SET END_PROPERTY
END_FUNCTION_BLOCK
"""
B = """FUNCTION_BLOCK FB_B EXTENDS FB_A
VAR_INPUT i_m : INT; END_VAR VAR_OUTPUT q_m : INT; END_VAR VAR_TEMP t_n : INT; END_VAR
t_n := i_m * 100; SUPER^(); q_m := t_n + THIS^.s_n;
METHOD Factor : INT Factor := SUPER^.Factor() + 1; END_METHOD
METHOD X : INT X := Inner(); END_METHOD
PROPERTY P : INT GET P := SUPER^.P * 10; END_GET END_PROPERTY
END_FUNCTION_BLOCK
"""
def P(v, c): return f"PROGRAM M VAR {v} END_VAR {c} END_PROGRAM\n"
S = "FUNCTION_BLOCK ABSTRACT FB_S METHOD ABSTRACT Go:INT END_METHOD METHOD Twice:INT Twice:=Go()*2; END_METHOD END_FUNCTION_BLOCK "
I = "INTERFACE I_A METHOD G:INT END_METHOD END_INTERFACE INTERFACE I_B EXTENDS I_A METHOD H:INT END_METHOD END_INTERFACE "
K = "FUNCTION_BLOCK K IMPLEMENTS I_B METHOD G:INT G:=1; END_METHOD METHOD H:INT H:=2; END_METHOD END_FUNCTION_BLOCK FUNCTION_BLOCK L EXTENDS K METHOD G:INT G:=7; END_METHOD END_FUNCTION_BLOCK "
W = "FUNCTION_BLOCK A VAR_INPUT i_a:INT; i_b:BOOL; END_VAR VAR_IN_OUT x:INT; END_VAR {} END_FUNCTION_BLOCK "+P("d:A;n:INT; h AT %IX0.0:BOOL;","d(x:=n);")


def cases(go):
    go("super, virtual, temps",B+A+P("b:FB_B; a:FB_A; p,x:INT;","b(i_n:=3,i_m:=2); a(i_n:=4); x:=b.X(); p:=b.P;"),b__q_n=6,b__q_m=203,a__q_n=4,p=30,x=5)
    go("inherited SET",A+B+P("b:FB_B;","b.P := 7; b(i_n:=0);"),b__q_n=14)
    go("temp visible",A+B+P("b:FB_B;","b(i_n:=3,i_m:=2);"),b__t_n=200)
    D = lambda code, decl="": A + f"FUNCTION_BLOCK D EXTENDS FB_A VAR_OUTPUT r:INT; END_VAR {decl} {code} END_FUNCTION_BLOCK " + P("d:D;", "d(i_n:=3);")
    own = "VAR_TEMP t_n:INT; END_VAR"
    go("temp of the base", D("SUPER^(); r:=t_n + SUPER^.t_n;"), d__r=6, d__t_n=3)
    go("temp of the base starts at 0", D("r:=r + t_n; t_n:=5;"), n=3, d__r=0)
    go("own temp of the same name", D("t_n:=9; SUPER^(); r:=t_n;", own), d__r=9, d__s_n=3)
    go("own temp hides the other", D("SUPER^(); r:=SUPER^.t_n;", own), bad="has its own 't_n'")
    go("own static of the same name", D("t_n:=t_n+1; SUPER^(); r:=t_n;", "VAR t_n:INT; END_VAR"), n=2, d__r=2, d__s_n=6)
    go("temp two levels up", A + "FUNCTION_BLOCK D EXTENDS FB_A SUPER^(); END_FUNCTION_BLOCK FUNCTION_BLOCK E EXTENDS D VAR_OUTPUT r:INT; END_VAR SUPER^(); r:=t_n; END_FUNCTION_BLOCK "
       + P("e:E;", "e(i_n:=4);"), e__r=4, e__t_n=4)
    go("two bases", "FUNCTION_BLOCK Z EXTENDS X, Y END_FUNCTION_BLOCK " + P("z:Z;", ""), bad="can extend only one other block")
    go("three levels",A+B+"FUNCTION_BLOCK FB_C EXTENDS FB_B VAR_TEMP t_n:INT; END_VAR t_n:=9; SUPER^(); q_m:=t_n; METHOD Factor:INT Factor:=SUPER^.Factor()*10; END_METHOD END_FUNCTION_BLOCK "+P("c:FB_C;","c(i_n:=1,i_m:=1);"),c__q_n=20,c__q_m=9)
    go("poly inout",A+B+"FUNCTION F:INT VAR_IN_OUT x:FB_A; END_VAR F:=x.Factor(); END_FUNCTION "+P("a:FB_A;b:FB_B;n,m:INT;","n:=F(x:=a);m:=F(x:=b);"),n=1,m=2)
    go("not up",A+B+"FUNCTION F:INT VAR_IN_OUT x:FB_B; END_VAR F:=x.Factor(); END_FUNCTION "+P("a:FB_A;n:INT;","n:=F(x:=a);"),bad="Expected a variable of type FB_B")
    go("protected outside",A+P("a:FB_A;n:INT;","n:=a.Inner();"),bad="PROTECTED")
    go("private in derived",A+"FUNCTION_BLOCK FB_D EXTENDS FB_A METHOD X:INT X:=Own(); END_METHOD SUPER^(); END_FUNCTION_BLOCK "+P("d:FB_D;","d();"),bad="PRIVATE")
    go("private replaced",A+"FUNCTION_BLOCK FB_D EXTENDS FB_A METHOD Own:INT Own:=1; END_METHOD SUPER^(); END_FUNCTION_BLOCK "+P("d:FB_D;","d();"),bad="cannot be replaced")
    go("signature",A+"FUNCTION_BLOCK FB_D EXTENDS FB_A METHOD Factor:REAL Factor:=1.0; END_METHOD SUPER^(); END_FUNCTION_BLOCK "+P("d:FB_D;","d();"),bad="differs from the one")
    go("dup var",A+"FUNCTION_BLOCK FB_D EXTENDS FB_A VAR s_n:INT; END_VAR SUPER^(); END_FUNCTION_BLOCK "+P("d:FB_D;","d();"),bad="already exists in 'FB_A'")
    go("var=method",A+"FUNCTION_BLOCK FB_D EXTENDS FB_A VAR Factor:INT; END_VAR SUPER^(); END_FUNCTION_BLOCK "+P("d:FB_D;","d();"),bad="already exists")
    go("cycle","FUNCTION_BLOCK A EXTENDS B END_FUNCTION_BLOCK FUNCTION_BLOCK B EXTENDS A END_FUNCTION_BLOCK "+P("d:A;","d();"),bad="extends itself")
    go("unknown","FUNCTION_BLOCK A EXTENDS Q END_FUNCTION_BLOCK "+P("d:A;","d();"),bad="there is no FUNCTION_BLOCK")
    go("std","FUNCTION_BLOCK A EXTENDS TON END_FUNCTION_BLOCK "+P("d:A;","d();"),bad="ready-made")
    go("no code",A+"FUNCTION_BLOCK FB_D EXTENDS FB_A END_FUNCTION_BLOCK "+P("d:FB_D;","d(i_n:=1);"),warn=1,d__q_n=0)
    go("abstract",S+"FUNCTION_BLOCK FINAL FB_T EXTENDS FB_S METHOD OVERRIDE Go:INT Go:=21; END_METHOD END_FUNCTION_BLOCK "+P("d:FB_T;n:INT;","n:=d.Twice();"),n=42)
    go("abstract inst",S+P("d:FB_S;",""),bad="is ABSTRACT, so there can be no 'd'")
    go("abstract missing",S+"FUNCTION_BLOCK FB_T EXTENDS FB_S END_FUNCTION_BLOCK "+P("d:FB_T;",""),bad="must have its own 'Go'")
    go("abstract inout",S+"FUNCTION_BLOCK FB_T EXTENDS FB_S METHOD Go:INT Go:=3; END_METHOD END_FUNCTION_BLOCK FUNCTION_BLOCK U VAR_IN_OUT x:FB_S; END_VAR VAR_OUTPUT n:INT; END_VAR n:=x.Twice(); END_FUNCTION_BLOCK "+P("t:FB_T;u:U;","u(x:=t);"),u__n=6)
    go("final",S.replace("ABSTRACT FB_S","FINAL FB_S").replace("METHOD ABSTRACT Go:INT","METHOD Go:INT Go:=1;")+"FUNCTION_BLOCK FB_T EXTENDS FB_S END_FUNCTION_BLOCK "+P("d:FB_T;",""),bad="FINAL and cannot")
    go("override nothing","FUNCTION_BLOCK A METHOD OVERRIDE X:INT X:=1; END_METHOD END_FUNCTION_BLOCK "+P("d:A;",""),bad="nothing to OVERRIDE")
    go("super without","FUNCTION_BLOCK A SUPER^(); END_FUNCTION_BLOCK "+P("d:A;","d();"),bad="that EXTENDS another")
    go("this in program",P("d:INT;","THIS^.d := 1;"),bad="exists only in a FUNCTION_BLOCK")
    go("self call","FUNCTION_BLOCK A THIS^(); END_FUNCTION_BLOCK "+P("d:A;","d();"),bad="cannot call itself")
    go("itf extends",I+K+P("k:K;l:L;a:I_A;b:I_B;n,m,o:INT;","b:=l; a:=b; n:=a.G(); m:=b.H(); a:=k; o:=a.G();"),n=7,m=2,o=1)
    go("itf missing",I+K.replace("METHOD G:INT G:=1; END_METHOD","")+P("k:K;",""),bad="must implement method 'G'")
    go("this as itf",I+K.replace("METHOD H:INT H:=2; END_METHOD","METHOD H:INT VAR x:I_A; END_VAR x:=THIS^; H:=x.G(); END_METHOD")+P("l:L;n:INT;","n:=l.H();"),n=7)
    go("edge+super","FUNCTION_BLOCK A VAR_INPUT c:BOOL R_EDGE; END_VAR VAR_OUTPUT n:INT; END_VAR IF c THEN n:=n+1; END_IF END_FUNCTION_BLOCK FUNCTION_BLOCK B EXTENDS A SUPER^(); IF c THEN n:=n+10; END_IF END_FUNCTION_BLOCK "+P("b:B;","b(c:=TRUE);"),n=3,b__n=11)
    go("strings",P("a,b:STRING; w:WSTRING; e:STRING; n:INT; k:STRING;","""a:='it''s'; b:=''; w:="a""b$0041"; e:=''''; n:=LEN(w); k:=CONCAT('','x');"""),a="it's",b="",w='a"bA',e="'",n=4,k="x")
    go("numbers",P("a,b,c:INT;r:REAL;l:LINT;w:STRING;","a:=STRING_TO_INT('12 kg'); b:=TO_INT('x'); c:=WSTRING_TO_INT(\"-7\"); r:=STRING_TO_REAL(' 4.5 bar'); l:=STRING_TO_LINT('9007199254740993'); w:=INT_TO_WSTRING(5);"),a=12,b=0,c=-7,r=4.5,l=9007199254740993,w="5")
    go("time",P("a,m:LINT;s:LREAL;","a:=TIME_TO_US(T#1500ms); s:=TIME_TO_S(T#1500ms); m:=TIME_TO_MS(T#2s);"),a=1500000,s=1.5,m=2000)
    go("enum","TYPE E : INT (Red, Green := 5); T : INT (0..9); END_TYPE "+P("e:E;x:T;","e:=Green; x:=4;"),e=5,x=4)
    go("typed counters",P("c:CTU_DINT;d:CTD_UDINT;i:INT;","FOR i:=1 TO 5 DO c(CU:=TRUE,PV:=100000);c(CU:=FALSE);d(CD:=TRUE);d(CD:=FALSE);END_FOR"),c__CV=5,d__CV=0)
    go("warn assign",W.format("i_a:=1; i_a:=2; i_b:=TRUE;"),warn=2)
    go("warn for",W.format("FOR i_a:=1 TO 2 DO x:=i_a; END_FOR"),warn=1)
    go("warn method",W.format("METHOD Q:INT VAR_INPUT i_z:INT; END_VAR i_z:=1; i_a:=2; Q:=i_z; END_METHOD"),warn=2)
    go("no warn",W.format("x:=i_a;"),warn=0)
    go("warn %I",P("h AT %IX0.0:BOOL;","h:=TRUE;"),warn=1,h=True)
    go("warn =>","FUNCTION_BLOCK A VAR_INPUT i_q:BOOL; END_VAR VAR t:TON; END_VAR t(Q=>i_q); END_FUNCTION_BLOCK "+P("d:A;","d();"),warn=1)
    go("names still free",P("Final:INT; Override:INT; Public:INT;","Final:=1; Override:=2; Public:=3;")+"FUNCTION_BLOCK Abstract VAR n:INT; END_VAR n:=1; END_FUNCTION_BLOCK",Final=1)


class Inheritance(unittest.TestCase):
    def test_all(self):
        def go(name, src, bad=None, warn=0, n=1, **want):
            """bad: the build must fail with this text. want: values after n cycles, b__q for b.q"""
            with self.subTest(name):
                if bad:
                    with self.assertRaises(STCompileError) as e:
                        VirtualPLC(src, verbose=False)
                    return self.assertIn(bad, str(e.exception))
                plc = VirtualPLC(src, verbose=False)
                for _ in range(n):
                    plc.scan()
                self.assertEqual(plc.state, "RUN", plc.fault)
                self.assertEqual({k: plc.get(k.replace("__", ".")) for k in want}, want)
                self.assertEqual(len(plc.info["warnings"]), warn, plc.info["warnings"])
        cases(go)

    def test_saved_blocks_bring_their_base(self):
        with tempfile.TemporaryDirectory() as folder:
            lib = UserLibrary(folder)
            lib.save(S.replace("FB_S", "FB_Base"), {})
            lib.save("FUNCTION_BLOCK FINAL FB_Top EXTENDS FB_Base\nMETHOD Go : INT\nGo := 4;\nEND_METHOD\nEND_FUNCTION_BLOCK", {})
            self.assertEqual(sorted(lib.names()), ["FB_Base", "FB_Top"])
            self.assertEqual(lib.describe("FB_Top", 1)["needs"], ["FB_Base V1"])


if __name__ == "__main__":
    unittest.main()
