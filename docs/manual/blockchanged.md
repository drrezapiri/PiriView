# 118.4   Choose when to start a new job

After the missing-source example, a new value was saved for B’s Score field. Retrying the old job now produced **changed**. Even an edit outside the segmentation can create another checkpoint.

![Figure 399. A new saved revision cannot be substituted into the historical calculation.](../assets/manual/b-changed.png)

## Start a calculation for the new inputs

1. Confirm which revision should represent B. Review the current field, masks, name/value pairs and source roles.
2. Close and reopen Statistics on the intended cases. Reapply the [portable settings](blockpreset.md) if useful. Select each current map and label explicitly.
3. Start a new job. Record its ID and explain the replacement in the research record. Compare new and previous case lists before interpreting a changed average.

A comparison result already retained for a case is protected against replacement during a retry. If PiriView reports that an existing comparison must be retained, create a new job. Never delete its result files to force recalculation.

[Recover a missing original without mixing revisions](blockfailure.md) · [Reopen the intended comparison snapshot](blockhistory.md)
