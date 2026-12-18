# 31.3   Hold the data fixed and change its colours

**3D exercise 16 · Make two renderings comparable.** Keep the [Stage Gradient surface](spectrum.md), camera and labels fixed. Start at 0–120 and Rainbow.

1. Enter 40 and 80 as the bounds. Read both ends of the legend. Values 22 and 35 now share the low endpoint. Values 90 and 99 share the high endpoint. The data still span 0–120.
2. Restore 0–120. Change only the map to **Hot**. Compare the same two targets. Try **Grayscale** and **Inverse Gray** for opposite brightness orders. There is no general reverse switch.

![Figure 131. Rainbow at 40–80, then Hot at 0–120. Compare the numbers on the legends before comparing colours.](../assets/manual/z-colours.png)

3. Switch Source off and back on. A reference image starts from its supplied level ± half width. In this example the initial snapshot supplied −150 to 250. A fused source starts from its recorded range and map. These bounds need not match the selected voxels. Re-enter 0 and 120 after changing source.

Keep minimum below maximum. Enter a wider maximum first when moving the entire span up. Invalid pairs revert. A different source such as [Flow](paired.md) changes the values being sampled. Changing the palette or limits only remaps them.

**Across subjects** match quantity, calibration, registration review, label definition, mode, mesh settings, range, map, opacity, resolution, clipping, camera and illumination conditions. Use a visible legend and report saturation. Colours alone cannot establish equal numerical values. [Compare measurements](unchanged.md)
