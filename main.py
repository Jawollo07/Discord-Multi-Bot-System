import asyncio
import discord
import os
import random
import json
from aiohttp import web
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

# --- GLOBALE STATE & VARIABLEN ---
BOTS = {}
CONNECTED_CLIENTS = set()
SHARED_STATE = {
    "channel_id": 0,
    "listener_bot_id": "1"
}

# --- HTML/CSS/JS FÜRS FRONTEND ---
HTML_PAGE = """
<!DOCTYPE html>
<html lang="de">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Multi-Bot Dashboard</title>
    <style>
        body { margin: 0; padding: 0; background-color: #36393f; color: #dcddde; font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; display: flex; flex-direction: column; height: 100vh; }
        #header { background-color: #202225; padding: 15px 20px; font-weight: bold; font-size: 1.2rem; box-shadow: 0 1px 2px rgba(0,0,0,0.2); display: flex; justify-content: space-between;}
        #header span { color: #43b581; }
        #chat { flex: 1; padding: 20px; overflow-y: auto; display: flex; flex-direction: column; gap: 10px; }
        .msg { padding: 8px 12px; border-radius: 5px; max-width: 80%; line-height: 1.4; word-wrap: break-word;}
        .msg.system { background-color: #4f545c; color: #fff; align-self: center; font-size: 0.9em; max-width: 90%; }
        .msg.bot { background-color: #3ba55c; color: white; align-self: flex-start; }
        .msg.user { background-color: #5865f2; color: white; align-self: flex-start; }
        .author { font-size: 0.8em; font-weight: bold; margin-bottom: 3px; opacity: 0.8; }
        #input-area { background-color: #40444b; padding: 15px; display: flex; gap: 10px; }
        input[type="text"] { flex: 1; padding: 12px; border-radius: 5px; border: none; background-color: #202225; color: #dcddde; font-size: 1rem; outline: none; }
        button { background-color: #5865f2; color: white; border: none; padding: 0 20px; border-radius: 5px; font-weight: bold; cursor: pointer; transition: 0.2s; }
        button:hover { background-color: #4752c4; }
        #help { background-color: #2f3136; padding: 10px; font-size: 0.85em; color: #b9bbbe; }
    </style>
</head>
<body>
    <div id="header">🤖 Multi-Bot WebUI <span id="status">Verbinde...</span></div>
    <div id="help">
        <b>Befehle:</b> <code>[ID] [Text]</code> | <code>all [Text]</code> | <code>list</code> | <code>channel [ID]</code> | <code>status [ID/all] [play/watch] [Text]</code> | <code>react [ID/all] [MsgID] [Emoji]</code> | <code>type [ID/all] [Sekunden]</code> | <code>spam [ID/all] [Anzahl] [Text]</code>
    </div>
    <div id="chat"></div>
    <div id="input-area">
        <input type="text" id="cmd-input" placeholder="Befehl eingeben (z.B. '1 Hallo' oder 'channel 123456789')..." autocomplete="off">
        <button onclick="sendCommand()">Senden</button>
    </div>

    <script>
        const chat = document.getElementById('chat');
        const input = document.getElementById('cmd-input');
        const status = document.getElementById('status');
        let ws;

        function connect() {
            ws = new WebSocket(`ws://${window.location.host}/ws`);
            
            ws.onopen = () => { status.innerText = "🟢 Online"; status.style.color = "#43b581"; };
            ws.onclose = () => { status.innerText = "🔴 Offline"; status.style.color = "#ed4245"; setTimeout(connect, 3000); };
            
            ws.onmessage = (event) => {
                const data = JSON.parse(event.data);
                appendMessage(data);
            };
        }

        function appendMessage(data) {
            const div = document.createElement('div');
            div.className = 'msg ' + data.type;
            
            if (data.type === 'system') {
                div.innerHTML = `⚙️ ${data.content}`;
            } else {
                div.innerHTML = `<div class="author">${data.author}</div><div>${data.content}</div>`;
            }
            
            chat.appendChild(div);
            chat.scrollTop = chat.scrollHeight;
        }

        function sendCommand() {
            const val = input.value.trim();
            if (!val || !ws || ws.readyState !== WebSocket.OPEN) return;
            
            ws.send(JSON.stringify({ command: val }));
            input.value = '';
        }

        input.addEventListener('keypress', function(e) {
            if (e.key === 'Enter') sendCommand();
        });

        connect();
    </script>
</body>
</html>
"""

