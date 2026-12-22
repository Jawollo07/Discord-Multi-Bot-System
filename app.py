from __future__ import annotations

import asyncio
import os
import random
import shlex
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


def env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError as exc:
        raise RuntimeError(f"{name} muss eine Ganzzahl sein.") from exc


def env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except ValueError as exc:
        raise RuntimeError(f"{name} muss eine Zahl sein.") from exc
    if value < minimum:
        raise RuntimeError(f"{name} muss mindestens {minimum} sein.")
    return value


STATE = {
    "channel_id": env_int("CHANNEL_ID", 0, 0),
    "ai_enabled": os.getenv("AI_MODE", "off").lower() in {"ollama", "on", "true", "1"},
}

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1").strip()
OLLAMA_TIMEOUT = env_float("OLLAMA_TIMEOUT", 90, 1)
AI_COOLDOWN = env_float("AI_COOLDOWN_SECONDS", 0, 0)
AI_GLOBAL_COOLDOWN = env_float("AI_GLOBAL_COOLDOWN_SECONDS", 2, 0)
AI_MAX_TOKENS = env_int("AI_MAX_TOKENS", 180)
AI_TEMPERATURE = env_float("AI_TEMPERATURE", 0.85, 0)
HISTORY_MESSAGES = env_int("AI_HISTORY_MESSAGES", 12)
AI_MAX_CONCURRENT = env_int("AI_MAX_CONCURRENT", 2)
AI_BOT_IDS = {x.strip() for x in os.getenv("AI_BOT_IDS", "all").split(",") if x.strip()}
AI_MAX_INPUT_CHARS = env_int("AI_MAX_INPUT_CHARS", 1800)
AI_MAX_OUTPUT_CHARS = min(1900, env_int("AI_MAX_OUTPUT_CHARS", 1800))
AI_MAX_CONTEXT_CHARS = env_int("AI_MAX_CONTEXT_CHARS", 10000)
AI_MENTION_POLICY = discord.AllowedMentions.none()


def bot_persona(bot_id: str) -> str:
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
    ).strip()


class OllamaClient:
    """Gemeinsam genutzter HTTP-Client mit Timeout und begrenzter Parallelität."""

    def __init__(self) -> None:
        self.timeout = aiohttp.ClientTimeout(total=OLLAMA_TIMEOUT)
        self.session: aiohttp.ClientSession | None = None
        self.semaphore = asyncio.Semaphore(AI_MAX_CONCURRENT)

    async def start(self) -> None:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(timeout=self.timeout)

    async def close(self) -> None:
        if self.session is not None and not self.session.closed:
            await self.session.close()

    async def chat(self, messages: list[dict[str, str]]) -> str:
        if self.session is None or self.session.closed:
            raise RuntimeError("Ollama-Client wurde nicht initialisiert.")
        payload = {
            "model": OLLAMA_MODEL,
            "messages": messages,
            "stream": False,
            "options": {"temperature": AI_TEMPERATURE, "num_predict": AI_MAX_TOKENS},
        }
        async with self.semaphore:
            async with self.session.post(f"{OLLAMA_URL}/api/chat", json=payload) as response:
                if response.status >= 400:
                    detail = (await response.text())[:400]
                    raise RuntimeError(f"Ollama HTTP {response.status}: {detail}")
                data = await response.json(content_type=None)
        answer = data.get("message", {}).get("content", "")
        if not isinstance(answer, str) or not answer.strip():
            raise RuntimeError("Ollama hat eine leere oder ungültige Antwort geliefert.")
        return answer.strip()


OLLAMA = OllamaClient()



# Gemeinsamer Verlauf pro Kanal: Jeder Bot sieht die Antworten der vorherigen Bots.
CHANNEL_HISTORY = defaultdict(lambda: deque(maxlen=HISTORY_MESSAGES * 2))
CHANNEL_LOCKS = defaultdict(asyncio.Lock)
LAST_AUTHOR_REPLY = {}
CHANNEL_NEXT_BOT_INDEX = defaultdict(int)
PROCESSED_MESSAGES = deque(maxlen=2000)
RUNNING_BOTS = {}


def get_coordinator() -> "InteractiveBot | None":
    """Choose the lowest-ID connected bot, so Bot 1 is not a single point of failure."""
    ready = [bot for bot in RUNNING_BOTS.values() if bot.is_ready()]
    return min(ready, key=lambda bot: int(bot.bot_id)) if ready else None


async def get_bot_channel(bot: "InteractiveBot", channel_id: int):
    channel = bot.get_channel(channel_id)
    return channel if channel is not None else await bot.fetch_channel(channel_id)


def bounded_history(history) -> list[dict[str, str]]:
    """Keep the newest shared context within a predictable prompt budget."""
    selected = []
    remaining = AI_MAX_CONTEXT_CHARS
    for item in reversed(history):
        content = item["content"]
        if remaining <= 0:
            break
        if len(content) > remaining:
            content = content[-remaining:]
        selected.append({"role": item["role"], "content": content})
        remaining -= len(content)
    return list(reversed(selected))


