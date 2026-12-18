# 127.5   Read the installation record and recover

Expand **Details**. Read Engine ID, Runtime, status messages, project source and documentation, package metadata and recent diagnostics. For a managed installation, the panel can display the end of installation.log, up to 32 KiB. Read the complete local log when the first failure has scrolled out of view.

![Figure 423. A fresh profile displays package metadata before a runtime has been configured.](../assets/manual/a-diagnosis.png)

**If you cancel**, let the installer stop. An interrupted or timed-out installation can preserve a partial environment. Check the recorded location. Move any unrelated research work out of that directory before considering removal.

1. Wait until local jobs stop. Select the affected row and **Remove / Unregister…**.
2. Read **Remove AI engine**. For a managed environment, Yes deletes the managed environment and its installed packages. For an external registration, Yes leaves the original installation in place. Choose No if the path or ownership is uncertain.
3. If a replacement is needed, use a fresh empty directory. Resolve a disk, access or network problem before repeating **Install**. Recheck the device list.

Experiments, Datasets and model records remain separate. Removing their engine can interrupt access to calculations. Never put valuable outputs under the managed installation root. There is no in-place package repair or version editor here.

[Install the managed environment](aiinstall.md) · [Estimate the footprint of a study](airesources.md)
