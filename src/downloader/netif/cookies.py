"""Cookies that never leave an encrypted connection unencrypted."""

from collections.abc import Sequence

from aiohttp import CookieJar
from yarl import URL


class EncryptedCookieJar(CookieJar):
    """A server often forgets to mark a cookie as Secure. aiohttp would then also
    send it to an http address, where everybody on the way can read it.

    Cookies are still kept, because some sites need them between two redirects.
    """

    def update_cookies_from_headers(
        self, headers: Sequence[str], response_url: URL
    ) -> None:
        if response_url.scheme == "https":
            headers = [f"{header}; Secure" for header in headers]
        super().update_cookies_from_headers(headers, response_url)
