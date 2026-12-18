# 138.4   Read a live or historical log

![Figure 452. Idle Run controls before the first launch. Pausing the text view leaves computation running.](../assets/manual/a-logbar.png)

1. Leave **Follow active fold** selected to track a queue. Turn it off when reading an earlier row. Select the row or use **View fold log** from **Results**.
2. Keep **Auto-scroll** on for the newest output. Turn it off to inspect an error. **Pause log updates** freezes the display. Resume updates after reading.
3. Open **Details** for context. **Copy visible log** copies only the current view. Use **Save full log…** with an available log and writable destination for the persistent record. Review paths and identifiers before sharing.

Expect preparation messages before the first training epoch. The status reader can search a bounded tail of the log for epoch lines. A blank Epoch value or a long gap alone says little about worker health. Check the selected attempt, pause state, current message, last file activity and free space. Never launch a duplicate job to see whether the first one is progressing.

**Finish Tutorial 14.** Match completed count to planned scope, then inspect each result. A completed single fold in a five-fold design is partial evidence.

[Read progress and stop safely](aistates.md) · [Distinguish three checkpoint files](aickeep.md)
