# 60.3   Choose and correct a mask

Work on a copy or save a baseline before changing the anatomy. Display Thoracic and verify the active label and reference before every edit. Aim to reproduce the border of Sides, including both ends.

1. **Manual.** Create separate Right and Left labels. Use [Brush and Eraser](trace.md) to trace and fill on successive slices. Adjust the footprint and check Cor and Sag for gaps. Inspect adjacent slices after [interpolation](tween.md).
2. **Seeded.** Inside an air space start a [slice grow](seedplane.md). Keep the test range bounded to that space. Check the preview for bridges. Use [3D growth](seedvolume.md) for connected regions and add an independent seed for the opposite side.
3. **Smart Seeded 3D.** Compare [Manual and Adaptive](smartcontrols.md) with Free or Compact. Check estimated bounds and seed placement. Inspect several planes before **Accept**. Undo a misplaced seed or discard a leak and start farther inside.
4. **External model.** Import a trusted prediction as Segmentation only against its exact anatomical image. Verify orientation, class definitions, spacing, laterality and omissions. No trained lung model is bundled. The Lung **AI Inference** tab cannot generate this mask.

Use [connected elements](islands.md) to isolate unwanted pieces. Lock labels you want to protect. Inspect any replacement of neighbouring codes. Copying an old mask onto a changed reconstruction without review can alter both numerator and denominator.

[Inspect defects](lungerrors.md) · [Multiple seeds](multiseed.md) · [Protected labels](protect.md)
