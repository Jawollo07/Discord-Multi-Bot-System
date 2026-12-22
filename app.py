from __future__ import annotations

import asyncio
import os
import random
import shlex
import sys
import time
from collections import defaultdict, deque
from typing import Deque

import aiohttp
import click
import discord
from aioconsole import ainput
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

# Runtime state shared by all bot instances.
STATE = {
    "channel_id": int(os.getenv("CHANNEL_ID", "0") or 0),
    "ai_enabled": os.getenv("AI_MODE", "off").lower() in {"ollama", "on", "true", "1"},
}

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1")
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "90"))
AI_COOLDOWN = float(os.getenv("AI_COOLDOWN_SECONDS", "20"))
AI_MAX_TOKENS = int(os.getenv("AI_MAX_TOKENS", "180"))
AI_TEMPERATURE = float(os.getenv("AI_TEMPERATURE", "0.85"))
AI_BOT_IDS = {
    item.strip() for item in os.getenv("AI_BOT_IDS", "all").split(",") if item.strip()
}
AI_REPLY_TO_BOTS = os.getenv("AI_REPLY_TO_BOTS", "false").lower() in {"1", "true", "yes"}
HISTORY_MESSAGES = max(2, int(os.getenv("AI_HISTORY_MESSAGES", "12")))


def bot_persona(bot_id: str) -> str:
    """Load an individual personality, falling back to the shared persona."""
    return os.getenv(
        f"BOT_{bot_id}_PERSONA",
        os.getenv(
            "AI_SYSTEM_PROMPT",
            "Du bist ein freundlicher, natürlicher Teilnehmer eines Discord-Chats. "
            "Schreibe locker, kurz und passend zum Gespräch. Antworte auf Deutsch, "
            "sofern die Unterhaltung keine andere Sprache verwendet. Erfinde keine "
            "persönlichen Erlebnisse oder Fakten. Behaupte nicht, ein Mensch zu sein. "
            "Vermeide Spam, Wiederholungen und unnötige Nachrichten.",
        ),
    )


class OllamaClient:
    """Small async client for Ollama's native /api/chat endpoint."""

    def __init__(self) -> None:
        self.timeout = aiohttp.ClientTimeout(total=OLLAMA_TIMEOUT)

    async def chat(self, messages: list[dict[str, str]]) -> str:
        url = f"{OLLAMA_URL}/api/chat"
        payload = {
            "model": OLLAMA_MODEL,
            "messages": messages,
            "stream": False,
            "options": {
                "temperature": AI_TEMPERATURE,
                "num_predict": AI_MAX_TOKENS,
            },
        }
        async with aiohttp.ClientSession(timeout=self.timeout) as session:
            async with session.post(url, json=payload) as response:
                if response.status >= 400:
                    detail = (await response.text())[:500]
                    raise RuntimeError(f"Ollama HTTP {response.status}: {detail}")
                data = await response.json()
        answer = str(data.get("message", {}).get("content", "")).strip()
        if not answer:
            raise RuntimeError("Ollama hat eine leere Antwort geliefert.")
        return answer


OLLAMA = OllamaClient()


