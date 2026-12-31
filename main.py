"""Personal read-only GiftStats Bot. Start with python main.py."""
import asyncio
import json
import os
import re
import urllib.request
import urllib.error
from dataclasses import dataclass
from pathlib import Path

from stats import collect_stars, collect_gifts, nft_value, render_stars, render_gifts, to_nanos


class StartupError(RuntimeError):
    """A safe-to-print configuration or startup error."""


class BotAPIError(RuntimeError):
    """Safe diagnostic: never contains URLs, tokens or response text."""


@dataclass(frozen=True, repr=False)
class Config:
    token: str
    owner: int | None
    api_id: int | None
    api_hash: str
    session: str
    setup_errors: tuple[str, ...] = ()

    @classmethod
    def load(cls):
        # Environment variables override any optional private local file.
        local = {}
        file = Path(__file__).with_name("secrets.json")
        if file.exists():
            try:
                local = json.loads(file.read_text(encoding="utf-8"))
                if not isinstance(local, dict):
                    raise ValueError()
            except (OSError, ValueError):
                raise StartupError("Invalid private secrets.json") from None

        def get(*keys):
            for key in keys:
                value = os.environ.get(key)
                if value and value.strip():
                    return value.strip()
            for key in keys:
                value = local.get(key)
                if value and str(value).strip():
                    return str(value).strip()
            return ""

        token = get("TELEGRAM_BOT_TOKEN", "BOT_TOKEN")
        if not token:
            raise StartupError("Missing TELEGRAM_BOT_TOKEN (or BOT_TOKEN)")
        if not re.fullmatch(r"\d+:[\w-]+", token):
            raise StartupError("Invalid bot token format")

        errors = []
        def positive_int(key):
            value = get(key)
            try:
                number = int(value)
                if number > 0:
                    return number
            except ValueError:
                pass
            errors.append(key)
            return None

        owner = positive_int("OWNER_ID")
        api_id = positive_int("API_ID")
        api_hash = get("API_HASH")
        if not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
            errors.append("API_HASH")
        session = get("TELETHON_SESSION")
        if not session:
            errors.append("TELETHON_SESSION")
        return cls(token, owner, api_id, api_hash, session, tuple(errors))


class BotAPI:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def sync(self, method, params):
        req = urllib.request.Request(self.base + method,
            data=json.dumps(params).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=45) as response:
                data = json.load(response)
            if not data.get("ok"):
                raise BotAPIError(f"{method}: Telegram API rejected request")
            return data["result"]
        except BotAPIError:
            raise
        except urllib.error.HTTPError as error:
            code = error.code
            hint = {401: "invalid bot token", 403: "forbidden", 409: "another poller or webhook", 429: "rate limited"}.get(code, "HTTP error")
            raise BotAPIError(f"{method}: HTTP {code} ({hint})") from None
        except Exception as error:
            # URL contains the bot token; never print raw network exceptions.
            kind = type(error).__name__
            raise BotAPIError(f"{method}: {kind}") from None

    async def call(self, method, **params):
        return await asyncio.to_thread(self.sync, method, params)


KEYBOARD = {"keyboard": [[{"text": "🎁 Статистика"}, {"text": "⭐ Звезды"}]],
            "resize_keyboard": True, "is_persistent": True}


async def read_stats(client, me, stars_only=False):
    """Read statistics from an already authorized personal account."""
    from telethon.tl.types import InputPeerSelf
    from telethon.tl.functions.payments import (
        GetStarsTransactionsRequest, GetStarsStatusRequest,
        GetSavedStarGiftsRequest, GetUniqueStarGiftValueInfoRequest,
    )
    peer = InputPeerSelf()

    async def stars_request(offset):
        return await client(GetStarsTransactionsRequest(peer=peer, offset=offset, limit=100))
    try:
        stars = await asyncio.wait_for(collect_stars(stars_request), 180)
        try:
            current = await asyncio.wait_for(client(GetStarsStatusRequest(peer=peer)), 20)
            stars.balance = to_nanos(current.balance)
        except Exception:
            pass  # The initial transaction response also contains a balance.
        stars_text = render_stars(stars)
    except Exception:
        stars_text = "⚠️ Не удалось дочитать историю звёзд. Неполные суммы не выдаются."
    if stars_only:
        return stars_text

    name = me.username or me.first_name or str(me.id)
    async def gifts_request(offset):
        return await client(GetSavedStarGiftsRequest(peer=peer, offset=offset, limit=100))
    try:
        gifts, slugs = await asyncio.wait_for(collect_gifts(gifts_request), 120)
        async def value_request(slug):
            return await asyncio.wait_for(client(GetUniqueStarGiftValueInfoRequest(slug=slug)), 15)
        try:
            value = await asyncio.wait_for(nft_value(slugs, value_request), 60)
        except asyncio.TimeoutError:
            value = "не удалось оценить за отведённое время"
        gift_text = render_gifts(name, gifts, value)
    except Exception:
        gift_text = "⚠️ Не удалось получить полный список подарков."
    return gift_text + "\n\n" + stars_text


