# 105.1   Define a field and record one value per case

End Review. As Administrator check A, B and C. Choose **Define fields… → Add field…**. Name it **Score**, choose **Scalar** and enter **points** as the optional unit. Confirm the field, then confirm the schema.

![Figure 352. A scalar definition supplies a unit. The value is recorded separately for each case.](../assets/manual/b-schema.png)

1. Clear the case checks. Highlight A and choose **Enter case value…**. Select Score, enter 1 and accept. Repeat for B with 2 and C with 3. Check each Case Fields branch and the recorded author.
2. Enter **Score >= 2** in the scalar filter. Try **Score = 2** to isolate B. The filter accepts =, <, >, <= and >= followed by a number. Omit the unit. Blank or missing values fail a numerical comparison.
3. Clear the filter. If a single value appeared everywhere, inspect which whole cases were checked. Bulk entry applies the same value to all targets.

> Use **Edit selected…** or **Delete selected** carefully. Used field types and units are protected. Define a new field for a different unit or meaning.

[Add and edit saved labels across cases](blocklabels.md) · [Choose fields, comments or review notes](blocknotes.md)
