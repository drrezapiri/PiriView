# Third-party notices

PiriView depends on third-party packages distributed under their own licenses.
The owner-controlled material is Copyright © 2026 Reza Piri and licensed under GPL-3.0-only. Separate grants, including the following statistics workbook notice, remain in effect.

## XlsxWriter

BSD 2-Clause License

Copyright (c) 2013-2025, John McNamara <jmcnamara@cpan.org>
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this
   list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

## Integration and source provenance

The text above is the retained XlsxWriter notice. PiriView source is supplied without a Python runtime, dependency wheels, installers, external executable programs, engine environments or model weights. Package managers may fetch additional software. Each component retains its own terms. The following references describe dependencies and planning for later distribution. Check the actual version, license files and build options whenever packaging.

- The [nnU-Net project](https://github.com/MIC-DKFZ/nnUNet) by the Division of Medical Image Computing, German Cancer Research Center (DKFZ), supplies the upstream trainer and inference interfaces. See Isensee et al., [Nature Methods](https://doi.org/10.1038/s41592-020-01008-z). PiriView's `ai/training/nnunet_entry.py` and `nnunet_augmentation.py` wrap the trainer factory, epochs, save/resume and transform behavior at runtime. See the [Apache 2.0 text](licenses/Apache-2.0.txt). The upstream grants apply to any adapted portions. The changes specific to PiriView are described below. No model or dataset rights follow from software licensing.
- Earlier owner-controlled contributions and changes in this edition are described in [COPYRIGHT.md](COPYRIGHT.md). Third-party rights remain separate.

### External training packages

The following copyright statements appear in the Apache 2.0 LICENSE files of the independently installed CPU reference packages. The [Apache license](licenses/Apache-2.0.txt) accompanies PiriView for reference. Keep each package’s original license and notices with any copy of that package. These references do not imply that the packages or models are included.

- nnunetv2 2.8.1 and batchgeneratorsv2 0.3.8 and 0.3.9 — Copyright [2019] [Division of Medical Image Computing, German Cancer Research Center (DKFZ), Heidelberg, Germany]
- dynamic-network-architectures 0.4.4 — Copyright [2022] [Division of Medical Image Computing, German Cancer Research Center (DKFZ), Heidelberg, Germany]
- batchgenerators 0.25.6 — Copyright [2021] [Division of Medical Image Computing, German Cancer Research Center (DKFZ), Heidelberg, Germany AND Applied Computer Vision Lab, Helmholtz Imaging Platform]

### Trainer integration changes

The reference is the [nnunetv2 2.8.1 distribution](https://pypi.org/project/nnunetv2/2.8.1/). Preserve the [upstream license and credit](licenses/nnUNet-2.8.1.txt) with the two integration modules. The release source archive includes LICENSE and no separate NOTICE file. The following describes the integration changes for attribution purposes. It does not assert that the original trainer files are included or that every line has a known origin.

- In relation to upstream `nnunetv2/run/run_training.py`, PiriView wraps trainer construction, applies saved epoch settings, prevents cascade export in standalone runs and records checkpoint ownership. It checks the upstream final, latest and best checkpoint order and rejects an unexpected file or fresh start before delegating continuation.
- In relation to `nnunetv2/training/nnUNetTrainer/nnUNetTrainer.py`, PiriView supplies saved recipes or calls the native transform factory. It uses the batchgeneratorsv2 mask operation and the trainer's validation formatting, derives worker seeds per fold and records effective settings. These hooks live in the training worker. They do not edit the installed framework.
- Retain the applicable Apache 2.0 notices, credit and license for any upstream portions, including when redistributing changes. Identify further modifications in affected files. PiriView additions are Copyright © 2026 Reza Piri, GPL-3.0-only. Separately installed frameworks retain their own licenses. Check the actual environment before sharing any engine.

## Artwork and examples

The owner identifies the artwork and icons as original designs and the imaging artwork as synthetic. The supplied example metadata and test fixtures include synthetic inputs and plain-text checkpoint markers. They supply no trained models or licenses to third-party data. Keep evidence for any external components and resolve outstanding attribution or permission questions before publication.

## Dependencies acquired separately

| Area | Upstream projects and review points |
|---|---|
| Desktop | [CPython](https://docs.python.org/3/license.html) and bundled libraries have separate notices. [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) includes PySide6 and Shiboken. Review module, plugin, font and native dependency terms. Confirm an applicable GPLv3 or compatible route for each component. |
| Computation | [NumPy](https://numpy.org/doc/stable/license.html), [SciPy](https://github.com/scipy/scipy/blob/main/LICENSE.txt) and [Shapely](https://github.com/shapely/shapely) have permissive project terms. Inspect BLAS, compiler runtimes and LGPL GEOS independently. |
| Medical images | [pydicom](https://github.com/pydicom/pydicom), [NiBabel](https://github.com/nipy/nibabel), [SimpleITK](https://github.com/SimpleITK/SimpleITK), [ITK](https://github.com/InsightSoftwareConsortium/ITK) and [Pillow](https://github.com/python-pillow/Pillow) include or use additional components. Preserve license and attribution files, including applicable Apache notices. |
| Compressed pixels | [pylibjpeg](https://github.com/pydicom/pylibjpeg) uses separate libjpeg, openjpeg and rle plugins. [pylibjpeg-libjpeg 2.5.0](https://pypi.org/project/pylibjpeg-libjpeg/2.5.0/) carries GPLv3. Check native codec sources and image format rights separately. |
| 3D and video | [VTK](https://vtk.org/about/) and its third-party modules require separate checks. [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg) can supply an [FFmpeg](https://ffmpeg.org/legal.html) executable. Inspect its actual configuration, GPL features, libx264, matching source and patent questions before distributing any executable. |
| Accounts | [Supabase Python](https://github.com/supabase/supabase-py/blob/v2.34.1/LICENSE), its auth, database, functions, realtime and storage clients, [HTTPX](https://github.com/encode/httpx), [keyring](https://github.com/jaraco/keyring), TLS and certificate data have independent notices. Review the [server libraries](https://github.com/supabase/supabase-js), npm dependency graph and service terms when deploying the optional function. |
| Engines | [PyTorch](https://github.com/pytorch/pytorch/blob/main/LICENSE), torchvision and licensed GPU components require separate analysis, including native dependencies and [CUDA terms](https://docs.nvidia.com/cuda/eula/index.html). No GPU redistribution approval is implied. |

For a combined build, preserve applicable copyright and warranty texts, license and NOTICE files, source and modification notices. Resolve source availability, rebuild scripts and relinking obligations for the exact conveyed payload. This inventory does not establish clearance for a binary bundle.

## Offline reference texts

The source directory `licenses/` and the Windows installation directory `Licenses/references/` carry selected original texts. These references describe the indicated versions. The actual component files, grants and required notices travel with each distribution. A dependency installed from source can resolve to a different version.

| Reference | Rights and attribution |
|---|---|
| `pylibjpeg-2.1.0.txt`, `pylibjpeg-openjpeg-2.6.0.txt`, `pylibjpeg-rle-2.2.0.txt` | MIT notices for scaramallion and the respective contributors. Retain the additional OpenJPEG grants and credits in the plugin text. |
| `pylibjpeg-libjpeg-2.5.0.txt` | Copyright (c) 2020 pylibjpeg contributors. The plugin and the [libjpeg implementation](https://github.com/thorfdbg/libjpeg) carry GPL version 3 terms. Supply the corresponding decoder and extension source with build instructions. |
| `SimpleITK-2.5.8-NOTICE.txt` and `Apache-2.0.txt` | Insight Software Consortium and NumFOCUS. Retain the Apache license, upstream NOTICE and terms of included ITK libraries. |
| `VTK-9.5.2.txt` | Ken Martin, Will Schroeder and Bill Lorensen. Retain the VTK BSD terms and the notices for individual bundled libraries. |
| `imageio-ffmpeg-0.8.2.txt` | Copyright (c) 2019-2025, imageio. BSD 2-Clause covers the wrapper. The Windows executable uses a separate GPL-enabled FFmpeg build. |
| `Supabase-2.34.1.txt` | Copyright (c) 2020 Supabase, MIT. Preserve additional grants for component packages and their dependencies. |
| `DejaVu.txt` | The manual uses embedded DejaVu Sans subsets. This file reproduces the Bitstream and Tavmjong Bah rights and license entries from the embedded fonts. DejaVu changes are in the public domain. |

## Windows component rights

Open `Licenses/index.json` in a text editor. Look up a runtime path to find the corresponding text by its digest filename in `Licenses`. Identical texts can share a file. The index covers discovered notices. Also consult the component directories, license references and release materials. Keep upstream attribution and warranty notices intact when sharing copies.

The Windows configuration includes [Qt](https://doc.qt.io/qt-6/licensing.html), Qt for Python and Shiboken. Qt modules, QML, plugins, Qt multimedia libraries and third-party code have individual grants. Some modules require GPLv3 under the open-source option. The installation includes GPLv3 and LGPL texts. For components supplied under the LGPL, users may modify the library and reverse engineer the combined work to debug those modifications. Preserve these rights and a working way to use compatible modified libraries. The [GEOS](https://libgeos.org/) libraries shipped with Shapely also carry LGPL terms.

The MP4 exporter can use FFmpeg from imageio-ffmpeg with [x264](https://www.videolan.org/developers/x264.html). The Windows dependency selection includes a static GPL build with version 3 features and x264 and x265 support. Qt multimedia has its own libraries. Preserve the license, attribution, source and build instructions appropriate to each build. These software licenses make no promise of codec patent clearance.

When distributing an installer by download, place clear links to the matching complete source and notices beside that exact download. See the Windows build instructions under `packaging/windows/WINDOWS.md`. The installed `runtime/piriview-runtime.json` identifies the application revision. Keep a record of the installer digest as well, since different packages can share a version number.

The [python-dateutil](https://github.com/dateutil/dateutil) 4.0.0 distribution includes material under two grants. Its LICENSE identifies contributions after 1 December 2017 and relicensed contributions under Apache 2.0, alongside earlier BSD 3-Clause material. Preserve both sections, the AUTHORS record and the full Apache text. The Windows inventory records both licenses for the package as a whole.

### Windows build references

The following details apply to the pinned Windows inputs. Verify the installer against them before distributing a build. No third-party executable is part of the source tree.

- **FFmpeg project and contributors.** The imageio-ffmpeg 0.8.2 Windows wheel supplies the [Gyan](https://www.gyan.dev/ffmpeg/builds/) 9.0.2 essentials build. Its libraries identify GPL version 3 or later. This static build enables x264 and x265. See LICENSE for GPLv3. Keep the matching FFmpeg and codec sources, configuration, patches and build scripts with the source distribution.
- **Qt Multimedia.** The PySide6 Addons 6.11.2 Windows wheel separately supplies FFmpeg 7.1.5 shared libraries. The avcodec, avformat, avutil, swresample and swscale DLLs identify LGPL version 2.1 or later. See the installed `Licenses/LGPL-2.1.txt`. Preserve the matching source, build instructions and the ability to replace the libraries. See [FFmpeg licensing](https://www.ffmpeg.org/legal.html). Qt WebEngine and its Chromium components require their own notices and review.
- **Qt modules.** The same Windows wheel contains [Qt Charts](https://doc.qt.io/qt-6/qtcharts-index.html), Qt Graphs, Qt Quick 3D and Qt Virtual Keyboard. See [Qt module licensing](https://doc.qt.io/qt-6/licensing.html) for the open-source GPLv3 terms on these modules. Check each module and plugin separately. The presence of a commercial license reference in a wheel does not establish a commercial grant.
- **Bindings and plugins.** [Qt for Python](https://doc.qt.io/qtforpython-6/licenses.html) includes PySide6 and Shiboken. Their open-source license choices include LGPLv3 and GPLv3. Apply the terms of each shipped file, including the modules above, QML, plugins, Qt PDF and [WebEngine with Chromium](https://doc.qt.io/qt-6/qtwebengine-licensing.html). Retain applicable copyright, license and change notices, component credits and matching sources. Preserve library modification and replacement rights and reverse engineering for debugging those modifications where required. See the [replacement and source instructions](packaging/windows/WINDOWS.md#library-replacement-and-source).
- **Python and pip.** The installed runtime includes CPython 3.12.16 and a second copy for independent engine environments. Keep its PSF terms and bundled-library notices. The pip 26.3.1 wheel includes the pip authors' MIT grant and separate vendor terms. In the installed index, `!/` separates a wheel path from a member. Look up `vendor.txt` for component versions and `dist-info/licenses/` for the supplied texts.
- **Installer.** The pinned [MSYS2 NSIS package](https://packages.msys2.org/packages/mingw-w64-ucrt-x86_64-nsis) supplies NSIS 3.13, Copyright (C) 1999-2026 Contributors, and Modern UI 2, Copyright © 2002-2026 Joost Verburg. The recipe uses solid zlib. See `NSIS-3.13.txt` and `NSIS-3.13-Modern-UI-2.txt` in the installed Licenses directory. Match the actual compiler, stub, plug-ins and artwork to their terms if using another toolchain. Inno Setup is a separate build option.

### Additional Windows license files

The following references are included in the Windows Licenses directory. Match the precise files against the release dependency inventory. Versions describe the pinned build inputs and supplemental source references. For independently installed packages use their own license files.

- Qt 6.11.2, PySide6 and Shiboken6. See `Qt-6.11.2-credits.txt` for component copyright statements and license texts from the source releases, including Python 3.7 material used by Shiboken. These credits cover optional implementations as well. The top-level Chromium license from the Qt 6.11.2 source archive accompanies them in `Chromium-Qt-6.11.2.txt`. Obtain the actual build's [WebEngine and Chromium credits](https://doc.qt.io/qt-6/qtwebengine-licensing.html) and confirm PDF, QML, plugins, fonts and accessibility dependencies before distributing a build. Retain the applicable Qt and third-party grants.
- The FFmpeg developers. See `FFmpeg-9.0.2.txt` and `FFmpeg-7.1.5.txt` for upstream configuration-dependent terms. The license of the Python wrapper does not cover either binary. The Windows MP4 build uses GPL features. Qt's shared libraries include zlib support. Match linked library versions and notices separately, including any code built into Chromium.
- Python Software Foundation and contributors. See `CPython-3.12.16.txt` and the runtime notices for historical terms. The embedded Python archive also supports creation of isolated environments. Check its native libraries independently of those in wheels. OpenSSL 3.5.10 is a reference for the Python DLLs. See `OpenSSL-3.5.10.txt` and [OpenSSL licensing](https://openssl-library.org/source/license/). Match cryptography's bundled implementation separately.
- GEOS contributors. See `GEOS-3.14.1.txt` for the reference library license. Retain both GEOS libraries and applicable notices with Shapely 2.2.0. The installed library replacement instructions apply here too.
- NumPy 2.5.5 and SciPy 1.18.1 include numerical library credits. Keep OpenBLAS, LAPACK and compiler runtime terms and exceptions. Preserve the package credits for NiBabel 5.5.0, pydicom 3.0.2 and its palettes, Pillow 13.0.0, Matplotlib 3.11.2 and its fonts. SimpleITK 2.5.8, VTK 9.5.2 and their native components have additional notices. Retain the separate pylibjpeg, libjpeg, OpenJPEG and RLE grants and the matching GPL decoder source.
- Microsoft Visual C++ libraries retain Microsoft's terms. Distribution requires a documented right for each actual file, including app-local and renamed copies. See [Microsoft redistribution guidance](https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files).

Owner educational material is covered by the same GPL-3.0-only grant. See `Tutorials.txt`, `XlsxWriter.txt` and `DejaVu.txt` in the license references. Keep these with the standalone examples and manual.
