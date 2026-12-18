# 130.2   Build a twelve-case teaching project

**Tutorial 6 · Create the input project.** Extract the tutorial ZIP. In **AI/Development** use shape_001 through shape_012 for this interface exercise. Reserve the complete 50-case design for the later split lesson. All intensities here are artificial.

1. Choose **File → Batch Workspace… → New…**. Name the project Signal course. Use one required channel named image. Save the project in a new writable working directory outside the extracted inputs.
2. Use **Add items… → Add files…**. Inside shape_001 choose shape_001_CT.nii.gz and shape_001_Reference.nii.gz together. Keep the matching _labels.json alongside. Choose Image for CT and Segmentation only for Reference. Set the CT as primary reference.
3. Review the [proposal](blockpreview.md), identify the case as shape_001 and retain a distinct patient/group ID. The image represents synthetic CT. Confirm that interpretation only for the CT exercise. Preview, confirm and choose **Add ready**.
4. Repeat for 002–012. Check twelve case parents, each with a single original and a single reference. Open each for review and save any edits through Batch.

**Expected.** A 40 × 40 × 24 file grid, 1 × 1 × 2 mm spacing and two foreground labels. More parents than expected suggests a detached mask. Correct the association before publishing. Do not mix in HeldOut.

[What nnU-Net plans and what you decide](aiintrodata.md) · [Publish only the reviewed inputs](aipublish.md)
