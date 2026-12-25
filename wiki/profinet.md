# PROFINET
Industrial Ethernet: devices are found by name, and both sides send by themselves.

Open the example [PROFINET](start:profinet): one PLC fills bottles, the other one screws on the caps. Press **Start**, then try **Unplug cable**.

## Describe the network

```text
NETWORK Line : PROFINET
  CONTROLLER Filler;
  DEVICE Capper (UPDATE := T#16ms, WATCHDOG := 3)
    Filler.q_bBottleThere => Capper.i_bBottleThere;
    Capper.q_bDone        => Filler.i_bCapDone;
    ONLINE                => Filler.i_bCapperOnline;
  END_DEVICE
END_NETWORK
```

| Option | Meaning | Normally |
|---|---|---|
| `UPDATE` | Time between two telegrams: 1, 2, 4, 8 … 512 ms | `T#16ms` |
| `WATCHDOG` | After so many missing telegrams the connection counts as lost | 3 |

## What happens at the start

Choose **Only start and alarms** in the telegram viewer. You see 12 steps:

1. The controller calls into the network: "Who has the name *capper*?" The device answers.
2. The controller gives the device an IP address, and checks that nobody else has it.
3. Both agree on the connection: which data, how often, and when it counts as lost.
4. The device reports that it is ready.

After that, both sides send their data again and again, without being asked. If one telegram gets lost, the next one is already on its way.

## Things to try

- **Unplug the cable.** After `UPDATE` times `WATCHDOG`, here 48 ms, the controller reports an alarm. Then it looks for the device again, once per second.
- **Change `UPDATE` to `T#128ms`** and run the cell. The telegrams come more slowly, and a broken cable is noticed later.
- **Click a telegram with data** and then the bytes on the right. You find the value of every signal.

## Words

| Word | Meaning |
|---|---|
| Controller | The leading PLC |
| Device | The PLC or device that belongs to it |
| MAC address | Fixed number of a network connection, such as 02:00:00:00:00:01 |
| Frame ID | Number that says what kind of telegram it is |
| Watchdog | Watches whether telegrams still arrive |
