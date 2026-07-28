# Calling Agent — Twilio + Gemini Live

Outbound voice agent that places a real phone call via **Twilio**, streams
the audio in real time to **Google Gemini 2.5 Flash Live** (unified
STT + LLM + TTS), and streams Gemini's spoken reply back to the call.

Runs on **native Windows**. No WSL2 required.

```
 You ──▶ twilio_caller.py ──▶ Twilio ──▶ Recipient's phone
                    ▲                        │
                    │                        ▼
                    └──── WebSocket ◀─── Twilio Media Streams (μ-law 8 kHz)
                    │
                    ▼
              Gemini Live  (PCM 16 kHz in, PCM 24 kHz out)
```

---

## Prerequisites

1. **Python 3.12** installed on Windows (3.13 not recommended — `audioop` was removed)
2. **Twilio account** with:
   - Account SID + Auth Token
   - A **voice-capable phone number** (buy one in the Twilio console → Phone Numbers → Buy a number → United States → tick "Voice")
   - On a **trial account**, the recipient's number must first be added under **Phone Numbers → Manage → Verified Caller IDs**
3. **Gemini API key** from https://aistudio.google.com/app/apikey
4. **ngrok account** (free) from https://dashboard.ngrok.com/signup — grab your authtoken

---

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

copy .env.example .env
notepad .env
```

Fill in the four required values in `.env`:

| Var                    | Where to get it                                       |
| ---------------------- | ----------------------------------------------------- |
| `GEMINI_API_KEY`       | https://aistudio.google.com/app/apikey                |
| `TWILIO_ACCOUNT_SID`   | Twilio Console → Account Dashboard                    |
| `TWILIO_AUTH_TOKEN`    | Twilio Console → Account Dashboard                    |
| `TWILIO_PHONE_NUMBER`  | Twilio Console → Phone Numbers → Active numbers       |
| `NGROK_AUTHTOKEN`      | https://dashboard.ngrok.com/get-started/your-authtoken|

---

## Run

```bash
.venv\Scripts\activate
python twilio_caller.py
```

Or simply:

```bash
run.bat
```

You'll be prompted for:
1. **Phone number to call** (E.164, e.g. `+919876543210`)
2. **Topic** — what the agent should discuss

The script will:
1. Start a local WebSocket server on port `5000`
2. Open an ngrok tunnel so Twilio can reach it
3. Open a Gemini Live session
4. POST to the Twilio REST API to place the call
5. When the recipient answers, Twilio connects to the WebSocket and audio flows both ways
6. `Ctrl-C` ends the call; a transcript is saved as `call_<timestamp>.json`

---

## Troubleshooting

| Symptom                                    | Likely cause                                                                          |
| ------------------------------------------ | ------------------------------------------------------------------------------------- |
| `Twilio 21608: phone number unverified`    | Trial account. Verify the recipient number in Twilio → Verified Caller IDs.           |
| `Twilio 21211: invalid To phone`           | Phone number not in E.164 format. Must be `+<country><number>`.                       |
| `Twilio 21219: From number not voice-enabled` | Buy a new number with Voice capability ticked.                                      |
| ngrok: `ERR_NGROK_4018` (authtoken required) | Set `NGROK_AUTHTOKEN` in `.env`.                                                     |
| Call connects but no audio                 | Check that port 5000 isn't firewalled locally. Try `WS_PORT=5050` in `.env`.          |
| `ModuleNotFoundError: audioop`             | You're on Python 3.13+. Install `pip install audioop-lts`, or downgrade to 3.12.      |
| `Recipient did not answer within 90 s`     | They didn't pick up. Try again or verify the number is correct.                       |

---

## Security

- `.env` is in `.gitignore` — real API keys stay out of version control
- `call_*.json` transcripts are also ignored (may contain personal data)
- **Rotate any key** that was ever committed or shared

