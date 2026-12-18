# 79.2   Give each source a stable role

**Batch exercise 7 · Bind by meaning.** Continue with Two sources and the open **Register current workspace as one case** form.

1. Set **Case name** to Case_001 and **Patient / group ID (optional)** to Study_A. Read each **Channel —** description. Type ct beside CT and signal beside Signal even if the form lists Signal first.

2. Verify **Template reference image**. It anchors a new target template where defined. It does not remap an existing mask. Choose **Continue**.

3. Check the case. In **Statistics… → Statistics…**, use both roles, Reference and Core. Choose Whole volume, Mean and Volume as in [exercise 12](study8603.md). Run and export.

![Figure 275. The descriptors beside the editable names identify the sources. The values in these fields become the calculation roles.](../assets/manual/c-275.png)

**Check.** Core volume is 2,000 mm³ on both rows. Signal mean is 118.5 and CT mean is 2 × 118.5 − 850 = −613. If reversed, check source bindings before interpreting any output. Re-register correctly in a clean project when necessary.

[Ordering and ranges](study7903.md) · [Source checks](study8801.md)
