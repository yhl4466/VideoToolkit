# 帧音 FrameFlow — 视频转 GIF / 音频提取

一个纯本地运行的 Windows 桌面小工具：把任意常见格式、任意大小的视频转成高质量 GIF 动图，或提取 / 转码为 6 种音频格式。文件不上传、不限时长与分辨率，全程用 FFmpeg 流式处理，大文件也不会占满内存。

![GIF 转换结果](screenshots/gif_result.png)

![音频提取结果](screenshots/audio_result.png)

## 立即开始

1. 双击仓库根目录的 **`启动.bat`**，或直接运行 **`FrameFlow\FrameFlow.exe`**（`FrameFlow` 文件夹与 `_internal` 必须放在一起，请勿单独移动 exe）。在 D:\blender 工作区里也可以双击上一级的 `视频转GIF音频工具.bat`。
2. 把视频 / 音频文件拖进窗口，或点击选择文件（`Ctrl+O`）。
3. 左侧选择「转为 GIF」或「提取音频」，调整宽度、帧率、画质、截取片段等参数。
4. 点击 **开始转换**（`Ctrl+Enter`）。转换过程可随时取消（`Esc` 或「取消转换」）。
5. 完成后在右侧直接预览动图 / 查看音频结果，点「打开 GIF / 播放音频」即可用系统默认程序打开。

> 一次处理一个文件。拖入多个文件时会自动取第一个。

## 功能一览

- **任意输入格式**：MP4、MOV、MKV、AVI、WebM、FLV、WMV、M4V、MPEG、TS、MTS、M2TS、3GP、OGV、VOB、GIF 动图、MP3、WAV、M4A、AAC、FLAC、OGG、Opus、WMA 等 FFmpeg 能读取的媒体都可直接拖入，不依赖扩展名判断。
- **任意大小**：不把视频读入内存，数 GB 的长视频也能处理；带旋转信息、非方形像素（DVD 变形宽屏）、竖屏视频都会按正确显示比例输出。
- **两遍调色板 GIF**：先生成专属调色板，再编码动图，并带矩形差分优化，比单遍转换画质更干净、体积更小。
- **GIF 可调参数**：输出宽度（`原始` / 640 / 480 / 360 / 240 / 可直接输入 16–8192 的自定义值）、帧率（`原始` / 24 / 15 / 12 / 10 / 8 / 6 / 5 / 自定义 1–60）、画质（256 / 128 / 64 色）。
- **6 种音频格式**：MP3、M4A (AAC)、WAV（无损）、FLAC（无损）、OGG (Vorbis)、Opus，可选码率；自动保留采样率与声道数（MP3 超过双声道时自动混缩为立体声、采样率高于 48 kHz 时自动降到 48 kHz；Opus 固定 48 kHz；OGG 高于 48 kHz 时自动重采样）。
- **任意片段**：输入秒数或 `分:秒` / `时:分:秒`（例如 `5`、`00:05`、`1:23.5`、`1:02:03`），结束时间留空表示到结尾。
- **实时反馈**：两阶段进度（分析调色板 → 编码动图）、百分比、速度、预计剩余时间；取消或失败不会留下半成品，也不会破坏已存在的同名文件。
- **结果预览**：GIF 完成后自动循环播放，点击动图可暂停 / 继续；超长或超大的 GIF 会自动改用抽帧预览或首帧静态预览，并明确提示；音频用矢量波形封面展示。
- **贴心细节**：输出路径可另存为、覆盖前确认、转换完成后打开文件 / 定位到资源管理器 / 复制路径、内置「转换日志」窗口（查看 FFmpeg 命令与错误详情）、深色界面、拖放高亮、全部在本机完成。

## GIF 参数怎么选

| 场景 | 建议 |
| --- | --- |
| 聊天表情、小图 | 宽度 240–360，帧率 8–10，画质「均衡」或「小体积」 |
| 高清动图、演示片段 | 宽度 640，帧率 10–12，画质「高画质」 |
| 想尽量小 | 缩短截取片段、降低帧率 / 宽度、选择「小体积 · 64 色」，或先裁剪时长 |
| 保留原始尺寸 | 宽度填「原始」；4K / 1080p 长片段会非常大，摘要区会出现橙色体积提醒 |

摘要栏会实时显示输出尺寸、帧率与预计帧数；参数不合法时会变红并禁用「开始转换」，同时给出原因。

## 音频格式说明

| 格式 | 扩展名 | 音质选项 | 说明 |
| --- | --- | --- | --- |
| MP3 | `.mp3` | 64–320 kbps | 兼容性最好；超过 2 声道时自动混缩为立体声 |
| M4A (AAC) | `.m4a` | 64–320 kbps | 苹果 / 移动端通用，带 `faststart` |
| WAV | `.wav` | 无损 PCM 16-bit | 适合二次剪辑，体积最大；自动启用 RF64 支持超长录音 |
| FLAC | `.flac` | 无损压缩 | 无损且比 WAV 小 |
| OGG (Vorbis) | `.ogg` | 64–320 kbps | 开源格式；高于 48 kHz 的源会自动重采样到 48 kHz |
| Opus | `.opus` | 64–256 kbps | 同码率下体积最小；固定 48 kHz 输出 |

多音轨文件会使用第 1 条音轨；封面图等「附加图片流」不会被误当成视频。

## 快捷键

| 按键 | 作用 |
| --- | --- |
| `Ctrl+O` | 选择文件 |
| `Ctrl+Enter` | 开始转换 / 取消转换 |
| `Esc` | 取消正在进行的转换（或关闭日志窗口） |
| 点击预览动图 | 暂停 / 继续播放 GIF 预览 |

## 文件结构

