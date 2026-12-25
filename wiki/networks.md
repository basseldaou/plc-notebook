# Networks
Two or more PLCs work together, and you can read every message between them.

Machines often have several PLCs or devices, joined by a cable. Here this network is simulated, but the messages (**telegrams**) look exactly like real ones.

| Network | Typical use | Example |
|---|---|---|
| [PROFINET](profinet) | Machines and plants | [PROFINET](start:profinet): filling and capping |
| [EtherCAT](ethercat) | Fast drives | [EtherCAT](start:ethercat): a paper winder |
| [CANopen](canopen) | Vehicles, lifts, small machines | [CANopen](start:canopen): pump and tank |
| [Modbus TCP](modbus) | Meters, inverters, buildings | [Modbus TCP](start:modbus-tcp): solar power and a battery |

## Compare them

| | PROFINET | EtherCAT | CANopen | Modbus TCP |
|---|---|---|---|---|
| Who sends | Both sides, by themselves | The master, one telegram for all | Everybody, the lowest number first | A device only when asked |
| A device is found by | Its name | Its place in the line | Its number | Its IP address |
| Cabling | Star, through a switch | One after the other | One common cable | Star, through a switch |
| If one cable breaks | Only this device is lost | This device and all behind it | Only this device is lost | Only this device is lost |
| Usual time | 1 to 100 ms | under 1 to 10 ms | 5 to 100 ms | 100 ms and more |

## How a network is described

Each PLC has its own tab with an ordinary program. Only the tab of the leading PLC describes the network, in a cell of its own:

```text
NETWORK Line : PROFINET
  CONTROLLER Filler;
  DEVICE Capper
    Filler.q_bBottleThere => Capper.i_bBottleThere;
    Capper.q_bDone        => Filler.i_bCapDone;
    ONLINE                => Filler.i_bCapperOnline;
  END_DEVICE
END_NETWORK
```

- `Line` is the name of the network. `Filler` and `Capper` are the names of the PLCs, from their `CONFIGURATION`.
- **Each arrow is one signal.** It goes from the left to the right. Both variables need the same type.
- Possible are `BOOL`, numbers, `TIME` and enumerations. Of a list, name one element: `s_aValues[2]`.
- `ONLINE` becomes TRUE while the partner is connected and runs.
- A network has one leading PLC and up to 8 others.

The programs know nothing of the network. For them the signals are ordinary variables.

## If the connection breaks

All received values become 0, and `ONLINE` becomes FALSE. As soon as the partner can be reached, it is connected again by itself.

Your program must be ready for this. Good practice:

- **Work only while the partner is online:** `q_bMotor := t_bStart AND t_bPartnerOnline;`
- **Let 0 be the safe value.** A signal called `q_bAllowed` is better than one called `q_bBlocked`: if the cable breaks, `q_bAllowed` becomes FALSE and the machine stops.
- **Try it.** Press **Unplug cable** and watch the machine.

## Telegram viewer

`CAPTURE Line;` opens it. All network examples show it already.

![Telegram viewer: stations and cables, list, explanation and bytes](img/telegrams.png)

1. **Stations** at the top show each PLC, the state of its connection, and a button to unplug its cable.
2. **Signals** shows all values that are exchanged, and where they stand in the telegram.
3. **The list** shows the telegrams, the newest at the bottom.
4. **The explanation** appears when you click a telegram: what it is for, and each field in it. Click a field to see its bytes, or a byte to see what it means.

| Choice above the list | Shows |
|---|---|
| **Start and changes** | Telegrams with something new. Repetitions with the same values are left out |
| **Only start and alarms** | How the connection is made, and what went wrong |
| **All telegrams** | Everything |

- **Pause** holds the list, so you can read in peace.
- **Find** searches for a name or a word.
- **Save for Wireshark** saves a file for the free program Wireshark, which is used for real networks. There you find the same fields again.

## What is simulated

The telegrams have the real format, byte for byte. They exist only on this page: nothing reaches a real network, and real devices cannot be connected. The travel times are assumed values.
