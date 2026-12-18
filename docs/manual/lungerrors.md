# 60.4   Reject a plausible wrong outline

Make two throwaway cases. Substitute **Offset**, then **Repair** for Sides. Keep Thoracic and Signal. Preserve the originals.

1. Inspect Offset on Thoracic at image 29. The array size and label counts match Sides, but its first centre is 9 mm farther left. Check the crescents along both lateral margins. Reject this placement and recover the original Sides.
2. For Repair, apply both labels with cropping off. Inspect the masked view. Look through the full stack, especially from image 41 onward.

![Figure 214. Offset over the original anatomy. Repair after masking leaves a hole and includes a central bridge.](../assets/manual/l-bad.png)

3. Repeat [generation at 20](lungmake.md) with Repair only as an error demonstration. Expect 2,975 of 67,293, or 4.4210%. Missing superior slices and an internal hole remove samples. Added tissue can admit real zeros.
4. Compare with 3,565 of 80,072 for Sides. The percentages look close despite a difference of 12,779 positions. Restore Sides or correct the source outline, then create a fresh masked pair and regenerate.

A defect-class hole may be a genuine high map value. A hole in the anatomical mask excludes that location entirely. Filling one does not repair the other.

[Apply a mask](lungmask.md) · [Validity](validity.md) · [Repair labels](cavities.md)
