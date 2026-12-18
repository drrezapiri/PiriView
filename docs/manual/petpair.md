# 12.7   Compare PET and CT

**Alternative exercise · PET with CT.** Use Study again. First view the two originals [side by side](linked.md) to understand their different spacings. Open **Fusion settings → Create fused image…**.

![Figure 46. Choose Practice base for CT and Practice tracer as the overlay. PT is the DICOM modality for the tracer.](../assets/manual/petct.png)

1. Set the CT level and width to −250 and 1500. Choose **PET uptake**, **Hot**, **Min** 0 and **Max** 8. Click **Apply**. Start with about 50% overlay opacity.
2. Scroll through the centre. Inspect axial image 13, then 15. Check coverage in the other two previews before accepting.

![Figure 47. The PET source uses a coarser grid. Low values fade away so the CT remains visible.](../assets/manual/petct-view.png)

3. Confirm the alignment and select **Add fused series**. Compare the fused cell with the original PET. Overlay values are interpolated onto CT points. Coarser samples need not reproduce the original peak at every CT pixel.

If the foci look uniformly bright, recheck Max. If positions disagree, restore the original coordinates and recheck the selected sources. This artificial example carries a Bq/mL tag. No SUV is supplied.

[Layer controls](mapping.md) · [Quantitative comparison](pairedroi.md)
