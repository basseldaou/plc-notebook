# Modbus TCP
Question and answer: simple, widespread, and easy to read.

Open the example [Modbus TCP](start:modbus-tcp): a small controller reads an energy meter and tells a battery when to charge. Move **Sun** to 0, then unplug the cable of the **battery**.

![Dashboard of the Modbus example](img/energy.png)

## Describe the network

```text
NETWORK Energy : MODBUS
  CLIENT Home (CYCLE := T#100ms);
  SERVER Battery (TIMEOUT := T#1s)
    Home.q_fSetPower  => Battery.i_fSetPower;
    Battery.q_fCharge => Home.i_fCharge;
    ONLINE            => Home.i_bBatteryOnline;
  END_SERVER
END_NETWORK
```

| Option | Meaning | Normally |
|---|---|---|
| `CYCLE` of the client | How often it writes and reads, 10 ms to 10 s | `T#100ms` |
| `TIMEOUT` of a server | After this time without an answer the connection is given up. Longer than two cycles | `T#1s` |

## The four tables

Each Modbus device keeps its data in four tables. The network puts your signals there by itself, beginning at address 0:

| Table | Holds | Used for |
|---|---|---|
| Coils | bits | `BOOL` to the server |
| Discrete inputs | bits | `BOOL` from the server |
| Holding registers | numbers of 16 bits | numbers to the server |
| Input registers | numbers of 16 bits | numbers from the server |

A `REAL` has 32 bits, so it needs two registers.

## Traps with real devices

- **Addresses:** many manuals count from 40001. That is address 0 in the telegram.
- **Order of the registers:** some devices send the lower half of a number first. If a value makes no sense, exchange the two halves.
- **No protection:** Modbus has no password and no encryption. Such devices belong in a protected network.

## Things to try

- **Unplug the battery.** You see the same order several times: it was not confirmed, so it is sent again. After one second the client gives up.
- **Plug it in again.** In five steps a new connection is made.
- **Click an answer.** The registers and your signals are named there.
