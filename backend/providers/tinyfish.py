from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from config import settings
from validation_budget import begin_tinyfish_request, settle_fixed_reservation


class ProviderError(RuntimeError):
    def __init__(self, message: str, usage: dict | None = None):
        super().__init__(message)
        self.usage = usage or {}


class TinyFishClient:
    SEARCH_URL = "https://api.search.tinyfish.ai"
    FETCH_URL = "https://api.fetch.tinyfish.ai"

    def __init__(self):
        self.key = settings.tinyfish_api_key

    def _headers(self):
        if not self.key:
            raise ProviderError("TINYFISH_API_KEY is not configured")
        return {"X-API-Key": self.key}

    async def search(self, query: str, *, include_domains: list[str] | None = None, location: str | None = None, language: str = "en") -> dict:
        reservation = None
        if settings.live_validation_mode:
            reservation = begin_tinyfish_request("tinysearch")
        params = {"query": query[:2000], "language": language}
        if location:
            params["location"] = location
        if include_domains:
            params["include_domains"] = ",".join(sorted(set(include_domains)))
        try:
            async with httpx.AsyncClient(timeout=25) as client:
                response = await client.get(self.SEARCH_URL, params=params, headers=self._headers())
                response.raise_for_status()
                return response.json()
        finally:
            if reservation:
                # Current TinyFish pricing lists Search as free within published
                # quotas. Request-count caps still apply in the validation ledger.
                settle_fixed_reservation(reservation, 0.0)

    async def fetch(self, urls: list[str], *, live: bool = True, format: str = "markdown") -> dict:
        if not 1 <= len(urls) <= 10:
            raise ValueError("TinyFetch accepts 1–10 URLs per request")
        if format not in {"markdown", "html", "json"}:
            raise ValueError("TinyFetch format must be markdown, html, or json")
        reservation = begin_tinyfish_request("tinyfetch_urls", len(urls)) if settings.live_validation_mode else None
        body = {"urls": urls, "format": format, "links": True, "iframe_links": True, "include_etag_and_last_modified": True}
        if live:
            body["ttl"] = 0
        try:
            async with httpx.AsyncClient(timeout=150) as client:
                response = await client.post(self.FETCH_URL, json=body, headers={**self._headers(), "Content-Type": "application/json"})
                response.raise_for_status()
                return response.json()
        finally:
            if reservation:
                settle_fixed_reservation(reservation, 0.0)

    @staticmethod
    def domain_for(url: str) -> str:
        return (urlsplit(url).hostname or "").removeprefix("www.")
