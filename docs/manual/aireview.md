# 148.2   Rehearse review on a known discrepancy

**Tutorial 20 · Inspect a simulated prediction.** Use **Batch/Cases/Case_001**. This exercise starts from files, after the point at which a real prediction would have been accepted. No engine is required.

1. In **File → Open** load Signal as Image and Prediction as **Segmentation only** on Signal. Keep the label JSON alongside it. Read [mask import](readmask.md) if the reference selector is ambiguous.
2. In Segmentation show Core alone. Move from the first positive section to the last. Compare the outline with the image in axial, coronal and sagittal views. In MPR inspect the transition through the ends. Review adjacent native slices wherever a reformat looks discontinuous.
3. Record observations before opening Reference on the same image. Toggle each Core separately, then compare. Never use color alone as the class identifier.

![Figure 471. Educational cross-section through Case_001. Numbers are file columns. The maps repeat through ten sections.](../assets/manual/a-agreement.png)

Expect two missed columns on one side and one extra on the other. If both edges coincide, check that the same map was not selected twice. This constructed discrepancy illustrates boundary review without any claim about a real predictor.

[Inspect every proposed output](aipending.md) · [Correct a copy and retain the original](aiedit.md)
