# 85.3   Understand what is being sampled

A quantitative calculation starts from the saved label grid. Each selected label supplies region positions. Each checked role supplies decoded scalar values. A label with two source roles generates two source–region combinations. Adding their volumes would count the same anatomy twice.

1. On the original grid use the selected native positions. For a reviewed relationship to another scalar grid, physical positions are mapped to that source and sampled linearly. A different field of view can leave positions uncovered.

2. Compare **Region positions**, **Covered samples**, **Finite samples**, **Excluded samples** and **Uncovered positions**. A missing sample is not a value of zero. Inspect metric-specific coverage requirements before reporting physical volumes or intensity summaries.

3. Confirm import scaling and declared units. Window/level, fusion opacity and colour do not change the calculation. Filtering defines an additional subset.

**Example.** In Case_001, 1,000 positions have 2 mm³ each. Core covers x = 5…14, y = 7…16, z = 4…13. Using the three midpoint indices, mean Signal = 1 + 9.5 + 2 × 11.5 + 10 × 8.5 = 118.5. Multiplying the voxel count by physical size gives 2,000 mm³.

[Sampling details](statinputs.md) · [Metric crosswalk](study8604.md)
