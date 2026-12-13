"""生成应用图标 assets/airelay.ico。

复用托盘图标的同一套矢量绘制逻辑（airelay.desktop.tray.build_icon_image），
先画 256px 母版，再让 Pillow 缩出多分辨率，保证 exe / 窗口 / 托盘观感一致。
托盘本身仍用运行时矢量绘制，ico 只服务于 exe 图标与窗口标题栏。

用法：.venv/Scripts/python scripts/make_icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TARGET = ROOT / "assets" / "airelay.ico"
SIZES = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]


def main() -> int:
    from airelay.desktop.tray import build_icon_image

    image = build_icon_image(256)
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    image.save(TARGET, format="ICO", sizes=SIZES)
    print(f"已生成 {TARGET}（含 {'/'.join(str(s[0]) for s in SIZES)} 共 {len(SIZES)} 个尺寸）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
