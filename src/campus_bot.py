"""Run the test Campus bot without the original bot's PostgreSQL services."""
import argparse
import asyncio
import logging
import os
import ssl
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import getproxies, getproxies_environment, proxy_bypass

from aiogram import Bot, Dispatcher, F, Router, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import Command, CommandStart
from dotenv import dotenv_values

from bot.campus import BUTTON, public_url, send_welcome

router = Router()
ROOT = Path(__file__).resolve().parents[1]
TELEGRAM_HOST = "api.telegram.org"


def windows_https_proxy() -> str | None:
    import winreg
    from urllib.request import proxy_bypass_registry

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        ) as key:
            if not winreg.QueryValueEx(key, "ProxyEnable")[0]:
                return None
            raw = winreg.QueryValueEx(key, "ProxyServer")[0]
    except OSError:
        return None
    if proxy_bypass_registry(TELEGRAM_HOST):
        return None

    # WinINet's "https=" selects HTTPS destinations. An address without
    # its own scheme is an HTTP CONNECT proxy, including in that slot.
    address = raw.strip()
    if "=" in raw:
        address = None
        for entry in raw.split(";"):
            destination, _, value = entry.partition("=")
            if destination.strip().lower() == "https":
                address = value.strip()
                break
    if address and "://" not in address:
        return "http://" + address
    return address or None


def select_proxy(configured: str, source: str) -> tuple[str | None, str]:
    if configured.lower() == "direct":
        return None, source
    if configured:
        return configured, source
    if proxy_bypass(TELEGRAM_HOST):
        return None, "proxy bypass"
    from_environment = getproxies_environment().get("https")
    if from_environment:
        return from_environment, "HTTPS_PROXY environment variable"
    if os.name == "nt":
        proxy = windows_https_proxy()
        return (proxy, "Windows proxy settings") if proxy else (None, "no proxy configured")
    proxy = getproxies().get("https")
    return (proxy, "system proxy settings") if proxy else (None, "no proxy configured")


class TLSProxySession(AiohttpSession):
    def __init__(self, connect_url: str):
        super().__init__(proxy=connect_url)
        # The pinned python-socks parser calls CONNECT "http"; its connector
        # enables TLS to the proxy independently of TLS to the Bot API.
        self._connector_init["proxy_ssl"] = ssl.create_default_context()


def telegram_session(proxy: str | None, source: str) -> AiohttpSession:
    logger = logging.getLogger("campus")
    if not proxy:
        logger.info("Telegram connection: direct (%s)", source)
        return AiohttpSession()
    if "://" not in proxy:
        proxy = "http://" + proxy
    parsed = urlsplit(proxy)
    ports = {"http": 80, "https": 443, "socks4": 1080, "socks5": 1080}
    if parsed.scheme not in ports or not parsed.hostname or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError(f"Invalid Telegram proxy in {source}; use http://, https:// or socks5:// with a host and port.")
    netloc = parsed.netloc
    if parsed.port is None:
        netloc += f":{ports[parsed.scheme]}"
    logger.info("Telegram connection: %s proxy (%s)", parsed.scheme, source)
    if parsed.scheme == "https":
        return TLSProxySession(f"http://{netloc}")
    return AiohttpSession(proxy=f"{parsed.scheme}://{netloc}")


class TokenSafeFormatter(logging.Formatter):
    def __init__(self, token: str):
        super().__init__("%(asctime)s %(levelname)s %(name)s: %(message)s")
        encoded = quote(token, safe="")
        self.secrets = (token, encoded, encoded.replace("%3A", "%3a")) if token else ()

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        for secret in self.secrets:
            message = message.replace(secret, "[BOT_TOKEN REDACTED]")
        return message


@router.message(CommandStart(), F.chat.type == "private")
@router.message(Command("campus"), F.chat.type == "private")
async def start(message: types.Message, campus_url: str) -> None:
    await send_welcome(message, campus_url)


async def main(check_only: bool, token: str, campus_url: str, proxy_setting: str, proxy_source: str) -> None:
    if not token:
        raise SystemExit("Set BOT_TOKEN in .env using the test bot token.")
    proxy, source = select_proxy(proxy_setting, proxy_source)
    try:
        async with Bot(token, session=telegram_session(proxy, source)).context() as bot:
            account = await bot.get_me(request_timeout=15)
            if (account.username or "").lower() != "itam_campus_bot":
                raise SystemExit("Telegram getMe: BOT_TOKEN must belong to @itam_campus_bot.")
            if check_only:
                print("Telegram getMe confirmed @itam_campus_bot.", flush=True)
                return
            url = public_url(campus_url)
            await bot.set_chat_menu_button(
                menu_button=types.MenuButtonWebApp(text=BUTTON, web_app=types.WebAppInfo(url=url)),
                request_timeout=15,
            )
            dispatcher = Dispatcher()
            dispatcher.include_router(router)
            await dispatcher.start_polling(bot, campus_url=url, close_bot_session=False)
    finally:
        # Give aiohttp's TLS transports time to close before asyncio.run exits.
        await asyncio.sleep(0.25)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check-token", action="store_true")
    check_only = parser.parse_args().check_token
    settings = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    token = (os.environ.get("BOT_TOKEN", settings.get("BOT_TOKEN")) or "").strip()
    url = (os.environ.get("CAMPUS_WEB_APP_URL", settings.get("CAMPUS_WEB_APP_URL")) or "").strip()
    proxy_key = "CAMPUS_TELEGRAM_PROXY"
    proxy_setting = (os.environ.get(proxy_key, settings.get(proxy_key)) or "").strip()
    proxy_source = "CAMPUS_TELEGRAM_PROXY environment variable" if proxy_key in os.environ else "CAMPUS_TELEGRAM_PROXY in .env"
    log_dir = ROOT / ".campus-run"
    log_dir.mkdir(exist_ok=True)
    handlers = [logging.StreamHandler(), logging.FileHandler(log_dir / "bot.log", encoding="utf-8")]
    for handler in handlers:
        handler.setFormatter(TokenSafeFormatter(token))
    logging.basicConfig(level=logging.INFO, handlers=handlers, force=True)
    if os.name == "nt":
        # The proxied TLS transport can outlive the Proactor loop on Python 3.10.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(main(check_only, token, url, proxy_setting, proxy_source))
    except Exception:
        operation = "Telegram getMe" if check_only else "Telegram bot startup or polling"
        logging.getLogger("campus").exception("%s failed", operation)
        raise SystemExit(1) from None
