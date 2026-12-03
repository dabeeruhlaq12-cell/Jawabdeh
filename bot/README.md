# Jawabdeh on WhatsApp

People describe their problem the way they talk, in Hindi, Hinglish or English:

> *indore me nali 5 din se jam hai*

The bot replies with the responsible department, the official numbers and portals for that city, the escalation ladder, and a complaint message ready to copy and send.

## How it stays trustworthy

```
message ──► understand (Claude, or offline keywords) ──► city id + problem id
                                                             │
                                  data/*.json  ◄─────────────┘
                                       │
                                       ▼
                         answer built only from the dataset
```

- **Claude never writes a phone number or a portal.** It only picks a city id and a problem id from fixed lists. Every number in a reply comes from `data/`, with its `verified` / `needs_verification` status shown to the user.
- **Details the user typed** (place, how long) go into the complaint draft. A guard removes any number or web address that wasn't in the user's own message.
- **Emergencies first.** If someone is in danger, the first reply is "call 112 now", before anything else.
- **No storage.** Conversation state lives in memory, keyed by a salted hash of the sender, and is forgotten after 30 minutes. Message text is never logged. Messages do pass through Meta (WhatsApp) and, if a key is set, Anthropic (Claude) to be understood.
- **Works without Claude.** With no `ANTHROPIC_API_KEY`, or if a Claude call fails, a keyword understander takes over.

## Try it in your terminal (2 minutes)

```bash
pip install -r bot/requirements.txt
python3 -m bot.cli
```

Set `ANTHROPIC_API_KEY` first to use Claude. Without it, offline keyword mode runs.

## Eval: how often does it understand people correctly?

`eval/questions.jsonl` has 50 realistic messages: Hindi, Hinglish, English, typos, missing city, emergencies, and deliberately hard ones ("sadak par saand", "light nahi hai").

```bash
python3 eval/run_eval.py --show-misses           # offline keywords
python3 eval/run_eval.py --claude --show-misses  # Claude
```

| Understander | City + problem both right | Emergencies caught |
|---|---|---|
| Offline keywords | 40/50 (80%) | 2/3 |
| Claude (`claude-haiku-5-5`) | run with your key and fill this in | |

The questions were written by the maintainers, so treat the numbers as a regression check, not a benchmark. The best next step is adding real messages from NGO pilots (with permission, personal details removed).

## Put it on WhatsApp

You need a Meta developer account, a server, and about an hour.

1. **Create the Meta app.** Go to developers.facebook.com → My Apps → Create App → type *Business* → add the *WhatsApp* product. Meta gives you a free **test phone number**.
2. **Collect four values:**
   - *Phone number ID*: WhatsApp → API Setup
   - *Access token*: the temporary one on API Setup works for 24 hours. For a lasting one, go to Business Settings → System Users → add a user → generate a token with `whatsapp_business_messaging` permission.
   - *App secret*: App Settings → Basic
   - *Verify token*: any random string you choose
3. **Deploy the server.** On render.com: New → Blueprint → pick this repo (it reads `render.yaml`). Fill in the env vars:
   `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, `ANTHROPIC_API_KEY`.
   Any host that runs a Python web server works (Railway, Fly.io, a VPS). Avoid serverless hosts: the reply is sent after the webhook returns.
4. **Connect the webhook.** In the Meta app: WhatsApp → Configuration → Callback URL `https://<your-server>/webhook`, Verify token = your string → *Verify and save*. Then subscribe to the **messages** field.
5. **Test.** In test mode you can add up to 5 recipient numbers on the API Setup page. That's enough for an NGO pilot. To open it to everyone, add your own number and complete Meta business verification.

**Cost:** replies to messages that users send you are currently free on WhatsApp (check Meta's pricing page, it changes). Claude Haiku costs very little per message; see the Anthropic pricing page.

## Files

| File | What it does |
|---|---|
| `data.py` | Loads `data/`, routes (same logic as the web app), writes the answer and complaint draft |
| `understand.py` | Claude understander + offline keyword understander |
| `engine.py` | Conversation: follow-up questions, menu, language, emergency, privacy |
| `whatsapp.py` | WhatsApp Cloud API webhook (signature check, retries, sending) |
| `cli.py` | Terminal chat for testing |
| `test_bot.py` | Offline tests, including "no number in any reply that isn't in data/" |

## Known gaps (good first contributions)

- Voice notes: currently asks the person to type. Speech-to-text for Hindi would help many users.
- Roman-script Hinglish users get replies in Devanagari Hindi. Ask pilot users which they prefer.
- Unsupported cities get the city list. A better reply would give the state channel and national helplines.
- On a free host that sleeps, the first reply after idle can be slow. WhatsApp retries, and the bot answers each message once.
