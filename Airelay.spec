# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包规格：本地 AI 中转站（Windows 桌面版，单目录模式）。

用法（项目根目录，且 .venv 已装好 requirements-desktop.txt + pyinstaller）：
    .venv/Scripts/pyinstaller Airelay.spec --noconfirm

为什么选单目录而不是单文件（onefile）：
- 启动快：onefile 每次启动都要把整个 bundle 解压到临时目录，托盘常驻软件
  冷启动慢好几秒，而且「主进程 + 窗口子进程」的双实例形态会解压两份；
- 杀软友好：onefile 自解压壳是误报重灾区，单目录布局配合明文版本信息
  （packaging/version_info.txt）能显著降低 Defender 的误判概率；
- 升级简单：整目录覆盖即可，数据都在 %LOCALAPPDATA%\\airelay，与程序分离。

产出：dist/Airelay/Airelay.exe（+ _internal 依赖目录）。
"""

from PyInstaller.utils.hooks import collect_submodules

datas = [
    ("airelay/web", "airelay/web"),
]

hiddenimports = collect_submodules("airelay") + [
    # uvicorn 动态导入的子模块（不同版本布局略有差异，多列无害）
    "uvicorn.logging",
    "uvicorn.loops", "uvicorn.loops.auto",
    "uvicorn.protocols", "uvicorn.protocols.http", "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.wsproto_impl", "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan", "uvicorn.lifespan.on", "uvicorn.lifespan.off",
    "sqlalchemy.dialects.sqlite",
    "aiosqlite",
    # 托盘（Windows 后端 + 画图标）
    "pystray._win32", "pystray._util.win32",
    "PIL.Image", "PIL.ImageDraw",
]


def _importable(name: str) -> bool:
    try:
        __import__(name)
        return True
    except Exception:
        return False


# 内嵌 WebView（WebView2 渲染）：构建环境装了 pythonnet 才把它带上；
# 没装也没关系，运行时自动降级到 Edge/Chrome 独立窗口。
if _importable("pythonnet") and _importable("webview"):
    hiddenimports += (
        collect_submodules("clr_loader")
        + ["pythonnet", "webview.platforms.winforms", "webview.platforms.edgechromium"]
    )
    print("spec: 已包含 pywebview + WebView2 后端")
else:
    print("spec: 构建环境缺少 pythonnet/webview，exe 将使用 Chromium 独立窗口降级")

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # tkinter（剪贴板首选后端，缺了自动降级 clip.exe）与 pytest 无需进发行版；
    # distutils/setuptools 在 3.14 + PyInstaller 6.22 下排除会与内部导入冲突，不再排除
    excludes=["tkinter", "pytest"],
    noarchive=False,
    # 不开 optimize：会剥掉模块 __doc__，而 CLI 的 --help 结尾示例正来自它
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Airelay",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # 压缩壳是杀软误报重灾区，发行版明确禁用
    console=False,  # 桌面常驻软件：不带黑控制台；诊断走数据目录 logs/
    icon="assets/airelay.ico",
    version="packaging/version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Airelay",
)
