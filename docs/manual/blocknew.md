# 102.3   Create the project and its channel template

Choose **File → Batch Workspace… → New…**. Enter the settings below and choose **Continue**. Save as **Blocks.piribatch** outside the source folders. Use **Open…** for an existing catalogue.

![Figure 341. A one-channel project. The blank target list lets the imported masks supply their own labels.](../assets/manual/b-project.png)

**Required channels** gives ordered, comma-separated roles. Use **image** here. **Target labels** accepts one name per line for a template. A channel describes an input image. A label describes a region. Use distinct names within each list, including when case is ignored.

Use **Instructions** to describe the task, **Annotation completeness requirement** for the extent to inspect and **Completion requirement** for any other acceptance check. Entering a requirement gives reviewers a condition to confirm. It cannot verify the drawing.

> Check **Project details…** before the first case. Required channels and target labels become read-only after registration. Keep the catalogue, managed files and original images available together.

[Read the practice files before import](blockfiles.md) · [Build one proposal from three files](blockadd.md)
