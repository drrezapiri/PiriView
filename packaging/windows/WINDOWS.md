# PiriView on Windows

Run the Windows x64 installer `PiriView-Setup.exe` locally. It includes a complete application-specific CPython 3.12 runtime, the viewer, Help, VTK and MP4 support. No system Python, Git, registration or update service is needed. For a first installation choose a short, new per-user folder. Keep projects and models outside the program directory. Installation and ordinary local launch work without internet access.

**Before an upgrade**, save all changes and exit PiriView and its workers. Protect a private backup of the complete application configuration folder including `local/identity.seed` as described in manual section 160.3. Keep it separate from project backups. Preserve original image files, project and case directories, model folders, training results and external environments. Use the same Windows account, installer family and existing location. The existing installation path can retain its original name. If Setup refuses the directory, stop and check the installation family before proceeding. Do not remove the identity file, installation marker or existing installation to bypass a warning.

Choose **PiriView** in the Start menu. An upgrade keeps the original installation folder. If another installation owns a shortcut, open PiriView.exe in the chosen folder. Verify the installed version in Help → About PiriView. Open **Help → User Guide** for searchable local topics. Help includes the GPL, notices, FAQ and voluntary software citation. In Start choose **PiriView User Manual**, or open `Documentation\PiriView_User_Manual.pdf` in the installation directory with a PDF reader. Extract the separate `PiriView_Tutorial_Dataset.zip` and open `00-Start.html` for the practice file guide. Consult the Licenses directory for the installed third-party texts. PiriView is developed for medical imaging research and educational purposes. It has not been validated for clinical diagnostic use. Users are responsible for independently verifying results and determining suitability for their intended application.

For local diagnosis select **PiriView Diagnostics** from Start. The installed PowerShell script uses the absolute bundled interpreter. It checks files, local startup, import and fusion, synthetic statistics, project round trip, AI environment creation and a short MP4 encoding. It also runs both graphics checks. A physical desktop OpenGL 3.2 or newer context is required. An exit code of 2 means unavailable. Keep all failures. Review the dated ZIP in the existing data folder `%LOCALAPPDATA%\PiriView Community\Diagnostics` before sharing privately. No automatic upload occurs.

Use AI Engines to register an existing trusted environment or create a separate environment for optional downloads. The desktop package contains no training environments or trained models. A managed engine gets its own base Python in its writable directory so it can survive application removal. Only install models you trust. GPU availability depends on separate drivers and a compatible external engine. Optional collaboration requires an independently configured account service. Local startup does not require either service.

An NSIS upgrade removes specific retired program and Help files only after verifying their hashes. Modified files or links can stop the upgrade. Preserve these files for review. The uninstaller removes known application files and shortcuts. It preserves profiles, identities, models and projects in user storage. Secure the local identity seed and project backups before moving a profile. No automatic recovery or ownership reassignment is provided.

## Library replacement and source

The application revision is recorded in `runtime/piriview-runtime.json`. Match it and the SHA-256 digest of Setup to the distribution's source and notices. Keep the original archive and license files. See `THIRD_PARTY_NOTICES.md` and `Licenses` for individual rights.

For LGPL components you can use compatible modified libraries. Exit the application and workers, back up your installation and use a separate writable copy for experiments. Keep the same architecture, ABI, filenames and relative paths. For Qt start in `runtime/Lib/site-packages/PySide6` and include compatible plugins. For GEOS see `runtime/Lib/site-packages/shapely.libs`. Start the copy with its own `PiriView.exe`. File diagnostics compare against the original distribution, so expect changed hashes. Updates may replace custom files. Retain your sources and changes separately.

For Qt Multimedia, the shared FFmpeg DLLs are alongside the Qt libraries under `runtime/Lib/site-packages/PySide6`. The MP4 executable under `runtime/Lib/site-packages/imageio_ffmpeg/binaries` is separate. When checking a library replacement, start the copied installation, exercise the feature that loads the library and confirm which binary was loaded. Keep a working copy of the original distribution for comparison.

## Maintainer build

Extract the entire kit to a short writable local folder. Keep source.zip and the tutorial ZIP compressed. In the extracted folder containing Build-PiriView.ps1, open 64-bit Windows PowerShell under your usual account and run

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\Build-PiriView.ps1"
```

Use a current x64 Windows 10 or 11 installation with Windows tar.exe. For upgrades build on the PC with the existing installation. The script reads the registration and checks for community-nsis.id or community-inno.id in the installed folder. It keeps the same installer family. For NSIS, a small compile checks native amd64 support before assembling the application. No existing PiriView files or registration are changed by the build.

- If the local NSIS compiler is missing or cannot compile the x64 stub, the build uses a separate SHA-256-pinned MSYS2 NSIS 3.13 toolchain and a build-only Zstandard reader. The build downloads them from the MSYS2 repository and PyPI. The extracted tools stay in the build directory. No system-wide installation is needed.
- For Inno Setup use Inno Setup 7 with ISCC from https://jrsoftware.org/isdl.php.
- On a different build computer, inspect the marker on the destination first. Append `-Compiler Inno` for community-inno.id or `-Compiler NSIS` for community-nsis.id. This kit defaults to NSIS. It stops on a conflicting installation marker. Never switch families during an upgrade.

If NSIS compilation fails after successful staging, keep the kit and the job folder in place. Correct the reported problem and run the same command with the recovery switch.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\Build-PiriView.ps1" -Resume
```

