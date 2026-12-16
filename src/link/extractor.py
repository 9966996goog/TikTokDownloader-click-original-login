# -*- coding: utf-8 -*-
"""TikTok 主页链接解析（原版逻辑放宽）：@主页链接/短链 -> secUid。

原版只认 https://www.tiktok.com/@... 一种写法，没 https、
m.tiktok.com、带参数的真主页链接都会被拒。现在各种写法
先统一成 https://www.tiktok.com/@账号名 再抓页面找 secUid，
secUid 也多认几种页面写法，不再只认一种固定格式。
"""

from re import IGNORECASE, compile
from typing import TYPE_CHECKING

from .requester import Requester

if TYPE_CHECKING:
    from src.config import Parameter

__all__ = ["ExtractorTikTok"]


class ExtractorTikTok:
    # 页面里 secUid 的几种写法，按可靠程度排
    SEC_UID_PATTERNS = (
        compile(r'"verified":(?:false|true),"secUid":"([a-zA-Z0-9_-]+)"'),
        compile(r'"secUid":"([a-zA-Z0-9_-]+)"'),
        compile(r'"sec_uid":"([a-zA-Z0-9_-]+)"'),
        compile(r"secUid\\?\"?\s*[:=]\s*\\?\"([a-zA-Z0-9_-]+)"),
    )
    account_link = compile(
        r"(?:https?://)?(?:www\.|m\.)?tiktok\.com/@([A-Za-z0-9_.]+)",
        IGNORECASE,
    )
    video_link = compile(
        r"(?:https?://)?(?:www\.|m\.)?tiktok\.com/"
        r"(?:@[A-Za-z0-9_.]+/)?(?:video|photo)/\d+",
        IGNORECASE,
    )

    def __init__(self, params: "Parameter"):
        self.requester = Requester(
            params,
            params.client_tiktok,
            params.headers_tiktok,
        )

    async def run(self, text: str, type_="user", proxy: str = None) -> list[str]:
        if type_ != "user":
            return []
        # 作品链接不是主页，别把作品页当账号解析
        if self.video_link.search(text or ""):
            return []
        text = await self.requester.run(text, proxy)
        return await self.user(text)

    async def user(self, urls: str) -> list[str]:
        if self.video_link.search(urls or ""):
            return []
        users = []
        for match in self.account_link.finditer(urls or ""):
            user = match.group(1).rstrip(".")
            if user and user not in users:
                users.append(user)
        result = []
        for user in users:
            sec_uid = await self.get_html_data(
                f"https://www.tiktok.com/@{user}"
            )
            if sec_uid:
                result.append(sec_uid)
        return result

    async def get_html_data(self, url: str, pattern=None, index=1) -> str:
        html = await self.requester.request_url(url, "text")
        return self.extract_sec_uid(html or "")

    @classmethod
    def extract_sec_uid(cls, html: str) -> str:
        for pattern in cls.SEC_UID_PATTERNS:
            data = pattern.search(html or "")
            if data:
                return data.group(1)
        return ""

    @staticmethod
    def extract_info(pattern, urls: str, index=1) -> list[str]:
        result = pattern.finditer(urls or "")
        return [i for i in (i.group(index) for i in result) if i]
