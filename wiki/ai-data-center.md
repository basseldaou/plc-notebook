# AI Data Center
Keep 1000 kW of computers cool and supplied, and see what the control does when something fails.

Open the example [AI Data Center](start:ai-data-center). It runs by itself.

![Hall with computers, two pumps and fans, and the power supply with generator, grid, battery and computers](img/ai-data-center.png)

## Why a data center needs a PLC

Computers for artificial intelligence turn nearly all their power into heat. Air alone cannot carry so much away, so water flows directly to the chips. Two things must never be missing:

- **Water:** without it, the chips are too hot after a few seconds.
- **Power:** a training runs for weeks. A gap of a tenth of a second stops everything.

That is why the important parts exist twice, and a control decides at once which of them works.

## The cooling

| Part | What it does |
|---|---|
| **Pumps** | One works, the other one waits. If the first one fails, the second one takes over |
| **Cold water** | Goes to the computers with about 30 °C. That is enough, because the chips are much hotter |
| **Warm water** | Comes back with about 40 °C |
| **Fans outside** | Cool the water with outdoor air. They turn as fast as necessary |

From 80 °C on, the control lets the computers work less, so that they produce less heat. At 95 °C it switches them off.

## The power

| Source | When |
|---|---|
| **Grid** | Normally |
| **Battery** | At once, when the grid fails. Also for the jumps of the load |
| **Generator** | After 8 seconds, when the grid does not come back |

**Why the load jumps:** in a training, all computers calculate at the same time, and then exchange their results at the same time. So the power of the whole hall goes up and down every few seconds. This is hard for the grid. The battery takes the jumps, and the grid sees a calm load.

## Make something fail

Guess first, then press the switch and watch.

| Switch | What happens |
|---|---|
| **Pump 1 fails** | The water stops for about 2 seconds, then pump 2 works. Switch the failure off again and press **Reset** |
| **Both pumps fail** | The computers may only save their results. After about half a minute the chips reach 95 °C, and everything is switched off |
| **Grid fails** | The battery takes over without a gap. After 8 seconds the generator works |
| **Grid fails** and **Generator does not start** | The battery lasts for about 40 seconds of computing. Below 30 % the computers only save their results |
| **Battery smooths the jumps** off | In the curve *Power in kW*, the grid now has to follow every jump |

**The hardest case:** set **Outdoor temperature** to 40 °C and **Computing** to 100 %, and switch **Training** off. Wait half a minute, then let pump 1 fail. The chips are already hot, so the pause of 2 seconds is too long: the control slows the computers down until the water flows again.

## Change the control

The third cell is the control program. Three tasks to try:

1. The PLC waits 1.5 seconds before it believes that a pump has failed. Find `PT := T#1s500ms` in both lines and write `T#5s`. How hot do the chips get?
2. Let both pumps run at half speed all the time. Is the water still missing when one fails?
3. In the part about smoothing, change `6.0` to `20.0`. The grid gets calmer. What does the battery have to do for it?

Use the [signal viewer](signals#signal-viewer) at the end of the example to measure the times.

## What is simulated

The hall is smaller and heats up faster than a real one, and the battery is small, so that you do not have to wait. The values are plausible, but they belong to no real plant. A real data center has many such halls, more reserves, and separate protection that works without the PLC.