The recovery record in this kit selects the last staging job. The retry verifies its source, reader edition, staging results and payload hashes, then compiles in a fresh directory with the pinned compiler. For an interruption before completed staging, repeat the normal command. If you used a custom work root, specify it again. Keep previous logs. Before repeating a completed build or recovering from an interrupted output copy, preserve any existing Output and PrivateEvidence folders together outside the kit.

Use 64-bit Windows PowerShell 5.1 or later. The first build needs internet access to obtain the pinned Python runtime, Windows packages and Zig compiler. If the Python runtime download fails, the script tries the same pinned file from the official GitHub release. No separate Python, Visual Studio, Git or Anaconda is required. The script verifies downloads, builds the native launcher, stages the isolated runtime, checks the packaged files and compiles Setup. Leave room for extraction, the payload and compression. If a download stops, keep the verified cache and retry. A damaged cache entry must be moved aside at the location named in the error. A short alternative working path can be supplied with `-WorkRoot` if directory lengths cause errors. The default scratch directory is %LOCALAPPDATA%\PVBuild.

On success look beside Build-PiriView.ps1 in **Output** for PiriView-Setup.exe, the manual, the separate tutorial ZIP and SHA256SUMS.txt. The command displays the size and SHA-256 of Setup. Keep this folder private. Move it aside before another build. Building does not install or launch Setup. Use the upgrade precautions above before running the installer. Physical installation, graphics and upgrade testing are separate.

To export a future kit from a clean checkout use `python packaging/windows/make_kit.py NEW_FOLDER --assets ASSET_FOLDER` with both pinned reader files. Update the digest and catalogue expectations in documentation.py together for a new edition. The full source snapshot is checked against its Git tree. Only the application wheel, selected reader resources, runtime, support files and attribution go into the installer. The existing per-build component and licence records remain in the private job directory.

## Preparing a download with corresponding source

1. Freeze a clean source revision. Record the commit and tree, exact reader file hashes, compiler version, stub and plugin hashes, lock, wheel exclusions, build options and any local changes. Commit necessary public build inputs first. A retry of a previously staged payload cannot incorporate revised notices.
2. Before assembly, retain the applicable licenses in `packaging/windows/legal/` and component reference texts in `licenses/`. Match the exact compiler, emitted installer and uninstaller code, plugins, artwork and compression method. The 3.11 reference and the 3.13 MSYS2 texts identify separate toolchains. For the pinned fallback compare the MSYS2 package digest against PiriViewResume.py and record makensis.exe, the amd64 solid zlib stub, System.dll, nsDialogs.dll and Modern UI 2 resources. Check other emitted components against the compiler log. Include the matching upstream and package notices for the chosen toolchain. Check entitlement separately for proprietary redistributables. Keep evidence of the grants.
3. Reconcile the installed files and nested archives with the notices, including the engine base, bootstrap wheel, native libraries, fonts, plugins, codecs and both FFmpeg distributions. Check `Licenses/index.json` and add any missing items. File discovery and the generated source URL list are starting points. Resolve all gaps before distribution. Confirm compatible replacement of LGPL libraries on the exact payload.
4. Prepare the preferred form for modification of PiriView and all covered works, with applicable patches, generators, interface definitions, build and installation scripts, complete matching library and codec sources and required installation information. Include the documentation inputs and build instructions needed to reproduce the pinned assets. Record hashes for every archive. Preserve upstream license, copyright and change notices.
5. For a GPLv3 section 6(d) download, offer equivalent access to the matching source at no additional charge. Put clear source directions beside the installer, preferably direct links to versioned archives at the same location. Retain access for as long as required, including any external hosting you rely on. Identify each installer by digest and immutable source revision. A moving branch, dependency lock or list of upstream URLs alone is insufficient.
6. Share only reviewed distribution files. Keep private jobs, machine paths, local configuration, logs and diagnostic archives outside all downloads. If matching source or permission is missing, withhold the binary.


### Checking supplier builds

Check the Qt plugin inventory, Chromium credits, codecs and fonts against the enabled features. Match each FFmpeg build separately. Embedded flags can omit options, so retain supplier recipes, patches and linked-library revisions. Test replacement of compatible DLLs in a disposable copy and document the paths, tools and installation steps. Match NSIS stubs, plugins and artwork to the compiler package. Trace every copy of the [Microsoft runtime](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files), including renamed DLLs in wheels, to a redistribution grant covering the actual distributor and files.

