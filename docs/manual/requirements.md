# 1.2   Prepare a local session

The Windows package includes its own runtime, the viewer, Help, 3D components and video support. Start with a local folder that you can write to. Keep original images separate from exports.

## What must be available?

| Activity | Requirement |
| --- | --- |
| Local viewing | A graphical desktop, readable sources and enough memory for decoded images and copies. |
| Saving | Space for project data, derived results and backups. Test a new folder if a network share is unavailable. |
| Interactive 3D | A desktop OpenGL 3.2 or newer context in the current Windows session. A remote session may expose a lower version. |
| Local AI | A compatible independent engine and trusted models. No trained models are included. Managed workers use Windows. |

A 512 × 512 × 500 image stored as four bytes per voxel needs 500 MiB for one decoded array. Masks, other views and temporary calculations can increase this substantially. Compressed file size is a poor estimate. There is no single verified RAM or GPU requirement for every workflow.

## What works offline?

Use the local profile for imaging, local analysis, stored projects and bundled Help. Extract the practice data first. Installation of additional engines or drivers can require downloads. GitHub links and online collaboration require access to their services.

An account is optional. **Account → Sign in for collaboration** requires independent service configuration. Save first. Switching sessions closes the current workspace and can change the visible registry and access rights. A matching name on a different service cannot restore protected access.

## Check the installation

Choose **PiriView Diagnostics** from Start for the packaged application. For an older installation, look in its existing Start group. See [What to do when 3D fails](support.md). An advanced [source setup](../INSTALLATION.md) uses a separate environment.

[Begin the tutorial](start.md) · [Protect local access](backup.md)