```
VideoToolkit\
├─ 启动.bat                     ← 双击这个启动（优先运行 FrameFlow\FrameFlow.exe）
├─ FrameFlow\                   ← 免安装运行目录（Python / Pillow / TkDnD 已打包）
│  ├─ FrameFlow.exe
│  └─ _internal\
├─ app.py                       ← 界面与交互
├─ engine.py                    ← FFmpeg 探测、GIF 两遍编码、音频转码、进度与取消
├─ artwork.py                   ← 预览图 / 音频封面 / 空状态插画（Pillow 绘制）
├─ ui_kit.py                    ← 圆角按钮、分段控件、进度条、拖放区等自绘控件
├─ theme.py                     ← 配色与字体
├─ vendor\tkinterdnd2\          ← 拖放支持（源码运行时使用）
├─ screenshots\                 ← 界面截图
├─ FrameFlow.ico
├─ LICENSE                      ← MIT License
├─ licenses\                    ← 第三方组件许可文本
├─ THIRD_PARTY_NOTICES.md       ← 随包分发的第三方组件许可说明
└─ README.md
```

## 环境与依赖

- **运行环境**：Windows 10 / 11。
- **FFmpeg（必需）**：已打包版本不包含 FFmpeg，需要本机可用的 `ffmpeg` 与 `ffprobe`。程序会按以下顺序自动查找：
  1. 环境变量 `FFMPEG_PATH` / `FFPROBE_PATH` 指向的路径；
  2. 程序目录（源码运行即仓库根目录，打包版为 `FrameFlow\`）以及其下的 `bin\` 文件夹；
  3. 系统 `PATH`；
  4. 常见安装位置（WinGet Links、Scoop、Chocolatey、`C:\ffmpeg\bin` 等）。

  如果右上角显示「未找到 FFmpeg」，在 PowerShell 执行 `winget install Gyan.FFmpeg` 后重新打开工具即可；也可以手动把 `ffmpeg.exe`、`ffprobe.exe` 放到 `FrameFlow\bin\`（源码运行时放仓库根目录下的 `bin\`）。

- **直接运行打包版**：无需安装 Python，双击启动脚本即可。
- **从源码运行**：在仓库根目录执行 `python app.py`（需要 Python 3.10+ 和 Pillow；界面依赖标准库 tkinter，拖放依赖已放在 `vendor\` 里的 tkinterdnd2，无需额外安装）。
- **重新打包（可选）**：使用 PyInstaller 6.x 的 onedir + windowed 模式：

  ```bat
  python -m PyInstaller --noconfirm --clean --onedir --windowed --name FrameFlow ^
    --icon FrameFlow.ico --distpath dist --workpath build --specpath build ^
    --paths . --paths vendor --additional-hooks-dir vendor\tkinterdnd2\__pyinstaller app.py
  ```

  用生成的 `dist\FrameFlow` 文件夹替换仓库里的 `FrameFlow` 即可（打包环境需为 Python 3.14 / Tk 9，以匹配 `tkinterdnd2` 的 `win-x64-tcl9` 二进制）。

## 许可

- 本项目代码以 [MIT License](LICENSE) 发布。
- `FrameFlow\` 打包目录内含 Python、Tcl/Tk、Pillow、tkinterdnd2 等第三方组件，`vendor\` 内含 tkinterdnd2；它们的许可与版权归各自作者所有，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- FFmpeg 不随仓库分发，程序仅以独立进程调用本机已安装的 FFmpeg；FFmpeg 的许可取决于你安装的构建版本。

## 常见问题

**GIF 预览为什么不动 / 只显示首帧？**
超长或分辨率很高的 GIF（例如 1080p 上百帧，或几千帧的长动图）如果全部解码进内存会占用数百 MB，因此程序会自动只均匀取最多 120 帧做预览（提示「预览抽帧」），或只显示首帧（提示「仅显示首帧预览」）。实际文件是完整动图，点「打开 GIF」即可查看原图。

**转换大文件时界面会卡住吗？**
FFmpeg 在后台线程中运行，界面保持响应；可以看进度、取消，或切换到其他窗口。FFmpeg 自身的进度/速度解析都在后台进行。

**为什么「提取音频」是灰色的？**
该文件没有音轨（例如无音轨的视频或 GIF 动图）。反之，纯音频文件不能转 GIF，对应的「转为 GIF」会变灰。

**取消或失败后会留下坏文件吗？**
不会。引擎先写入同目录下的临时文件，成功后再原子替换目标文件；取消或任意失败都会清理临时文件与调色板缓存，已存在的同名旧文件不受影响。

**如何查看失败原因？**
失败时右侧会显示简明原因，点「查看日志」或右下角「转换日志」可看到完整的 FFmpeg 命令与错误输出，并可一键复制。

**输出文件保存在哪里？**
默认保存在原文件所在文件夹：GIF 为 `<原文件名>_gif.gif`，音频为 `<原文件名>_audio.<扩展名>`。点击「另存为…」可以改到任意位置；切换格式后如果手动路径的扩展名不匹配，会自动回到默认路径。

**会把我的视频传到网上吗？**
不会。全部处理都在本机由 FFmpeg 完成，程序没有任何联网功能。

## 已验证范围

开发时使用合成素材验证过：MP4 (H.264/AAC，含竖屏 1080×1920 与中文/空格文件名)、WebM (VP9/Opus)、MKV (H.264/FLAC)、AVI (MPEG-4/MP3)、FLV、WMV、MOV (PCM)、MPEG-TS（DVD 变形宽屏 720×576 SAR 64:45）、GIF 动图输入、带旋转元数据的手机视频、5.1 声道音频、96 kHz 高采样率音频、多音轨 MKA、带封面图的 MP3，以及无音轨视频、纯音频、无视频文件、损坏/非媒体文件、90 秒长视频的取消与清理。
