"""The NETWORK language: which PLCs talk to each other, and which signals go from one to the other.

    NETWORK Line : PROFINET
      CONTROLLER Filler;
      DEVICE Capper (UPDATE := T#16ms, WATCHDOG := 3)
        Filler.BottleThere => Capper.BottleThere;
        Capper.Done        => Filler.CapDone;
        ONLINE             => Filler.CapperOnline;
      END_DEVICE
    END_NETWORK

With EtherCAT, all slaves share one telegram, so the time belongs to the master:

    NETWORK Web : ETHERCAT
      MASTER Winder (CYCLE := T#10ms);
      SLAVE Unwinder (WATCHDOG := T#100ms)
        ...
      END_SLAVE
    END_NETWORK
"""
from .engine.parser import RESERVED
from .layout import _Reader

PROTOCOLS = {"PROFINET": ("CONTROLLER", "DEVICE"), "ETHERCAT": ("MASTER", "SLAVE")}
UPDATES = (1, 2, 4, 8, 16, 32, 64, 128, 256, 512)    # ms; PROFINET halves and doubles
MAX_DEVICES = 8
MAX_CYCLE, MAX_WATCHDOG = 100, 5000                  # ms; EtherCAT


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
    head, part = PROTOCOLS[protocol.u]
    if protocol.u == "ETHERCAT":
        net["cycle"] = 10
    targets = {}                                     # what the network writes -> line
    while not r.take("END_NETWORK"):
        t = r.t
        if t.kind == "eof":
            r.fail("NETWORK has no END_NETWORK", start)
        elif r.take(";"):
            continue
        elif r.take(head):
            if net["controller"]:
                r.fail(f"A {protocol.u} network has one {head}", t)
            net["controller"] = _plc(r)
            if protocol.u == "ETHERCAT" and r.take("("):
                option = r.next()
                if option.u != "CYCLE":
                    r.fail(f"MASTER has no option {option.text}. Option: CYCLE", option)
                r.expect(":=")
                value = r.next()
                if value.kind != "time" or not 1 <= value.val <= MAX_CYCLE:
                    r.fail(f"CYCLE is a time from T#1ms to T#{MAX_CYCLE}ms", value)
                net["cycle"] = value.val
                r.expect(")")
            r.expect(";")
        elif r.take(part):
            if not net["controller"]:
                r.fail(f"Write the {head} above the first {part}", t)
            net["devices"].append(_device(r, net, targets, t, part))
        else:
            r.fail(f"Unexpected '{t.text}'. A {protocol.u} network holds {head} and {part}")
    if not net["controller"]:
        r.fail(f"The NETWORK needs a {head}, for example {head} Filler;", start)
    if not net["devices"]:
        r.fail(f"The NETWORK needs a {part}", start)
    if len(net["devices"]) > MAX_DEVICES:
        r.fail(f"A NETWORK has at most {MAX_DEVICES} devices", start)
    return net, r.i


def _plc(r):
    if r.t.kind != "id" or r.t.u in RESERVED:
        r.fail("Expected the name of a PLC. It is the name behind CONFIGURATION")
    return r.next().text


def _device(r, net, targets, start, part):
    name = _plc(r)
    if name.upper() in {net["controller"].upper(), *(d["name"].upper() for d in net["devices"])}:
        r.fail(f"{name} is already in this network", start)
    # signals: [from, to, line]; out = from the controller to the device
    ethercat = part == "SLAVE"
    d = dict(name=name, update=net.get("cycle", 16), watchdog=100 if ethercat else 3, line=start.line, out=[], into=[], online=[], alive=[])
    if r.take("("):
        while True:
            option = r.next()
            r.expect(":=")
            value = r.next()
            if option.u == "UPDATE" and not ethercat:
                if value.kind != "time" or value.val not in UPDATES:
                    r.fail(f"UPDATE is one of T#1ms, T#2ms, T#4ms and so on up to T#{UPDATES[-1]}ms", value)
                d["update"] = value.val
            elif option.u == "WATCHDOG" and ethercat:
                if value.kind != "time" or not 1 <= value.val <= MAX_WATCHDOG:
                    r.fail(f"WATCHDOG is a time up to T#{MAX_WATCHDOG}ms", value)
                d["watchdog"] = value.val
            elif option.u == "WATCHDOG":
                if value.kind != "int" or not 2 <= value.val <= 255:
                    r.fail("WATCHDOG is the number of missing telegrams after which the connection is lost, 2 to 255", value)
                d["watchdog"] = value.val
            else:
                r.fail(f"{part} has no option {option.text}. " + ("Option: WATCHDOG" if ethercat else "Options: UPDATE, WATCHDOG"), option)
            if not r.take(","):
                break
        r.expect(")")
    if ethercat and d["watchdog"] <= 2 * net["cycle"]:
        r.fail(f"The WATCHDOG of {name} must be longer than two cycles, here T#{2 * net['cycle']}ms", start)
    own, partner = name.upper(), net["controller"].upper()
    while not r.take("END_" + part):
        t = r.t
        if t.kind == "eof" or t.u in (part, "END_NETWORK"):
            r.fail(f"{part} {name} has no END_{part}", start)
        if r.take(";"):
            continue
        if t.kind != "id" or t.u in RESERVED:
            r.fail(f"A {part} holds lines such as {net['controller']}.Start => {name}.Start;")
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
        r.fail(f"{part} {name} exchanges no signals", start)
    return d
