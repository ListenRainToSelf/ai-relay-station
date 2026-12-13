# 一键构建 Windows 桌面版（exe）。
#
# 前置：本机装有 Python 3.11+。脚本会自动完成 建虚拟环境 -> 装依赖 -> 生成图标
#       -> PyInstaller 打包 -> 组装发布目录，全程幂等（重复运行安全）。
# 用法：powershell -ExecutionPolicy Bypass -File scripts\build-windows-exe.ps1
# 产出：dist\Airelay\Airelay.exe（单目录模式）
#       dist\Airelay-windows-x64-<版本>.zip（可直接分发的压缩包）

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "[1/5] 创建虚拟环境 .venv"
    python -m venv .venv
} else {
    Write-Host "[1/5] 复用现有 .venv"
}

Write-Host "[2/5] 安装依赖（桌面版 + 打包工具）"
& $venvPy -m pip install -q -r requirements-desktop.txt pyinstaller

Write-Host "[3/5] 生成应用图标"
& $venvPy scripts\make_icon.py

Write-Host "[4/5] PyInstaller 打包（单目录）"
& $venvPy -m PyInstaller Airelay.spec --noconfirm

$dist = Join-Path $root "dist\Airelay"
$exe = Join-Path $dist "Airelay.exe"
if (-not (Test-Path $exe)) { throw "打包失败：未找到 $exe" }

Write-Host "[5/5] 组装发布目录"
Copy-Item (Join-Path $root "使用说明.txt") $dist -Force

$version = (& $venvPy -c "import sys; sys.path.insert(0, $root); from airelay.version import __version__; print(__version__)").Trim()
$zip = Join-Path $root "dist\Airelay-windows-x64-$version.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path $dist -DestinationPath $zip -Force

Write-Host ""
Write-Host "构建完成："
Write-Host "  程序目录  $dist"
Write-Host "  可执行    $exe"
Write-Host "  分发包    $zip"
