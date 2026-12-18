# 130.5   Define foreground and background

**Tutorial 8 · Define the learning target.** Use an open shape case with Reference. If drawing from scratch, follow [Create and inspect masks](labelmaps.md) and [paint and erase](trace.md).

1. Inspect Core and Branch individually on all occupied slices. Background is zero. Keep stable names across cases even when a structure is genuinely absent.
2. In the experiment task editor choose Input for image. Choose Target for Branch and Core. Leave unrelated variables at Ignore. A single target produces a binary task. Multiple targets produce a multiclass map.
3. Compare the selected target order with the original label dictionary. For the teaching maps, original Core = 1 and Branch = 2. Selecting Branch then Core writes Branch = 1 and Core = 2 in the training map.

**Check by name.** Every selected name must identify exactly one segmentation in each case. A second map with the same label can make the selection ambiguous. Select the intended content when publishing. Selected targets can come from distinct maps only when aligned and mutually exclusive.

Overlapping foreground at one voxel is refused. Decide a consistent annotation rule and correct the source. When training only a subset, unselected structures can fall outside the foreground definition. Never use Ignore to disguise unreviewed voxels as confirmed background.

[Assign two channels without changing their meaning](aimulti.md) · [Recognize unusable training cases](aiexclusions.md)
