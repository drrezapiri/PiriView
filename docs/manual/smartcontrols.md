# 19.1   Set up Smart Seeded 3D

Open **Segmentation → Semi-automatic → Seeded grow · 3D**. Two independent choices determine which voxels can join. **Threshold** sets acceptable intensities. **Growth** determines whether a local shape model also constrains the region. Both use image measurements. No trained model is involved.

![Figure 75. Adaptive and Compact active. The left controls set sampling and growth. The list and buttons manage a pending result.](../assets/manual/seedpanel.png)

**Manual** uses your common interval. **Adaptive from seed** estimates one interval per seed. **Free** follows connected eligible voxels. **Compact / near-spherical** can exclude eligible voxels when local shape or boundary evidence opposes growth. **Shape strength** is visible in Compact.

Start with **Preview before Apply** checked. Turning it off makes a click an immediate single-seed edit. Changes to Threshold mode, Growth mode and the preview preference are remembered. The initial combination is Manual and Free with preview on. Inspect the current state before clicking on another case. A saved preference does not restore pending seeds.

Use a native scalar source for the four-way comparison. A supported fusion can use Manual plus Free with its enabled source ranges. Adaptive or Compact requires the original image. A derived plane with a non-native footprint is unsuitable for a Smart preview. Return to the original, edit there and review the mapped overlay.

[Estimate an interval](estimate.md) · [Compare modes](fourways.md) · [Manage seeds](multiseed.md)
