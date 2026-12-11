"""Telegram entry point shared by Campus and the original ITAM bot."""
from ipaddress import ip_address
import re
from urllib.parse import urlsplit

from aiogram import types

WELCOME = (
    "👋 Добро пожаловать в ITAM Campus!\n\n"
    "Здесь ты можешь проходить курсы, выполнять задания, участвовать в хакатонах "
    "и отслеживать свой прогресс.\n\n"
    "Нажми на кнопку ниже, чтобы начать!"
)
BUTTON = "Открыть ITAM Campus"


def public_url(value: str) -> str:
    url = urlsplit(value)
    host = (url.hostname or "").rstrip(".")
    if url.scheme != "https" or not host or url.username is not None or url.fragment:
        raise ValueError("CAMPUS_WEB_APP_URL must be a public HTTPS URL")
    # Accessing port also rejects malformed and out-of-range port numbers.
    _ = url.port
    try:
        address = ip_address(host)
    except ValueError:
        if (not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z][a-z0-9-]*", host)
                or host.endswith((".localhost", ".local", ".internal"))):
            raise ValueError("CAMPUS_WEB_APP_URL must use a public host") from None
    else:
        if not address.is_global:
            raise ValueError("CAMPUS_WEB_APP_URL must use a public host")
    return value


async def send_welcome(message: types.Message, url: str) -> None:
    button = types.InlineKeyboardButton(
        text=BUTTON, web_app=types.WebAppInfo(url=public_url(url))
    )
    await message.answer(
        WELCOME, reply_markup=types.InlineKeyboardMarkup(inline_keyboard=[[button]])
    )
