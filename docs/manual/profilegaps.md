# 51.4   Explain gaps and spikes in a profile

Compare **AortaMask** and **FocalMask** in their own cases, using the same straight 96 mm trunk. Select Lumen in each and enable the graph. The ideal waist is identical. Aorta contains additional connected branches above and below it.

![Figure 194. The simple neck and the branched trunk. The extra peaks on the right arise from labelled side branches intersecting the plane.](../assets/manual/v-spikes.png)

The sampler spaces stations uniformly, endpoints included, about 1 mm apart up to 2,049 stations. The 96 mm reference uses 97. Sampling can miss an extremum between stations. Click nearby and inspect a series of sections. The graph uses the physical label, independent of display zoom, CPR angle, window and slab.

A missing centre, ambiguous component, clipped coverage or excessive work can leave a gap. Hover to inspect **Invalid** and the reason. The search grows its own local field up to a 512 mm radius. The section calculation is bounded to two million candidate cells and 200,000 active cells. Magnifying the image cannot fill missing data.

The profile has a 60-second processing budget. A hatched remainder is uncalculated. Never replace a gap with zero. Shorten the path, check label coverage and rerun. A changed label or geometry invalidates the old computation.

[Review image and label](correspond.md) · [Troubleshoot](routecare.md)
