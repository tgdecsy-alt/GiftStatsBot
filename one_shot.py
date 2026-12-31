"""One-time private statistics. Use on your own device or trusted private terminal.

Never run as a bot command or in a shared hosting log. No session is exported.
"""
import argparse
import asyncio
import os
import re
import sys
from getpass import getpass

from main import read_stats


async def revoke(client):
    """Revoke this newly created authorization; report uncertainty accurately."""
    try:
        if not client.is_connected():
            await client.connect()
        if await client.is_user_authorized():
            return bool(await client.log_out())
        return True
    except Exception:
        return False


async def main(stars_only=False):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Нужен личный интерактивный терминал. Не запускай в логах бота.")
        return 1
    from telethon import TelegramClient
    from telethon.sessions import MemorySession
    print("GiftStats: одноразовая статистика только твоего Telegram-аккаунта.")
    print("Код и пароль вводятся здесь скрыто. Сессия не сохранится.")
    if input("Продолжить? (да/нет): ").strip().lower() not in ("да", "yes", "y"):
        return 0
    try:
        api_id = int(os.environ.get("API_ID") or input("API_ID: ").strip())
        api_hash = os.environ.get("API_HASH") or getpass("API_HASH: ").strip()
        if api_id <= 0 or not re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
            print("Неверный API_ID или API_HASH.")
            return 1
    except ValueError:
        print("Неверный API_ID.")
        return 1
    client = TelegramClient(MemorySession(), api_id, api_hash,
                            receive_updates=False, device_model="GiftStats One-time",
                            flood_sleep_threshold=10, connection_retries=2)
    status = 1
    try:
        await client.start(
            phone=lambda: getpass("Твой номер телефона (+...): ").strip(),
            code_callback=lambda: getpass("Код Telegram: ").strip(),
            password=lambda: getpass("Пароль 2FA: "),
        )
        me = await client.get_me()
        if not me or getattr(me, "bot", False):
            print("Нужен личный Telegram-аккаунт.")
        else:
            print(await read_stats(client, me, stars_only))
            status = 0
    except Exception as error:
        # Raw exceptions can contain private input or Telegram data.
        print(f"Не удалось завершить запрос: {type(error).__name__}")
    finally:
        revoked = await revoke(client)
        if client.is_connected():
            await client.disconnect()
        if revoked:
            print("Одноразовая авторизация завершена.")
        else:
            print("Не удалось подтвердить выход. Открой Telegram → Настройки → Устройства и заверши сессию GiftStats One-time.")
            status = 1
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--stars", action="store_true", help="Только транзакции и баланс")
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(main(args.stars)))
    except KeyboardInterrupt:
        print("Прервано. Проверь Telegram → Настройки → Устройства.")
        raise SystemExit(1)
