# -*- coding: utf-8 -*-
"""TikTok 账号作品批量下载引擎（原版 TikTokDownloader 5.8 逻辑）。

只保留账号作品一条路：解析主页链接、拉作品列表、提取、
下载。拉列表时边找边下：每拿到一页就把这一页交给下载，
不用等全部页拉完；下载并发、跳过已下载、失败重试、命名
和画质全部沿用原版。没有直播、合集、文本文档读等入口。
"""

import asyncio
from datetime import date
from time import time
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ..custom import suspend
from ..downloader import Downloader
from ..extract import Extractor
from ..interface import API, AccountTikTok, InfoTikTok
from ..link import ExtractorTikTok
from ..manager import Cache
from ..storage import RecordManager
from ..translation import _

if TYPE_CHECKING:
    from ..config import Parameter
    from ..manager import Database

__all__ = ["TikTok"]


class TikTok:
    def __init__(
        self,
        parameter: "Parameter",
        database: "Database",
        server_mode: bool = False,
    ):
        self.parameter = parameter
        self.database = database
        self.console = parameter.console
        self.logger = parameter.logger
        API.init_progress_object(server_mode)
        self.links_tiktok = ExtractorTikTok(parameter)
        self.downloader = Downloader(parameter, server_mode)
        self.extractor = Extractor(parameter)
        self.record = RecordManager()
        self.settings = parameter.settings
        self.accounts_tiktok = parameter.accounts_urls_tiktok
        self.running = True
        self.ffmpeg = parameter.ffmpeg.state
        self.cache = Cache(
            parameter,
            self.database,
            "mark" in parameter.name_format,
            "nickname" in parameter.name_format,
        )

    def _summarize(self, count: SimpleNamespace) -> None:
        elapsed = time() - count.time
        self.logger.info(
            _(
                "程序共处理 {0} 个账号，成功 {1} 个，失败 {2} 个，"
                "耗时 {3} 分钟 {4} 秒"
            ).format(
                count.success + count.failed,
                count.success,
                count.failed,
                int(elapsed // 60),
                int(elapsed % 60),
            )
        )

    async def account_detail_batch_tiktok(self) -> None:
        accounts = self.accounts_tiktok
        count = SimpleNamespace(time=time(), success=0, failed=0)
        self.logger.info(
            _("共有 {count} 个账号的作品等待下载").format(count=len(accounts))
        )
        for index, data in enumerate(accounts, start=1):
            sec_user_id = await self.check_sec_user_id(data.url, True)
            if not sec_user_id:
                self.logger.warning(
                    _("保存账号 {url} 没认出主页链接").format(url=data.url)
                )
                count.failed += 1
                continue
            if not await self.deal_account_detail(
                index,
                **vars(data),
                sec_user_id=sec_user_id,
            ):
                count.failed += 1
                continue
            count.success += 1
            if index != len(accounts):
                await suspend(index, self.console)
        self._summarize(count)

    async def account_detail_handle(self, links: list[str]) -> None:
        count = SimpleNamespace(time=time(), success=0, failed=0)
        for index, sec_user_id in enumerate(links, start=1):
            if not await self.deal_account_detail(
                index, sec_user_id=sec_user_id
            ):
                count.failed += 1
                continue
            count.success += 1
            if index != len(links):
                await suspend(index, self.console)
        self._summarize(count)

    async def check_sec_user_id(self, url: str, tiktok: bool = True) -> str:
        links = await self.links_tiktok.run(
            url, "user", proxy=getattr(self.parameter, "proxy_tiktok", None)
        )
        return links[0] if links else ""

    async def get_user_info_data(
        self,
        tiktok: bool = True,
        cookie: str = None,
        proxy: str = None,
        unique_id: str = "",
        sec_user_id: str = "",
    ):
        return await InfoTikTok(
            self.parameter,
            cookie,
            proxy or getattr(self.parameter, "proxy_tiktok", None),
            unique_id,
            sec_user_id,
        ).run()

    async def deal_account_detail(
        self,
        index: int,
        sec_user_id: str,
        mark: str = "",
        tab: str = "post",
        earliest: str = "",
        latest: str = "",
        pages: int = None,
        cookie: str = None,
        proxy: str = None,
        **kwargs,
    ):
        self.logger.info(
            _("开始处理第 {index} 个账号").format(index=index)
            if index
            else _("开始处理账号")
        )
        info = await self.get_user_info_data(
            True, cookie, proxy, sec_user_id=sec_user_id
        )
        if not info:
            self.logger.info(
                _(
                    "{sec_user_id} 获取账号信息失败，请检查 Cookie 登录状态！"
                ).format(sec_user_id=sec_user_id)
            )
        account = AccountTikTok(
            self.parameter,
            cookie,
            proxy or getattr(self.parameter, "proxy_tiktok", None),
            sec_user_id,
            tab or "post",
            earliest,
            latest,
            pages,
        )
        # 边找边下：每拉到一页就把这一页排进下载队列，
        # 拉下一页和下载这一页同时进行，第一批立刻开下。
        queue: asyncio.Queue = asyncio.Queue()
        seen = 0

        async def on_page() -> None:
            nonlocal seen
            await account.early_stop()
            chunk = account.response[seen:]
            seen = len(account.response)
            if chunk:
                await queue.put(list(chunk))

        async def consume() -> None:
            while True:
                chunk = await queue.get()
                if chunk is None:
                    return
                await self._batch_process_detail(
                    chunk,
                    tiktok=True,
                    info=info,
                    mark=mark,
                    user_id=sec_user_id,
                    mode=tab or "post",
                    earliest=account.earliest,
                    latest=account.latest,
                )

        consumer = asyncio.create_task(consume())
        try:
            await account.run(callback=on_page)
        except BaseException:
            consumer.cancel()
            raise
        await queue.put(None)
        await consumer
        if not seen:
            return None
        return True

    async def _batch_process_detail(
        self,
        data: list[dict],
        tiktok: bool = True,
        info: dict = None,
        mode: str = "post",
        mark: str = "",
        user_id: str = "",
        earliest: date = None,
        latest: date = None,
    ):
        id_, name, mark = self.extractor.preprocessing_data(
            info or data,
            tiktok,
            mode,
            mark,
            user_id,
            "",
            "",
            "",
            "",
        )
        if not all((id_, name, mark)):
            self.logger.error(_("提取账号信息发生错误！"))
            return False
        self.logger.info(f"主播：{name or mark}")
        prefix = "UID"
        suffix = _("发布作品")
        old_mark = (
            f"{m['MARK']}_{suffix}"
            if (m := await self.cache.has_cache(id_))
            else None
        )
        root, params, logger = self.record.run(self.parameter)
        async with logger(
            root,
            name=f"{prefix}{id_}_{mark}_{suffix}",
            old=old_mark,
            console=self.console,
            **params,
        ) as recorder:
            extracted = await self.extractor.run(
                data,
                recorder,
                type_="batch",
                tiktok=tiktok,
                name=name,
                mark=mark,
                earliest=earliest or date(2016, 9, 20),
                latest=latest or date.today(),
                same=True,
            )
        await self.cache.update_cache(
            self.parameter.folder_mode,
            prefix,
            suffix,
            id_,
            name,
            mark,
        )
        await self.download_detail_batch(
            extracted,
            tiktok=tiktok,
            mode=mode,
            mark=mark,
            user_id=id_,
            user_name=name,
        )
        return True

    async def download_detail_batch(
        self,
        data: list[dict],
        type_: str = "batch",
        tiktok: bool = True,
        mode: str = "post",
        mark: str = "",
        user_id: str = "",
        user_name: str = "",
    ):
        self.downloader.record_source = _("账号作品")
        await self.downloader.run(
            data,
            type_,
            tiktok,
            mode=mode,
            mark=mark,
            user_id=user_id,
            user_name=user_name,
        )
