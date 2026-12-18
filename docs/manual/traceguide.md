# 40.7   Check the constraint order and the join

Repeat [Exercise 5](ctroute.md) with Focal. Select the original Ax, Cor or Sag plane and turn off slab. Unlike manual placement on a valid physical oblique plane, the two guided methods require one of these three original orientations. Finish any manual draft first.

1. Place Start and End as before. Click **Add Guidance** and Ctrl+click the middle at Ax 105. Verify **Start**, **Guidance 1** and **End** appear in travel order.
2. Choose **Generate Path**. Inspect the square start, diamond guidance point and circular end. A valid proposal is dashed cyan. Grey indicates an outdated proposal. Choose **Accept** only after review.
3. Keep the route selected. On the source choose **Extend Path** and **Last endpoint**. Check **Start · fixed endpoint**. Place the new end at Ax 201. Generate, check the last 8 mm and accept.

![Figure 165. The guidance diamond at the waist and the extension controls. Start is fixed only for extension.](../assets/manual/v-guide.png)

The two accepted lengths were 80.24 and 88.10 mm in this run. Verify that only one route was extended. **New Path** would have created a separate object. The path list tooltip can say **Manual vessel path** even for this CT result. Record the generation method when you name the route.

[Manage paths](pathlist.md) · [Repair a wrong turn](extendpath.md)
