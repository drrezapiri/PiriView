# 116.4   Investigate unavailable boundary measurements

Start with the exact unavailable reason. A resource limit and an empty mask require different responses. Check the [case result](blockempty.md) and both label assignments first.

| Recorded reason | Next check |
|---|---|
| one_surface_absent | Verify that both mapped labels contain the intended foreground. |
| both_empty_no_surfaces | Check whether a double absence is expected and retain the count. |
| spatial_relationship_not_validated | Inspect the saved geometry and alignment evidence. |
| numeric_overflow | Review spacing, origins and the physical transform for invalid or extreme values. |
| resource_limit | Determine whether the entire pair or only the surface stage lacks a result. |

The comparison uses bounded memory and search work. Even with adequate memory the surface calculation allows at most two million combined centres. Sample and memory budgets can reduce this. Search limits include 64 million candidate distance pairs and four million node visits.

A boundary limit can leave valid voxel overlap results. Keep those rows and disclose the missing surface results. Splitting a mask creates new boundaries. Smoothing or downsampling changes the object under study. If a separate analysis is justified, preserve the original and describe the new method.

[Explain a perfect Surface Dice with imperfect overlap](blocksurface.md) · [Give each eligible case equal weight](blockmacro.md)
