# 118.5   Reopen the intended comparison snapshot

Choose the **Segmentation comparison** entry for the intended time and map direction. Inspect the full description or tooltip when the selector truncates it. Check Cases before relying on the summary.

![Figure 400. The three comparison tabs belong to the selected saved result.](../assets/manual/b-matchhistory.png)

| Input evidence | Interpretation |
|---|---|
| current | Checkpoint and original source verification succeeded. |
| stale | The checkpoint changed or an available original differs. |
| unverified | The evidence cannot be confirmed, for example when originals are offline. |

A measurement can have succeeded at calculation time and be stale today. A quantitative export with the same checkpoint can also say unverified because its export check alone does not establish current source bytes.

A retained comparison includes the plan, cases, pair results and summaries from that execution. A retry can add another snapshot for the same job. Reopening or exporting a snapshot reads those saved values. **Resume / retry** acts on the underlying job. Choose a new run to change the mappings or reporting options.

> Older comparison jobs can lack boundary metrics or a cohort summary. Preserve the historical record and make a separately identified run if those measurements are necessary.

[Choose when to start a new job](blockchanged.md) · [Build a combined workbook or CSV package](blockexport.md)
