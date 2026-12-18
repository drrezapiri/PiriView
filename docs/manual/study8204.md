# 82.4   Separate progress from approval

**Unsaved** signals an active change. **Save** commits the current case. **Saved** indicates a checkpoint and says nothing about completeness. Use **Notes / completeness…** to document case-level coverage. **Add comment…** adds a shared comment to the target cases. Check the selection before including any study information.

| Action | Effect |
|---|---|
| Mark Ready… | Commits eligible work and records review of the exact checkpoint. Confirm applicable project requirements. |
| Finalize… | Administrative approval from Saved or Ready. Current requirements must be met. A reviewer loses editing permission on a finalized case. |
| Return to Saved… | Administrator removes current approval from Ready or Finalized. This retains the saved work. |
| Review history… | Shows the highlighted case’s recorded decisions, reviewer, time, checkpoint and note. |

The review palette can replace Mark Ready with Return to Saved for an administrator on a clean approved case. Editing and saving can return an approved case to Saved. A mixed selection with ineligible states may block the transition. Filter and review eligible cases separately.

![Figure 289. The optional review note and a shared comment are distinct records.](../assets/manual/c-289.png)

**Three different signals.** Ready during import permits intake. Ready on a case records review. Succeeded in a job records calculation completion. Inspect metric availability separately.

[Team permissions](study8401.md) · [Reference snapshots](study8304.md)
