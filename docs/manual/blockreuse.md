# 113.2   Choose between palette and saved run settings

**Use palette settings** copies the current single-case Statistics configuration. Prepare a valid palette selection first. Choose Whole volume or native slice indices. A captured oblique plane or ROI needs its own placement in each case.

1. Inspect the first palette binding. Its requested volume metrics and recorded histogram choice feed the batch settings, together with the scope, native indices and clinical options.
2. Click **Use palette settings**. Check the summary. Review the visible Batch channels and label mappings, which remain in place.
3. To reproduce a historical quantitative configuration instead, select the job below and choose **Use saved run settings**. Inspect the restored order, scope, saved maps, label names and values before starting a new run.

Changed checkpoints, a different ordered case set, changed label identities or unavailable channels can prevent restoration. Reopen the current revisions and choose the intended regions again. For a comparison build a fresh pair plan.

## Older selections

A legacy summary can refer to a literal segmentation name or the case template target and literal label names. Use **Use saved case tree** to switch to explicit current identities. Review every row. Loading settings alone neither starts a calculation nor alters the earlier job.

[Save and reopen a calculation preset](blockpreset.md) · [Choose a reference and a comparison](blockpair.md)