class InteractiveBot(commands.Bot):
    def __init__(self, bot_id: str):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.bot_id = bot_id
        self.persona = bot_persona(bot_id)
        self.history: dict[int, Deque[dict[str, str]]] = defaultdict(
            lambda: deque(maxlen=HISTORY_MESSAGES)
        )
        self.last_reply: dict[int, float] = {}
        self.last_global_reply = 0.0

    async def on_ready(self) -> None:
        click.secho(
            f"[*] Bot {self.bot_id} | {self.user} ist bereit.",
            fg="green",
        )

    async def on_message(self, message: discord.Message) -> None:
        if message.channel.id != STATE["channel_id"]:
            await self.process_commands(message)
            return

        if self.bot_id == "1":
            stamp = message.created_at.strftime("%H:%M:%S")
            author = getattr(message.author, "display_name", message.author.name)
            click.secho(f"[{stamp}] {author}: {message.content}", fg="cyan" if message.author.bot else "white")

        # Standardmäßig antworten Bots nur auf echte Nutzer. So entsteht keine
        # unendliche Bot-zu-Bot-Konversation.
        is_human = not message.author.bot and message.webhook_id is None
        if STATE["ai_enabled"] and self.bot_id in AI_BOT_IDS or (
            STATE["ai_enabled"] and "all" in AI_BOT_IDS
        ):
            if is_human or (AI_REPLY_TO_BOTS and message.author.id != self.user.id):
                await self.generate_reply(message)

        await self.process_commands(message)

    async def generate_reply(self, message: discord.Message) -> None:
        now = time.monotonic()
        user_id = message.author.id
        if now - self.last_reply.get(user_id, 0.0) < AI_COOLDOWN:
            return
        # Ein kleiner globaler Abstand pro Bot schützt vor Discord-Rate-Limits.
        if now - self.last_global_reply < 2.0:
            return

        self.last_reply[user_id] = now
        self.last_global_reply = now
        history = self.history[user_id]
        history.append({
            "role": "user",
            "content": f"{message.author.display_name}: {message.content[:1500]}",
        })
        messages = [{"role": "system", "content": self.persona}, *list(history)]

        try:
            async with message.channel.typing():
                # Leichte Staffelung, wenn mehrere Bots denselben Kanal bedienen.
                await asyncio.sleep(random.uniform(0.4, 1.8))
                answer = await OLLAMA.chat(messages)
            answer = answer[:1900].strip()
            if not answer:
                return
            await message.reply(
                answer,
                mention_author=False,
                allowed_mentions=discord.AllowedMentions.none(),
            )
            history.append({"role": "assistant", "content": answer})
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
            click.secho(f"[Ollama][Bot {self.bot_id}] {exc}", fg="red")
        except discord.Forbidden:
            click.secho(f"[Discord][Bot {self.bot_id}] Keine Sendeberechtigung.", fg="red")
        except discord.HTTPException as exc:
            click.secho(f"[Discord][Bot {self.bot_id}] {exc}", fg="red")


def get_targets(bots: dict[str, InteractiveBot], target: str) -> list[InteractiveBot]:
    return list(bots.values()) if target.lower() == "all" else (
        [bots[target]] if target in bots else []
    )


async def get_channel(bot: InteractiveBot, channel_id: int):
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None
    return channel


async def send_message(bot: InteractiveBot, channel_id: int, content: str) -> bool:
    channel = await get_channel(bot, channel_id)
    if channel is None:
        return False
    try:
        await channel.send(content)
        return True
    except (discord.Forbidden, discord.HTTPException) as exc:
        click.secho(f"[Bot {bot.bot_id}] Senden fehlgeschlagen: {exc}", fg="red")
        return False


async def change_status(bot: InteractiveBot, kind: str, text: str) -> None:
    activity_types = {
        "play": discord.ActivityType.playing,
        "watch": discord.ActivityType.watching,
        "listen": discord.ActivityType.listening,
    }
    activity = discord.Activity(
        type=activity_types.get(kind.lower(), discord.ActivityType.playing),
        name=text,
    )
    await bot.change_presence(activity=activity)


def print_header() -> None:
    click.clear()
    click.secho(
        "\n╔══════════════════════════════════════════════════════╗\n"
        "║             DISCORD MULTI-BOT CONTROL                ║\n"
        "╚══════════════════════════════════════════════════════╝",
        fg="magenta",
        bold=True,
    )
    click.echo(f" Kanal: {STATE['channel_id']} | Ollama-KI: ", nl=False)
    click.secho("AN" if STATE["ai_enabled"] else "AUS", fg="green" if STATE["ai_enabled"] else "yellow")
    click.echo("-" * 60)


