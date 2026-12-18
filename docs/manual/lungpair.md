# 57.1   Assign the numerical layers

**Lung exercise 2 · Build a pair.** Continue [exercise 1](lungstart.md) after importing Thoracic, Signal and Sides. Use the original images.

1. In **Volume Selection** select **Separate volumes**. Open **Background** and choose Thoracic. Choose Signal under **Overlay**. Check both names before continuing.
2. Click **Load Volumes**. This opens a Fusion review for the pair. Set **Series name** to Review Signal. Follow [exercise 4](lungreview.md) to review and accept the matched example.
3. Verify the 1+2 arrangement. View 1 combines both images. Views 2 and 3 show the numerical inputs. All three here have 57 axial slices.

![Figure 205. Independent sources on the left. The alternative on the right selects an existing pair by its series name.](../assets/manual/l-roles.png)

Only a CT is offered for Background. The second image must be distinct and scalar. Another CT is possible. A fusion, segmentation, RTSTRUCT or RGB image cannot serve as that layer. A CT accidentally chosen as the overlay will classify CT values even if the display looks plausible.

If loading fails, check the selected radio button, both lists and **Confirm CT modality** during import. Never relabel a quantitative map as CT to force eligibility.

[Existing pair](reusepair.md) · [Other CT pairs](ctpair.md) · [Import roles](lungimport.md)