# --- WEBSOCKET BROADCASTER ---
async def broadcast_ws(payload: dict):
    """Sendet ein JSON-Objekt an alle verbundenen Web-Clients."""
    if not CONNECTED_CLIENTS: return
    
    msg = json.dumps(payload)
    for ws in list(CONNECTED_CLIENTS):
        try:
            await ws.send_str(msg)
        except Exception:
            CONNECTED_CLIENTS.remove(ws)

# --- BOT KLASSE ---
class InteractiveBot(commands.Bot):
    def __init__(self, name, bot_id):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.name = name
        self.bot_id = bot_id

    async def on_ready(self):
        msg = f"Bot {self.bot_id} | {self.user.name} ist online!"
        print(f"[*] {msg}")
        await broadcast_ws({"type": "system", "content": msg})

    async def on_message(self, message):
        # Nur auf Nachrichten im aktuellen Kanal reagieren
        if message.channel.id == SHARED_STATE["channel_id"]:
            # Verhindert Spam: Nur Bot 1 leitet eingehende Nachrichten ans UI weiter
            if self.bot_id == SHARED_STATE["listener_bot_id"]:
                msg_type = "bot" if message.author.bot else "user"
                await broadcast_ws({
                    "type": msg_type,
                    "author": f"{message.author.name} (ID: {message.author.id})",
                    "content": message.content
                })

        await self.process_commands(message)

# --- HILFSFUNKTIONEN FÜR BOTS ---
async def send_message(bot, channel_id, message, delay=0):
    if delay > 0: await asyncio.sleep(delay)
    channel = bot.get_channel(channel_id)
    if channel:
        await channel.send(message)
        return True
    return False

async def trigger_typing(bot, channel_id, duration):
    channel = bot.get_channel(channel_id)
    if channel:
        async with channel.typing():
            await asyncio.sleep(duration)

async def add_reaction(bot, channel_id, message_id, emoji):
    channel = bot.get_channel(channel_id)
    if channel:
        try:
            msg = await channel.fetch_message(message_id)
            await msg.add_reaction(emoji)
        except discord.NotFound: pass

async def change_status(bot, act_type, text):
    types = {"play": discord.ActivityType.playing, "watch": discord.ActivityType.watching, "listen": discord.ActivityType.listening}
    activity = discord.Activity(type=types.get(act_type.lower(), discord.ActivityType.playing), name=text)
    await bot.change_presence(activity=activity)