async def cli_input_loop(bots: dict[str, InteractiveBot]) -> None:
    click.secho("[*] Warte auf Discord-Bots ...", fg="yellow")
    while not all(bot.is_ready() for bot in bots.values()):
        if any(task.done() for task in BOT_TASKS):
            raise RuntimeError("Mindestens ein Bot konnte nicht gestartet werden.")
        await asyncio.sleep(0.5)

    print_header()
    click.echo("Befehle:")
    click.echo("  list                              Bots und Status anzeigen")
    click.echo("  channel <ID>                      Zielkanal wechseln")
    click.echo("  ai on | ai off                    Automatische Ollama-Antworten")
    click.echo("  status <all/ID> <play/watch/listen> <Text>")
    click.echo("  <ID/all> <Text>                   Manuell Nachricht senden")
    click.echo("  exit                              Beenden")
    click.echo("-" * 60)

    while True:
        raw = await ainput(click.style("Discord > ", fg="magenta", bold=True))
        if not raw.strip():
            continue
        try:
            parts = shlex.split(raw)
            command = parts[0].lower()

            if command in {"exit", "quit"}:
                return
            if command == "list":
                for bot_id, bot in bots.items():
                    click.echo(f"[{bot_id}] {bot.user} - {'ONLINE' if bot.is_ready() else 'OFFLINE'}")
            elif command == "channel" and len(parts) == 2:
                STATE["channel_id"] = int(parts[1])
                print_header()
            elif command == "ai" and len(parts) == 2 and parts[1].lower() in {"on", "off"}:
                STATE["ai_enabled"] = parts[1].lower() == "on"
                click.secho(f"Ollama-Modus {'aktiviert' if STATE['ai_enabled'] else 'deaktiviert'}.", fg="green")
            elif command == "status" and len(parts) >= 4:
                targets = get_targets(bots, parts[1])
                if not targets:
                    click.secho("Unbekannte Bot-ID.", fg="red")
                    continue
                await asyncio.gather(*(change_status(bot, parts[2], " ".join(parts[3:])) for bot in targets))
                click.secho(f"Status für {len(targets)} Bot(s) geändert.", fg="green")
            elif len(parts) >= 2 and (parts[0] == "all" or parts[0] in bots):
                targets = get_targets(bots, parts[0])
                content = " ".join(parts[1:])
                results = await asyncio.gather(
                    *(send_message(bot, STATE["channel_id"], content) for bot in targets)
                )
                click.echo(f"Nachrichten gesendet: {sum(results)}/{len(results)}")
            else:
                click.secho("Unbekannter Befehl. Siehe Befehlsübersicht.", fg="yellow")
        except (ValueError, IndexError) as exc:
            click.secho(f"Eingabefehler: {exc}", fg="red")
        except Exception as exc:
            click.secho(f"Fehler: {exc}", fg="red")


BOT_TASKS: list[asyncio.Task] = []


async def start_system() -> None:
    token_map: dict[str, str] = {}
    index = 1
    while token := os.getenv(f"TOKEN_{index}"):
        token_map[str(index)] = token
        index += 1

    if not token_map:
        raise RuntimeError("Keine Bot-Tokens gefunden. Bitte TOKEN_1 in .env setzen.")
    if not STATE["channel_id"]:
        raise RuntimeError("CHANNEL_ID fehlt oder ist ungültig.")

    bots = {bot_id: InteractiveBot(bot_id) for bot_id in token_map}
    global BOT_TASKS
    BOT_TASKS = [
        asyncio.create_task(bots[bot_id].start(token), name=f"discord-bot-{bot_id}")
        for bot_id, token in token_map.items()
    ]

    try:
        await cli_input_loop(bots)
    finally:
        await asyncio.gather(*(bot.close() for bot in bots.values()), return_exceptions=True)
        for task in BOT_TASKS:
            if not task.done():
                task.cancel()
        await asyncio.gather(*BOT_TASKS, return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(start_system())
    except KeyboardInterrupt:
        click.secho("\n[!] Beendet.", fg="yellow")
    except Exception as exc:
        click.secho(f"[FEHLER] {exc}", fg="red")
