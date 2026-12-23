"""The NETWORK language: which PLCs talk to each other, and which signals go from one to the other.

    NETWORK Line : PROFINET
      CONTROLLER Filler;
      DEVICE Capper (UPDATE := T#16ms, WATCHDOG := 3)
        Filler.BottleThere => Capper.BottleThere;
        Capper.Done        => Filler.CapDone;
        ONLINE             => Filler.CapperOnline;
      END_DEVICE
    END_NETWORK
"""
from .engine.parser import RESERVED
from .layout import _Reader

PROTOCOLS = ("PROFINET",)
UPDATES = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512)    # ms; PROFINET halves and doubles
MAX_DEVICES = 8


def parse_network(toks, i):
    """toks[i] is NETWORK -> (dict for the runtime, index after END_NETWORK)"""
    r = _Reader(toks, i)
    start, name = r.next(), r.next()
    if name.kind != "id" or name.u in RESERVED:
        r.fail("NETWORK needs a name, for example NETWORK Line : PROFINET", name)
    r.expect(":", " and the protocol, for example NETWORK Line : PROFINET")
    protocol = r.next()
    if protocol.u not in PROTOCOLS:
        r.fail(f"Unknown protocol {protocol.text}. Possible: {', '.join(PROTOCOLS)}", protocol)
    net = dict(name=name.text, protocol=protocol.u, controller="", devices=[])
    targets = {}                                     # what the network writes -> line
    while not r.take("END_NETWORK"):
        t = r.t
        if t.kind == "eof":
            r.fail("NETWORK has no END_NETWORK", start)
        elif r.take(";"):
            continue
        elif r.take("CONTROLLER"):
            if net["controller"]:
                r.fail("A PROFINET network has one CONTROLLER", t)
            net["controller"] = _plc(r)
            r.expect(";")
        elif r.take("DEVICE"):
            if not net["controller"]:
                r.fail("Write the CONTROLLER above the first DEVICE", t)
            net["devices"].append(_device(r, net, targets, t))
        else:
            r.fail(f"Unexpected '{t.text}'. A NETWORK holds CONTROLLER and DEVICE")
    if not net["controller"]:
        r.fail("The NETWORK needs a CONTROLLER, for example CONTROLLER Filler;", start)
    if not net["devices"]:
        r.fail("The NETWORK needs a DEVICE", start)
    if len(net["devices"]) > MAX_DEVICES:
        r.fail(f"A NETWORK has at most {MAX_DEVICES} devices", start)
    return net, r.i


def _plc(r):
    if r.t.kind != "id" or r.t.u in RESERVED:
        r.fail("Expected the name of a PLC. It is the name behind CONFIGURATION")
    return r.next().text


def _device(r, net, targets, start):
    name = _plc(r)
    if name.upper() in {net["controller"].upper(), *(d["name"].upper() for d in net["devices"])}:
        r.fail(f"{name} is already in this network", start)
    # signals: [from, to, line]; out = from the controller to the device
    d = dict(name=name, update=16, watchdog=3, line=start.line, out=[], into=[], online=[], alive=[])
    if r.take("("):
        while True:
            option = r.next()
            r.expect(":=")
            value = r.next()
            if option.u == "UPDATE":
                if value.kind != "time" or value.val not in UPDATES:
                    r.fail(f"UPDATE is one of T#1ms, T#2ms, T#4ms and so on up to T#{UPDATES[-1]}ms", value)
                d["update"] = value.val
            elif option.u == "WATCHDOG":
                if value.kind != "int" or not 2 <= value.val <= 255:
                    r.fail("WATCHDOG is the number of missing telegrams after which the connection is lost, 2 to 255", value)
                d["watchdog"] = value.val
            else:
                r.fail(f"DEVICE has no option {option.text}. Options: UPDATE, WATCHDOG", option)
            if not r.take(","):
                break
        r.expect(")")
    own, partner = name.upper(), net["controller"].upper()
    while not r.take("END_DEVICE"):
        t = r.t
        if t.kind == "eof":
            r.fail(f"DEVICE {name} has no END_DEVICE", start)
        if r.take(";"):
            continue
        if t.kind != "id" or t.u in RESERVED or t.u in ("DEVICE", "END_NETWORK"):
            r.fail(f"A DEVICE holds lines such as {net['controller']}.Start => {name}.Start;")
        source = r.variable()
        r.expect("=>", " and where the signal goes")
        goal_tok, goal = r.t, r.variable()
        r.expect(";")
        a, b = source.upper().partition("."), goal.upper().partition(".")
        if b[0] not in (own, partner) or not b[2]:
            r.fail(f"Write the PLC in front of the variable: {net['controller']}.{goal} or {name}.{goal}", goal_tok)
        if goal.upper() in targets:
            r.fail(f"{goal} already gets a value in line {targets[goal.upper()]}", goal_tok)
        targets[goal.upper()] = t.line
        inner = goal.partition(".")[2]
        if source.upper() == "ONLINE":
            d["online" if b[0] == partner else "alive"].append([inner, t.line])
            continue
        if a[0] not in (own, partner) or not a[2]:
            r.fail(f"Write the PLC in front of the variable: {net['controller']}.{source} or {name}.{source}", t)
        if a[0] == b[0]:
            r.fail(f"Both signals are in {source.partition('.')[0]}. A line goes from one PLC to the other", t)
        d["out" if a[0] == partner else "into"].append([source.partition(".")[2], inner, t.line])
    if not d["out"] and not d["into"]:
        r.fail(f"DEVICE {name} exchanges no signals", start)
    return d
