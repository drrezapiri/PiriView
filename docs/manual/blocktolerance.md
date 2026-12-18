# 114.5   Choose a surface tolerance in millimetres

Below the case table set **Surface Dice tolerance for this run** to **1.000 mm**. The accepted range is 0–1,000 mm with three decimal places. A distance exactly on the threshold qualifies. Zero requires coincident face centres.

![Figure 386. Demonstration only. Block has a 2 mm override while Marker inherits the run value.](../assets/manual/b-override.png)

To reproduce the answer key, restore **Use run tolerance** for every row. An explicit zero remains fixed even when you change the run value. Check the effective tolerance on each result.

## Sensitivity exercise

1. Keep all label mappings and run at 1 mm. Record the time and group names.
2. Run the same comparison at 0 mm and 2 mm. Keep each result. Compare [the three Surface Dice columns](blocksurface.md) in the exercise.
3. Check Dice and HD95 across these runs. Only the tolerance-dependent measure changes for a fixed pair.

Decide on a tolerance from the intended study question before assessing results. Mixed effective tolerances produce separate Surface Dice summary rows.

[Check every pair before calculating](blockgroup.md) · [Select the outputs and start the comparison](blockreport.md)
