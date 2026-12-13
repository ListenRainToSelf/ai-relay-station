"""控制台窗口：优先 pywebview 内嵌窗口（WebView2 渲染），其次 Chromium 系应用的「独立窗口」模式。

之所以不把 pywebview 作为硬依赖：NAS/Linux 服务端根本不需要 GUI，
Windows 上也常常没装 pythonnet。这里做成三级降级，任何环境都能打开控制台。

渲染形态取舍（按优先级）：
1. **pywebview + WebView2（EdgeChromium）**——真正的独立桌面窗口：有自己的任务栏图标、
   无地址栏、与系统浏览器会话隔离，渲染引擎是系统自带的 Evergreen WebView2，
   不依赖用户装没装 Edge/Chrome。窗口底色与控制台同色、页面就绪前有品牌加载页，不闪白。
   唯一前提是 WebView2 运行时（Win10 21H2+/Win11 出厂自带，老系统装一次即可）。
   **绝不静默回退到 IE 内核（mshtml）**：现代 CSS 会整页崩坏，宁可降级去 Chromium 独立窗口。
2. **Chromium 系 `--app` 独立窗口**——用系统已装的 Edge/Chrome 起 app 模式，
   一样无地址栏、任务栏显示站点图标。
3. **默认浏览器**——最后的兜底，普通标签页打开。
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

log = logging.getLogger(__name__)

WINDOW_TITLE = "本地 AI 中转站 · 控制台"

# 页面就绪前的占位页：与控制台同底色（#0d1117），避免 WebView 白闪一瞬
_LOADING_SPLASH = """<!doctype html><html><head><meta charset="utf-8">
<style>html,body{height:100%;margin:0;background:#0d1117}
.wrap{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:22px;
font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#8b949e}
.spin{width:34px;height:34px;border-radius:50%;border:3px solid #21262d;border-top-color:#38bdf8;
animation:s .9s linear infinite}@keyframes s{to{transform:rotate(360deg)}}
p{margin:0;font-size:13px;letter-spacing:.12em}</style></head>
<body><div class="wrap"><div class="spin"></div><p>本地 AI 中转站 · 控制台启动中</p></div></body></html>"""

# Chromium 系浏览器的常见可执行文件名（用 --app= 起独立窗口）
_CHROMIUM_CANDIDATES = [
    "msedge",
    "chrome",
    "chromium",
    "chromium-browser",
    "brave",
    "brave-browser",
    "google-chrome",
    "google-chrome-stable",
    "microsoft-edge",
    "microsoft-edge-stable",
]

_WINDOWS_PATHS = [
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe",
    r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe",
]

# WebView2 Evergreen 运行时的注册表位置（官方判定口径，pv 为版本号）
_WEBVIEW2_CLIENT_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
_WEBVIEW2_REG_KEYS = (
    ("HKLM", r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
    ("HKLM", r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
    ("HKCU", r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
)


def pywebview_available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:
        return False
    return True


def webview2_runtime_available() -> bool:
    """检测 WebView2 Evergreen 运行时是否已安装（仅 Windows 有意义）。

    为什么自己查注册表而不靠 pywebview 报错：线程方式启动时异常发生在
    后台线程里，外面已经返回「pywebview」拿不到失败信号。提前探明，
    没有运行时就直接走 Chromium 独立窗口，绝不用 IE 内核渲染现代控制台。
    """
    if sys.platform != "win32":
        return False
    try:
        import winreg
    except ImportError:
        return False
    hive_map = {
        "HKLM": winreg.HKEY_LOCAL_MACHINE,
        "HKCU": winreg.HKEY_CURRENT_USER,
    }
    for hive_name, sub_key in _WEBVIEW2_REG_KEYS:
        hive = hive_map.get(hive_name)
        if hive is None:
            continue
        try:
            with winreg.OpenKey(hive, f"{sub_key}\\{_WEBVIEW2_CLIENT_GUID}") as key:
                pv, _ = winreg.QueryValueEx(key, "pv")
                return bool(pv and pv not in ("", "0.0.0.0"))
        except OSError:
            continue
    return False


def find_chromium() -> str | None:
    for name in _CHROMIUM_CANDIDATES:
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        for pattern in _WINDOWS_PATHS:
            expanded = os.path.expandvars(pattern)
            if os.path.isfile(expanded):
                return expanded
    elif sys.platform == "darwin":
        for path in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ):
            if os.path.isfile(path):
                return path
    return None


def focus_console_window(title: str = WINDOW_TITLE) -> bool:
    """把已打开的控制台窗口拉到前台，找到并成功置前返回 True。

    托盘菜单点「打开控制台」时窗口可能已存在：子进程复用解决的是「别开两个」，
    这里解决的是「用户还想看到它」——最小化时先还原，再置顶。
    SwitchToThisWindow 不受系统前台锁限制，比裸 SetForegroundWindow 可靠。
    """
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        SW_RESTORE = 9
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        try:
            user32.SwitchToThisWindow(hwnd, True)
        except Exception:
            pass
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        log.debug("聚焦控制台窗口失败", exc_info=True)
        return False


def open_console(
    url: str,
    *,
    profile_dir: Path | None = None,
    width: int = 1360,
    height: int = 900,
    prefer: str = "auto",
    blocking: bool = False,
) -> str:
    """打开控制台窗口，返回实际使用的方式（pywebview / chromium / browser）。"""
    if prefer in ("auto", "pywebview") and pywebview_available():
        if sys.platform == "win32" and not webview2_runtime_available():
            # WebView2 运行时缺失：不进 pywebview（否则会静默掉进 IE 内核）
            log.info("未检测到 WebView2 运行时，改用 Chromium 独立窗口渲染")
        else:
            try:
                return _open_pywebview(url, width=width, height=height, blocking=blocking)
            except Exception:
                log.warning("pywebview 启动失败，改用浏览器独立窗口", exc_info=True)
                if prefer == "pywebview":
                    raise

    chromium = find_chromium() if prefer in ("auto", "chromium") else None
    if chromium:
        _open_chromium(
            chromium,
            url,
            profile_dir=profile_dir,
            width=width,
            height=height,
            wait=blocking,
        )
        return "chromium"

    webbrowser.open(url)
    return "browser"


def _open_pywebview(url: str, *, width: int, height: int, blocking: bool) -> str:
    import inspect

    import webview

    kwargs: dict = dict(
        title=WINDOW_TITLE,
        url=url,
        width=width,
        height=height,
        min_size=(900, 620),
        text_select=True,
        background_color="#0d1117",  # 与控制台同底色：首帧不闪白
    )
    # pywebview 5.x 有 loading（页面就绪前的品牌加载页），6.x 移除了该参数——
    # 按签名探测，两代都兼容；6.x 下暗色底色已足够避免白闪
    if "loading" in inspect.signature(webview.create_window).parameters:
        kwargs["loading"] = _LOADING_SPLASH
    window = webview.create_window(**kwargs)
    if sys.platform == "win32":
        # 明确指定 WebView2 后端；缺失运行时的场景已在 open_console 里提前拦掉
        gui = "edgechromium"
    else:
        gui = None

    def _run() -> None:
        try:
            webview.start(gui=gui)
        except Exception:
            log.exception("pywebview 窗口线程异常退出")

    if blocking:
        _run()
    else:
        threading.Thread(target=_run, name="airelay-webview", daemon=True).start()
    return "pywebview"


def _open_chromium(
    executable: str,
    url: str,
    *,
    profile_dir: Path | None,
    width: int,
    height: int,
    wait: bool = False,
) -> None:
    args = [
        executable,
        f"--app={url}",
        f"--window-size={width},{height}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate,MediaRouter",
    ]
    if profile_dir is not None:
        profile_dir.mkdir(parents=True, exist_ok=True)
        args.append(f"--user-data-dir={profile_dir}")
    kwargs: dict = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True
    process = subprocess.Popen(args, **kwargs)
    if wait:
        # 窗口子进程形态：等浏览器主进程退出，维持「窗口活着 = 子进程活着」的
        # 语义——否则子进程开完窗口就退出，托盘再点会开出第二个重复窗口。
        # 独立 profile（DesktopApp 总会传）保证这个 Edge/Chrome 实例只属于本窗口。
        try:
            process.wait()
        except Exception:
            log.debug("等待浏览器窗口进程退出失败", exc_info=True)


# --------------------------------------------------------------------------- #
# 独立进程入口：`python -m airelay.desktop.window --url http://127.0.0.1:8000/admin`
# 桌面托盘用它把 WebView 窗口放进自己的进程，规避 GUI 主线程限制；
# 打包成 exe 后由 `Airelay.exe --open-console`（见 __main__.py 的隐藏开关）走同一个入口。
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    from ..logging_setup import ensure_console_streams

    # 打包成窗口化 exe 后子进程同样没有标准流，先把流兜住再配日志
    ensure_console_streams()
    parser = argparse.ArgumentParser(description="打开本地 AI 中转站控制台窗口")
    parser.add_argument("--url", required=True)
    parser.add_argument("--profile-dir", default="")
    parser.add_argument("--log-file", default="", help="窗口进程日志（可选，用于打包版排障）")
    parser.add_argument("--width", type=int, default=1360)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--prefer", default="auto", choices=("auto", "pywebview", "chromium", "browser"))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.log_file:
        try:
            from logging.handlers import RotatingFileHandler

            handler = RotatingFileHandler(
                args.log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8"
            )
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
            logging.getLogger().addHandler(handler)
        except OSError:
            pass
    profile = Path(args.profile_dir).expanduser() if args.profile_dir else None
    # 独立进程里让 pywebview 阻塞运行，窗口关掉即进程退出
    mode = open_console(
        args.url,
        profile_dir=profile,
        width=args.width,
        height=args.height,
        prefer=args.prefer,
        blocking=True,
    )
    log.info("控制台窗口已打开（%s）：%s", mode, args.url)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
