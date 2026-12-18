# 125.3   Choose the right AI window

Open the **AI** menu from the main window. The order below follows a first study. The menu also works in a local workspace.

| Window | Put this question to it |
|---|---|
| AI Engines… | Which local software can run training and inference on this computer? |
| AI Experiment… | What published Dataset, task, partition and settings describe this study? What did each fold produce? |
| AI Models… | Which packages are installed? What do they expect? Which workflow revisions refer to them? Use Ctrl+Shift+A. |
| AI Inference… | Which eligible model or workflow should process this image? This opens the AI palette. |

For multiple saved cases open **File → Batch Workspace…** and use **AI inference…** in the manager. For evaluation choose **Statistics…** there. Review [the saved case](blocktree.md) first.

**A configuration** such as 3d_fullres describes how a particular network operates. **Weights** contain learned values for that architecture. **A package** describes inputs, outputs, provenance and artifacts. **A pipeline** records how processing steps fit together. Selecting a package cannot install its framework.

> The Lung Perfusion AI Inference entry is a placeholder. Use the main AI tools with eligible source data. The ordinary viewer, annotation and measurement tools remain available without AI.

[Follow one case through a study](ailearn.md) · [Trace the local data flow](ailocal.md)
