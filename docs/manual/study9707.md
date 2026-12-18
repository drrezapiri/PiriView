# 97.7   Prepare tables for analysis

In a spreadsheet use the data import command. In R use read.csv with character IDs and a decimal point. In Python with pandas, read the extracted results_long.csv and cases.csv separately. This example operates on the synthetic quantitative export only.

```python
import pandas as pd
def table(path):
    t = pd.read_csv(path, dtype=str,
                    keep_default_na=False)
    def clean(c):
        return c.str.removeprefix("'")
    return t.apply(clean)
cases = table("cases.csv")
rows = table("results_long.csv")
mask = rows["Metric ID"] == "mean"
means = rows[mask].copy()
v = means["Value"]
means["Value"] = pd.to_numeric(v, errors="coerce")
```

The CSV writer protects text with a leading apostrophe. Remove a single known export prefix only for parsed text. Keep original files intact. Do not execute spreadsheet formulas from untrusted inputs. Preserve **Status** and **Reason** before treating a blank as missing.

Start from Cases and left-join on Case ID and Run ID. Restrict to one source, region, scope and metric version or document a one-to-many join. For this job expect twelve mean rows, ten numerical means and two empty-region reasons. Do not pool histogram bins, duplicate Summary rows or append Per-slice rows to Results.

Use results.csv for comparison. Case IDs link the study, while quantitative and comparison Run IDs identify different calculations.

[Workbook keys](study9704.md) · [Research checklist](study10102.md)
