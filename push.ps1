# ===== 推送脚本：将本地 main 推送到 GitHub =====
# 本机 git schannel TLS 在沙箱环境下不可用，此脚本用 gh token 直连推送。
# 用法：.\push.ps1  [可选: 提交信息]
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$msg = $args[0]
if ($msg) {
    git add -A
    git commit -m $msg
}

$token = gh auth token
if (-not $token) {
    Write-Error "gh 未登录，请先运行 gh auth login"
}

git -c http.sslBackend=openssl -c credential.helper= push "https://x-access-token:$token@github.com/chaoccccc/qq-music-mp3-converter.git" main:main
Write-Host "推送完成" -ForegroundColor Green
