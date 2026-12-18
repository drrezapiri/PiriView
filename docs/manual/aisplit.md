# 132.1   Separate development and independent testing

**Design exercise.** Open AI/subjects.csv in a spreadsheet. Each row represents one invented subject. The 60 cases contain no repeat visits. Keep shape_051 through shape_060 in HeldOut. They have no development fold assignment.

![Figure 432. Educational assignment diagram. A column is one group of ten subjects. A row is one fit. The dark test column stays outside all five fits.](../assets/manual/a-split.png)

Use 50 development cases. Assign case number n to validation fold (n − 1) modulo 5. Fold 0 holds out 001, 006, …, 046. Fold 4 holds out 005, 010, …, 050. Each fit sees 40 training and ten validation subjects. Over five fits there are 50 distinct validation subjects and 200 training appearances.

Only after fixing the development choices would you use the ten independent subjects. This is a proposed design. No model was trained. The CSV records an assignment example, with no automatic import into the partition dialog.

[Compare the native and learning grids](aigrid.md) · [Protect identity and balance rare classes](aileak.md)
