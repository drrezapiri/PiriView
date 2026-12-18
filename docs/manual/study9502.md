# 95.2   Diagnose a missing case or label

Use one subfolder or file at a time from **Practice_errors**. Do not scan these with the main cohort. A proposal error happens before job creation and may leave no saved case.

![Figure 325. The deliberately incomplete Unreadable file produced no usable proposal. The empty list is a failed intake check.](../assets/manual/c-325.png)

| Observation | Inspect and recover |
|---|---|
| Signal only in Missing_mask | An image-only item can be valid. Add the verified map before label statistics. |
| Reference only in Missing_image | A standalone map has no intensity channel. Add the reviewed image or rebuild the pair. |
| Background | Verify whether this is truly an empty target or a missing definition. A zero array alone need not define Core. |
| Unknown | Value 17 has no supplied anatomical name. Review the dictionary with the source owner. Do not infer identity from intensity. |
| Duplicate | Compare the content bindings. Add another mask to the same image. Never perturb an image just to bypass duplicate detection. |

If a directory seems incomplete, remove filters, verify supported extensions and sidecars, and look for unresolved **Choose role…** or **Choose reference…** entries. Read Error details before Retry failed only.

[Case selection](study8201.md) · [Failure after intake](study9503.md)
