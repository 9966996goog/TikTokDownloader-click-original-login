# -*- coding: utf-8 -*-
"""应用层：配置、Cookie、下载记录和参数更新（原版逻辑）。

界面在 main_click.py，下载引擎在 main_terminal.py；这里只
管启动时读配置、设置变更后重读、后台定时更新 TikTok 参数。
登录保留原版方式：粘贴 Cookie 保存（module/cookie.py）。
"""

from asyncio import run
from threading import Event, Thread
from time import sleep

from src.config import Parameter, Settings
from src.custom import COOKIE_UPDATE_INTERVAL, TEXT_REPLACEMENT, VOLUME
from src.manager import Database, DownloadRecorder
from src.module import Cookie, MigrateFolder
from src.record import BaseLogger, LoggerManager
from src.tools import ColorfulConsole, RenameCompatible, remove_empty_directories
from src.translation import switch_language

__all__ = ["TikTokDownloader"]


class TikTokDownloader:
    def __init__(self):
        RenameCompatible.migration_file()
        self.console = ColorfulConsole(debug=False)
        self.logger = None
        self.recorder = None
        self.settings = Settings(VOLUME, self.console)
        self.event_cookie = Event()
        self.cookie = Cookie(self.settings, self.console)
        self.params_task = None
        self.parameter = None
        self.database = Database()
        self.config = None
        self.option = None

    async def read_config(self):
        self.config = self.__format_config(await self.database.read_config_data())
        self.option = self.__format_config(await self.database.read_option_data())
        switch_language(self.option["Language"])

    @staticmethod
    def __format_config(config: list) -> dict:
        return {i["NAME"]: i["VALUE"] for i in config}

    async def __aenter__(self):
        await self.database.__aenter__()
        await self.read_config()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.database.__aexit__(exc_type, exc_val, exc_tb)
        if self.parameter:
            await self.parameter.close_client()
            self.close()

    def check_config(self):
        self.recorder = DownloadRecorder(
            self.database,
            self.config["Record"],
            self.console,
        )
        self.logger = {1: LoggerManager, 0: BaseLogger}[self.config["Logger"]]

    async def change_config(self, key: str):
        self.config[key] = 0 if self.config[key] else 1
        await self.database.update_config_data(key, self.config[key])
        self.check_config()
        await self.check_settings()

    async def check_settings(self, restart=True):
        if restart:
            await self.parameter.close_client()
        self.parameter = Parameter(
            self.settings,
            self.cookie,
            logger=self.logger,
            console=self.console,
            **self.settings.read(),
            recorder=self.recorder,
        )
        MigrateFolder(self.parameter).compatible()
        self.parameter.set_headers_cookie()
        self.restart_cycle_task(restart)
        self.parameter.CLEANER.set_rule(TEXT_REPLACEMENT, True)

    def periodic_update_params(self):
        async def inner():
            while not self.event_cookie.is_set():
                await self.parameter.update_params()
                if self.event_cookie.wait(COOKIE_UPDATE_INTERVAL):
                    break

        run(inner())

    def restart_cycle_task(self, restart=True):
        if restart:
            self.event_cookie.set()
            while self.params_task is not None and self.params_task.is_alive():
                sleep(0.2)
        self.event_cookie.clear()
        self.params_task = Thread(
            target=self.periodic_update_params, daemon=True
        )
        self.params_task.start()

    def close(self):
        self.event_cookie.set()
        if self.params_task is not None and self.params_task.is_alive():
            self.params_task.join(timeout=5)
        if self.params_task is not None and self.params_task.is_alive():
            self.logger.console_muted = True
        if self.parameter.folder_mode:
            remove_empty_directories(self.parameter.ROOT)
            remove_empty_directories(self.parameter.root)
        self.parameter.logger.info("正在关闭程序")
