import asyncio
import discord
import os
import click
import random
import sys
from discord.ext import commands
from aioconsole import ainput
from dotenv import load_dotenv
from typing import Dict, List, Optional

load_dotenv()

# --- GETEILTER STATUS ---
SHARED_STATE = {
    "channel_id": 0,
    "listener_bot_id": "1" # Nur Bot 1 gibt Nachrichten im Terminal aus
}

class InteractiveBot(commands.Bot):
    def __init__(self, name: str, bot_id: str):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.bot_name = name 
        self.bot_id = bot_id

    async def on_ready(self):
        # Initialer Login-Hinweis (wird vor dem Header angezeigt)
        click.secho(f"[*] Bot {self.bot_id} | {self.user.name} ist bereit.", fg="green")

    async def on_message(self, message: discord.Message):
        if message.channel.id == SHARED_STATE["channel_id"]:
            if self.bot_id == SHARED_STATE["listener_bot_id"]:
                time_str = message.created_at.strftime("%H:%M:%S")
                color = "cyan" if message.author.bot else "white"
                
                # Terminal-Trick: Zeile leeren, schreiben, Prompt neu setzen
                sys.stdout.write("\r\033[K") 
                click.secho(f"[{time_str}] {message.author.name}: {message.content}", fg=color)
                sys.stdout.write(click.style("Kommando @ Discord > ", fg="magenta", bold=True))
                sys.stdout.flush()

        await self.process_commands(message)


# --- HILFSFUNKTIONEN ---

