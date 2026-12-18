# 66.1   Save a three-step recipe

**Lung exercise 16 · Build a reusable sequence.** In Study Signal select the original [Lung perfusion result at 20](lungmake.md). Work in an editable case. No label changes are needed.

1. Open **Postprocessing → New/Edit Package… → New package**. Enter Study clean for **Package name**. Use a descriptive name up to 200 characters without case identifiers.
2. In **Choose operation…** select **Remove small islands → Add Step**. Click its row. Set **Extent** to **True 3D** and **Min. island** to 60 mm³.
3. Add **Fill holes**, Max. hole 0 (All holes), then **Closing**, Radius 2 mm. Keep True 3D for both. Check all three rows from the top before **Save**. Tool shortens the island names to Remove small and Keep largest.

![Figure 227. The last step selected in the editor and the saved package in Postprocessing. Save leaves image labels untouched.](../assets/manual/l-editor.png)

4. Reopen to check the order. Select a row to change **Tool** or parameters. Use **Up**, **Down** or **Remove**. **Cancel** discards unsaved editor changes. Save requires 1–100 ordered steps.

If the saved recipe is missing, verify which local user profile is active. Reopen the selector and check the package name before applying.

[Apply or delete](applylung.md) · [Extent and units](lungops.md) · [Earlier package example](packages.md)
