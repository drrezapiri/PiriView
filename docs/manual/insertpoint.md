# 39.4   Insert, append or remove a point

Use the corrected Straight path. The order in **Control points** determines which segments connect. Screen position alone cannot tell PiriView which side of a turn you intended.

1. Select Cor 65. In **Pathlines**, expand **Control points (3)**. Select **Point 2**. Watch the original slice and any matching selected orthogonal position update.
2. Enable **Insert After Selected Point**. Ctrl+click midway from P2 to the top end, S = +24 mm. Use empty space on the line away from an existing handle.
3. Check **Control points (4)**. The added point becomes P3 and the previous end becomes P4. Select P3 and choose **Delete selected point** to return to three.
4. To extend manually, select the last point and insert after it. Use a route that ends short of the desired destination.

![Figure 158. Insertion after P2 leaves the end in place. The list records path order, even when some points are off the active slice.](../assets/manual/v-insert.png)

A path must retain at least two points and supports up to 4,096. If insertion seems to move a point, undo, verify the selected row and click farther from its handle. If no compatible view is active, select the original again.

[Extend by tracking](extendpath.md) · [Manage routes](manypaths.md)
