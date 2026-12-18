# 156.1   Locate the first failed step

Read the first failure in context. Record which profile, engine, Dataset or package was selected and what action preceded the message. Preserve logs, with identifiers removed before sharing.

| Symptom | Next safe action |
|---|---|
| AI Engines does not open | Save the workspace and reopen the desktop under the intended profile. Try **Open AI Engines** from Training Setup. Check configuration access. The Lung Perfusion placeholder is separate. |
| No engine can run | Distinguish an empty model list from an uninstalled provider. Read [Status and Usable devices](aistatus.md). A fresh installation has no model weights. |
| Download failed or offline | Use the first failed step in [installation.log](ailogs.md). Check access to the relevant package source, destination and cache space. If offline, arrange a complete compatible trusted environment separately. |
| Existing environment is invisible | Select its root through [Add existing installation](aiexternal.md). In the separate interpreter dialog choose the executable. Moving a virtual environment can leave command launchers pointing to the old path. |
| Missing Python or failed imports | Confirm the selected interpreter, its actual packages and the two nnU-Net commands. Repair an external environment with its owner or replace only the affected managed environment. |

After interrupted setup, distinguish **Remove** from unregistering before confirming. Reinstalling the viewer alone cannot reconstruct a misplaced model or a deleted training directory.

[Report denominators at each decision](aimethods.md) · [Resolve device and storage failures](aihelpmemory.md)
