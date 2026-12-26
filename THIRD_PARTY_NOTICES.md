# Third-Party Notices

FrameFlow（本仓库的 `app.py`、`engine.py`、`artwork.py`、`ui_kit.py`、`theme.py` 等原创代码）以根目录的 [MIT License](LICENSE) 发布。

仓库中的 `FrameFlow/` 是使用 PyInstaller 打包的免安装运行目录，`vendor/` 是源码运行所需的拖放依赖。它们包含下列第三方组件；这些组件仍归各自作者所有，并适用各自的许可条款。发布或再分发本仓库（尤其是 `FrameFlow/` 打包目录）时，请保留本文件及 `licenses/` 中的许可文本。

| 组件 | 版本 | 许可 | 位置 | 许可文本 |
| --- | --- | --- | --- | --- |
| Python | 3.14 | Python Software Foundation License Agreement (PSF-2.0) | `FrameFlow/_internal/python314.dll`、标准库模块 | [licenses/Python-LICENSE.txt](licenses/Python-LICENSE.txt) |
| Tcl / Tk | 9.0 | Tcl/Tk License Terms（BSD 风格） | `FrameFlow/_internal/tcl9/`、`tcl90.dll`、`tcl9tk90.dll`、`_tk_data/` | [licenses/Tcl-Tk-license.terms](licenses/Tcl-Tk-license.terms) |
| Pillow (PIL fork) | 13.0.0 | MIT-CMU / HPND | `FrameFlow/_internal/PIL/` | [licenses/Pillow-LICENSE.txt](licenses/Pillow-LICENSE.txt) |
| tkinterdnd2 | 0.7.0 | MIT | `vendor/tkinterdnd2/`、`FrameFlow/_internal/tkinterdnd2/` | [licenses/tkinterdnd2-LICENSE.txt](licenses/tkinterdnd2-LICENSE.txt) |
| TkDND (tkdnd) | 2.10.3 | TkDND License（BSD 风格） | `vendor/tkinterdnd2/tkdnd/`、`FrameFlow/_internal/tkinterdnd2/tkdnd/` | [licenses/tkdnd-LICENSE.txt](licenses/tkdnd-LICENSE.txt) |
| PyInstaller bootloader | 6.22.3 | GPL-2.0 with PyInstaller Bootloader Exception | 仅嵌入 `FrameFlow/FrameFlow.exe` 的启动器部分 | <https://pyinstaller.org/en/stable/license.html> |

## FFmpeg

FFmpeg **不包含**在本仓库或 `FrameFlow/` 中。程序仅以独立进程的方式调用用户本机安装的 `ffmpeg.exe` / `ffprobe.exe`。FFmpeg 的许可（LGPL / GPL，取决于具体构建，例如 Gyan 的 essentials/full 构建为 GPL）由你安装的版本决定，详见 <https://ffmpeg.org/legal.html>。

## 说明

- 本仓库对第三方组件的引用仅用于说明依赖关系，不代表其作者对本项目提供担保或背书。
- 若只需使用源码运行（`python app.py`），请确保本机已安装 Python 3.10+ 与 Pillow；拖放依赖已随 `vendor/tkinterdnd2` 提供。