async def get_stats(config, stars_only=False):
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    # Only Telegram read RPCs below. No sending messages as the user.
    client = TelegramClient(StringSession(config.session), config.api_id, config.api_hash,
        receive_updates=False, connection_retries=2, request_retries=2,
        flood_sleep_threshold=10, timeout=12)
    try:
        await asyncio.wait_for(client.connect(), 35)
        if not await client.is_user_authorized():
            return "❌ Пользовательская сессия недействительна. Создай новую локально."
        me = await client.get_me()
        if not me or me.id != config.owner or getattr(me, "bot", False):
            return "❌ Сессия должна принадлежать личному аккаунту с OWNER_ID."
        return await read_stats(client, me, stars_only)
    finally:
        await client.disconnect()


async def run(config):
    print("Startup: checking Bot API token (value hidden)...", flush=True)
    bot = BotAPI(config.token)
    await bot.call("getMe")
    print("Startup: Bot API authentication OK", flush=True)
    webhook = await bot.call("getWebhookInfo")
    if webhook.get("url"):
        raise StartupError("Webhook active: disable it or use a dedicated polling bot")
    await bot.call("setMyCommands", commands=[
        {"command": "start", "description": "Меню"},
        {"command": "giftstat", "description": "Подарки и звёзды"},
        {"command": "stars", "description": "Только история звёзд"},
    ])
    if config.setup_errors:
        print("Setup needed (missing/invalid): " + ", ".join(config.setup_errors), flush=True)
    else:
        print("Personal account settings present; MTProto will be checked on command.", flush=True)
    print("GiftStatsBot started; waiting for polling updates.", flush=True)
    offset = 0
    # One owner, one process, one request at a time.
    while True:
        try:
            updates = await bot.call("getUpdates", offset=offset, timeout=25, allowed_updates=["message"])
            for update in updates:
                offset = max(offset, update["update_id"] + 1)
                msg = update.get("message", {})
                chat = msg.get("chat", {})
                sender = msg.get("from", {})
                if chat.get("type") != "private" or chat.get("id") != sender.get("id"):
                    continue
                if config.owner is not None and sender.get("id") != config.owner:
                    continue
                text = (msg.get("text") or "").strip()
                command = text.split(maxsplit=1)[0].split("@")[0].lower() if text else ""
                if config.setup_errors:
                    if command in ("/start", "/giftstat", "/stars") or text in ("🎁 Статистика", "⭐ Звезды"):
                        # Until an owner is configured, reveal only the caller's own ID.
                        if config.owner is None:
                            reply = f"⚙️ Владелец ещё не настроен. Твой Telegram ID: {sender['id']}. Добавь его как OWNER_ID в настройках хостинга."
                        else:
                            reply = "⚙️ Не заполнены или неверны переменные: " + ", ".join(config.setup_errors) + ". Добавь их в панели хостинга и перезапусти."
                        await bot.call("sendMessage", chat_id=chat["id"], text=reply)
                    continue
                if command == "/start":
                    await bot.call("sendMessage", chat_id=config.owner,
                        text="GiftStats — личная статистика. Выбери раздел.", reply_markup=KEYBOARD)
                elif command in ("/giftstat", "/stars") or text in ("🎁 Статистика", "⭐ Звезды"):
                    pending = await bot.call("sendMessage", chat_id=config.owner, text="⏳ Получаю историю Telegram...")
                    try:
                        answer = await get_stats(config, stars_only=(command == "/stars" or text == "⭐ Звезды"))
                    except Exception as e:
                        print(f"Statistics request failed: {type(e).__name__}", flush=True)
                        answer = "❌ Не удалось подключиться к личному аккаунту. Проверь сессию, API ID/Hash и MTProto."
                    await bot.call("editMessageText", chat_id=config.owner,
                                   message_id=pending["message_id"], text=answer)
        except Exception as e:
            detail = str(e) if isinstance(e, BotAPIError) else type(e).__name__
            print(f"Polling failed: {detail}; retry in 10 seconds.", flush=True)
            await asyncio.sleep(10)


if __name__ == "__main__":
    print("GiftStatsBot v0.1.1: loading configuration", flush=True)
    try:
        asyncio.run(run(Config.load()))
    except KeyboardInterrupt:
        pass
    except Exception as error:
        detail = str(error) if isinstance(error, (StartupError, BotAPIError)) else type(error).__name__
        print(f"Startup failed: {detail}", flush=True)
        raise SystemExit(1)
