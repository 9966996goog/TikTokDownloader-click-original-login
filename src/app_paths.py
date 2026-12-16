# -*- coding: utf-8 -*-
"""程序文件放哪：自己一个桌面「TikTok下载器点击版」文件夹。

不管 exe 放在哪，Volume（设置含 Cookie、下载记录、缓存、
默认下载）永远用桌面上这一个文件夹，跟其他版本完全分开，
不互串、不去别的文件夹抄 Cookie。桌面位置先问 Windows
本身（可能被 OneDrive 重定向），问不到再退到用户目录
Desktop，再不行退回 exe 旁边，保证打得开。旧版在 exe
旁边生成的 Volume 会搬/合并进来，不覆盖已有的。
源码直接跑（没打包）时用仓库根目录。
"""

import os
import shutil
import sys
from pathlib import Path

APP_FOLDER_NAME = "TikTok下载器点击版"

_LEGACY_FOLDERS = ("Volume", "static", "locale")
_LEGACY_MARKERS = {
    "Volume": ("settings.json", "DouK-Downloader.db"),
    "static": ("images/DouK-Downloader.ico", "js/tiktok-web-params.js"),
    "locale": ("zh_CN/LC_MESSAGES",),
}

_cached_home: Path | None = None


def app_home(
    exe_dir: Path | None = None,
    desktop: Path | None = None,
    user_home: Path | None = None,
    environ: dict | None = None,
) -> Path:
    global _cached_home
    injected = (
        exe_dir is not None
        or desktop is not None
        or user_home is not None
        or environ is not None
    )
    if not injected:
        if not getattr(sys, "frozen", False):
            return Path(__file__).resolve().parent.parent
        if _cached_home is not None:
            return _cached_home
    if exe_dir is None:
        exe_dir = Path(sys.executable).resolve().parent
    desktop_candidates = _desktop_candidates(
        desktop, user_home, environ, injected
    )
    ordered = [d for d in desktop_candidates if d.is_dir()] + [
        d for d in desktop_candidates if not d.is_dir()
    ]
    candidates = [d / APP_FOLDER_NAME for d in ordered]
    candidates.append(
        exe_dir if exe_dir.name == APP_FOLDER_NAME else exe_dir / APP_FOLDER_NAME
    )
    for home in candidates:
        try:
            home.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
        _migrate_old_settings(exe_dir, desktop_candidates, home)
        if not injected:
            _cached_home = home
        return home
    if not injected:
        _cached_home = exe_dir
    return exe_dir


def _desktop_candidates(primary, user_home, environ, injected):
    candidates: list[Path] = []

    def add(path) -> None:
        if path is None:
            return
        try:
            candidate = Path(path)
        except (TypeError, ValueError):
            return
        if candidate not in candidates:
            candidates.append(candidate)

    if primary is not None:
        add(primary)
    elif not injected:
        add(_known_folder_desktop())
    if user_home is not None or environ is not None or not injected:
        home = None
        if user_home is not None:
            home = Path(user_home)
        elif not injected:
            try:
                home = Path.home()
            except (OSError, RuntimeError):
                home = None
        env = environ if environ is not None else (os.environ if not injected else {})
        if home is not None:
            add(home / "Desktop")
            add(home / "桌面")
        for key in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
            value = env.get(key) if env else None
            if value:
                add(Path(value) / "Desktop")
                add(Path(value) / "桌面")
        if home is not None:
            add(home / "OneDrive" / "Desktop")
            add(home / "OneDrive" / "桌面")
            try:
                for onedrive in sorted(home.glob("OneDrive*")):
                    if onedrive.is_dir():
                        add(onedrive / "Desktop")
                        add(onedrive / "桌面")
            except OSError:
                pass
    return candidates


def _known_folder_desktop() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from uuid import UUID

        folder_id = ctypes.create_string_buffer(
            UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}").bytes_le, 16
        )
        path_ptr = ctypes.c_wchar_p()
        result = ctypes.windll.shell32.SHGetKnownFolderPath(
            folder_id, 0, None, ctypes.byref(path_ptr)
        )
        if result != 0 or not path_ptr.value:
            return None
        try:
            return Path(path_ptr.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(path_ptr)
    except Exception:
        return None


def _old_homes(exe_dir, desktop_candidates, home):
    """本程序自己的旧设置可能待的地方（装着 Volume 的那一层）。
    其他版本的文件夹永远不在这里，不搬、不抄。"""
    homes: list[Path] = []
    named = exe_dir if exe_dir.name == APP_FOLDER_NAME else exe_dir / APP_FOLDER_NAME
    home_resolved = home.resolve()
    for candidate in [named, exe_dir]:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved != home_resolved and resolved not in homes:
            homes.append(resolved)
    return homes


def _migrate_old_settings(exe_dir, desktop_candidates, home) -> None:
    try:
        old_homes = _old_homes(exe_dir, desktop_candidates, home)
    except Exception:
        return
    for old_home in old_homes:
        trusted = old_home.name == APP_FOLDER_NAME
        for name in _LEGACY_FOLDERS:
            old = old_home / name
            if not old.is_dir():
                continue
            if not trusted and not any(
                (old / marker).exists() for marker in _LEGACY_MARKERS[name]
            ):
                continue
            _merge_move(old, home / name)


def _merge_move(old: Path, new: Path) -> None:
    try:
        if old.resolve() == new.resolve():
            return
        new.mkdir(parents=True, exist_ok=True)
        for child in list(old.iterdir()):
            dest = new / child.name
            try:
                if child.is_dir() and dest.is_dir():
                    _merge_move(child, dest)
                elif not dest.exists():
                    shutil.move(str(child), str(dest))
            except OSError:
                continue
        old.rmdir()
    except OSError:
        pass
