# 107.3   Publish and inspect the first version

The new **Dataset versions…** window first shows a Draft. Expand it. Check the three names, image and segmentation counts, selected fields and required dependencies. Hover over the content summary for identifiers.

![Figure 359. The Draft records three selections. Each includes one image, two segmentations and one field.](../assets/manual/b-draft.png)

1. Choose **Publish Draft**. Review the metadata warning and confirm. PiriView verifies the pinned content and copies the required sources into a new version. Keep originals accessible throughout.
2. Select **v1**. Choose **Inspect version…**. Select each case and review image roles, maps, workflow history and checkpoint provenance. Compare against the intended saved records. Historical references need not include every earlier payload.
3. Close the window. Choose **Open Dataset…** and select the Dataset folder. Inspect v1 again. A published portable version should verify from its own copies.

> Privacy. Original medical-image metadata can accompany the selection. Treat the entire folder as sensitive. The Draft saves membership automatically, but portability depends on successful publication.

[Name the Dataset and review target roles](blockroles.md) · [Create v2 while keeping v1 reproducible](blockclone.md)
