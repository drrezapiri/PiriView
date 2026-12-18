# 37.2   Choose a vascular practice case

Extract the complete tutorial ZIP. In **Vascular**, each folder contains an image named for the folder and a matching **Mask** file. Both end in .nii.gz. Keep the label JSON alongside the mask. Only open one example at a time. Several grids are identical, so grid equality alone cannot identify the right vessel.

| Folder | Intended geometry | Axis length |
| --- | --- | --- |
| Straight | Radius 5 mm | 96 mm |
| Oblique | Same radius, tilted | 80 mm |
| Curve | One bend, radius 4 mm | 103.045 mm |
| Tortuous | Two waves, radius 3 mm | 134.632 mm |
| Focal | Radius 5 to 3 to 5 mm | 96 mm |
| Aorta | Same neck plus five branches and a bright wall patch | Trunk 96 mm |
| Long | Radius tapers from 6 to 3 mm over 180 mm | 570 mm |

**Routes.csv** gives zero-based file indices i, j, k and positions in millimetres. Positive L, P, S point left, posterior and superior. Distance restarts for each route. Radius, diameter and area describe the isolated tube away from junctions and end caps. The CSV is a reference for placement, with no route importer.

For the small volumes the centre is (64, 64, 104), spacing 0.5 mm. Position in mm equals (index − centre) × spacing. Thus k = 104 is S = 0 and **Image 105/209**. Long uses (80, 72, 200) and 0.8 × 0.8 × 1.5 mm.

**Checks.json** records NIfTI RAS affines. Negate the first two physical axes to compare with LPS. The root generator and SHA256SUMS_VASC cover the complete collection. Intensities are artificial.

[Open the files](enterartery.md) · [Independent checks](comparearea.md)