async def get_or_fetch_channel(bot: commands.Bot, channel_id: int) -> Optional[discord.abc.Messageable]:
    channel = bot.get_channel(channel_id)
    if not channel:
        try:
            channel = await bot.fetch_channel(channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return None
    return channel

def get_targets(bots: Dict[str, commands.Bot], target_id: str) -> List[commands.Bot]:
    if target_id == "all":
        return list(bots.values())
    bot = bots.get(target_id)
    return [bot] if bot else []

async def send_message(bot: commands.Bot, channel_id: int, message: str, delay: float = 0):
    if delay > 0:
        await asyncio.sleep(delay)
    channel = await get_or_fetch_channel(bot, channel_id)
    if channel:
        try:
            await channel.send(message)
            return True
        except discord.Forbidden:
            click.secho(f"\n[!] Bot {bot.user.name} fehlen die Rechte zum Senden.", fg="red")
    return False

async def trigger_typing(bot: commands.Bot, channel_id: int, duration: int):
    channel = await get_or_fetch_channel(bot, channel_id)
    if channel:
        try:
            async with channel.typing():
                await asyncio.sleep(duration)
            return True
        except discord.Forbidden:
            pass
    return False

async def add_reaction(bot: commands.Bot, channel_id: int, message_id: int, emoji: str):
    channel = await get_or_fetch_channel(bot, channel_id)
    if channel:
        try:
            msg = await channel.fetch_message(message_id)
            await msg.add_reaction(emoji)
            return True
        except (discord.NotFound, discord.Forbidden):
            return False
    return False

async def change_status(bot: commands.Bot, act_type: str, text: str):
    types = {
        "play": discord.ActivityType.playing,
        "watch": discord.ActivityType.watching,
        "listen": discord.ActivityType.listening
    }
    activity = discord.Activity(type=types.get(act_type.lower(), discord.ActivityType.playing), name=text)
    await bot.change_presence(activity=activity)


# --- VERBESSERTE UI FUNKTIONEN ---

def print_header(active_channel):
    """Zeigt einen stylischen Header und den aktuellen Kanal an."""
    click.clear()
    click.secho("""
    ╔══════════════════════════════════════════════════════╗
    ║             MULTI-BOT TERMINAL CONTROL               ║
    ╚══════════════════════════════════════════════════════╝""", fg="magenta", bold=True)
    
    click.echo(f" Aktiver Kanal: ", nl=False)
    click.secho(f"ID {active_channel}", fg="cyan", underline=True)
    click.echo("-" * 60)

async def cli_input_loop(bots: Dict[str, commands.Bot], initial_channel_id: int):
    SHARED_STATE["channel_id"] = initial_channel_id

    # Warten auf Bots
    click.secho("[*] Verbinde Bots...", fg="yellow")
    while not all(bot.is_ready() for bot in bots.values()):
        await asyncio.sleep(1)
    
    print_header(SHARED_STATE["channel_id"])

    menu_options = [
        ("list", "Alle Bots anzeigen"),
        ("channel <ID>", "Kanal wechseln"),
        ("status <all/ID> <play/watch> <Text>", "Status ändern"),
        ("react <all/ID> <Msg-ID> <Emoji>", "Reaktion hinzufügen"),
        ("type <all/ID> <Sekunden>", "Tippen simulieren"),
        ("spam <all/ID> <X> <Text>", "X Nachrichten senden"),
        ("<ID> <Text>", "Nachricht als Bot senden"),
        ("exit", "Programm beenden")
    ]

    click.secho(" Verfügbare Befehle:", fg="white", bold=True)
    for cmd, desc in menu_options:
        click.echo(f"  {cmd.ljust(35)} -> {desc}")
    click.echo("-" * 60)

    while True:
        user_input = await ainput(click.style("Kommando @ Discord > ", fg="magenta", bold=True))
        if not user_input.strip(): continue

        parts = user_input.strip().split(" ")
        cmd = parts[0].lower()
        current_channel_id = SHARED_STATE["channel_id"]

        try:
            if cmd in ['exit', 'quit']:
                click.secho("[-] Schalte Systeme aus...", fg="red", italic=True)
                for bot in bots.values(): await bot.close()
                return

            elif cmd == "list":
                click.echo("\n" + "═" * 45)
                click.secho(" ID   BOT-NAME            STATUS", fg="yellow", bold=True)
                click.echo("─" * 45)
                for bid, bot in bots.items():
                    status = "ONLINE" if bot.is_ready() else "OFFLINE"
                    click.echo(f" [{bid.ljust(2)}] {bot.user.name.ljust(18)} {status}")
                click.echo("═" * 45 + "\n")

            elif cmd == "channel" and len(parts) >= 2:
                SHARED_STATE["channel_id"] = int(parts[1])
                print_header(SHARED_STATE["channel_id"])
                click.secho(f"[✔] Fokus gewechselt zu: {SHARED_STATE['channel_id']}", fg="green")

            elif cmd == "status" and len(parts) >= 4:
                targets = get_targets(bots, parts[1])
                act_type = parts[2]
                text = " ".join(parts[3:])
                for b in targets:
                    await change_status(b, act_type, text)
                click.secho(f"[✔] Status für {len(targets)} Bots aktualisiert.", fg="green")

            elif cmd == "type" and len(parts) >= 3:
                targets = get_targets(bots, parts[1])
                duration = int(parts[2])
                tasks = [trigger_typing(b, current_channel_id, duration) for b in targets]
                asyncio.create_task(asyncio.gather(*tasks))
                click.secho(f"[*] Bots tippen...", fg="yellow")

            elif cmd == "react" and len(parts) >= 4:
                targets = get_targets(bots, parts[1])
                msg_id = int(parts[2])
                emoji = parts[3]
                for b in targets:
                    await add_reaction(b, current_channel_id, msg_id, emoji)
                click.secho(f"[✔] Reaktionen angefragt.", fg="green")

            elif cmd == "spam" and len(parts) >= 4:
                targets = get_targets(bots, parts[1])
                count = int(parts[2])
                message = " ".join(parts[3:])
                
                with click.progressbar(range(count), label="Sende Nachrichten") as bar:
                    for _ in bar:
                        tasks = [send_message(b, current_channel_id, message, delay=random.uniform(0.1, 0.4)) for b in targets]
                        await asyncio.gather(*tasks)
                        await asyncio.sleep(0.3)
                click.secho("[✔] Spam abgeschlossen.", fg="green")

            else:
                # Schnelles Senden: <ID> <Text> oder all <Text>
                target_id = parts[0]
                message = " ".join(parts[1:])
                
                if not message:
                    click.secho("[!] Keine Nachricht angegeben.", fg="red")
                    continue

                if target_id == "all" or target_id in bots:
                    targets = get_targets(bots, target_id)
                    tasks = [send_message(b, current_channel_id, message, delay=random.uniform(0.05, 0.2)) for b in targets]
                    await asyncio.gather(*tasks)
                else:
                    click.secho(f"[!] Unbekannter Befehl oder Bot-ID: {target_id}", fg="red")

        except Exception as e:
            click.secho(f"[!] Fehler: {e}", fg="red")


# --- START SYSTEM ---

async def start_system():
    tokens = []
    i = 1
    while True:
        t = os.getenv(f"TOKEN_{i}")
        if not t: break
        tokens.append(t)
        i += 1
    
    channel_id = os.getenv("CHANNEL_ID")
    if not tokens or not channel_id:
        click.secho("Fehler: TOKEN_1... oder CHANNEL_ID fehlt in .env!", fg="red")
        return

    # Bots initialisieren (ID beginnt bei 1)
    bots = {str(i+1): InteractiveBot(f"Bot_{i+1}", str(i+1)) for i in range(len(tokens))}

    # Start-Tasks
    tasks = [asyncio.create_task(bot.start(tokens[i])) for i, bot in enumerate(bots.values())]
    cli_task = asyncio.create_task(cli_input_loop(bots, int(channel_id)))
    
    await cli_task
    for task in tasks: task.cancel()

if __name__ == "__main__":
    try:
        asyncio.run(start_system())
    except KeyboardInterrupt:
        click.secho("\n[!] Beendet.", fg="yellow")
