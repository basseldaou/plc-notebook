# EtherCAT
One telegram runs through all devices, and each one takes out its data on the way.

Open the example [EtherCAT](start:ethercat): a master and two drives wind paper from one roll to the other. Press **Start** and wait until the rolls turn.

## Describe the network

```text
NETWORK Web : ETHERCAT
  MASTER Winder (CYCLE := T#10ms);
  SLAVE Unwinder (WATCHDOG := T#100ms)
    Winder.q_fSetSpeed   => Unwinder.i_fSetSpeed;
    Unwinder.q_fActSpeed => Winder.i_fUnwindSpeed;
    ONLINE               => Winder.i_bUnwindOnline;
  END_SLAVE
END_NETWORK
```

| Option | Meaning | Normally |
|---|---|---|
| `CYCLE` of the master | Time between two telegrams, 1 to 100 ms | `T#10ms` |
| `WATCHDOG` of a slave | A slave without data for this long works with 0. Longer than two cycles | `T#100ms` |

**The order counts.** The slaves are connected one after the other, as you write them.

## How it works

Think of a train that does not stop: the telegram leaves the master and runs through all slaves. Each slave takes its data out and puts its own data in while the train passes. The last one sends it back.

Each slave also adds to a counter in the telegram, the **working counter**. If the number is too low when the telegram returns, the master knows in the same cycle that a slave is missing.

At the start, each slave goes through four states:

| State | Meaning |
|---|---|
| INIT | Nothing is set up yet |
| PRE-OP | The slave can be set up |
| SAFE-OP | It sends data, but its outputs stay off |
| OP | Everything works |

## Things to try

- **Unplug the rewinder.** It is the last one, so only this one is lost. The master stops both drives, and the paper stays whole.
- **Unplug the unwinder.** Now the rewinder is lost as well, because it is behind it.
- **Click a telegram.** It holds the data of both drives.