When documentation or notices change after a build, preserve the original source archive beside that build's record. Use a new build and fresh evidence to deliver updated installed files. A separate website edit alone leaves the existing build identity intact.

### Matching the public downloads

Keep the editable source and the release manifest together. Make a separate entry for each installer digest even when the version is unchanged. Record the following in a reviewed manifest before uploading anything.

| Download | What to provide alongside it |
|---|---|
| Application source | Immutable tag, commit and tree, the source archive digest, GPL text, copyright and change notices, build instructions, all patches, dependency lock and scripts. Export from the reviewed publication commit. |
| Manual and tutorial ZIP | Exact files named in `documentation.py`, their hashes, editable documentation sources, figure and tutorial generators, the licensing and copyright files, third-party notices and `licenses/DejaVu.txt`. Make the notices available even to readers who do not install the application. |
| Windows installer | Final SHA-256 after any signing, build family, compiler identity and flags, exact source and document entries above, license index, and the download locations and digests for the corresponding third-party source packages. |
| Third-party sources | Match each covered executable or library to the actual build, including local and supplier patches, configuration, scripts and installation instructions. List each FFmpeg implementation separately. Retain the source needed to rebuild the Python distribution and applicable nested components. |

Test the links from an account without repository access. Check that recipients can obtain the referenced archives and use the provided instructions without private paths or services. Keep the release and its source together when moving or retiring a download. Verify the notices and the installation and modification information required for the specific distribution method.

## Retain private build evidence

A successful build also writes a ZIP in **PrivateEvidence** beside **Output**. Keep it with the original kit and source archive. The archive is named `PiriView_Build_Evidence.zip`. Its candidate.json records the full Setup hash. Changing or signing Setup creates a different artifact. Keep the original, record both digests and repeat the source and delivery reconciliation before distributing a signed file.

The normal and resumed NSIS paths use the same recorder. It indexes the verified payload, wheel and dependency hashes, plugins, license resources, Python and Setup. The exporter records the checkout as clean or dirty and takes source only from the selected commit. A dirty checkout warrants review even though working files are excluded. Check that the selected commit, tree, application version and document hashes match your intended build.

Review **candidate.json**, **compiler.json**, **media.json**, **native.json** and **licenses.json**. Version probes retain selected tokens and configuration switches. No raw console output is copied. Static strings can include unused code. Confirm the selected NSIS toolchain inputs and emitted components, especially when using a local compiler. Missing probe results require manual verification. The ZIP is private and is excluded from Output. Share neither the temporary job nor its raw logs.

## Assemble matching sources

Use Python 3.12 from the matching source checkout. Choose a dedicated private directory outside the repository. This example verifies the preserved Setup in the kit's Output folder against its own evidence archive.

```powershell
python packaging/windows/collect_sources.py SOURCE_FOLDER --download --kit KIT_FOLDER --evidence EVIDENCE_ZIP
```

Omit both kit arguments to prefetch upstream sources before building. Omit `--download` for offline verification. Reuse a verified cache within the same candidate. A nonzero exit indicates an incomplete collection or failed verification. Inspect **collection.json**, isolate any mismatched archive and verify its upstream origin before retrying. Do not change a digest simply to accept a different file.

- **application** contains the hash-checked kit source including build, installation, dependency and Help inputs. Confirm the commit and tree independently. Supply the editable manual sources, tutorial generation resources and matching example inputs as well.
- **upstream** holds the release archives pinned in windows.lock.json and native-sources.json. The latter includes Qt, both FFmpeg versions, OpenSSL and GEOS reference sources. Binding packages share one archive. Keep a separate private folder for each set of supplier patches, build recipes, generated configuration, compiler options and installation instructions. Record a relative filename, upstream version, component hashes, license, local modifications and SHA-256 for each item.
- Reconcile **each shipped file** with its supplier. Check the Python standalone toolchain, Qt modules and plugins, WebEngine and PDF credits, Shiboken, Chromium, native decoder code, GEOS, numerical libraries, and both multimedia stacks. In particular match the static encoder's complete linked library set, including x264 and x265, and the shared Qt DLLs separately. Obtain supplier build instructions and patches for the actual binary. Include required material for modification and installation. Preserve independent notices, modification rights and applicable exceptions.
- Verify that the source set reproduces the relevant components and matches the installer. Remove any unrelated cache entries from the reviewed delivery. Stage only cleared material with equivalent access and direct download instructions. The collector records archive integrity. It cannot certify completeness, rights or build equivalence.

## Export the reviewed application source

In a Git checkout with Python 3.12, select the reviewed commit and independently verified tree hash. Use a new destination outside the checkout.

```powershell
python tools/source_snapshot.py REVIEWED_COMMIT REVIEWED_TREE SOURCE.zip
```

Record the file count and SHA-256. The archive contains the tracked files only, with fixed timestamps and no history. The script rejects unexpected paths, modes and selected sensitive patterns. Review changes and assets for privacy and attribution before approving each tree. This step neither publishes anything nor assembles the separate third-party sources described above.