class InteractiveBot(commands.Bot):
    def __init__(self, bot_id: str):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.bot_id = bot_id
        self.persona = bot_persona(bot_id)

    async def on_ready(self) -> None:
        click.secho(f"[*] Bot {self.bot_id} | {self.user} ist bereit.", fg="green")

    async def on_message(self, message: discord.Message) -> None:
        if message.channel.id == STATE["channel_id"] and get_coordinator() is self:
            if not message.author.bot and message.webhook_id is None:
                stamp = message.created_at.strftime("%H:%M:%S")
                author = getattr(message.author, "display_name", message.author.name)
                click.secho(f"[{stamp}] {author}: {message.content}", fg="white")
                if STATE["ai_enabled"] and message.content.strip():
                    await self.coordinate_replies(message)
        await self.process_commands(message)

    def eligible_bots(self, message: discord.Message):
        configured = [
            bot for bot in RUNNING_BOTS.values()
            if "all" in AI_BOT_IDS or bot.bot_id in AI_BOT_IDS
        ]
        # Jede explizite Bot-Erwähnung unterdrückt die allgemeine Runde.
        # So antworten bei Erwähnung eines fremden Bots nicht ersatzweise alle.
        mentioned_ids = {user.id for user in message.mentions if user.bot}
        if mentioned_ids:
            return [
                bot for bot in configured
                if bot.user is not None and bot.user.id in mentioned_ids
            ]
        return configured

    async def coordinate_replies(self, message: discord.Message) -> None:
        if message.id in PROCESSED_MESSAGES:
            return
        async with CHANNEL_LOCKS[message.channel.id]:
            if message.id in PROCESSED_MESSAGES:
                return
            PROCESSED_MESSAGES.append(message.id)

            key = (message.channel.id, message.author.id)
            history = CHANNEL_HISTORY[message.channel.id]
            prompt = message.content[:AI_MAX_INPUT_CHARS]
            if message.reference and message.reference.resolved:
                referenced = message.reference.resolved
                if isinstance(referenced, discord.Message):
                    quoted = referenced.content[:500]
                    if quoted:
                        prompt = f"Bezug auf Nachricht von {referenced.author.display_name}: {quoted}\n\nNachricht: {prompt}"

            history.append({"role": "user", "content": f"{message.author.display_name}: {prompt}"})

            if time.monotonic() - LAST_AUTHOR_REPLY.get(key, 0.0) < AI_COOLDOWN:
                return

            participants = self.eligible_bots(message)
            if not participants:
                return

            # Bei normalen Nachrichten rotiert der Start-Bot pro Runde.
            # Direkte Erwähnungen bleiben exklusiv beim angesprochenen Bot.
            has_bot_mention = any(user.bot for user in message.mentions)
            if not has_bot_mention and len(participants) > 1:
                start = CHANNEL_NEXT_BOT_INDEX[message.channel.id] % len(participants)
                participants = participants[start:] + participants[:start]
                CHANNEL_NEXT_BOT_INDEX[message.channel.id] = (start + 1) % len(participants)

            any_success = False
            for index, bot in enumerate(participants):
                messages = [
                    {
                        "role": "system",
                        "content": (
                            f"{bot.persona}\nDu bist Discord-Bot {bot.bot_id}. "
                            "Du kennst den gemeinsamen Verlauf dieses Kanals einschließlich "
                            "der Antworten anderer Bots. Wiederhole keine bereits gegebenen "
                            "Antworten und trage nur etwas bei, wenn es sinnvoll ist."
                        ),
                    },
                    *bounded_history(history),
                ]
                try:
                    # Wichtig: Den Kanal über den jeweiligen Bot-Client beziehen.
                    # Sonst würden sämtliche Antworten als Bot 1 erscheinen.
                    bot_channel = await get_bot_channel(bot, message.channel.id)
                    async with bot_channel.typing():
                        await asyncio.sleep(random.uniform(0.25, 0.65))
                        answer = (await OLLAMA.chat(messages)).strip()
                    if not answer:
                        continue
                    answer = answer[:AI_MAX_OUTPUT_CHARS]
                    await bot_channel.send(
                        answer,
                        allowed_mentions=AI_MENTION_POLICY,
                    )
                    history.append({
                        "role": "assistant",
                        "content": f"[Bot {bot.bot_id} / {bot.user}]: {answer}",
                    })
                    any_success = True
                    if index < len(participants) - 1 and AI_GLOBAL_COOLDOWN:
                        await asyncio.sleep(AI_GLOBAL_COOLDOWN)
                except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError) as exc:
                    click.secho(f"[Ollama][Bot {bot.bot_id}] {exc}", fg="red")
                except discord.Forbidden:
                    click.secho(f"[Discord][Bot {bot.bot_id}] Keine Sendeberechtigung.", fg="red")
                except discord.HTTPException as exc:
                    click.secho(f"[Discord][Bot {bot.bot_id}] {exc}", fg="red")

            if any_success:
                LAST_AUTHOR_REPLY[key] = time.monotonic()


