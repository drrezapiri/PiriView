# 10.8   Check a coordinate relationship

A coordinate link tells the viewer that two sources already agree in patient space. It performs no registration. An incorrect declaration can also put a shared mask or crosshair in the wrong place.

![Figure 33. Two CT sources cannot use this PET/CT declaration. Use independent comparison or review their alignment in Fusion.](../assets/manual/links.png)

1. Select the source cell. Open **Sync settings → Coordinate links…** and choose the intended displayed peer in **Link with**. Check the reason shown. A validated shared PET/CT frame needs no manual assumption.
2. Only for a supported pair whose coordinates you have independently verified, check **These series are already aligned in patient coordinates**, then **Link coordinates**. Close the dialog. For scrolling, include both views and enable Sync.
3. To withdraw a declaration, return to that pair and choose **Remove link**. Recheck all dependent displays. Verify links again after reopening or replacing a study.

## What can follow?

A repeated series can follow the same slice. Different sources require a supported coordinate relationship. A validated PET/CT pair can follow physical positions. An exact reviewed fusion pair can also qualify for scrolling. This does not grant every source in the study the same relationship.

Inspect each member's tooltip. Parallel planes and overlapping coverage matter. A reversed stack can run in the other direction. There may be no corresponding plane outside the common field. A hidden cell retains state but cannot demonstrate linked motion.

**Crosshair** and **Locator planes** work separately from the chain. They can relate different orientations when geometry permits. For an incompatible relationship use side-by-side views. Do not approve a link to silence a warning.

[Follow a point](planes.md) · [Align a pair](alignment.md) · [Review dependencies](associations.md)
