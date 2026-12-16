"""TikTok 链接请求：显式走用户保存的代理，失败原因说清。

以前代理测试失败会被上层悄悄清空，解析请求变直连还不提示；
请求失败又被统一吞掉，只剩一句“检查代理和 Cookie”。
现在每次请求都记录诊断（地址、走没走代理、状态码、页面
长度、找到 secUid 没有），写进桌面文件夹的「解析诊断.txt」，
绝不记录 Cookie 值，代理里的账号密码也脱敏。
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from re import compile
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from ..custom import IMPERSONATE, USERAGENT

if TYPE_CHECKING:
    from curl_cffi.requests import AsyncSession

    from ..config import Parameter

__all__ = ["Requester", "ResolveDiagnostic", "mask_proxy"]


def mask_proxy(proxy: str | None) -> str:
    """诊断里显示代理地址，但账号密码必须脱敏。"""
    proxy = str(proxy or "").strip()
    if not proxy:
        return "未使用代理（直连）"
    try:
        parts = urlsplit(proxy if "://" in proxy else f"http://{proxy}")
        host = parts.hostname or ""
        if parts.port:
            host = f"{host}:{parts.port}"
        auth = "***:***@" if parts.username or parts.password else ""
        return f"{parts.scheme}://{auth}{host}"
    except Exception:
        return "已填写代理（地址无法解析）"


@dataclass
class ResolveDiagnostic:
    """一次解析请求的诊断结果，不含 Cookie 和 secUid 本身。"""

    url: str
    proxy: str = ""
    status_code: int | None = None
    final_url: str = ""
    page_length: int = 0
    found_sec_uid: bool = False
    kind: str = ""
    detail: str = ""
    stage: str = "主页页面"
    extra: dict = field(default_factory=dict)

    @property
    def message(self) -> str:
        if self.kind == "network":
            if self.proxy:
                return (
                    "代理没走通：程序用你填的代理连不上 TikTok。"
                    "确认代理软件开着、地址和端口没填错，再点「测试代理」看结果。"
                )
            return "连不上 TikTok：现在没填代理，是直连。填好代理地址再试。"
        if self.kind == "blocked":
            code = self.status_code or "未知"
            return (
                f"被 TikTok 拦下了（状态码 {code}），没拿到账号页面。"
                "换个代理节点，或在浏览器重新登录后更新 Cookie 再试。"
            )
        if self.kind == "http":
            return (
                f"TikTok 返回了异常状态码 {self.status_code}，"
                "没拿到账号页面，稍后再试。"
            )
        if self.kind == "no_account":
            return (
                "页面拿到了，但里面没有这个账号的信息，接口也没查到。"
                "确认主页链接没错、账号没改名，再试一次。"
            )
        return self.detail or "没解析到这个账号。"

    def lines(self) -> list[str]:
        return [
            f"时间：{datetime.now():%Y-%m-%d %H:%M:%S}",
            f"阶段：{self.stage}",
            f"请求地址：{self.url}",
            f"代理：{mask_proxy(self.proxy)}",
            f"状态码：{self.status_code if self.status_code is not None else '无（没连上）'}",
            f"最终地址：{self.final_url or '无'}",
            f"页面长度：{self.page_length}",
            f"找到 secUid：{'是' if self.found_sec_uid else '否'}",
            f"结果：{self.kind or '未知'} {self.detail}".rstrip(),
            "---",
        ]


class Requester:
    URL = compile(
        r"(https?://[^\s\"<>\\^`{|}，。；！？、【】《》]+"
        r"|(?:www\.|m\.|vm\.|vt\.)?tiktok\.com/[^\s\"<>\\^`{|}，。；！？、【】《》]+)"
    )
    BLOCKED_MARKERS = (
        "captcha",
        "verify to continue",
        "access denied",
        "please wait",
        "robot",
    )

    def __init__(
        self,
        params: "Parameter",
        client: "AsyncSession",
        headers: dict[str, str],
        impersonate: str = IMPERSONATE,
    ):
        self.params = params
        self.client = client
        self.headers = headers
        self.impersonate = impersonate
        self.log = params.logger
        self.max_retry = max(1, int(getattr(params, "max_retry", 2) or 2))
        self.timeout = params.timeout
        self.default_proxy = str(
            getattr(params, "proxy_tiktok", "") or ""
        ).strip()
        self.user_agent = (
            getattr(params, "user_agent_tiktok", "") or USERAGENT
        )
        self.diagnostic_path = Path(
            getattr(params, "diagnostic_path", "")
            or self._default_diagnostic_path()
        )
        self.last_diagnostic: ResolveDiagnostic | None = None
        self.diagnostics: list[ResolveDiagnostic] = []

    @staticmethod
    def _default_diagnostic_path() -> Path:
        from ..app_paths import app_home

        return app_home() / "解析诊断.txt"

    def browser_headers(self, referer: str = "") -> dict[str, str]:
        """装成正常浏览器打开主页的样子，并带上已保存 Cookie。"""
        headers = dict(self.headers or {})
        headers.pop("Content-Type", None)
        headers.pop("Accept-Encoding", None)
        headers.update(
            {
                "User-Agent": self.user_agent,
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;"
                    "q=0.9,image/avif,image/webp,*/*;q=0.8"
                ),
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Referer": referer or "https://www.tiktok.com/explore",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "same-origin",
                "Sec-Fetch-User": "?1",
            }
        )
        return headers

    def _effective_proxy(self, proxy: str | None) -> str:
        if proxy is None:
            return self.default_proxy
        return str(proxy or "").strip()

    def record_diagnostic(self, diagnostic: ResolveDiagnostic) -> None:
        self.last_diagnostic = diagnostic
        self.diagnostics.append(diagnostic)
        try:
            self.diagnostic_path.parent.mkdir(parents=True, exist_ok=True)
            with self.diagnostic_path.open("a", encoding="utf-8") as file:
                file.write("\n".join(diagnostic.lines()) + "\n")
        except OSError:
            pass

    async def run(self, text: str, proxy: str = None) -> str:
        urls = list(self.URL.finditer(text or ""))
        if not urls:
            return ""
        result = []
        for index, i in enumerate(urls):
            if index:
                await asyncio.sleep(0.5)
            u = i.group()
            if not u.lower().startswith(("http://", "https://")):
                u = f"https://{u}"
            if "tiktok.com/@" in u.lower():
                result.append(u)
            else:
                result.append(await self.request_url(u, proxy=proxy) or u)
        return " ".join(i for i in result if i)

    async def request_url(
        self,
        url: str,
        content="url",
        proxy: str = None,
        headers: dict | None = None,
        stage: str = "主页页面",
    ):
        value, _diagnostic = await self.request_with_diagnostic(
            url,
            content=content,
            proxy=proxy,
            headers=headers,
            stage=stage,
        )
        return value

    async def request_with_diagnostic(
        self,
        url: str,
        content="url",
        proxy: str = None,
        headers: dict | None = None,
        stage: str = "主页页面",
        attempts: int | None = None,
    ):
        effective_proxy = self._effective_proxy(proxy)
        request_headers = headers or self.browser_headers()
        total_attempts = attempts or min(self.max_retry, 2)
        diagnostic = ResolveDiagnostic(
            url=url, proxy=effective_proxy, stage=stage
        )
        for attempt in range(1, total_attempts + 1):
            try:
                response = await self._get(
                    url, effective_proxy, request_headers
                )
            except Exception as error:
                diagnostic = ResolveDiagnostic(
                    url=url,
                    proxy=effective_proxy,
                    kind="network",
                    detail=f"{type(error).__name__}: {error}",
                    stage=stage,
                )
                if attempt < total_attempts:
                    await asyncio.sleep(0.5)
                    continue
                self.record_diagnostic(diagnostic)
                return None, diagnostic

            text = getattr(response, "text", "") or ""
            status = int(getattr(response, "status_code", 0) or 0)
            diagnostic = ResolveDiagnostic(
                url=url,
                proxy=effective_proxy,
                status_code=status or None,
                final_url=str(getattr(response, "url", "") or ""),
                page_length=len(text),
                stage=stage,
            )
            if status >= 400:
                diagnostic.kind = (
                    "blocked"
                    if status in (401, 403, 429)
                    or self._looks_blocked(text)
                    else "http"
                )
                diagnostic.detail = f"HTTP {status}"
                if attempt < total_attempts and status in (
                    429,
                    500,
                    502,
                    503,
                ):
                    await asyncio.sleep(0.5)
                    continue
                self.record_diagnostic(diagnostic)
                return None, diagnostic
            if self._looks_blocked(text) and "secUid" not in text:
                diagnostic.kind = "blocked"
                diagnostic.detail = "页面像验证码/拦截页"
                self.record_diagnostic(diagnostic)
                return None, diagnostic

            diagnostic.kind = "ok"
            self.record_diagnostic(diagnostic)
            match content:
                case "text":
                    return text, diagnostic
                case "content":
                    return response.content, diagnostic
                case "json":
                    try:
                        return response.json(), diagnostic
                    except Exception as error:
                        diagnostic.kind = "no_account"
                        diagnostic.detail = f"响应不是 JSON：{error}"
                        return None, diagnostic
                case "headers":
                    return response.headers, diagnostic
                case "url":
                    return str(response.url), diagnostic
                case _:
                    return None, diagnostic
        self.record_diagnostic(diagnostic)
        return None, diagnostic

    @classmethod
    def _looks_blocked(cls, text: str) -> bool:
        lowered = (text or "").lower()
        return any(marker in lowered for marker in cls.BLOCKED_MARKERS)

    async def _get(self, url: str, proxy: str, headers: dict):
        if proxy:
            from curl_cffi.requests import get

            return await asyncio.to_thread(
                get,
                url,
                headers=headers,
                proxy=proxy,
                impersonate=self.impersonate,
                allow_redirects=True,
                verify=False,
                timeout=self.timeout,
            )
        return await self.client.get(url, headers=headers)

    async def test_proxy(
        self, proxy: str | None = None
    ) -> tuple[bool, str, ResolveDiagnostic]:
        """真连一次 TikTok，报代理通不通；失败不改保存的代理。"""
        effective_proxy = self._effective_proxy(proxy)
        _value, diagnostic = await self.request_with_diagnostic(
            "https://www.tiktok.com/explore",
            content="text",
            proxy=effective_proxy,
            stage="测试代理",
            attempts=1,
        )
        if diagnostic.kind == "ok":
            if effective_proxy:
                return True, "代理通了：程序能通过代理连上 TikTok。", diagnostic
            return True, "现在没填代理，直连能连上 TikTok。", diagnostic
        if diagnostic.kind == "network":
            return False, diagnostic.message, diagnostic
        if diagnostic.kind == "blocked":
            return (
                False,
                f"代理能连到 TikTok，但被拦下了（状态码 {diagnostic.status_code}）。"
                "换个节点再测。",
                diagnostic,
            )
        return False, diagnostic.message, diagnostic

    async def request_url_head(self, url: str):
        return await self.client.head(url, headers=self.browser_headers())

    def request_url_head_proxy(self, url: str, proxy: str):
        from curl_cffi.requests import head

        return head(
            url,
            headers=self.browser_headers(),
            proxy=proxy,
            impersonate=self.impersonate,
            allow_redirects=True,
            verify=False,
            timeout=self.timeout,
        )

    async def request_url_get(self, url: str):
        return await self.client.get(url, headers=self.browser_headers())

    def request_url_get_proxy(self, url: str, proxy: str):
        from curl_cffi.requests import get

        return get(
            url,
            headers=self.browser_headers(),
            proxy=proxy,
            impersonate=self.impersonate,
            allow_redirects=True,
            verify=False,
            timeout=self.timeout,
        )