def get_targets(bots: dict[str, InteractiveBot], target: str) -> list[InteractiveBot]:
    return list(bots.values()) if target.lower() == "all" else ([bots[target]] if target in bots else [])


async def send_message(bot: InteractiveBot, channel_id: int, content: str) -> bool:
    try:
        channel = await get_bot_channel(bot, channel_id)
        await channel.send(content, allowed_mentions=AI_MENTION_POLICY)
        if channel_id == STATE["channel_id"]:
            async with CHANNEL_LOCKS[channel_id]:
                CHANNEL_HISTORY[channel_id].append({
                    "role": "assistant",
                    "content": f"[Bot {bot.bot_id} / {bot.user}]: {content[:AI_MAX_OUTPUT_CHARS]}",
                })
        return True
    except (discord.NotFound, discord.Forbidden, discord.HTTPException) as exc:
        click.secho(f"[Bot {bot.bot_id}] Senden fehlgeschlagen: {exc}", fg="red")
        return False


async def change_status(bot: InteractiveBot, kind: str, text: str) -> None:
    activity_types = {
        "play": discord.ActivityType.playing,
        "watch": discord.ActivityType.watching,
        "listen": discord.ActivityType.listening,
    }
    activity = discord.Activity(type=activity_types.get(kind.lower(), discord.ActivityType.playing), name=text)
    await bot.change_presence(activity=activity)


def print_header() -> None:
    click.clear()
    click.secho(
        "\n╔══════════════════════════════════════════════════════╗\n"
        "║             DISCORD MULTI-BOT CONTROL                ║\n"
        "╚══════════════════════════════════════════════════════╝",
        fg="magenta", bold=True,
    )
    click.echo(f" Kanal: {STATE['channel_id']} | Ollama-KI: ", nl=False)
    click.secho("AN" if STATE["ai_enabled"] else "AUS", fg="green" if STATE["ai_enabled"] else "yellow")
    click.echo("-" * 60)


async def cli_input_loop(bots: dict[str, InteractiveBot], tasks: list[asyncio.Task]) -> None:
    click.secho("[*] Warte auf Discord-Bots ...", fg="yellow")
    while not all(bot.is_ready() for bot in bots.values()):
        failed = [task for task in tasks if task.done()]
        if failed:
            errors = [task.exception() for task in failed if not task.cancelled()]
            raise RuntimeError(f"Ein Bot konnte nicht starten: {errors}")
        await asyncio.sleep(0.5)

    print_header()
    click.echo("list | channel <ID> | ai on/off | status <all/ID> <play/watch/listen> <Text>")
    click.echo("<ID/all> <Text> | exit")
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
                channel_id = int(parts[1])
                if channel_id <= 0:
                    raise ValueError("Die Kanal-ID muss positiv sein.")
                STATE["channel_id"] = channel_id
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
            elif len(parts) >= 2 and (parts[0] == "all" or parts[0] in bots):
                targets = get_targets(bots, parts[0])
                content = " ".join(parts[1:])
                results = await asyncio.gather(*(send_message(bot, STATE["channel_id"], content) for bot in targets))
                click.echo(f"Nachrichten gesendet: {sum(results)}/{len(results)}")
            else:
                click.secho("Unbekannter Befehl. Siehe Befehlsübersicht.", fg="yellow")
        except (ValueError, IndexError) as exc:
            click.secho(f"Eingabefehler: {exc}", fg="red")
        except Exception as exc:
            click.secho(f"Fehler: {exc}", fg="red")


async def start_system() -> None:
    token_map: dict[str, str] = {}
    index = 1
    while token := os.getenv(f"TOKEN_{index}"):
        token_map[str(index)] = token.strip()
        index += 1
    if not token_map:
        raise RuntimeError("Keine Bot-Tokens gefunden. Bitte TOKEN_1 in .env setzen.")
    if not STATE["channel_id"]:
        raise RuntimeError("CHANNEL_ID fehlt oder ist ungültig.")
    if not OLLAMA_MODEL:
        raise RuntimeError("OLLAMA_MODEL darf nicht leer sein.")
    unknown = AI_BOT_IDS - {"all"} - set(token_map)
    if unknown:
        raise RuntimeError(f"AI_BOT_IDS enthält unbekannte Bot-IDs: {', '.join(sorted(unknown))}")

    bots = {bot_id: InteractiveBot(bot_id) for bot_id in token_map}
    RUNNING_BOTS.update(bots)
    tasks: list[asyncio.Task] = []
    await OLLAMA.start()
    try:
        tasks = [
            asyncio.create_task(bots[bot_id].start(token), name=f"discord-bot-{bot_id}")
            for bot_id, token in token_map.items()
        ]
        await cli_input_loop(bots, tasks)
    finally:
        await asyncio.gather(*(bot.close() for bot in bots.values()), return_exceptions=True)
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        RUNNING_BOTS.clear()
        await OLLAMA.close()


if __name__ == "__main__":
    try:
        asyncio.run(start_system())
    except KeyboardInterrupt:
        click.secho("\n[!] Beendet.", fg="yellow")
    except Exception as exc:
        click.secho(f"[FEHLER] {exc}", fg="red")
