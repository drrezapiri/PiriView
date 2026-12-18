# 21.8   Recognize a reusable Lung package

In the ordinary palette each Apply edits the active label. **Lung Perfusion** provides a separate package editor for a generated perfusion result. Field illustrates the parameters. It is not a two-source perfusion study.

1. In Lung postprocessing choose **New/Edit Package… → New package**. Enter a reusable **Package name** without identifiers.
2. Choose **Remove small islands → Add Step**. Set True 3D and a positive Min. island. Then add **Fill holes**. Set its maximum separately. New steps start in True 3D. Remove small starts at 1 mm³ here. Review each row. Use **Up**, **Down** or **Remove** to change the order.
3. **Save** stores the recipe locally. Select it and choose **Apply Package** on the eligible result. Wait for completion or cancel. If unavailable, check the selected package, original result, case access and current workspace.

![Figure 93. The package editor shows the order above and the selected step’s parameters below.](../assets/manual/orderedsteps.png)

A package processes the defect class in order within the valid domain. The complement becomes Normal perfusion. A successful run creates a numbered **POST PROCESS** segmentation with new red Perfusion defect and green Normal perfusion labels, source links, recipe and resolved planes. Locked conflicts can block publication. The original remains available.

**Delete Package…** removes the recipe, leaving existing results and their recorded provenance. Check a result’s identity before any separate removal. Save the project. Compare against the original in [Statistics](runstats.md).
