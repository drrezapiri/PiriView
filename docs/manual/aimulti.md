# 130.4   Assign two channels without changing their meaning

**Tutorial 7 · Prepare two inputs.** Use a separate project and **Batch/Cases/Case_001**. For this demonstration use CT, Signal and Reference only. No engine is needed. The comparison masks in this folder can repeat across subjects, so stop at input mapping.

1. Define required roles ct and signal. Open the two originals. Confirm only the simulated CT as CT. Create a [reviewed fusion](blockchannels.md), using CT as reference. Confirm geometry, then register the combined workspace through Batch.
2. Assign CT to ct and the scalar image to signal. Add Reference on the intended original. Repeat for another case. Save and inspect both channel bindings. Publish the selected originals and reference.
3. In **AI Experiment…**, open the version. Create a separate experiment. In **Preprocessing**, inspect the variable rows. Choose Input for both image roles and Target for the intended labels.

**Expected.** Two input names in the task. Variables are discovered by stable type and name keys in sorted order. Inspect the resulting order before conversion. Swapping the files under unchanged channel names can silently change the research question.

The Local nnU-Net training descriptor admits 1–16 images and 1–16 segmentation targets. The current CT prediction and external import paths are substantially narrower. A multichannel training setup cannot be assumed deployable in the viewer.

[Publish only the reviewed inputs](aipublish.md) · [Define foreground and background](ailabels.md)
