# 137.1   Choose a training-time policy

Augmentation constructs related samples during a fit. The published image and reference remain available in their native form. The validation and independent test sets should represent the intended evaluation conditions.

![Figure 447. The Augmentation view shows the saved snapshot and the policy that will supply transformations.](../assets/manual/a-augnav.png)

**Engine default** delegates to the trainer. Stock nnU-Net training can include rotations and scaling, mirroring on permitted axes, Gaussian noise and blur, brightness, contrast, simulated low resolution and gamma changes. Probabilities, axes and anisotropy treatment depend on the plan and trainer version. Read **Details** and keep the effective summary. Values in the custom editor describe a different policy.

**None** removes the stochastic augmentation stack. Required patch handling, conversion and formatting still occur. **Custom recipe** uses the enabled operations in the experiment. An empty custom list supplies no random transformations. The custom list does not offer a free-form deformation field, an elastic-warp editor or an independent mirror-axis selector.

Mirroring a laterality-specific reference without a class remapping can change its meaning. Review the anatomical assumptions of the selected trainer before adopting its defaults.

[Recognize framework-owned parameters](aifixed.md) · [See what must move with the target](aishowaug.md)
