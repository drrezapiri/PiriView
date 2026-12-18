# 8.2   Diagnose and report a problem

## When 3D will not open

- **Installed Windows application**   Exit PiriView and open **PiriView Diagnostics** from Start. The packaged tool uses its own runtime. Keep the dated diagnostic ZIP private. Check the first failure and whether graphics and interactive Qt checks ran.
- **Source installation**   Use the same Python environment that launches the viewer. Follow [source installation](../INSTALLATION.md) for the optional 3D components. Run `python -m piriview.three_d.diagnostic --check --output artifacts/three_d`. For the interactive check run `python -m piriview.three_d.diagnostic --qt-smoke --output artifacts/three_d_qt`.

Windows needs desktop OpenGL 3.2 or newer. An unavailable check, including exit code 2, leaves rendering unverified. Try the physical desktop, check the graphics driver and retest with a small synthetic case. A remote session can expose a different graphics version.

![Figure 21. Local reader actions and links to external services share the Help menu.](../assets/manual/menu.png)

## Choose a reporting route

**Ordinary bug**   Record the version from About, platform, steps, expected result and first error. Reproduce with the tutorial data. Choose **Help → Report an Issue** and review the warning before opening GitHub.

> **Privacy**   Never submit patient data, identifiable screenshots, credentials, private paths, identity files, diagnostic archives or sensitive projects in a public issue.

**Suspected vulnerability**   Cancel public reporting. Use GitHub private vulnerability reporting only if **Report a vulnerability** is available under the repository's Security advisories. Availability is unverified. If absent, keep details private. See [Security and privacy](../../SECURITY.md).

[Troubleshooting index](../reference/troubleshooting.md)
