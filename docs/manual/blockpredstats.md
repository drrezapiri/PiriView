# 124.4   Measure accepted predictions from the manager

Return to the Batch manager. Check the intended cases or explicit saved prediction segmentations. Choose **Statistics… → Statistics on accepted predictions…**. This route opens comparison setup.

1. Check both masks per case. One unambiguous manual reference and one accepted prediction can be proposed. With several predictions, check the explicitly selected one or choose the intended output. Resolve empty selectors yourself.
2. [Map labels](blockmapping.md) and review coverage. Use consistent group names and tolerance. Run and inspect per-case eligibility before using a cohort summary.
3. For intensity or size, open ordinary **Statistics…**, select Quantitative statistics and choose the accepted segmentation, labels and source channel in the current saved tree.

## If the shortcut inside inference fails

The inference panel also offers a shared output selector. It requires the same accepted output in every selected run row and the acceptance checkpoint still current. This build’s shortcut then addresses older selection controls. If the dialog fails to open, use the manager route above and verify all current inputs. An input changed after acceptance warrants a new selection.

> Keep the prediction, any manual correction and the independent reference identifiable throughout analysis and Dataset publication.

[Inspect every output before acceptance](blockprediction.md)
