# 102.1   Choose the right record for the task

**Goal · Measure the same structure in three cases and check two readers against each other.** One pair of masks agrees perfectly. One has the right volume in the wrong place. One covers just half the reference. Can a single summary distinguish them?

Use **Blocks** in the extracted ZIP for Chapters 102–124. This is a separate study from the [twelve cases](study7503.md) in Batch. Use a new writable working folder next to the extracted files. This exercise runs locally without a model or a collaboration account.

| Record | What it lets you recover |
|---|---|
| Batch project | A working catalogue of cases, original image references, saved revisions and review decisions. Reopen the .piribatch file. |
| Case checkpoint | One saved state of one case. A later annotation edit can give that case a new checkpoint. |
| Dataset version | A selection frozen for reuse. Publish a portable version to carry the selected content with it. |
| Statistics job | The calculation choices and the particular saved inputs used in one run. Select its history entry to export those results. |

## Keep two questions separate

First ask what the signal is **inside Ref**. This needs one scalar image and one defined region per case. Then ask how well **Test agrees with Ref**. This needs two distinct masks, a decision about which labels correspond and a physical relationship between the masks.

> Keep Ref and Test separate throughout. If both selectors point to the same map, even an apparently perfect result cannot answer the second question.

[Read the practice files before import](blockfiles.md)
