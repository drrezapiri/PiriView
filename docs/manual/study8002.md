# 80.2   Leave an edit unsaved and repeat

Repeat this experiment in a disposable Signal project. The images document one replay. Different manual strokes will change the new count.

1. Register Case_001 as in [exercise 5](study7803.md). The initial case creation saves the masks. The reference Core spans 10 × 10 × 10 positions. At 1 × 1 × 2 mm the first job returned **2,000 mm³**.

2. Open that case for review. Select Reference → Core and axial slice 9. Use a one-pixel brush to paint ten previously blank positions outside the box. End the stroke. Leave the case unsaved.

![Figure 279. The orange Unsaved changes indicator belongs to the live review. The case now contains 1,010 Core voxels.](../assets/manual/c-279.png)

3. Use **File → Batch Workspace…** while review is active. The palette’s return command can prompt you to resolve edits, so use the File route here. Check the same cases and open **Statistics…**. Select the earlier job and choose **Resume / retry**.

![Figure 280. The Statistics menu remains accessible from the manager during an active review.](../assets/manual/c-280.png)

The original checkpoint ID stayed unchanged. The successful result was retained at **2,000 mm³**. The live edit remained unsaved. Resume verifies the job’s original inputs. It does not sample the active brush state.

[Start a new calculation](study8003.md) · [Review controls](study8101.md)
