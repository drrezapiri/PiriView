# Source installation

Use a fresh Python 3.11 or 3.12 environment with a graphical desktop. Run commands from the directory containing `pyproject.toml`. Keep this environment separate from other editions and from training environments.

| Platform | Create environment | Activate |
|---|---|---|
| Windows PowerShell | `py -3.11 -m venv .venv` | `.\.venv\Scripts\Activate.ps1` |
| Linux or macOS shell | `python3.12 -m venv .venv` | `. .venv/bin/activate` |

If activation is unavailable, substitute the interpreter in the new environment for `python`. On Linux, provide the system libraries used by Qt's platform plugin and a graphics driver for interactive rendering. Availability of wheels and drivers varies by platform.

```sh
python -m pip install --upgrade pip
python -m pip install ".[three_d]"
python -m pip check
python -m piriview.main
```

The base install `python -m pip install .` omits optional 3D dependencies. The full command adds the tested VTK pin, Qt pin and video wrapper. Check the visible viewer and local session label. Open a synthetic volume, scroll, draw an ROI, save a project and reopen it. Keep referenced image files accessible. To investigate rendering, run `python -m piriview.three_d.diagnostic --check --output artifacts/three_d` and try the interactive 3D window on the target display. On Windows, verify desktop OpenGL 3.2 or newer. In the actual desktop session run `python -m piriview.three_d.diagnostic --qt-smoke --output artifacts/three_d_qt`. Exit 2 indicates unavailable graphics. A headless diagnostic cannot qualify the desktop driver.

## Offline use and additional engines

### Choose your source

For the current branch, open [PiriView on GitHub](https://github.com/drrezapiri/PiriView) and choose **Code → Download ZIP**. Record the commit you used. For a specific release, use its **Assets** list when available. The source archive for version 0.1.0 is `PiriView-0.1.0-source.zip`. [Verify its checksum](#verify-a-download) before extracting it. GitHub's automatic archives can have different checksums.

Extract the ZIP to a writable folder and open PowerShell in the directory containing `pyproject.toml`. Use the [base installation commands](#windows-powershell-without-activation) below or the 3D commands above. On first launch, check **Help → About PiriView** for the version. Press **F1** for offline Help. [Get the synthetic tutorial files](README.md#practice-files) and [try the first measurement](QUICK_START.md) without signing in.

### Dependencies and offline setup

[Windows package](#windows-package) · [Verify a download](#verify-a-download) · [PowerShell without activation](#windows-powershell-without-activation) · [Quick Start](QUICK_START.md)

The package declares Python 3.11 or newer. Prefer a 64-bit Python 3.12 environment with compatible wheels. Desktop behavior on Linux and macOS depends on available Qt libraries and drivers. Full Windows functionality has not been verified there.

Download dependencies during setup. To prepare an offline system, on a connected machine with matching OS, architecture and interpreter, run `python -m pip wheel --wheel-dir wheelhouse ".[three_d]"`. Verify the origins, hashes and terms of all packages before transfer. In a fresh target environment install with `python -m pip install --no-index --find-links wheelhouse "piriview[three_d]"`. Start locally with the same launch command. A wheelhouse is platform-specific and is outside this source distribution.

In **AI Engines**, check an existing compatible local Python environment or install the required engine using a supported download path. Keep the engine interpreter separate. Use Windows for the full desktop AI workflow. Managed worker operations that depend on Windows Job Objects are unavailable on other platforms. A standalone engine test on Linux does not verify the Windows application launcher. Package indexes and GPU libraries may require internet access, storage and separate terms. Once the dependencies, data and authorized model files are local, training and inference can use the local profile. No engine login or account service is required by PiriView. See [model setup](EXTERNAL_NNUNET_IMPORT.md).

Developers can use [editable installation and test instructions](../CONTRIBUTING.md). For optional account access, see [account setup](ACCOUNTS.md).

## Windows package

**Public installer downloads are pending clearance.** Source users can use the commands below. A standalone Windows distribution targets current x64 Windows 10 and 11 desktops. Driver and hardware support vary. Interactive 3D needs a compatible desktop OpenGL 3.2 or newer driver on the display in use.

1. When a package is published, use the matching GitHub release's **Assets** and check its published digest. The current build recipe does not sign Setup. Check the specific file's publisher and signature status. A checksum alone cannot authenticate its origin. Stop if Windows blocks the file or its origin is uncertain. Keep Windows protections enabled.
2. Run `PiriView-Setup.exe` under the intended Windows account. Choose a short, empty per-user location for a new installation. Select the desktop shortcut if desired. Setup contains Python, the application dependencies, 3D support, Help and the PDF. No system Python, Anaconda, Git or development tools are needed.
3. Open **Start → PiriView → PiriView**. Check **Local workspace (no account)** and **Help → About PiriView**. Press **F1**. Installation and ordinary local startup can work offline. Optional accounts need a configured service. Installing new AI engines normally needs downloads.

### Updates and removal

Save open work and close PiriView and all workers. Back up the entire configuration folder, including [local identity](ACCOUNTS.md), along with projects, original images, model registrations and independent engines. Store these outside the program directory. Keep the identity backup private.

For an NSIS upgrade, use the same account, installer family and existing location. The directory can retain its original name. If Setup reports a conflict or changed files, stop and inspect the installation. Do not remove markers or reset the profile to force an upgrade. Check existing projects, settings and engine access after updating.

Use **Settings → Apps → Installed apps → PiriView → Uninstall** or the corresponding Windows 10 Apps list. The uninstaller targets registered program files and shortcuts. Keep backups of your retained data and profile. Uninstallation does not provide a secure data erase.

### Verify a download

Run in the download folder for each supplied asset. Compare the entire SHA-256 value with the entry for that filename in the trusted release's `SHA256SUMS.txt`. Skip assets absent from that release. A missing or mismatched entry warrants investigation before use.

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath .\PiriView-0.1.0-source.zip
Get-FileHash -Algorithm SHA256 -LiteralPath .\PiriView_User_Manual.pdf
Get-FileHash -Algorithm SHA256 -LiteralPath .\PiriView_Tutorial_Dataset.zip
```

## Windows PowerShell without activation

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m piriview.main
```

For optional 3D and MP4 support, close the viewer and install the extra in the same environment. It selects VTK 9.5.2, PySide6 6.11.2 and imageio-ffmpeg.

```powershell
.\.venv\Scripts\python.exe -m pip install ".[three_d]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m piriview.main
```

## Register an existing CPU engine on Windows

For an independent CPU environment, run these PowerShell commands from the source directory. Use a new directory outside the viewer environment. Check the package sources and available disk space first.

```powershell
py -3.11 -m venv .engine
.\.engine\Scripts\python.exe -m pip install --upgrade pip
.\.engine\Scripts\python.exe -m pip install --index-url https://download.pytorch.org/whl/cpu -r requirements/engine-cpu.in
.\.engine\Scripts\python.exe -m pip install -c requirements/engine-cpu.in nnunetv2==2.8.1
.\.engine\Scripts\python.exe -m pip check
```

In **AI → AI Engines**, select **Add existing installation** and choose the `.engine` directory. Run **Diagnose / Test**. The CPU requirements file accompanies the source. The managed **Install** action is an alternative for users without a source tree. No trained models are installed by these steps. See the [user guide](USER_GUIDE.md) for training, model exchange and inference.
