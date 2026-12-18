# 95.1   Detect a plausible but wrong association

In a disposable project open Case_001_Signal with **Batch/Practice_errors/Wrong_origin.nii.gz**. Choose the segmentation role and point it at Signal. This mask has identical dimensions to the reference, but its x origin is displaced by 120 mm.

![Figure 324. The proposal remains in Error and asks for geometry review or separate import.](../assets/manual/c-324.png)

**Review geometry…** allows inspection of available candidate relationships. Here the deliberate translation moves the structure beyond the intended coverage. Cancel, verify the affine and select Case_001_Reference.nii.gz instead. Preview the corrected draft. Expect the 1,000-position box and a separate Branch. Save and run a new job.

**A harder mistake.** Signal in Case_001 and Alternate/Case_001_Signal have the same size and geometry. The alternate image adds 100 to every sample. Using the correct mask against the alternate would still yield 2,000 mm³ but a mean of 218.5 instead of 118.5. This independent calculation illustrates why geometry cannot establish identity.

Compare file digests, study, phase, role and original landmarks. Never correct a wrong examination by approving a convenient transform.

[Geometry decisions](geometry.md) · [Review queue](study8104.md)
