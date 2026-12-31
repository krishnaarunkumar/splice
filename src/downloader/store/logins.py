"""Who may use the dashboard: logged-in browsers and one-time login links."""

import hashlib
import hmac
import secrets
import sqlite3
import time

from downloader.store.database import Database
from downloader.store.migrations import transaction

_SECRET = "session_secret"
# In front of the ID of a browser. The value says when its cookie would have ended.
_LOGGED_OUT = "logged_out:"
_LINK = "login_link"
# Long enough to copy a link from the terminal to a browser.
LINK_SECONDS = 10 * 60
SESSION_SECONDS = 30 * 24 * 60 * 60
# 256 random bits. Nobody can guess that, so wrong tries need no limit.
_BYTES = 32


def same_text(first: str, second: str) -> bool:
    """Compare secrets. The time it takes does not say how much of one was right."""
    # compare_digest() refuses text with other letters, and a stranger can send any.
    return hmac.compare_digest(
        first.encode(errors="replace"), second.encode(errors="replace")
    )


def _now() -> int:
    return int(time.time())


def _sign(secret: str, name: str) -> str:
    """Only somebody who knows the secret can make this."""
    data = name.encode(errors="replace")
    return hmac.new(secret.encode(), data, hashlib.sha256).hexdigest()


def _value(connection: sqlite3.Connection, name: str) -> str | None:
    row = connection.execute(
        "SELECT value FROM settings WHERE name = ?",
        (name,),
    ).fetchone()
    return None if row is None else str(row["value"])


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode(errors="replace")).hexdigest()


class LoginStore:
    """In the database, so that `splice login` can reach a server that is running."""

    def __init__(self, database: Database) -> None:
        self._database = database

    async def new_session(self, browser: str | None = None) -> str:
        """The cookie for a login: the browser's ID, an end and a signature.

        A browser that is still logged in keeps its ID. Otherwise a logout would miss
        the pages that it opened before.
        """
        name = f"{browser or secrets.token_urlsafe(16)}.{_now() + SESSION_SECONDS}"

        def work(connection: sqlite3.Connection) -> str:
            with transaction(connection):
                # Made at the first login, and again after everybody was logged out.
                connection.execute(
                    "INSERT INTO settings VALUES (?, ?) ON CONFLICT DO NOTHING",
                    (_SECRET, secrets.token_urlsafe(_BYTES)),
                )
                secret = _value(connection, _SECRET)
                assert secret is not None
                return f"{name}.{_sign(secret, name)}"

        return await self._database.run(work)

    async def browser_of(self, cookie: str) -> str | None:
        """The ID of a browser that is logged in, or None.

        Asks the database each time, because `splice logout` is another program.
        """
        name, _, signature = cookie.rpartition(".")
        browser, _, end = name.partition(".")
        if not browser or not signature:
            return None

        def work(connection: sqlite3.Connection) -> str | None:
            secret = _value(connection, _SECRET)
            if secret is None or not same_text(signature, _sign(secret, name)):
                return None
            # The signature is right, so we wrote the rest ourselves.
            if _now() >= int(end) or _value(connection, _LOGGED_OUT + browser):
                return None
            return browser

        return await self._database.run(work)

    async def log_out(self, browser: str) -> None:
        """Its cookie stops working, also if somebody has copied it."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                # Cookies that have ended need no entry any more.
                connection.execute(
                    "DELETE FROM settings WHERE name GLOB ?"
                    " AND CAST(value AS INTEGER) <= ?",
                    (f"{_LOGGED_OUT}*", _now()),
                )
                connection.execute(
                    "INSERT INTO settings VALUES (?, ?)"
                    " ON CONFLICT DO UPDATE SET value = excluded.value",
                    (_LOGGED_OUT + browser, str(_now() + SESSION_SECONDS)),
                )

        await self._database.run(work)

    async def log_out_all(self) -> None:
        """A new secret, so no signature is right any more. An unused login link
        stops working too: somebody else may have seen it."""

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "DELETE FROM settings WHERE name IN (?, ?) OR name GLOB ?",
                    (_SECRET, _LINK, f"{_LOGGED_OUT}*"),
                )

        await self._database.run(work)

    async def new_token(self) -> str:
        """For one login. An older link that was not used stops working."""
        token = secrets.token_urlsafe(_BYTES)
        # Only the hash is saved, so the database never holds a usable link.
        value = f"{_hash(token)} {_now() + LINK_SECONDS}"

        def work(connection: sqlite3.Connection) -> None:
            with transaction(connection):
                connection.execute(
                    "INSERT INTO settings VALUES (?, ?)"
                    " ON CONFLICT DO UPDATE SET value = excluded.value",
                    (_LINK, value),
                )

        await self._database.run(work)
        return token

    async def use_token(self, token: str) -> bool:
        """True once for the newest token. A wrong one does not use it up."""
        hashed = _hash(token)

        def work(connection: sqlite3.Connection) -> bool:
            # One transaction, so that two browsers cannot both use it.
            with transaction(connection):
                saved = _value(connection, _LINK)
                if saved is None:
                    return False
                expected, end = saved.split()
                if not same_text(hashed, expected):
                    return False
                connection.execute("DELETE FROM settings WHERE name = ?", (_LINK,))
                return _now() < int(end)

        return await self._database.run(work)
