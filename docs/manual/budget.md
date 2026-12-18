# 40.3   Handle a long or weakly enhanced route

In **Long**, use Cor 73 and Ax images 11 and 391. The centres are 570 mm apart. The grid contains 9,361,345 voxels. Its 1.5 mm slice pitch differs from its 0.8 mm in-plane step. Begin with a shorter interval and extend it after review.

![Figure 162. Long at mid-distance. The narrow end changes slowly. The path shown uses known endpoints, without a claim of automatic tracking over 570 mm.](../assets/manual/v-long.png)

A search box above two million voxels triggers coarse discovery followed by native refinement in bounded regions. No supported route may trigger further attempts at doubled expansion up to 3. Limits include 30 seconds, 250,000 visited nodes, 750,000 heap entries and 256 regions. Guidance can reduce ambiguity but also adds work. Shorten the request when the budget is exhausted.

**Insufficient enhanced-vessel support near a constraint** can occur below 15 units of local contrast against estimated background. Move the anchor off the wall. Low or non-contrast CT is experimental. Non-finite values and sheared grids can also block tracking.

The tracker preserves constraints and checks simplified or smoothed segments against source support and a 0.6 mm deviation bound. This controls approximation to the found route, with no anatomical accuracy guarantee. Review orange stretches for weak support, sharp turns or large detours.

[Extend in stages](extendpath.md) · [Field of view](widefield.md)
