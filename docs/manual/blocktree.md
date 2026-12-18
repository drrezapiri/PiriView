# 104.1   Read the tree before using a command

Open **Blocks.piribatch**. Expand Case A, then expand RefA and TestA. Compare the label codes with the sidecars. A named line can represent a case, an image role, a whole segmentation, a label, an ROI or a group of metadata.

![Figure 347. Expanded Case A. Both masks belong to the same case. Block has a different integer code in each.](../assets/manual/b-tree.png)

| Selection | Typical use |
|---|---|
| Highlight one row | Start Review, Rename or use Item actions on its parent case. The highlight can move independently of the checks. |
| Check a case | Include its checkable contents. Unchecking one child can make the parent partial. |
| Check a segmentation | Pass a complete map to Statistics or select it for a Dataset. A single checked label need not select its parent. |
| Check individual labels | Edit saved labels through Labels. Inspect the intended map and case before applying a change. |

**Try it.** Clear Case A and check only RefA. Inspect the partial parent. Restore all three parents with **Select entire batch**. This command checks the whole accessible tree, including filtered rows. Clear all filters and inspect every parent before a bulk action.

[Review fusion and paired manifests](blockfusion.md) · [Filter cases without losing earlier checks](blockfind.md)
