# Discord Multi-Bot System

Ein CLI-Controller für mehrere Discord-Bots mit optionalem **Ollama-Modus**. Ohne direkte Bot-Erwähnung antworten die aktivierten Bots nacheinander. Sie teilen sich den Kanalverlauf, sodass jeder Bot die vorherigen Antworten kennt. Wird ein Bot direkt erwähnt, antwortet ausschließlich dieser Bot.

## Voraussetzungen

- Python 3.10+
- Discord-Bot(s) mit aktivierter Message Content Intent und Berechtigung zum Lesen/Senden von Nachrichten
- Optional: lokal erreichbarer Ollama-Server und ein heruntergeladenes Modell

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Trage deine Discord-Bot-Tokens und die Kanal-ID in `.env` ein. Tokens niemals committen oder teilen.

## Ollama einrichten

Beispiel für eine lokale Ollama-Installation:

```bash
ollama pull llama3.1
ollama serve
```

Passe in `.env` bei Bedarf `OLLAMA_URL` und `OLLAMA_MODEL` an. Standardmäßig wird `http://127.0.0.1:11434` verwendet.

Aktiviere `AI_MODE=ollama`, um den KI-Modus direkt beim Start einzuschalten. Alternativ kann er während des Betriebs mit `ai on` aktiviert und mit `ai off` deaktiviert werden.

## Konfiguration

| Variable | Standard | Bedeutung |
|---|---|---|
| `TOKEN_1`, `TOKEN_2`, ... | – | Discord-Bot-Tokens |
| `CHANNEL_ID` | – | Kanal, in dem gelesen und geantwortet wird |
| `AI_MODE` | `off` | `ollama` aktiviert automatische KI-Antworten |
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama-Basis-URL |
| `OLLAMA_MODEL` | `llama3.1` | Modellname |
| `AI_BOT_IDS` | `all` | `all` oder kommaseparierte Bot-IDs, z. B. `1,3` |
| `AI_SYSTEM_PROMPT` | – | Gemeinsame Persona/Systemanweisung |
| `BOT_1_PERSONA`, ... | gemeinsamer Prompt | Individuelle Persona pro Bot |
| `AI_COOLDOWN_SECONDS` | `0` | Mindestabstand je Nutzer und Kanal nach einer abgeschlossenen Bot-Runde |
| `AI_GLOBAL_COOLDOWN_SECONDS` | `2` | Pause zwischen den Antworten innerhalb einer Bot-Runde |
| `AI_MAX_CONCURRENT` | `2` | Maximale gleichzeitige Ollama-Anfragen |
| `AI_MAX_INPUT_CHARS` | `1800` | Maximale Länge einer eingehenden Nachricht im Prompt |
| `AI_MAX_OUTPUT_CHARS` | `1800` | Maximale Länge einer Bot-Antwort (höchstens 1900) |
| `AI_MAX_CONTEXT_CHARS` | `10000` | Zeichenbudget für den gemeinsamen Gesprächskontext |
| `AI_HISTORY_MESSAGES` | `12` | Größe des gemeinsamen Kanalverlaufs (intern bis zu doppelt so viele Einträge) |
| `AI_MAX_TOKENS` | `180` | Maximale Antwortlänge in Tokens |
| `AI_TEMPERATURE` | `0.85` | Kreativität |
| – | – | Bot-zu-Bot-Antworten sind absichtlich deaktiviert, um Antwortschleifen zu verhindern |

## CLI

- `list` – Bots und Verbindungsstatus anzeigen
- `channel <ID>` – Zielkanal wechseln
- `ai on` / `ai off` – KI-Modus ein-/ausschalten
- `status <all/ID> <play/watch/listen> <Text>` – Aktivität setzen
- `<ID/all> <Text>` – manuell senden
- `exit` – sauber beenden

## Verhalten und Schutzmaßnahmen

- Standardmäßig antworten die Bots nur auf menschliche Nachrichten im ausgewählten Kanal.
- Bot- und Webhook-Nachrichten werden immer ignoriert. Bot-zu-Bot-Antworten sind bewusst nicht aktivierbar, damit keine Antwortschleifen entstehen.
- `AI_BOT_IDS` erlaubt, nur ausgewählte Bots automatisch antworten zu lassen.
- Ohne Bot-Erwähnung antworten alle ausgewählten Bots nacheinander; jeder erhält die Antworten seiner Vorgänger als Kontext. Die Reihenfolge rotiert zwischen den Gesprächsrunden.
- Bei einer direkten Erwähnung eines Bots antwortet nur der/die erwähnte(n) Bot(s). Ist der erwähnte Bot nicht Teil dieses Systems oder durch `AI_BOT_IDS` deaktiviert, antwortet kein anderer Bot ersatzweise.
- Pro Nutzer und Kanal gibt es einen Cooldown für die gesamte Bot-Runde; zwischen den Bot-Antworten gilt eine kurze Pause.
- Antworten werden auf Discord-kompatible Länge begrenzt und @Mentions nicht automatisch aufgelöst.
- Der gemeinsame Gesprächskontext wird je Kanal nur im Arbeitsspeicher gehalten und beim Beenden verworfen.
- HTTP-Verbindungen zu Ollama werden wiederverwendet; Anfragen sind zeitlich und parallel begrenzt.
- Ein fehlgeschlagener Ollama-Aufruf verbraucht keinen Nutzer-Cooldown.
- Antworten verwenden standardmäßig keine auflösbaren @Mentions.
- Der niedrigste verbundene Bot übernimmt die Koordination. Fällt Bot 1 aus, kann ein anderer verbundener Bot übernehmen.
- Jeder Teilnehmer sendet über seinen eigenen Discord-Client; Antworten erscheinen daher unter dem richtigen Bot-Konto.
- Der gemeinsame Verlauf ist zusätzlich durch `AI_MAX_CONTEXT_CHARS` begrenzt, damit lange Chats keine unbegrenzt großen Ollama-Prompts erzeugen.
- Manuell über die CLI gesendete Nachrichten werden ebenfalls in den Kanalverlauf aufgenommen.
- Der KI-Modus ist optional; ohne `AI_MODE=ollama` funktioniert die manuelle CLI weiterhin.

Bitte beachte die Discord Developer Terms und die Regeln des Servers. Automatische Antworten sollten in einem dafür vorgesehenen Kanal und transparent als Bot-Nachrichten eingesetzt werden.
