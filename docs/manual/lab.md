# 15.2   Set up the practice field

Extract the entire tutorial ZIP. Keep **Lab** and its label JSON files together. Use a fresh Standard Viewer workspace. Save any existing work before replacing it.

1. Press **Ctrl+O → Add files…**. In Lab choose **Field.nii.gz** as **Image**. Leave **Confirm CT modality** clear. These synthetic values have no calibrated unit.
2. For the **reference setup**, also choose **Truth.nii.gz** as **Segmentation only** against Field. To reproduce the two-mask example add **Shift.nii.gz** against Field as well. For the **empty setup**, load only Field and use **+ New segmentation** then **+ New label** to create Growth and Isolate.
3. Review the assignments, check the review box and choose **Prepare and preview…**. Check orientation and overlap. Confirm **Replace workspace** only in the empty session. Select **Ax** and image **17/33**, Slab Off. Try WL 80 and WW 320.

![Figure 60. Only Field supplies intensities. Truth supplies integer codes at corresponding physical locations.](../assets/manual/labroles.png)

| Look on image 17 | What to expect |
|---|---|
| Across the top | Ramp, Sphere and Satellite. The round objects both have value 100. |
| Lower left | Repair contains a notch, a cavity, a spur and two small separate pieces. |
| Lower right | A textured Target joins Neighbour through a thin bridge in the image. Their reference codes differ. |

Each position is 1 × 1 × 2 mm. Shape alone cannot prove correspondence. Check the same landmarks in all planes. If they disagree, cancel and [check the geometry](matching.md). Save a clean project before trying [the editing tools](tree.md).
