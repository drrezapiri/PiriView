# 12.2   Review and create a fusion

**Continue Exercise 7.** You should see the two filenames above three previews. The CT remains fixed. Fusion draws the other image at corresponding CT positions. Registration is the separate task of determining that correspondence. PiriView provides a coordinate-based starting point and manual adjustment. It does not automatically find matching anatomy.

1. Set **CT level** to −250 and **CT width** to 1500. For **Overlay mapping** choose **Scalar / material · sequential**. Set **Min** to 0 and **Max** to 8, then **Apply**. Enable **Show fused overlay**. Start at about half opacity.

![Figure 40. The preview uses the CT grid. The two signal peaks sit over the foci. The review box is still clear, so Add fused series is disabled.](../assets/manual/pairing.png)

2. Scroll in each preview. Use Ctrl+wheel to enlarge and drag with the middle button to pan. Compare several landmarks at different depths and check the coverage. For this pair try the [reversible shift](alignment.md) and reset it.
3. When satisfied tick **I have reviewed and accept this fused-image alignment**. Choose **Add fused series**. Select a cell and double-click the new entry. Check axial images 33 and 35.

If the peaks are displaced, cancel and check the pair. A visually pleasing overlay can still be wrong. Reopen Fusion if a source changed. Keep the original scalar images available.

[Adjust the layers](mapping.md) · [Review the warning](paircare.md)
