# 10.2   Separate display from calibration

A modality describes the source. A calibration declares what numbers mean for a particular calculation. A display range maps those numbers to colours. Keep these decisions separate.

Right-click an original series and select **Quantitative calibration…**. Inspect the source name and **Original pixel values**. The options depend on the source. For the practice data use **Cancel**. The artificial values cannot support a physiological declaration.

![Figure 27. The review starts with the selected source. Scroll for supporting evidence and confirmation. A blank entry is no evidence of calibration.](../assets/manual/calibrate.png)

## What the choices mean

- **Unknown / clear declaration** removes a manual declaration. Use this when the evidence is insufficient. Check the source's own metadata separately.
- **Verified CT HU** requires verified original Hounsfield units. A CT-like appearance, a display preset and a CT role during import cannot establish these units.
- **Verified source SUVbw** means the source already contains standardized uptake values normalized by body weight. Avoid applying a second conversion.
- **PET activity: Bq/mL → SUVbw** requires verified static, attenuation- and decay-corrected activity. Check weight in kg, net administered dose in MBq, half-life in seconds and the pixel decay reference. For **START** use seconds from injection to the image reference. For **ADMIN** use zero.

Confirm the tracer and record evidence without identifiers. Select **Verified** and accept only when the inputs are established. Recheck the quantitative output and units. This declaration leaves the source array intact. Never infer a dose or time from image brightness, or apply this conversion to arbitrary counts or dynamic data.

[Inspect a point](sampling.md) · [PET display](pet.md) · [Stored image values](singlemap.md)
