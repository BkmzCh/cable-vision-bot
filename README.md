# Cable Vision Bot

Multimodal **Telegram bot** powered by **Google Gemini 2.5 Flash Vision** for automated inspection and reconciliation of industrial cable reel tags (factory labels) against PDF/photo shipping invoices (UPD), with structured export to **XLSX, PDF, and DOCX**.

---

## Processing Pipeline

```mermaid
flowchart LR
    TG["Telegram Batch (Photos + PDFs / Forum Topics)"] --> DB["SQLite Batch Queue (per chat & topic)"]
    DB --> Dialog["Inline Prompts (Sheathing / Storage Zone)"]
    Dialog --> Prep["Pillow Auto-Orient & Watermark"]
    Prep --> AI["Gemini 2.5 Flash Vision (system_prompt.txt)"]
    AI --> Norm["pandas Table Normalization & Gap Filling"]
    Norm --> Out["Export: XLSX / PDF (DejaVu TTF) / DOCX"]
```

---

## Key Features

- **Batch Ingestion & Forum Topics Support:** accepts JPEG, PNG, WebP photos and PDF documents; groups files per `(chat_id, topic_id)` in SQLite with a debounced 5-second batch summary job.
- **Interactive Operator Workflow:** asks clarifying inline button questions (drum sheathing status and configurable storage zone or auto-detect from tag comments) before running inference.
- **Multimodal Vision + Domain Rules:** distinguishes factory reel tags from A4 invoice tables visually, rotates documents as needed, cross-checks cable grade, core count, cross-section, insulation/color coding, voltage, and length against `system_prompt.txt` (default prompt covers **GOST 22483** industrial cable rules in Russian and is live-mounted for instant edits without rebuilding the image).
- **Image Pre-Processing:** EXIF-safe auto-orientation and reference watermarking via `Pillow` so operators can trace every parsed row back to its Telegram message link.
- **Structured Multi-Format Export:** normalizes extracted tables with `pandas` and generates formatted **`.xlsx`** (`openpyxl`), Cyrillic-ready **`.pdf`** (`fpdf2` + bundled `DejaVuSansCondensed` fonts), and **`.docx`** (`python-docx`) reports.

---

## Project Layout

```text
.
├── main.py              # Bot entrypoint, handlers & polling loop
├── config.py            # Env configuration, callbacks & font paths
├── database.py          # SQLAlchemy + SQLite batch file queue
├── gemini_client.py     # Google Gemini client & prompt loader
├── handlers.py          # Telegram commands, inline UI & batch jobs
├── image_utils.py       # Pillow orientation & watermark helpers
├── report_utils.py      # pandas normalization + XLSX/PDF/DOCX builders
├── system_prompt.txt    # Editable vision prompt (live-mounted in Docker)
├── TTF/                 # DejaVu Sans Condensed TTF subset for PDF export
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

---

## Quick Start

1. Clone the repository and create `.env`:
   ```bash
   git clone https://github.com/BkmzCh/cable-vision-bot.git
   cd cable-vision-bot
   cp .env.example .env
   ```
2. Set `TELEGRAM_BOT_TOKEN` and `GEMINI_API_KEY` (and customize `STORAGE_ZONES` or `GEMINI_MODEL` if desired).
3. Run with Docker Compose:
   ```bash
   docker compose up -d --build
   docker compose logs -f
   ```

---

## Configuration

| Variable | Default | Description |
| :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | *(required)* | Telegram Bot API token from `@BotFather` |
| `GEMINI_API_KEY` | *(required)* | Google Gemini API key |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID used for vision analysis |
| `STORAGE_ZONES` | `Zone-A,Zone-B,Zone-C` | Comma-separated labels for the 3 inline storage-zone buttons |

> **Customization Note:** The default `system_prompt.txt` is written in Russian for GOST 22483 cable documentation and reconciliation workflows. Because it is bind-mounted into `/app/system_prompt.txt`, you can adapt or translate the rules for any other industrial inspection domain without rebuilding the container.

---

## Commands

- `/start` — inspect current batch and start analysis
- `/status` — show queued files in the current chat/topic
- `/prompt` — view the active `system_prompt.txt`
- `/cancel` — clear pending batch state

---

## License

MIT — see [LICENSE](LICENSE).
