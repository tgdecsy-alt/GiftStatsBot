"""Run ONLY locally, never on the host or in a public terminal log."""
import asyncio
from getpass import getpass
from telethon import TelegramClient
from telethon.sessions import StringSession


async def main():
    print("Локальная авторизация. Никому не передавай код, пароль и сессию.")
    api_id = int(input("API_ID: ").strip())
    api_hash = getpass("API_HASH: ").strip()
    client = TelegramClient(StringSession(), api_id, api_hash, receive_updates=False)
    try:
        await client.start(
            phone=lambda: input("Номер телефона с кодом страны: ").strip(),
            code_callback=lambda: getpass("Код Telegram: ").strip(),
            password=lambda: getpass("Пароль 2FA (если включён): "),
        )
        me = await client.get_me()
        if getattr(me, "bot", False):
            raise ValueError("Нужен личный аккаунт")
        print(f"OWNER_ID={me.id}")
        print("TELETHON_SESSION (секрет; вставь только в панель хостинга):")
        print(client.session.save())
    finally:
        await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
