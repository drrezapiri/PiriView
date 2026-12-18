# 83.4   Keep a reference snapshot instead

The Advanced route makes a smaller, location-dependent record. Keep the original Batch storage and image files. Use this route only if they will remain resolvable.

1. Check whole cases. Review every selection. The reference route accepts Ready or Finalized cases. An error may say “Finalize every selected case” when Saved cases remain. Finish review and save pending edits.

2. Choose **Advanced… → Create reference snapshot only…**. Review Dataset name, Dataset ID and Target role. Check the selected content confirmation and choose **Choose snapshot file…**. Preserve the .piridataset.json file.

3. Use **Open reference snapshot…** to inspect the recorded inputs. Choose **Package existing snapshot…** to create a portable copy from resolvable original content.

![Figure 293. The version list shown here belongs to the portable workflow. A reference JSON alone has no editable version list.](../assets/manual/c-293.png)

An existing snapshot keeps the captured checkpoint and image–segmentation associations. Later edits create new revisions without moving the snapshot forward. A broken source path can still prevent reuse. Verify a portable copy before moving originals.

[Review states](study8204.md) · [Portable alternatives](study8305.md)
