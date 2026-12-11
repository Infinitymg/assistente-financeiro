# WhatsApp Finance Assistant

An AI assistant for small business owners who don't have time for spreadsheets. They send a **text or voice message**
on WhatsApp, and the assistant logs it, summarizes it and helps with pricing. Built in Python with Claude, FastAPI and
Supabase. It was designed for, and is tested with, a real home bakery.

[Leia em português](README.pt-BR.md)

## What it does

- "sold 3 cakes for 90" → logs an income entry
- "spent 40 on flour" → logs an expense
- "how am I doing this month?" → income, expenses, what's left and where most of the money went
- "the cake costs 12 to make, what price gives me a 40% margin?" → calculates the price
- **Orders and credit:** deposits go into the cashbox, the rest stays as receivable. "who owes me?", "what do I deliver tomorrow?"
- **Fixed bills:** rent, electricity, tax with due dates. "what's left to pay this month?"
- **Monthly goal:** how much is left and how much to sell per day, compared with the same period last month
- **Recipe costing:** real cost per unit from each ingredient. When an ingredient price changes, every product using it is recalculated
- **Remembers her extras:** the first time she adds a % for gas/water/energy to a recipe it becomes her default, so every next recipe already includes it
- **No double entries:** the same sale sent twice within 5 minutes (the server was slow to wake up) is logged once
- **Search:** "how much did I spend on condensed milk?"
- **Photos and audio:** voice notes are transcribed (Groq), images are read by Claude vision
- Automatic reminders for orders and bills due tomorrow, plus a weekly summary

## Design decisions

- **All math happens in code** (`assistente/ferramentas.py`). The model only decides which tool to call and relays the numbers, so it can't invent totals.
- **Prompt-injection hardening:** user-supplied names are validated before they are stored, and there are dedicated security tests for attempts like "ignore your rules".
- **Cost protection:** allow-list of authorized phone numbers (empty means nobody), per-user and global daily message caps, and webhook signature validation.
- **Fast replies:** when the user just logs something, the confirmation is built in code without a second model call.

## Stack

Python · FastAPI · Anthropic API (Claude Haiku) · Groq (speech-to-text, fallback model) · Supabase (Postgres) · WhatsApp Cloud API (Meta) · Render

## Run it

1. Create a Supabase project and run the SQL files in `migrations/` in order.
2. Copy `.env.example` to `.env` and fill in your own keys. Never commit `.env`.
3. `pip install -r requirements.txt`
4. Try it without WhatsApp: `python chat_terminal.py` (on Windows, `chat.bat`)
5. Start the server: `uvicorn assistente.servidor:app --port 8001`, expose it over HTTPS and set it as the webhook in the Meta developer console.
6. Tests: `python -m pytest`

`render.yaml` is included for a free-tier deploy on Render. Secrets are set in the Render dashboard, never in the repo.

## Status

Working project in real use by one small business, still early. Issues and PRs are welcome.

## License

MIT, see [LICENSE](LICENSE).
