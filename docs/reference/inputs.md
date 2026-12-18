# Practice files for the viewer exercises

Keep the original [four volumes and label companions](case.md) together. Study contains the DICOM examples. The artificial DICOM objects test particular reading behaviours. They have no clinical or scanner provenance. Extract them before opening and preserve filenames when moving projects.

| Folder | Contents and independent checks |
| --- | --- |
| Study/Base | 25 greyscale CT files. 241 × 201 per plane. Spacing 1 × 1 × 2 mm. Stored values have an offset of 1,000. |
| Study/Second | 25 losslessly compressed CT files. The added signal equals 80 times the original Signal field rounded to whole stored increments. |
| Study/Tracer | One enhanced PET object, 13 frames of 121 × 101. Spacing 2 × 2 × 4 mm. Multiply the stored pixel by 0.125. The Bq/mL tag is artificial. |

## Keep three practice projects

1. **Study** for [series comparison](../manual/compare.md), [linked scrolling](../manual/linked.md), [CT with CT](../manual/ctpair.md) and [PET with CT](../manual/petpair.md). All three series span −24 to +24 mm. Original CT filenames run in descending physical position.
2. **Viewer** for [Thorax and Signal](../manual/pairing.md), [MPR](../manual/planes.md) and [region measurements](../manual/square.md). Use separate files for the original Quick Start with Regions and for this two-image exercise.
3. **Lab** for [segmentation](../manual/lab.md) and [Statistics](../manual/runstats.md). Use Field with Truth. Add Shift for overlap checks.

The ZIP includes a generator, instructions, checksums and **Reference.json**. Array indices there start at zero. Image, Row and Col in PiriView start at one.

[Import the study](../manual/study.md) · [Check a single point](../manual/sampling.md)
