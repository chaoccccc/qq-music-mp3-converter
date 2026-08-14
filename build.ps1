# ===== 打包脚本：一键生成 QQMusicMP3Converter.exe =====
# 用法：.\build.ps1
# 产物：dist\QQMusicMP3Converter.exe（单文件，内置 qmc-decoder）
# 说明：ffmpeg 体积大（~160MB）不内置；exe 运行时自动探测
#       PATH/常见位置中的 ffmpeg，或用 --ffmpeg/--ffprobe 指定。
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

# 0. 本机打包环境（手动安装的 PyInstaller 与临时目录补丁）
if (Test-Path "F:\work\_analysis\pysite") {
    $env:PYTHONPATH = "F:\work\_analysis\pysite;F:\work\_analysis\pyenv\site"
}
$env:TMP = Join-Path $Root "build_tmp"
$env:TEMP = $env:TMP
New-Item -ItemType Directory -Force -Path $env:TMP | Out-Null

# 1. 检查 PyInstaller
python -m PyInstaller --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "安装 PyInstaller ..." -ForegroundColor Yellow
    python -m pip install pyinstaller
}

# 2. 准备内置资源：qmc-decoder.exe 与 Frida hook 脚本
$binDir = Join-Path $Root "bin"
New-Item -ItemType Directory -Force -Path $binDir | Out-Null
$qmcExe = @(
    (Join-Path $binDir "qmc-decoder.exe"),
    (Join-Path $Root "vendor\qmc-decoder\target\release\qmc-decoder.exe"),
    "F:\work\audio-tools\qmc-decoder-v1.2.0\bin\qmc-decoder.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $qmcExe) {
    Write-Error "未找到 qmc-decoder.exe，请先编译 vendor\qmc-decoder 或放入 bin\"
}
Copy-Item $qmcExe (Join-Path $binDir "qmc-decoder.exe") -Force

$hookJs = Join-Path $Root "vendor\QQ-Music-Audio-Decryption-Tool\hook_qq_music.js"
if (-not (Test-Path $hookJs)) {
    Write-Error "未找到 hook_qq_music.js"
}

# 3. 生成图标（如不存在）
$iconPy = Join-Path $Root "scripts\make_icon.py"
$icon = Join-Path $Root "app.ico"
if (-not (Test-Path $icon)) {
    python $iconPy
}
$versionFile = Join-Path $Root "version.txt"

# 4. PyInstaller 打包（onefile + 图标 + 版本信息）
python -m PyInstaller --noconfirm --clean --onefile --name "QQMusicMP3Converter" `
    --icon "$icon" `
    --version-file "$versionFile" `
    --add-binary "$binDir\qmc-decoder.exe;." `
    --add-data "$hookJs;." `
    --collect-submodules qqmusic `
    main.py

Write-Host ""
Write-Host "打包完成: $Root\dist\QQMusicMP3Converter.exe" -ForegroundColor Green
