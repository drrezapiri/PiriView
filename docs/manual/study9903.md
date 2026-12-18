# 99.3   Choose accepted or external predictions

There are two distinct routes into the saved tree.

**Accepted application outputs.** In the main Batch manager choose **Statistics… → Statistics on accepted predictions…**. This enters Segmentation comparison. An explicitly selected accepted prediction can prefill Comparison. Otherwise a single accepted candidate can be suggested. One unambiguous manual reference can prefill Reference. Verify the two identities and map the labels yourself.

![Figure 336. Use the manager’s Statistics menu. The ordinary entry handles external masks as well.](../assets/manual/c-336.png)

![Figure 337. When adding a map, review its primary reference before saving.](../assets/manual/c-337.png)

**External predictions.** Keep a case key, model or simulation identity, study split, source-grid metadata and label dictionary with each mask. Use **Add segmentation(s)…** on the existing case or import both maps together. Verify the exact primary reference and physical geometry. Select **Statistics… → Statistics… → Segmentation comparison** manually. A filename containing Prediction does not establish application acceptance.

For a real evaluation, preserve the unmodified model outputs, isolate test subjects from training, and document any review corrections separately. Never silently replace the candidate with a corrected reference.

[End-to-end simulation](study9904.md) · [Change a case](study8102.md)
