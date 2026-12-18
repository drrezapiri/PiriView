# 107.6   Use a reference snapshot with its sources

Choose **Advanced…** for the legacy Dataset tools. Use this path when an existing workflow needs a reference file or when you already have a snapshot to package. For new incrementally edited selections use the versioned workflow.

![Figure 362. The three legacy commands sit together beneath Data export tools.](../assets/manual/b-advanced.png)

1. Check whole **Ready** or **Finalized** cases. Resolve active edits. Choose **Create reference snapshot only…**. Review target roles, confirm and save the **.piridataset.json** file.
2. Choose **Open reference snapshot…** to inspect its records. Retain the source project, referenced checkpoints and original images. A readable list of cases does not establish source availability.
3. To copy the data, choose **Package existing snapshot…**, select the verified snapshot and an existing parent directory. Verify the resulting **.piridataset** folder with **Open Dataset…**.

[Resolve a publication failure](blockversions.md) · [Trace one published annotation to its checkpoint](blockinspect.md)
