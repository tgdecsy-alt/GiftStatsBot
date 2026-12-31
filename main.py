"""Personal read-only GiftStats Bot. Start with python main.py."""
import asyncio
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from stats import collect_stars, collect_gifts, nft_value, render_stars, render_gifts, to_nanos


@dataclass(frozen=True, repr=False)
class Config:
    token: str
    owner: int
    api_id: int
    api_hash: str
    session: str

    @classmethod
    def load(cls):
        # Env variables have priority. Optional local file is never committed.
        local = {}
        file = Path(__file__).with_name("secrets.json")
        if file.exists():
            local = json.loads(file.read_text(encoding="utf-8"))
        def get(key):
            val = os.environ.get(key) or local.get(key)
            if not val:
                raise ValueError(f"Missing setting: {key}")
            return str(val)
        token = get("BOT_TOKEN")
        api_hash = get("API_HASH")
        if not re.fullmatch(r"\d+:[\w-]+", token) or not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
            raise ValueError("Invalid BOT_TOKEN or API_HASH")
        owner, api_id = int(get("OWNER_ID")), int(get("API_ID"))
        session = get("TELETHON_SESSION").strip()
        if owner <= 0 or api_id <= 0:
            raise ValueError("OWNER_ID and API_ID must be positive")
        return cls(token, owner, api_id, api_hash, session)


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
                raise RuntimeError("Bot API error")
            return data["result"]
        except Exception:
            # URL contains the bot token; never print raw network exceptions.
            raise RuntimeError(f"Bot API request failed: {method}") from None

    async def call(self, method, **params):
        return await asyncio.to_thread(self.sync, method, params)


KEYBOARD = {"keyboard": [[{"text": "🎁 Статистика"}, {"text": "⭐ Звезды"}]],
            "resize_keyboard": True, "is_persistent": True}


async def get_stats(config, stars_only=False):
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    from telethon.tl.types import InputPeerSelf
    from telethon.tl.functions.payments import (
        GetStarsTransactionsRequest, GetStarsStatusRequest,
        GetSavedStarGiftsRequest, GetUniqueStarGiftValueInfoRequest,
    )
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
    finally:
        await client.disconnect()


async def run(config):
    bot = BotAPI(config.token)
    await bot.call("getMe")
    webhook = await bot.call("getWebhookInfo")
    if webhook.get("url"):
        print("Bot API webhook is active. Use a dedicated polling bot; see README.", flush=True)
        return
    await bot.call("setMyCommands", commands=[
        {"command": "start", "description": "Меню"},
        {"command": "giftstat", "description": "Подарки и звёзды"},
        {"command": "stars", "description": "Только история звёзд"},
    ])
    print("GiftStatsBot started.", flush=True)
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
                if chat.get("type") != "private" or chat.get("id") != config.owner or sender.get("id") != config.owner:
                    continue
                text = (msg.get("text") or "").strip()
                command = text.split(maxsplit=1)[0].split("@")[0].lower() if text else ""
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
            print(f"Polling failed: {type(e).__name__}; retry in 10 seconds.", flush=True)
            await asyncio.sleep(10)


if __name__ == "__main__":
    try:
        asyncio.run(run(Config.load()))
    except KeyboardInterrupt:
        pass
    except Exception as error:
        print(f"Startup failed: {type(error).__name__}. Check required settings, token and network.", flush=True)
        raise SystemExit(1)
