# 129.3   Resolve installation and device problems

| Symptom | Work from the first relevant record |
|---|---|
| AI Engines cannot open | Save work, close competing desktop instances and reopen under the intended profile. Check access to application configuration storage. |
| Install is disabled | Finish active work. Inspect Installation and Runtime. Resolve a previous registration before replacing it. |
| Download stalls or fails | Find the failed step in installation.log. Check access to download.pytorch.org and pypi.org with local support. For offline use arrange a complete trusted environment beforehand. |
| Python is missing | Re-link the environment root. If the packaged engine base is damaged, use the desktop repair route. Do not point at an arbitrary system executable. |
| Imports fail | Check nnunetv2, torch, NumPy, SciPy and SimpleITK in the selected environment. Inspect launcher paths after an environment move. |
| GPU absent | Check CPU versus CUDA package source, compatible driver and accessible devices. Use a qualified CPU route where suitable. |
| Disk full | Preserve originals and logs. Choose an empty destination with space for downloads and expansion. Keep active working files intact. |

**After a restart**, inspect current device evidence. A previously recorded version may still be visible before the engine qualifies in the current session. Opening AI Experiment can initiate a check of an already trusted runtime. Use **Details** to distinguish a new check from old results.

[Understand interpreter and setup controls](aitechnical.md) · [What nnU-Net plans and what you decide](aiintrodata.md)
