# 18.1   Grow one connected region

**Exercise 6 · Separate equally bright objects.** Use empty Isolate on [Field](lab.md), axial 17. The last threshold selected two circles. A seed adds another requirement. A path of eligible neighbours must connect a position to the starting point.

1. Choose **Semi-automatic → Seeded grow · 2D**. Enter 98 to 102, **Add**, **Connectivity → 4 (edges)**, **Min. contacts** 1 and **Max. area** 100 cm².
2. Activate **Pick seed**. Click the larger circle near **Row 23, Col 43**. The click applies one edit. Expect 317 pixels or 3.17 cm². Check the adjacent slices. They should be empty.
3. Click inside the smaller circle to add a second component. Undo that click, then undo the first. Toggle Pick seed off before ordinary pointing.

![Figure 72. The larger component alone passes the path test from the clicked seed. The smaller circle still reads 100.](../assets/manual/seedflat.png)

## How a path can break

Four neighbours share an edge. **8 (+ corners)** admits diagonal steps. **Min. contacts** requires a fixed number of eligible neighbours at a candidate, independent of how many have already grown. The valid seed itself is exempt from this support count. Increase it to reject narrow links, at the risk of losing thin edges.

The seed must be in bounds, finite, within range and permitted. An image edge supplies no extra neighbours. If the seed fails, check the value and selected label. If a valid object stops early, inspect connectivity, contacts and the area cap.

[One seed through many planes](seedvolume.md) · [Global test](rangecheck.md)
