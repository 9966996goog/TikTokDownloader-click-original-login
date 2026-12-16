# -*- coding: utf-8 -*-
"""TikTok 主页链接解析：@主页链接/短链 -> secUid。

解析、接口、下载统一显式使用用户保存的代理，代理测试失败
也不许悄悄改直连。主页请求装成正常浏览器并带 Cookie；
优先解析页面结构化数据（__UNIVERSAL_DATA_FOR_REHYDRATION__、
SIGI_STATE），找不到再用正则，最后改走 api/user/detail/
按 @用户名查询。失败原因分类保留在 last_message，并写进
「解析诊断.txt」，不记录 Cookie 值。
"""

import html as html_module
import json
from re import IGNORECASE, compile
from typing import TYPE_CHECKING

from .requester import Requester, ResolveDiagnostic

if TYPE_CHECKING:
    from src.config import Parameter

__all__ = ["ExtractorTikTok"]


class ExtractorTikTok:
    SEC_UID_PATTERNS = (
        compile(r'"verified":(?:false|true),"secUid":"([a-zA-Z0-9_-]+)"'),
        compile(r'"secUid":"([a-zA-Z0-9_-]+)"'),
        compile(r'"sec_uid":"([a-zA-Z0-9_-]+)"'),
        compile(r"secUid\\?\"?\s*[:=]\s*\\?\"([a-zA-Z0-9_-]+)"),
    )
    STRUCTURED_SCRIPTS = (
        compile(
            r'<script[^>]+id=["\']__UNIVERSAL_DATA_FOR_REHYDRATION__["\'][^>]*>'
            r"(.*?)</script>",
            IGNORECASE,
        ),
        compile(
            r'<script[^>]+id=["\']SIGI_STATE["\'][^>]*>(.*?)</script>',
            IGNORECASE,
        ),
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
        self.params = params
        self.proxy = str(getattr(params, "proxy_tiktok", "") or "").strip()
        self.requester = Requester(
            params,
            params.client_tiktok,
            params.headers_tiktok,
        )
        self.last_diagnostic: ResolveDiagnostic | None = None
        self.last_message = ""

    def _effective_proxy(self, proxy: str | None) -> str:
        if proxy is None:
            return self.proxy
        return str(proxy or "").strip()

    def _cookie_text(self) -> str:
        headers = getattr(self.params, "headers_tiktok", {}) or {}
        cookie = str(headers.get("Cookie") or "").strip()
        if cookie:
            return cookie
        cookie_dict = getattr(self.params, "cookie_dict_tiktok", {}) or {}
        if isinstance(cookie_dict, dict) and cookie_dict:
            return "; ".join(
                f"{key}={value}"
                for key, value in cookie_dict.items()
                if value is not None and str(value) != ""
            )
        return str(
            getattr(self.params, "cookie_str_tiktok", "") or ""
        ).strip()

    async def run(self, text: str, type_="user", proxy: str = None) -> list[str]:
        if type_ != "user":
            return []
        if self.video_link.search(text or ""):
            return []
        effective_proxy = self._effective_proxy(proxy)
        resolved = await self.requester.run(text, effective_proxy)
        if not resolved:
            diagnostic = self.requester.last_diagnostic
            self.last_diagnostic = diagnostic
            self.last_message = (
                diagnostic.message if diagnostic else "没解析到这个账号。"
            )
            return []
        return await self.user(resolved, proxy=effective_proxy)

    async def user(self, urls: str, proxy: str = None) -> list[str]:
        if self.video_link.search(urls or ""):
            return []
        effective_proxy = self._effective_proxy(proxy)
        users = []
        for match in self.account_link.finditer(urls or ""):
            user = match.group(1).rstrip(".")
            if user and user not in users:
                users.append(user)
        result = []
        for user in users:
            sec_uid = await self.resolve_user(user, proxy=effective_proxy)
            if sec_uid:
                result.append(sec_uid)
        return result

    async def resolve_user(self, user: str, proxy: str = None) -> str:
        effective_proxy = self._effective_proxy(proxy)
        url = f"https://www.tiktok.com/@{user}"
        html, diagnostic = await self.requester.request_with_diagnostic(
            url,
            content="text",
            proxy=effective_proxy,
            headers=self.requester.browser_headers(
                referer="https://www.tiktok.com/explore"
            ),
            stage="主页页面",
        )
        sec_uid = self.extract_sec_uid(html or "", user)
        if sec_uid:
            diagnostic.found_sec_uid = True
            diagnostic.kind = "ok"
            diagnostic.detail = "主页页面找到 secUid"
            self.last_diagnostic = diagnostic
            self.last_message = ""
            return sec_uid

        # 页面没拿到账号信息（或被拦/连不上）时，再走官方接口
        # 按 @用户名查一次；接口同样显式走保存的代理并带 Cookie。
        api_sec_uid, api_detail = await self._resolve_by_api(
            user, effective_proxy
        )
        if api_sec_uid:
            diagnostic.found_sec_uid = True
            diagnostic.kind = "ok"
            diagnostic.detail = "主页没找到，api/user/detail/ 查到 secUid"
            diagnostic.stage = "主页页面+接口兜底"
            self.requester.record_diagnostic(diagnostic)
            self.last_diagnostic = diagnostic
            self.last_message = ""
            return api_sec_uid

        if diagnostic.kind == "ok":
            diagnostic.kind = "no_account"
            diagnostic.detail = api_detail or "页面和接口都没有账号信息"
            self.requester.record_diagnostic(diagnostic)
        elif api_detail:
            diagnostic.detail = f"{diagnostic.detail}；接口兜底：{api_detail}"
        self.last_diagnostic = diagnostic
        self.last_message = diagnostic.message
        return ""

    async def _resolve_by_api(
        self, user: str, proxy: str
    ) -> tuple[str, str]:
        try:
            from ..interface.info_tiktok import InfoTikTok

            info = await InfoTikTok(
                self.params,
                self._cookie_text(),
                proxy,
                unique_id=user,
                quiet=True,
            ).run()
        except Exception as error:  # 接口失败不能盖掉主页诊断
            return "", f"{type(error).__name__}: {error}"
        sec_uid = self._sec_uid_from_info(info, user)
        if sec_uid:
            return sec_uid, ""
        return "", "接口没返回这个账号"

    @classmethod
    def _sec_uid_from_info(cls, info, user: str = "") -> str:
        if not isinstance(info, dict):
            return ""
        candidates = [info]
        if isinstance(info.get("user"), dict):
            candidates.append(info["user"])
        if isinstance(info.get("userInfo"), dict):
            candidates.append(info["userInfo"])
            if isinstance(info["userInfo"].get("user"), dict):
                candidates.append(info["userInfo"]["user"])
        for candidate in candidates:
            unique_id = str(candidate.get("uniqueId") or "")
            if user and unique_id and unique_id.lower() != user.lower():
                continue
            sec_uid = str(
                candidate.get("secUid") or candidate.get("sec_uid") or ""
            ).strip()
            if sec_uid:
                return sec_uid
        return cls._find_sec_uid_in_data(info, user)

    async def get_html_data(
        self, url: str, pattern=None, index=1, proxy: str = None
    ) -> str:
        match = self.account_link.search(url or "")
        user = match.group(1).rstrip(".") if match else ""
        if user:
            return await self.resolve_user(user, proxy=proxy)
        html, diagnostic = await self.requester.request_with_diagnostic(
            url,
            content="text",
            proxy=self._effective_proxy(proxy),
            stage="主页页面",
        )
        sec_uid = self.extract_sec_uid(html or "")
        diagnostic.found_sec_uid = bool(sec_uid)
        self.last_diagnostic = diagnostic
        self.last_message = "" if sec_uid else diagnostic.message
        return sec_uid

    async def test_proxy(
        self, proxy: str | None = None
    ) -> tuple[bool, str]:
        ok, message, diagnostic = await self.requester.test_proxy(
            self._effective_proxy(proxy)
        )
        self.last_diagnostic = diagnostic
        self.last_message = "" if ok else message
        return ok, message

    @classmethod
    def extract_sec_uid(cls, html: str, user: str = "") -> str:
        # 先解析结构化数据，并按 @用户名对上，避免页面里
        # 推荐账号的 secUid 被误认成目标账号
        for pattern in cls.STRUCTURED_SCRIPTS:
            for match in pattern.finditer(html or ""):
                raw = html_module.unescape(match.group(1).strip())
                try:
                    data = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                sec_uid = cls._find_sec_uid_in_data(data, user)
                if sec_uid:
                    return sec_uid
        for pattern in cls.SEC_UID_PATTERNS:
            data = pattern.search(html or "")
            if data:
                return data.group(1)
        return ""

    @classmethod
    def _find_sec_uid_in_data(cls, data, user: str = "") -> str:
        fallback = ""
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                sec_uid = str(
                    item.get("secUid") or item.get("sec_uid") or ""
                ).strip()
                unique_id = str(item.get("uniqueId") or "").strip()
                if sec_uid:
                    if user and unique_id.lower() == user.lower():
                        return sec_uid
                    if not user and not fallback:
                        fallback = sec_uid
                    elif user and not unique_id and not fallback:
                        # 结构化数据里目标用户对象有时不带
                        # uniqueId，先记下，正则兜底前再用
                        fallback = sec_uid
                stack.extend(item.values())
            elif isinstance(item, list):
                stack.extend(item)
        return fallback

    @staticmethod
    def extract_info(pattern, urls: str, index=1) -> list[str]:
        result = pattern.finditer(urls or "")
        return [i for i in (i.group(index) for i in result) if i]
