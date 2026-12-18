# 110.2   Measure a single native plane

Keep the same sources and labels. Select **Specified native slice**. Choose **Axial** and set **First slice** to 6. Run again and export this new job. Read the Scope field.

![Figure 370. Slice 6 means the sixth native mask plane in each selected case.](../assets/manual/b-single.png)

| Orientation | Index along | Plane area per pixel here |
|---|---|---|
| Axial | Mask planes, z | 1 × 1 = 1 mm² |
| Coronal | Mask rows, y | 1 × 2 = 2 mm² |
| Sagittal | Mask columns, x | 1 × 2 = 2 mm² |

For A the sixth plane has z = 5. Expect 80 positions, 80 mm² and mean 111.5. B contributes 20 positions at mean 205 and C contributes 16 at 304.5. Request **Area** to see a physical slice measure. A volume-only measurement can be unavailable.

Use indices starting at 1. The input permits up to 100,000, but the selected axis must contain the requested position in each case. Equal indices across different studies need not identify matching anatomy.

[Verify the whole-volume results](blockwhole.md) · [Read one stack and its individual slices](blockstack.md)
