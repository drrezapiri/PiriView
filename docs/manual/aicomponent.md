# 146.4   Inspect one component without adopting it

The advanced palette provides two distinct ways to investigate an installed model.

**Check model preparation…** opens the selected model’s preparation controls. Review the intended stage and device using [model preparation](aidetail.md). This operation can load the exact weights. A previous report for another device or another package digest is insufficient.

**Test individual component…** opens an isolated prediction request for an eligible original CT volume or selected plane. Choose **Component**, **Original source**, the required slice and **Compute device**. Use **Review input and model**. Read the interpretation and exact-file evidence. Where units are undocumented, confirming CT/HU is a test-specific assertion. It changes neither source metadata nor the package. Do not make that assertion without independent knowledge of the values.

Only a trusted preparation with a compatible input should proceed to **Test component**. This produces a temporary inspection result. The action does not install a segmentation in the live case and does not continue a saved workflow from that node. Discard it when finished.

To retain an eligible result, return to guided **AI Segmentation…**. Select the reviewed model or complete saved workflow and go through the ordinary output review. A component that succeeds by itself can still be incompatible with a later stage.

[Review the request and start](aiconsent.md) · [Understand overlapping windows](aiwindow.md)
