# 9.4   Resolve an import warning

Repeat [the Offset exercise](geometry.md) with Thorax as **Image** and Offset as **Segmentation only**. In the synthetic test, attempting to prepare the unresolved pair produces this warning. Dismiss it and return to the list.

![Figure 24. The import stops before changing the workspace. Offset is deliberately displaced by 400 mm. Reject it.](../assets/manual/reject.png)

## Review a real disagreement

1. Check the original export, case identifier, component and intended reference. A suggestion can use source information or a matching filename identifier with compatible geometry. Several plausible targets need a manual choice. Identical dimensions are insufficient.
2. If **Review geometry…** is offered, select **Original segmentation — retain original geometry**, then **Preview selected against source image…**. Inspect the same asymmetric landmarks on several slices in each plane.
3. Preview any proposed correction separately. A proposed axis swap is a hypothesis. The preview does not accept it. Choose **Use selected option** only for a verified mapping. Otherwise cancel, use **Independent segmentation view** or obtain a corrected export.
4. For this test replace Offset with Regions, review again and check [the matching overlay](preview.md). Verify both foci, including their first and last slices.

## When preparation fails

Check for missing data files, unsupported encoding, malformed geometry or invalid labels. A labelmap needs a spatial volume and integer labels, with zero for background and up to 4,096 nonzero labels. Continuous probabilities belong in an image. Complex data, overlapping layered masks, DICOM SEG and RTSTRUCT require another supported representation. Do not simply cast probabilities to integers.

**Cancel** during preparation requests a stop. Wait for the worker. Cancelling preview returns to review. Decode failure leaves the live workspace unchanged. Isolate a failing row with **Ignore**, then prepare only the verified subset.

[Share one mask](associations.md) · [Format checklist](formats.md)
