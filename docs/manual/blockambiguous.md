# 103.4   Resolve an ambiguous role or displaced grid

**Exercise · Recognize when to stop.** Use a separate practice project. Select **Challenges/Ambiguous.nii.gz** and SignalA. Ambiguous contains the reference codes without a label sidecar. A small set of integers could describe a scalar image or a labelmap.

1. Inspect the logical source. An integer file that can be a mask and has at most 32 unique values can require **Choose role…**. Select **Segmentation only** for this known mask. Choose SignalA and preview it.
2. To study a mask independently choose **Standalone / native grid** instead. A segmentation-only item preserves its grid but lacks a scalar image for intensity measurements. Do not assign a convenient unrelated scan.
3. Close the draft without adding it. In a fresh draft pair SignalA with **Challenges/Displaced.nii.gz**. Select the mask source, then **Review geometry…**. Compare the origin and coverage with the [import geometry checks](geometry.md).

## Explain the failure

The shifted file has the same 48 columns and the same codes. Its origin differs by 65 mm along the first file axis. A field only 48 mm wide cannot overlap its counterpart after that shift. Recheck the source pair, orientation and transform before any correction.

> Stop at the mismatch. Close this challenge without adding it. A known matching RefA is available. The exercise tests whether an incorrect reference is recognized before analysis.

[Add ready proposals and recover partial imports](blockcommit.md) · [Bind two original images to one case](blockchannels.md)
