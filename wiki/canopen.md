# CANopen
One common cable for all, and a clear rule who may send first.

Open the example [CANopen](start:canopen): a station fills a tank with a pump. Press **Start**, then unplug the cable of the **tank**.

## Describe the network

```text
NETWORK Water : CANOPEN
  MANAGER Station (BITRATE := 250, CYCLE := T#50ms, HEARTBEAT := T#200ms);
  NODE Pump (ID := 2)
    Station.q_fSetSpeed => Pump.i_fSetSpeed;
    Pump.q_fActSpeed    => Station.i_fPumpSpeed;
    ONLINE              => Station.i_bPumpOnline;
  END_NODE
END_NETWORK
```

| Option | Meaning | Normally |
|---|---|---|
| `BITRATE` | Speed of the cable in kbit/s: 50, 125, 250, 500, 800 or 1000 | 250 |
| `CYCLE` | How often the signals are exchanged, 5 ms to 1 s | `T#50ms` |
| `HEARTBEAT` | Time between two signs of life, 50 ms to 5 s | `T#200ms` |
| `ID` of a node | Its number, 2 to 127. The manager is 1 | the next free one |

One telegram holds only 8 bytes. For each node and direction there are up to 4 telegrams.

## Who may send first?

All nodes hang on the same cable, so only one can send at a time. If two begin at the same moment, the **lower number wins**. It does not even notice that there was another one, and nothing is lost. The loser tries again directly afterwards.

So the most important telegrams get the lowest numbers.

## How it works

1. The manager sets up each node and starts it.
2. In each cycle the manager sends a short telegram, **SYNC**. All nodes then send their values.
3. Each node sends a **heartbeat** regularly. If two of them are missing, it counts as lost.

## Things to try

- **Unplug the tank.** Nobody knows the level any more, so the station stops the pump. Nothing overflows.
- **Unplug both nodes.** A CAN station needs somebody who confirms its telegrams. The viewer reports that nobody does.
- **Set `BITRATE := 50`** and look at the load of the bus in the viewer.

## Words

| Word | Meaning |
|---|---|
| Identifier | Number at the start of each telegram. It says what the telegram holds, and who may send first |
| PDO | Telegram with signals |
| SDO | Telegram with a setting. It is answered |
| Heartbeat | Sign of life |
| EMCY | Error message of a node |
