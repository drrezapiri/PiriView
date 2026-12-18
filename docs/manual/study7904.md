# 79.4   Pair sources during intake

In **Add Items** a CT series with another image in the same DICOM study can produce a suggested pair. More than one plausible partner blocks automatic selection. A shared study identifier alone does not establish alignment.

1. Use **Separate** if the grouping is wrong. Ctrl-click exactly two image rows. Choose **Pair selected images / Configure fusion…**.

2. Check Base and Overlay, relative anatomy and the mask’s primary reference. Review the fusion draft, adjust alignment only with defensible correspondence, and confirm the pair. Resolve outstanding preview requirements.

3. Check the project’s required order before **Add ready**. The pair uses required role names by position. A second source beyond a single required role defaults to overlay. For explicit control use **Add current workspace…** instead.

![Figure 277. These controls operate on draft proposals. The Ready count is the number of cases that can be added together.](../assets/manual/c-277.png)

Keep an unaligned reconstruction separate. If the project requires two roles, a single-image proposal will not supply both. If a reviewed label belongs to the other layer, correct its reference before saving.

[Register explicitly](study7902.md) · [Correct a saved pair](study8102.md)
