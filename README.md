# QQ 音乐加密音频 → MP3 两步转换工具

将 QQ 音乐下载的加密音频文件（`.mgg` / `.mflac` / `.qmc*` 等）转换为通用 MP3 格式。

> GitHub 仓库：https://github.com/chaoccccc/qq-music-mp3-converter
> Releases（Windows 单文件 exe 下载）：https://github.com/chaoccccc/qq-music-mp3-converter/releases

## 快速开始（exe 方式）

1. 从 [Releases](https://github.com/chaoccccc/qq-music-mp3-converter/releases) 下载 `QQMusicMP3Converter.exe`；
2. 安装 [ffmpeg](https://ffmpeg.org/download.html) 并加入 PATH（或用 `--ffmpeg`/`--ffprobe` 指定路径）；
3. 运行：

```powershell
# 批量两步转换（默认输入 QQ 音乐下载目录）
QQMusicMP3Converter.exe batch -i "C:\Users\你的用户名\Music\VipSongsDownload" -o "C:\Users\你的用户名\Music\VipSongsDownload_MP3"

# 持续监控：新文件稳定后自动转换
QQMusicMP3Converter.exe monitor -i "C:\Users\你的用户名\Music\VipSongsDownload" -o "C:\Users\你的用户名\Music\VipSongsDownload_MP3"
```

> exe 已内置 qmc-decoder.exe，无需安装 Python；ffmpeg 体积大（约 160MB）不内置，需单独安装。

## 两步流程

```
第一步（decrypt）                     第二步（convert）
QQ音乐加密文件  ───────────────►  中间格式  ───────────────►  MP3 (320kbps)
.mgg/.mflac/.qmc0/.qmc3/...      .ogg/.flac/.mp3           保留元数据
        │                              │
        └── 解密后端：qmc-decoder（主）/ Frida（备选）
```

- **第一步**：解密。默认使用 `qmc-decoder`（Rust）解码，支持 QMC1/QMC2 全格式；
  带内嵌密钥（QTag/V1 尾部）的文件无需 QQ 音乐客户端运行。`musicex` 尾部文件
  会自动尝试 `--fetch-ekey`（需 QQ 音乐客户端运行）。Frida 后端作为备选，
  注入 QQMusic.exe 进程解密。
- **第二步**：转码。使用 ffmpeg `libmp3lame 320k` 编码并保留元数据，转码后
  经 ffprobe 参数验证 + ffmpeg 完整解码校验，通过才发布为最终文件。

## 项目结构

```
qq-music-mp3-converter/
├── main.py                  # 统一 CLI 入口
├── build.ps1                # 一键打包 exe（PyInstaller）
├── qqmusic/
│   ├── decrypt.py           # 第一步：解密后端（qmc / frida）
│   ├── convert.py           # 第二步：ffmpeg 转 MP3 + 三重校验
│   ├── pipeline.py          # 两步流程编排（单文件 / 批量）
│   ├── monitor.py           # 监控模式（稳定性跟踪、独占检测、单实例）
│   └── paths.py             # 工具二进制自动探测
├── vendor/                  # 归档的原项目
│   ├── qmc-decoder/                  # 原 Rust 解密器（含源码与文档）
│   └── QQ-Music-Audio-Decryption-Tool/  # 原 Python + Frida 工具
└── docs/
```

## 从源码运行

```powershell
pip install -r requirements.txt   # Frida 备选后端才需要
python main.py batch -i <输入目录> -o <输出目录>
```

## 自行打包 exe

```powershell
.\build.ps1   # 产物：dist\QQMusicMP3Converter.exe（内置 qmc-decoder）
```

工具二进制自动探测（也可用 `--qmc-decoder` / `--ffmpeg` / `--ffprobe` 指定）：

- `qmc-decoder.exe`：项目 `bin/`、`vendor/qmc-decoder/target/release/`、
  `F:\work\audio-tools\qmc-decoder-v1.2.0\bin\`
- `ffmpeg.exe` / `ffprobe.exe`：项目 `bin/`、`F:\work\audio-tools\ffmpeg\...`

## 用法

```powershell
# 批量两步转换（默认输入 QQ 音乐下载目录）
python main.py batch -i "C:\Users\123456\Music\VipSongsDownload" -o "C:\Users\123456\Music\VipSongsDownload_MP3"

# 持续监控：新文件稳定后自动转换
python main.py monitor -i "C:\Users\123456\Music\VipSongsDownload" -o "C:\Users\123456\Music\VipSongsDownload_MP3"

# 仅第一步：解密为中间格式（ogg/flac/mp3）
python main.py decrypt -i <输入目录> -o <中间格式目录>

# 仅第二步：中间格式转 MP3
python main.py convert -i <中间格式目录> -o <MP3目录>

# 使用 Frida 备选解密后端（需 QQ 音乐客户端运行）
python main.py batch -i <输入目录> -o <输出目录> --decoder frida
```

## 常用参数

| 参数 | 说明 |
|---|---|
| `-i / --input` | 输入目录，可重复指定多个 |
| `-o / --output` | MP3 输出目录 |
| `--decoder qmc\|frida` | 解密后端，默认 `qmc` |
| `--intermediate-dir` | 中间格式目录，默认 `<output>/_intermediate` |
| `--no-keep-intermediate` | 不保留中间格式文件（默认保留） |
| `--qmc-decoder / --ffmpeg / --ffprobe / --hook-script` | 覆盖工具路径 |
| `--max-files` | 最多转换文件数（0 不限制） |
| `--verbose` | 调试日志 |

## 注意事项

- 默认输出目录为 `C:\Users\<用户名>\Music\VipSongsDownload_MP3`。
- `musicex` 尾部（新版 QQ 音乐 ≥ 19.57）文件需要 QQ 音乐客户端运行才能自动
  获取 ekey；旧格式文件无需客户端。
- Frida 后端仅支持 `.mflac` / `.mgg`，且 QQ 音乐客户端必须运行。
- 转换失败会记录日志并继续处理其他文件；监控模式会自动延迟重试。