# --- COMMAND HANDLER FÜRS WEB ---
async def handle_web_command(cmd_string):
    parts = cmd_string.strip().split(" ")
    cmd = parts[0].lower()
    current_channel_id = SHARED_STATE["channel_id"]

    try:
        # LISTE BOTS
        if cmd == "list":
            lst = ", ".join([f"[{bid}] {b.user.name}" for bid, b in BOTS.items()])
            await broadcast_ws({"type": "system", "content": f"Aktive Bots: {lst}"})

        # KANAL WECHSELN
        elif cmd == "channel" and len(parts) >= 2:
            SHARED_STATE["channel_id"] = int(parts[1])
            await broadcast_ws({"type": "system", "content": f"Zielkanal auf {SHARED_STATE['channel_id']} geändert."})

        # STATUS ÄNDERN
        elif cmd == "status" and len(parts) >= 4:
            target, act_type, text = parts[1], parts[2], " ".join(parts[3:])
            targets = BOTS.values() if target == "all" else [BOTS.get(target)]
            for b in targets:
                if b: await change_status(b, act_type, text)
            await broadcast_ws({"type": "system", "content": f"Status aktualisiert für {target}."})

        # TIPPEN SIMULIEREN
        elif cmd == "type" and len(parts) >= 3:
            target, duration = parts[1], int(parts[2])
            targets = BOTS.values() if target == "all" else [BOTS.get(target)]
            tasks = [trigger_typing(b, current_channel_id, duration) for b in targets if b]
            asyncio.create_task(asyncio.gather(*tasks))
            await broadcast_ws({"type": "system", "content": f"Bots tippen nun für {duration} Sekunden..."})

        # REAKTION HINZUFÜGEN
        elif cmd == "react" and len(parts) >= 4:
            target, msg_id, emoji = parts[1], int(parts[2]), parts[3]
            targets = BOTS.values() if target == "all" else [BOTS.get(target)]
            for b in targets:
                if b: await add_reaction(b, current_channel_id, msg_id, emoji)
            await broadcast_ws({"type": "system", "content": f"Reaktion gesendet."})

        # SPAM / MULTI-NACHRICHT
        elif cmd == "spam" and len(parts) >= 4:
            target, count, message = parts[1], int(parts[2]), " ".join(parts[3:])
            targets = BOTS.values() if target == "all" else [BOTS.get(target)]
            await broadcast_ws({"type": "system", "content": f"Sende {count} Nachrichten..."})
            for _ in range(count):
                tasks = [send_message(b, current_channel_id, message, delay=random.uniform(0.1, 0.5)) for b in targets if b]
                await asyncio.gather(*tasks)
                await asyncio.sleep(0.5)

        # STANDARD: NACHRICHT SENDEN
        else:
            target_id, message = parts[0], " ".join(parts[1:])
            if not message:
                await broadcast_ws({"type": "system", "content": "Fehler: Keine Nachricht angegeben!"})
                return

            if target_id == "all":
                tasks = [send_message(b, current_channel_id, message, delay=random.uniform(0.1, 0.8)) for b in BOTS.values()]
                await asyncio.gather(*tasks)
            elif target_id in BOTS:
                success = await send_message(BOTS[target_id], current_channel_id, message)
                if not success:
                    await broadcast_ws({"type": "system", "content": f"Fehler: Bot {target_id} hat keinen Zugriff auf den Kanal."})
            else:
                await broadcast_ws({"type": "system", "content": f"Unbekannter Befehl oder ID: '{target_id}'"})

    except Exception as e:
        await broadcast_ws({"type": "system", "content": f"Fehlerhafte Eingabe: {e}"})

# --- AIOHTTP WEB SERVER HANDLER ---
async def web_index(request):
    return web.Response(text=HTML_PAGE, content_type='text/html')

async def web_websocket(request):
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    CONNECTED_CLIENTS.add(ws)
    
    try:
        async for msg in ws:
            if msg.type == web.WSMsgType.TEXT:
                data = json.loads(msg.data)
                if 'command' in data:
                    # Befehl im Hintergrund ausführen, um Webserver nicht zu blockieren
                    asyncio.create_task(handle_web_command(data['command']))
    finally:
        CONNECTED_CLIENTS.remove(ws)
    return ws

# --- HAUPTSTART-ROUTINE ---
async def start_system():
    tokens = []
    i = 1
    while True:
        t = os.getenv(f"TOKEN_{i}")
        if not t: break
        tokens.append(t)
        i += 1
    
    channel_id = int(os.getenv("CHANNEL_ID", 0))
    if not tokens or not channel_id:
        print("Fehler: Prüfe deine .env Datei! (TOKEN_1, TOKEN_2... und CHANNEL_ID)")
        return

    SHARED_STATE["channel_id"] = channel_id

    # Bots initialisieren
    global BOTS
    BOTS = {str(i+1): InteractiveBot(f"Bot_{i+1}", str(i+1)) for i in range(len(tokens))}

    # Webserver aufsetzen
    app = web.Application()
    app.add_routes([
        web.get('/', web_index),
        web.get('/ws', web_websocket)
    ])
    
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, 'localhost', 8080)
    await site.start()
    
    print(f"\n🚀 WEBSERVER LÄUFT! Öffne http://localhost:8080 in deinem Browser.\n")

    # Alle Bots starten
    tasks = [asyncio.create_task(bot.start(tokens[i])) for i, bot in enumerate(BOTS.values())]
    await asyncio.gather(*tasks)

if __name__ == "__main__":
    try:
        asyncio.run(start_system())
    except KeyboardInterrupt:
        print("\n[!] System wird heruntergefahren...")