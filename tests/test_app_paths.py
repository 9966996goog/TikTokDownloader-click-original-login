# -*- coding: utf-8 -*-
"""文件位置测试：自己一个桌面「TikTok下载器点击版」文件夹。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.app_paths import APP_FOLDER_NAME, app_home


def test_desktop_folder_regardless_of_exe_dir(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert home == desktop / "TikTok下载器点击版"
    assert APP_FOLDER_NAME == "TikTok下载器点击版"
    assert not (exe_dir / "TikTok下载器点击版").exists()


def test_other_versions_folders_untouched(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    other = desktop / "TikTok下载器" / "Volume"
    other.mkdir(parents=True)
    (other / "settings.json").write_text(
        '{"cookie_tiktok": "sessionid_ss=other"}', encoding="utf-8"
    )
    exe_dir = tmp_path / "Downloads"
    exe_dir.mkdir()
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    # 不抄其他版本的 Cookie，自己的文件夹里没有 settings
    assert not (home / "Volume" / "settings.json").exists()
    assert "other" in (other / "settings.json").read_text(encoding="utf-8")


def test_own_old_volume_migrates_without_overwrite(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    exe_dir = tmp_path / "Downloads"
    old_volume = exe_dir / "Volume"
    old_volume.mkdir(parents=True)
    (old_volume / "settings.json").write_text(
        '{"cookie_tiktok": "sessionid_ss=mine"}', encoding="utf-8"
    )
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    moved = home / "Volume" / "settings.json"
    assert "mine" in moved.read_text(encoding="utf-8")
    assert not old_volume.exists()


def test_exe_inside_own_folder(tmp_path):
    desktop = tmp_path / "Desktop"
    desktop.mkdir()
    exe_dir = desktop / "TikTok下载器点击版"
    exe_dir.mkdir()
    home = app_home(exe_dir=exe_dir, desktop=desktop, environ={})
    assert home == exe_dir
