# 116.3   Explain a perfect Surface Dice with imperfect overlap

For tolerance t, sum the areas of all reference faces whose nearest comparison centre is at most t away. Add qualifying comparison areas in reverse. Divide by the total area of both surfaces.

| Pair | Total area | At 0 mm | At 1 mm | At 2 mm |
|---|---|---|---|---|
| A | 896 mm² | 0.571429 | 0.678571 | 1 |
| B | 224 mm² | 1 | 1 | 1 |
| C | 160 mm² | 0.600000 | 0.750000 | 1 |

A contributes 512 mm² at zero and 608 mm² at 1 mm. Its 1 mm result is 608 / 896. At 2 mm all faces qualify, but only 256 of its 320 reference voxels are shared. Its overlap Dice remains 0.8.

C has only half the reference volume. A 2 mm tolerance still accepts its entire boundary. Report the tolerance and a volume or overlap measure alongside Surface Dice. Always retain the effective pair setting.

Compare these values with **surface_dice** in **Blocks/Checks.json**. The tutorial generator independently enumerates the faces of the small practice boxes and checks both directions.

[Read HD100 and HD95 and check ASD availability](blockhd.md) · [Investigate unavailable boundary measurements](blocklimits.md)
