# 102.2   Read the practice files before import

Open **Blocks/START.txt**. In each of A, B and C there are three compressed NIfTI volumes. The two small JSON files supply label names. Leave them beside the corresponding volumes. Select only the NIfTI files when adding an individual case.

| File in A | Intended role | Check before accepting |
|---|---|---|
| SignalA.nii.gz | Image, channel image | A smooth numerical ramp. Leave CT off. |
| RefA.nii.gz | Segmentation only | Block = 1 and Marker = 2 on SignalA. |
| TestA.nii.gz | Segmentation only | Block = 7 and Marker = 8 on SignalA. |

Repeat with matching letters for B and C. In C the second reader called the larger object **Focus**. Its code remains 7. The name change is intentional. All maps share a 48 × 40 × 12 grid with 1 × 1 × 2 mm spacing.

## Keep the challenges outside the main study

- **Challenges** contains a displaced origin, an ambiguous integer volume and an image without annotations. Use them individually in a disposable project.
- **Channels** supplies two quantitative images of the same synthetic scene and one target map. Use the separate two-channel exercise.
- **Checks.json** gives independent values for the larger object. Marker is a separate control. Exclude it when reproducing those values.

> Do not add the entire tutorial directory recursively. Matching dimensions are deliberately common across cases. Geometry alone cannot identify which reader reviewed which subject.

[Choose the right record for the task](blockstudy.md) · [Create the project and its channel template](blocknew.md)
