# 135.3   Follow the values through conversion

1. PiriView materializes the [raw files](airaw.md) and maps foreground masks into integer class values. It keeps original case membership for splitting. Adjacent integer labels represent distinct categories.
2. nnU-Net characterizes the dataset, records a fingerprint and writes plans. Inspect **dataset_fingerprint.json** and the plans JSON under the prepared dataset when present. The selected configuration determines the representation to be generated.
3. The framework can crop unused borders, transpose axes, normalize intensities and resample. A voxel index on this grid need not identify the same location in the original. Class-aware handling avoids treating label 2 as twice label 1.
4. Prepared arrays and properties support repeated patch extraction. **splits_final.json** associates staged sample IDs with training and validation. Preserve the mapping to source cases.

**Worked example.** With mean 80 and standard deviation 20 over the normalization region, an intensity of 110 becomes (110 − 80) / 20 = 1.5. A value of 60 becomes −1. These numbers are dimensionless. They are unsuitable for reporting native CT attenuation. Region, background handling and protection against very small variance belong to the effective plan.

The generated channel names request z-score handling. Do not infer the upstream CT intensity-clipping recipe from the modality of the source image. Compare intensities in the original image when reviewing a restored prediction.

[Prepare the first experiment](aiprepstep.md) · [Reuse preparation or request another revision](aireuse.md)
