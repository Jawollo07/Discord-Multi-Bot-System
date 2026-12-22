# Discord Multi-Bot System

Ein CLI-Controller für mehrere Discord-Bots mit optionalem **Ollama-Modus**. Im Ollama-Modus formuliert jedes aktivierte Bot-Konto Antworten selbstständig anhand des Nachrichtenverlaufs und seiner eigenen Persona.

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
| `AI_COOLDOWN_SECONDS` | `20` | Mindestabstand je Nutzer, Kanal und Bot (erst nach erfolgreicher Antwort) |\n| `AI_GLOBAL_COOLDOWN_SECONDS` | `2` | Mindestabstand zwischen Antworten eines Bots |\n| `AI_MAX_CONCURRENT` | `2` | Maximale gleichzeitige Ollama-Anfragen |\n| `AI_MAX_INPUT_CHARS` | `1800` | Maximale Länge einer eingehenden Nachricht im Prompt |\n| `AI_MAX_OUTPUT_CHARS` | `1800` | Maximale Länge einer Bot-Antwort (höchstens 1900) |
| `AI_HISTORY_MESSAGES` | `12` | Gesprächsnachrichten im Kontext je Nutzer und Bot |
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
- Pro Bot gibt es einen Cooldown je Nutzer und einen globalen Mindestabstand.
- Antworten werden auf Discord-kompatible Länge begrenzt und @Mentions nicht automatisch aufgelöst.
- Gesprächskontext wird getrennt nach Bot, Kanal und Nutzer nur im Arbeitsspeicher gehalten und beim Beenden verworfen.\n- HTTP-Verbindungen zu Ollama werden wiederverwendet; Anfragen sind zeitlich und parallel begrenzt.\n- Ein fehlgeschlagener Ollama-Aufruf verbraucht keinen Nutzer-Cooldown.\n- Antworten verwenden standardmäßig keine auflösbaren @Mentions.\n- Antworten werden pro Nutzer serialisiert, damit parallele Nachrichten den Verlauf nicht durcheinanderbringen.
- Der KI-Modus ist optional; ohne `AI_MODE=ollama` funktioniert die manuelle CLI weiterhin.

Bitte beachte die Discord Developer Terms und die Regeln des Servers. Automatische Antworten sollten in einem dafür vorgesehenen Kanal und transparent als Bot-Nachrichten eingesetzt werden.
