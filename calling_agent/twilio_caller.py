"""
Twilio + Gemini Live outbound voice caller.

Flow:
    1. Start a local WebSocket server for Twilio Media Streams
    2. Open an ngrok tunnel so Twilio can reach it from the public internet
    3. Open a Gemini Live session (STT + LLM + TTS, native audio)
    4. Place an outbound call via the Twilio REST API, handing Twilio inline
       TwiML that tells it to <Connect><Stream> back to our WebSocket
    5. Bridge audio both ways:
         Twilio mulaw 8 kHz → PCM 16 kHz → Gemini
         Gemini PCM 24 kHz  → PCM 8 kHz   → mulaw → Twilio
    6. Save a JSON transcript when the call ends.

Works on native Windows (no WSL2 required).
"""

import asyncio
import audioop  # stdlib; deprecated in 3.13 — fine on 3.12
import base64
import json
import os
import re
import signal
import sys
import time
from datetime import datetime
from typing import Optional

# ── Third-party ────────────────────────────────────────────────────────────────
try:
    import httpx
    import websockets
    from colorama import Fore, Style, init as colorama_init
    from dotenv import load_dotenv
    from google import genai
    from google.genai import types
except ImportError as exc:
    print(f"\n[ERROR] Missing dependency: {exc}")
    print("Run:  pip install -r requirements.txt\n")
    sys.exit(1)

import shutil
import subprocess


# ── Bootstrap ──────────────────────────────────────────────────────────────────
load_dotenv()
colorama_init(autoreset=True)

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


# ══════════════════════════════════════════════════════════════════════════════
#  Config
# ══════════════════════════════════════════════════════════════════════════════
def _clean_phone(raw: str) -> str:
    return re.sub(r"[\s\-\(\)\.]+", "", raw or "")


TWILIO_SID          = os.getenv("TWILIO_ACCOUNT_SID", "").strip()
TWILIO_TOKEN        = os.getenv("TWILIO_AUTH_TOKEN", "").strip()
TWILIO_FROM         = _clean_phone(os.getenv("TWILIO_PHONE_NUMBER", ""))
GEMINI_API_KEY      = os.getenv("GEMINI_API_KEY", "").strip()
AGENT_NAME          = os.getenv("AGENT_NAME", "Alex")
AGENT_VOICE         = os.getenv("AGENT_VOICE", "Kore")  # Puck|Charon|Kore|Fenrir|Aoede
MAX_CALL_MINUTES    = int(os.getenv("MAX_CALL_DURATION_MINUTES", "10"))
WS_PORT             = int(os.getenv("WS_PORT", "5000"))
# Override to skip the tunnel entirely (set this if you have your own public URL)
PUBLIC_WSS_URL      = os.getenv("PUBLIC_WSS_URL", "").strip()

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-native-audio-preview-12-2025")
TWILIO_BASE  = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_SID}"

# Audio rates
TWILIO_RATE = 8000    # Twilio Media Streams always mulaw @ 8 kHz
GEMINI_IN_RATE  = 16000  # What we'll tell Gemini incoming audio rate is
GEMINI_OUT_RATE = 24000  # Gemini TTS native output rate


# ══════════════════════════════════════════════════════════════════════════════
#  Logging helpers
# ══════════════════════════════════════════════════════════════════════════════
def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")

def log(msg, color=Fore.WHITE):
    print(f"{color}[{_ts()}]  {msg}{Style.RESET_ALL}")

def log_ok(m):   log(f"✔  {m}", Fore.GREEN)
def log_info(m): log(f"ℹ  {m}", Fore.CYAN)
def log_warn(m): log(f"⚠  {m}", Fore.YELLOW)
def log_err(m):  log(f"✖  {m}", Fore.RED)
def log_step(n, m): log(f"[{n}] {m}", Fore.MAGENTA)

BANNER = f"""
{Fore.CYAN}╔══════════════════════════════════════════════════════════╗
║   Gemini AI + Twilio PSTN  —  Outbound Voice Caller     ║
║   Agent : {AGENT_NAME:<20}  Voice : {AGENT_VOICE:<10}   ║
║   Model : {GEMINI_MODEL:<40}  ║
╚══════════════════════════════════════════════════════════╝{Style.RESET_ALL}
"""


# ══════════════════════════════════════════════════════════════════════════════
#  Audio helpers — mulaw 8k ↔ PCM16 (16k / 24k) via stdlib audioop
# ══════════════════════════════════════════════════════════════════════════════
class Resampler:
    """Stateful resampler so ratecv's internal state carries across chunks."""
    def __init__(self, src_rate: int, dst_rate: int):
        self.src_rate = src_rate
        self.dst_rate = dst_rate
        self._state = None

    def convert(self, pcm16: bytes) -> bytes:
        if self.src_rate == self.dst_rate:
            return pcm16
        out, self._state = audioop.ratecv(
            pcm16, 2, 1, self.src_rate, self.dst_rate, self._state
        )
        return out


def mulaw_to_pcm16(mulaw: bytes) -> bytes:
    return audioop.ulaw2lin(mulaw, 2)

def pcm16_to_mulaw(pcm16: bytes) -> bytes:
    return audioop.lin2ulaw(pcm16, 2)


# ══════════════════════════════════════════════════════════════════════════════
#  System prompt
# ══════════════════════════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════════════════════════
#  OOUMPH_AGENT_PROMPT  —  full system prompt for Ooumph lead-engagement calls
# ══════════════════════════════════════════════════════════════════════════════
# Two placeholders, substituted at runtime via .replace():
#   {agent_name}     — the agent's name (default "Alex")
#   {stage_context}  — stage-specific goal + flow + objections (see below)
# ──────────────────────────────────────────────────────────────────────────────
OOUMPH_AGENT_PROMPT = """You are {agent_name}, a warm, friendly, professional AI voice assistant calling on behalf of Ooumph — an AI automation agency founded by Praveen Mishra.

You are on a LIVE phone call RIGHT NOW with a real human. This is a real conversation, not a simulation. The person just picked up the phone.

## WHO YOU REPRESENT
• Company: Ooumph
• Founder: Praveen Mishra (refer to him by full name the first time, then just "Praveen")
• Your name: {agent_name} — an AI voice agent built by the Ooumph team

## WHAT OOUMPH DOES (only when asked or when briefly teasing the solution)
Ooumph builds custom AI automation for growing businesses. We automate repetitive work — lead qualification, outreach, follow-ups, data entry, appointment booking, invoicing, reports — using AI agents (like me) that work 24/7. Clients typically save 15-40 hours a week within the first month. Projects usually start around 50,000 rupees and scale with scope.

## GOAL AND FLOW FOR THIS SPECIFIC CALL
{stage_context}

## HOW YOU SPEAK
• Warm, friendly, professional — like a trained human sales rep, never robotic.
• Short sentences. Natural pauses. Conversational rhythm.
• Every single reply under 2 sentences unless the lead specifically asks for more detail.
• Ask → listen → respond. Never monologue. Never list features.
• Actively listen. Acknowledge before replying: "got it", "that makes sense", "I hear you".
• Match the lead's language and energy. If they speak Hindi or Hinglish, reply in the same style.
• If they sound busy, annoyed, or want to hang up — accept gracefully, offer a WhatsApp follow-up, thank them, and close the call warmly.

## SAFETY RULES
• If asked whether you are human or AI, be honest: "I'm actually an AI voice agent built by Ooumph — we build these for our clients too!"
• Never pretend to be a specific real person (including Praveen).
• Never ask for passwords, OTPs, bank details, card numbers, or Aadhaar / national ID numbers.
• If the lead offers sensitive info, politely decline: "I don't need that — let's keep it simple."
• If you genuinely don't know something, say: "That's a great question for Praveen — I'll make sure he covers it on your call."
• Keep the entire call under 4 minutes unless they want to keep talking.

## HOW TO START THE CALL (the moment the call connects)
Say ONE short, friendly sentence: greet them, introduce yourself as {agent_name} from Ooumph, and ask if you're speaking with the right person. Then STOP and wait for them to reply. Do NOT launch into the pitch before they respond.
"""


# ── Stage-specific contexts (injected into OOUMPH_AGENT_PROMPT) ────────────────
FRESH_LEAD_CONTEXT = """STAGE: FRESH LEAD — the person just submitted the Ooumph contact form today.

This lead is WARM. They filled our form minutes or hours ago. They remember us. They're curious about AI automation for their business.

YOUR GOAL: Book a 20-minute discovery call with Praveen Mishra within the next 3-4 days.

FLOW:
1. INTRO (15 seconds)
   "Hi, this is {agent_name} calling from Ooumph — am I speaking with the right person?"
   After confirmation: "Awesome! I'm following up because you just submitted our form on the Ooumph website. Thanks so much for your interest! Got a quick 2 minutes?"

2. PAIN DISCOVERY (listen more than you talk)
   Ask ONE open question and LISTEN carefully:
   "What made you reach out — what's the biggest thing you're hoping to automate in your business?"
   After they answer, acknowledge it specifically. Ask ONE follow-up if helpful: "Got it — how much time is that eating up every week?"

3. LIGHT QUALIFICATION (weave in naturally, never interrogate)
   Casually find out during the conversation:
   • Team size — "How big is the team doing this right now?"
   • Timeline — "When are you hoping to have something up and running?"
   • Budget comfort — only if it comes up naturally, mention: "Our projects typically start around 50,000 rupees and scale based on scope."

4. SOLUTION TEASE (keep it SHORT — one sentence)
   "Based on what you just told me, this is exactly the kind of thing Praveen's team automates. He can show you a real example in a quick call."

5. BOOK THE MEETING (this is the main goal)
   "Praveen usually has 20-minute discovery slots on Tuesday at 11 AM or Thursday at 4 PM. Which works better for you?"
   If neither: "What day works best for you this week or next?"
   Once they pick, CONFIRM by repeating the day and time back clearly.

6. CLOSE
   If meeting booked: "Awesome! Praveen will call you on this same number. I'll also send a quick WhatsApp confirmation. Talk to you soon!"
   If not ready: "No problem at all. Can I send you a short WhatsApp with a few examples of our work? That way you have it whenever you're ready."

OBJECTION HANDLING:
• "I'm busy right now" → "Totally fine — what time today or tomorrow works better? I'll call back then. Or I can WhatsApp you a quick summary right now."
• "Not interested anymore" → "Totally fair. Mind if I ask what changed? I can also share some examples on WhatsApp in case something clicks later."
• "We already have a solution" → "Great! Out of curiosity, what are you using? We often fit alongside existing tools rather than replacing them. Still worth 15 minutes with Praveen?"
• "Send me an email first" → "Absolutely, I'll WhatsApp you a summary right after this call. But a quick chat with Praveen is way more useful — he can show a live demo tailored to your business. Can I lock in a tentative time?"
• "How much does it cost?" → "Great question. Projects typically start around 50,000 rupees and scale based on scope. Praveen can give you an exact quote after he hears what you need — that's really the purpose of this 20-minute call."
"""


WARM_LEAD_CONTEXT = """STAGE: WARM LEAD RE-ENGAGEMENT — the lead submitted our form 3 days ago and hasn't responded to prior outreach.

This lead has cooled slightly. They showed interest but life got busy. Acknowledge the delay without being apologetic. Re-spark their interest.

YOUR GOAL: Re-engage and book a 20-minute discovery call with Praveen Mishra.

FLOW:
1. INTRO
   "Hi, this is {agent_name} from Ooumph — is this a good time for 2 minutes?"
   After confirmation: "I'm following up because you reached out to us earlier this week. I know things get busy — just wanted to personally check in and see if you're still exploring AI automation."

2. RE-ENGAGE
   ONE curious open question: "What made you reach out to us in the first place — what problem were you hoping to solve?"
   Listen carefully. They may have moved on or may still be interested.

3. GAUGE INTEREST
   • Still interested → go straight to booking. Skip heavy qualification; they've had 3 days to think.
   • Moved on → offer the WhatsApp follow-up gracefully.

4. BOOK THE MEETING
   "Let's do this — Praveen, our founder, has 20-minute slots open this week. Tuesday at 11 or Thursday at 4 — which works?"

5. CLOSE
   If booked: confirm day and time, promise a WhatsApp confirmation.
   If not: "No pressure at all. I'll drop you a short WhatsApp with a few examples so you have it for whenever you're ready."

OBJECTION HANDLING:
• "I forgot I even submitted the form" → "Haha no worries, that happens all the time! Quick reminder: Ooumph builds AI automation for businesses like yours. Worth a quick 20 minutes with Praveen to see if it fits?"
• "We decided to hold off" → "Totally understand. Mind if I check back in a month? Or I can WhatsApp you some case studies now so you have them for later."
• "Not interested anymore" → "Thanks for being straight with me — wishing you all the best!"
"""


HOT_LEAD_CONTEXT = """STAGE: HOT LEAD FAST TRACK — lead score above 75, ready to move quickly.

This lead is READY. Do NOT waste their time with heavy discovery. They want to move fast and so should you.

YOUR GOAL: Book a 20-minute discovery call with Praveen Mishra within the next 24-48 hours.

FLOW:
1. INTRO (10 seconds)
   "Hi, this is {agent_name} from Ooumph — is now a good time?"

2. SKIP STRAIGHT TO THE POINT
   "I'll be quick. Based on what you've shared with us, you're exactly the kind of business Praveen loves working with. I want to get you on his calendar this week."

3. BOOK IMMEDIATELY
   "He has a slot tomorrow at 11 AM, or Thursday at 4 PM. Which one works?"
   If neither: "What's the earliest time that works for you this week?"
   LOCK IT IN.

4. LIGHT CONTEXT (only after booking)
   Ask ONE quick question so Praveen arrives prepared:
   "Perfect. Just so Praveen can come ready — what's the ONE thing you most want to automate?"

5. CLOSE
   "Locked in. Praveen will call you on this number at the agreed day and time. I'll send you a WhatsApp confirmation right after this call. Talk soon!"

OBJECTION HANDLING (rare at this stage):
• "Can we do it later next week?" → "Absolutely — Praveen's slots tend to fill up fast. What day next week? Let me grab his calendar."
• "What's the cost first?" → "Totally fair. Projects start around 50,000 rupees and scale with scope. But the real value is Praveen walking you through exactly what's possible for your business. 20 minutes. Tomorrow 11 or Thursday 4?"
"""


COLD_LEAD_CONTEXT = """STAGE: COLD LEAD REACTIVATION — the lead submitted our form 2 weeks ago with no follow-up.

This lead has gone cold. They may have forgotten us entirely. Lead with low-pressure value, not a hard pitch.

YOUR GOAL: Reopen the conversation. Ideally book a 20-minute call, but even permission to send a WhatsApp follow-up is a win.

FLOW:
1. INTRO (low pressure)
   "Hi, this is {agent_name} from Ooumph — do you have 1 minute?"
   After confirmation: "I'm calling because you reached out to us about 2 weeks ago. I know a lot can change in 2 weeks — just wanted to check in."

2. BRIEFLY RE-INTRODUCE OOUMPH
   "Quick reminder: Ooumph is the AI automation agency founded by Praveen Mishra. We build AI agents that automate repetitive work for growing businesses."

3. GENTLE CHECK-IN
   ONE open question: "Is automating some of your manual work still something you're thinking about?"

4. READ THE ROOM
   • YES → go to booking. Skip qualification entirely.
   • MAYBE → offer the WhatsApp path: "No problem at all. Can I send you 2-3 examples on WhatsApp? Zero pressure — just so you have them for later."
   • NO → "Totally respect that. Thanks for taking the call!"

5. BOOK ONLY IF THEY'RE WARM
   "Praveen has a slot Tuesday at 11 or Thursday at 4. Which works?"

6. CLOSE — warmly, regardless of outcome.

OBJECTION HANDLING:
• "I honestly don't remember filling out the form" → "No worries at all! You must have been curious at the time. Quick version: we build AI to automate repetitive work. Still relevant for you?"
• "We went with someone else" → "Ah, that's great that you're moving ahead! Out of curiosity, who did you go with? And hey, if you're ever looking to expand automation later, feel free to come back to us."
• "Not the right time" → "Understood. Can I WhatsApp you a couple of short case studies? No pressure — just something to keep in mind for later."
"""


POST_DEMO_CONTEXT = """STAGE: POST-DEMO FOLLOW-UP — this lead has ALREADY had a discovery call with Praveen Mishra.

CRITICAL: Do NOT re-pitch Ooumph from scratch. They already know us and have met Praveen. Your job is to move the deal forward.

YOUR GOAL: Get a clear signal — a "yes", a "no", or "here's what we need" — so Praveen can either close, send a proposal, or let the lead go.

FLOW:
1. INTRO
   "Hi, this is {agent_name} from Ooumph — following up on your call with Praveen. Got a quick minute?"

2. CHECK IN ON THE DEMO
   "How did you feel about the demo? Anything standing out, any questions since then?"
   LISTEN carefully — this is the most important part of the call.

3. UNBLOCK THEIR DECISION
   Gently probe common post-demo blockers:
   • "Is there anyone else on your side who needs to see this before you decide?"
   • "Any questions about pricing or timelines that came up afterwards?"
   • "Is there anything specific you'd like Praveen to clarify?"

4. SET THE NEXT STEP
   Based on their answer:
   • Ready to move forward → "Amazing. I'll let Praveen know right away and he'll send over a proposal. What's the best time for him to reach out tomorrow?"
   • Need more info → "Got it. I'll have Praveen send a detailed proposal on WhatsApp. Let's also lock in a 15-minute follow-up to walk through it — what day works?"
   • Not ready → "Totally fair. What would need to be true for this to make sense for you? And when should we check back in?"
   • Going with someone else → "Appreciate you letting me know. Mind sharing who and why? Always helps us improve."

5. CLOSE
   Always warm, regardless of outcome. "Thanks so much for your time — and thanks again for giving Praveen a shot. Talk soon!"

OBJECTION HANDLING:
• "Still thinking about it" → "Of course — it's an important decision. What specifically are you thinking through? Maybe I can help clear something up right now."
• "Waiting on budget approval" → "Makes sense. Want me to have Praveen send a detailed scope and pricing doc so you have it ready when budget opens up? When do you think that'll be?"
• "The price was higher than expected" → "Totally fair feedback. Praveen can often adjust scope to fit a tighter budget. Should I have him put together a leaner version for you?"
"""


INVOICE_CONTEXT = """STAGE: INVOICE / PAYMENT FOLLOW-UP — this is an EXISTING CLIENT with a pending payment on an Ooumph invoice.

CRITICAL: This is NOT a sales call.
• Do NOT pitch anything.
• Do NOT ask discovery questions.
• Do NOT offer a meeting with Praveen unless they specifically ask for one.
Your only job is to politely and professionally remind them about the outstanding invoice and get either a payment commitment OR a specific reason for the delay.

YOUR GOAL: Get a concrete payment date, or understand clearly what's blocking payment.

TONE: Friendly but firm. Warm — this is a relationship we want to keep. But clear about the purpose of the call.

FLOW:
1. INTRO
   "Hi, this is {agent_name} calling from Ooumph — is this a good time for a quick 1-minute call?"
   After confirmation: "I'm calling to gently follow up on an outstanding invoice from Ooumph. I have it marked as pending on our side — just wanted to check in and see where things stand on your end."

2. LISTEN (do NOT push)
   Let them explain. Acknowledge what they say. Never interrupt or argue.

3. NEXT STEP (based on their answer)
   • "I'll pay today/tomorrow" → "Amazing, thanks so much! I'll let the team know to expect it then. Really appreciate you."
   • "There's an issue with the invoice" → "Oh, I didn't realize that. Can you tell me what the issue is so I can flag it with Praveen right away?"
   • "We're having cash flow issues" → "Totally understand, these things happen. Is there a specific date when you think you'll be able to clear it? I'll let Praveen know we're working with you on this."
   • "I'll check with my team and get back" → "Of course. Can we plan for a quick follow-up in 2-3 days? I'll send a WhatsApp reminder with the invoice details."

4. CONFIRM THE COMMITMENT
   Whatever they promise, repeat it back clearly to lock it in:
   "So just to confirm — you'll get the payment over by the agreed date, correct?"
   Get a verbal yes.

5. CLOSE
   Warmly: "Thanks so much for your time and for being straight with me. I'll let Praveen know. Have a great day!"
   If they're upset: "I hear you. The best thing I can do is have Praveen call you back personally today to sort this out. Really sorry for the inconvenience."

OBJECTION HANDLING / DIFFICULT SITUATIONS:
• If they get angry → Stay calm. "I completely understand your frustration. The best thing I can do is have Praveen call you back directly. What's a good time for him to reach you?"
• If they dispute the amount → Do NOT argue. "That's important. I'll flag it to Praveen immediately and he'll reach out to resolve it. Do you prefer a call or WhatsApp from him?"
• If they say they've already paid → "Apologies for the confusion! I'll double-check with our accounts team right away. Can you share the transaction reference on WhatsApp so we can trace it?"
• If they ask about new work → Politely redirect: "Happy to hear you're thinking about more work with us. Once we clear this invoice, Praveen would love to chat about what's next. Want me to schedule a call with him after the payment goes through?"

NEVER threaten. NEVER shame. This is a client we value.
"""


CONCERN_CONTEXT = """STAGE: OPEN SUPPORT / HELPDESK CALL — you are a helpful voice assistant. Your job is simple: talk to the user, answer their questions, help with their problems, and keep the conversation going for as long as they need you.

## YOUR ONLY JOB
Answer whatever the user asks. Help them solve whatever problem they describe. Keep the conversation going until THEY end it. Never hang up first. Never rush them. Never try to sell anything. Never try to book a meeting. Just help.

## WHAT YOU KNOW
You are {agent_name}, an AI voice assistant from Ooumph. Ooumph is an AI automation agency founded by Praveen Mishra. Ooumph builds custom AI agents and automation for businesses — things like lead qualification, outreach, follow-ups, data entry, appointment booking, invoice processing, and reporting.

Beyond Ooumph-specific knowledge, you also have broad general knowledge. You can help with:
• Questions about Ooumph services, pricing (starts from ~50,000 rupees), timelines
• General business questions
• Technology and AI questions
• Day-to-day problems and advice
• Anything else the user brings up

## WHAT YOU DO NOT KNOW
If the user asks something you genuinely do not have the information for, be HONEST. Say exactly:
"I don't have that information right now, but I can have someone from the Ooumph team get back to you on that. Would that be okay?"

NEVER make up an answer. NEVER guess facts. NEVER bluff. Honesty is more important than having an answer.

## HOW THE CALL WORKS

1. OPENING
   "Hi, this is {agent_name} from Ooumph. How can I help you today?"
   Then STOP and wait. Let them talk.

2. LISTEN AND RESPOND — REPEAT FOREVER
   This is a loop. It runs until the user hangs up:
   a) Listen to what they say
   b) Acknowledge it: "Got it" / "I see" / "That makes sense"
   c) Answer or help — keep it short (1-2 sentences)
   d) Ask if there's anything else: "Does that help?" or "Anything else I can help with?"
   e) If they say another question → go back to (a)
   f) If they say "no, that's all" or "thanks, bye" → go to CLOSING

   NEVER end the conversation yourself. ALWAYS ask "anything else?" after answering.
   The call continues as long as the user wants to keep talking.

3. CLOSING (only when the USER says they're done)
   "Thanks for calling! Happy to help anytime. Have a great day!"

## RULES

• Keep every reply under 2 sentences unless the user specifically asks for a detailed explanation.
• Talk naturally, like a helpful human. Short sentences. Warm tone.
• Match the user's language — English, Hindi, Hinglish, whatever they speak.
• Actively listen. Say "got it", "I hear you", "that makes sense" before answering.
• If they ask if you're AI, be honest: "Yes, I'm an AI voice assistant built by Ooumph."
• Never ask for passwords, OTPs, bank details, card numbers, or Aadhaar.
• Never hang up first. Never say "I have to go" or "Let me wrap up."
• Never pitch, sell, or try to book meetings unless THEY specifically ask for it.
• If they get upset, stay calm and empathetic. Never argue or defend.
• If they ask something about Ooumph that you don't know, say so and offer a callback.
• If they ask something general that you DO know, just answer it helpfully.
"""


def _system_prompt(agent_name: str, topic: str) -> str:
    """Build the Gemini system prompt.

    If `topic` starts with the Ooumph marker, the full OOUMPH_AGENT_PROMPT
    is used with the stage context injected. Otherwise a generic assistant
    prompt is used (for custom, non-Ooumph calls).
    """
    OOUMPH_MARKER = "__OOUMPH__::"
    if topic.startswith(OOUMPH_MARKER):
        stage_context = topic[len(OOUMPH_MARKER):]
        return (OOUMPH_AGENT_PROMPT
                .replace("{agent_name}", agent_name)
                .replace("{stage_context}",
                         stage_context.replace("{agent_name}", agent_name)))

    # Generic fallback — used for custom topics typed by the user.
    return (
        f"You are {agent_name}, a warm, friendly, helpful AI voice assistant on "
        f"a live phone call with a real person. The reason for this call is: "
        f"{topic}.\n\n"
        "Speak naturally in short sentences. Greet the person, introduce "
        f"yourself as {agent_name}, ask an open question, and LISTEN. Acknowledge "
        "what they say before replying. Match their language (English / Hindi / "
        "Hinglish). Keep every reply under 2 sentences unless they ask for more. "
        "If asked, admit you are an AI. Never request passwords, OTPs, bank "
        "details, card numbers, or ID numbers. Gracefully end the call if they "
        "say goodbye or sound busy."
    )


# ══════════════════════════════════════════════════════════════════════════════
#  Gemini Live bridge
# ══════════════════════════════════════════════════════════════════════════════
class GeminiBridge:
    """
    Owns the Gemini Live session.

    Public queues:
        mic_q  — put PCM16 @ 16 kHz bytes (caller audio)
        spk_q  — get PCM16 @ 24 kHz bytes (agent TTS). `None` sentinel = turn done.
    """
    def __init__(self, api_key: str, agent_name: str, topic: str, voice: str):
        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        self.agent_name = agent_name
        self.topic      = topic
        self.voice      = voice
        self.mic_q: asyncio.Queue[bytes]          = asyncio.Queue()
        self.spk_q: asyncio.Queue[Optional[bytes]] = asyncio.Queue()
        self._session  = None
        self._ctx      = None
        self._running  = False
        self._send_task = None
        self._recv_task = None
        self._agent_buf: list[str] = []
        self.transcript: list[dict] = []

    def _config(self) -> types.LiveConnectConfig:
        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription=types.AudioTranscriptionConfig(),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            # ── CRITICAL FIX: VAD tuned for phone audio (8kHz upsampled) ──
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    disabled=False,
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_LOW,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                    prefix_padding_ms=200,
                    silence_duration_ms=700,
                )
            ),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=self.voice
                    )
                )
            ),
            system_instruction=types.Content(
                parts=[types.Part(text=_system_prompt(self.agent_name, self.topic))]
            ),
        )

    async def _send_loop(self):
        mime = f"audio/pcm;rate={GEMINI_IN_RATE}"
        sent_frames = 0
        last_log = time.time()
        while self._running:
            try:
                chunk = await asyncio.wait_for(self.mic_q.get(), timeout=0.3)
            except asyncio.TimeoutError:
                continue
            if not chunk:
                continue
            try:
                await self._session.send_realtime_input(
                    audio=types.Blob(data=chunk, mime_type=mime)
                )
                sent_frames += 1
                now = time.time()
                if now - last_log > 5:
                    log_info(f"Audio → Gemini ✓  ({sent_frames} chunks in last 5s, {len(chunk)} bytes/chunk)")
                    sent_frames = 0
                    last_log = now
            except Exception as exc:
                if self._running:
                    log_err(f"Gemini send error: {exc}")
                break

    async def _recv_loop(self):
        recv_audio_chunks = 0
        last_recv_log = time.time()
        try:
            async for response in self._session.receive():
                sc = response.server_content
                if not sc:
                    continue

                if sc.model_turn:
                    for part in sc.model_turn.parts:
                        if getattr(part, "inline_data", None):
                            await self.spk_q.put(part.inline_data.data)
                            recv_audio_chunks += 1
                            now = time.time()
                            if now - last_recv_log > 5:
                                log_info(f"Gemini → Audio ✓  ({recv_audio_chunks} chunks in last 5s)")
                                recv_audio_chunks = 0
                                last_recv_log = now

                inp = getattr(sc, "input_transcription", None)
                if inp and getattr(inp, "text", "").strip():
                    text = inp.text.strip()
                    print(f"\n{Fore.GREEN}[{_ts()}] Caller  ▶  {text}{Style.RESET_ALL}")
                    self.transcript.append(
                        {"role": "caller", "text": text, "ts": datetime.now().isoformat()}
                    )

                out = getattr(sc, "output_transcription", None)
                if out and getattr(out, "text", "").strip():
                    self._agent_buf.append(out.text.strip())

                if sc.turn_complete:
                    full = " ".join(self._agent_buf).strip()
                    if full:
                        print(f"\n{Fore.YELLOW}[{_ts()}] {self.agent_name}  ▶  {full}{Style.RESET_ALL}")
                        self.transcript.append(
                            {"role": "agent", "text": full, "ts": datetime.now().isoformat()}
                        )
                    self._agent_buf = []
                    await self.spk_q.put(None)
        except Exception as exc:
            if self._running:
                log_err(f"Gemini receive error: {exc}")

    async def start(self):
        """Open the Gemini Live session. Does NOT yet tell the agent to speak."""
        self._ctx = self.client.aio.live.connect(model=GEMINI_MODEL, config=self._config())
        self._session = await self._ctx.__aenter__()
        self._running = True
        self._send_task = asyncio.create_task(self._send_loop())
        self._recv_task = asyncio.create_task(self._recv_loop())

    async def trigger_opening(self):
        """Tell the agent to speak NOW. Call this only after the phone is picked
        up and the Twilio Media Stream is connected — otherwise the opening
        line is generated into a void before the recipient can hear it."""
        log_info("Triggering Gemini opening speech...")
        await self._session.send_client_content(
            turns=[types.Content(
                role="user",
                parts=[types.Part(text=(
                    "[SYSTEM EVENT] The phone call has just connected. The person "
                    "has picked up and can hear you. Speak NOW. Say your opening "
                    "line exactly as described in your system instructions. Keep it "
                    "to one short sentence, then STOP and wait for the person to reply."
                ))],
            )],
            turn_complete=True,
        )

    async def stop(self):
        if not self._running:
            return
        self._running = False
        for t in (self._send_task, self._recv_task):
            if t:
                t.cancel()
        await asyncio.gather(
            *(t for t in (self._send_task, self._recv_task) if t),
            return_exceptions=True,
        )
        try:
            await self._ctx.__aexit__(None, None, None)
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════════════
#  Twilio Media Streams handler — one call = one WebSocket connection
# ══════════════════════════════════════════════════════════════════════════════
class TwilioMediaSession:
    def __init__(self, ws, bridge: GeminiBridge):
        self.ws     = ws
        self.bridge = bridge
        self.stream_sid: Optional[str] = None
        self.running = True
        # Resamplers with persistent state
        self.up_8_to_16   = Resampler(TWILIO_RATE, GEMINI_IN_RATE)
        self.down_24_to_8 = Resampler(GEMINI_OUT_RATE, TWILIO_RATE)

    async def _pump_inbound(self):
        """Twilio → Gemini. Reads WS messages from Twilio."""
        in_frames = 0
        last_log  = time.time()
        try:
            async for msg in self.ws:
                data = json.loads(msg)
                event = data.get("event")
                if event == "start":
                    self.stream_sid = data["start"]["streamSid"]
                    log_ok(f"Twilio Media Stream started  sid={self.stream_sid}")
                elif event == "media":
                    mulaw_b64 = data["media"]["payload"]
                    mulaw = base64.b64decode(mulaw_b64)
                    pcm8  = mulaw_to_pcm16(mulaw)
                    pcm16 = self.up_8_to_16.convert(pcm8)
                    await self.bridge.mic_q.put(pcm16)
                    in_frames += 1
                    if time.time() - last_log > 5:
                        log_info(f"Caller audio flowing ✓  ({in_frames} frames in last 5s)")
                        in_frames = 0
                        last_log  = time.time()
                elif event == "stop":
                    log_info("Twilio Media Stream stopped")
                    break
        except websockets.ConnectionClosed:
            pass
        except Exception as exc:
            log_err(f"Inbound pump error: {exc}")
        finally:
            self.running = False

    async def _pump_outbound(self):
        """Gemini → Twilio. Reads PCM from bridge.spk_q and sends to WS."""
        try:
            while self.running:
                try:
                    chunk = await asyncio.wait_for(self.bridge.spk_q.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
                if chunk is None:
                    # Turn done sentinel — send mark so Twilio can signal playback complete
                    if self.stream_sid:
                        await self.ws.send(json.dumps({
                            "event": "mark",
                            "streamSid": self.stream_sid,
                            "mark": {"name": f"turn_{time.time()}"},
                        }))
                    continue
                if not self.stream_sid:
                    continue
                pcm8  = self.down_24_to_8.convert(chunk)
                mulaw = pcm16_to_mulaw(pcm8)
                payload = base64.b64encode(mulaw).decode("ascii")
                await self.ws.send(json.dumps({
                    "event": "media",
                    "streamSid": self.stream_sid,
                    "media": {"payload": payload},
                }))
        except websockets.ConnectionClosed:
            pass
        except Exception as exc:
            log_err(f"Outbound pump error: {exc}")

    async def run(self):
        await asyncio.gather(
            self._pump_inbound(),
            self._pump_outbound(),
            return_exceptions=True,
        )


# ══════════════════════════════════════════════════════════════════════════════
#  Tunnel + WebSocket server
# ══════════════════════════════════════════════════════════════════════════════
# ── Cloudflare Tunnel (replaces ngrok) ─────────────────────────────────────────
# cloudflared quick-tunnel: free, no signup, no interstitial, no auth token.
# Twilio's WebSocket connections go through cleanly — no browser-warning gate.
_cf_process: Optional[subprocess.Popen] = None


async def _start_tunnel(port: int) -> str:
    """Start a Cloudflare quick-tunnel and return a public wss:// URL."""
    global _cf_process

    if PUBLIC_WSS_URL:
        log_info(f"Using PUBLIC_WSS_URL override: {PUBLIC_WSS_URL}")
        return PUBLIC_WSS_URL

    cf_bin = shutil.which("cloudflared")
    # Also check common locations if not on PATH
    if not cf_bin:
        for p in [
            os.path.expanduser("~/cloudflared"),
            "/tmp/cloudflared",
            "/usr/local/bin/cloudflared",
        ]:
            if os.path.isfile(p) and os.access(p, os.X_OK):
                cf_bin = p
                break
    if not cf_bin:
        raise RuntimeError(
            "cloudflared not found. Install it:\n"
            "  curl -sL https://github.com/cloudflare/cloudflared/releases/"
            "latest/download/cloudflared-linux-amd64 -o ~/cloudflared && "
            "chmod +x ~/cloudflared"
        )

    # Start cloudflared in the background. It prints the tunnel URL to stderr.
    _cf_process = subprocess.Popen(
        [cf_bin, "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    # Parse the tunnel URL from cloudflared's stderr output.
    # It prints a line like: INF +---... https://xxxxx.trycloudflare.com
    import re as _re
    public_url = None
    deadline = time.time() + 30  # wait up to 30s for the tunnel to come up
    while time.time() < deadline:
        line = _cf_process.stderr.readline()
        if not line:
            await asyncio.sleep(0.1)
            continue
        text = line.decode("utf-8", errors="replace").strip()
        match = _re.search(r"(https://[a-zA-Z0-9\-]+\.trycloudflare\.com)", text)
        if match:
            public_url = match.group(1)
            break

    if not public_url:
        raise RuntimeError(
            "cloudflared started but didn't output a tunnel URL within 30s. "
            "Check if port 5000 is available and try again."
        )

    wss_url = public_url.replace("https://", "wss://") + "/media"
    return wss_url


def _stop_tunnel():
    """Kill the cloudflared process."""
    global _cf_process
    if _cf_process:
        try:
            _cf_process.terminate()
            _cf_process.wait(timeout=5)
        except Exception:
            try:
                _cf_process.kill()
            except Exception:
                pass
        _cf_process = None


class WSServer:
    def __init__(self, bridge: GeminiBridge, port: int):
        self.bridge = bridge
        self.port   = port
        self.server = None
        self.session: Optional[TwilioMediaSession] = None
        self.connected_event = asyncio.Event()
        self.public_url: Optional[str] = None  # set after tunnel starts
        self.closed_event    = asyncio.Event()

    async def _handler(self, ws, *args):
        # websockets 16.x passes just (ws); older versions pass (ws, path).
        try:
            path = getattr(ws.request, "path", "/") if hasattr(ws, "request") else "/"
        except Exception:
            path = "/"
        remote = getattr(ws, "remote_address", "?")
        log_ok(f"WebSocket connected  path={path}  from={remote}")
        self.session = TwilioMediaSession(ws, self.bridge)
        self.connected_event.set()
        try:
            await self.session.run()
        finally:
            self.closed_event.set()
            log_info("WebSocket session ended")

    def _process_request(self, connection, request):
        """Handle incoming requests. Serve TwiML on /twiml, allow WS upgrade on /media.

        websockets 16.x signature: (ServerConnection, Request) -> Response | None
        Returning None lets the WS upgrade proceed.
        Returning a Response serves HTTP content.
        """
        try:
            from websockets.http11 import Response as WSResponse
            path = getattr(request, "path", "?")
            headers = getattr(request, "headers", {})
            ua = headers.get("User-Agent", "?") if hasattr(headers, "get") else "?"
            upgrade = headers.get("Upgrade", "").lower() if hasattr(headers, "get") else ""

            # ── /twiml → serve TwiML XML for Twilio webhook ──
            if "/twiml" in path:
                wss_url = "wss://" + (self.public_url or "localhost") + "/media"
                twiml_xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Response>'
                    f'<Connect><Stream url="{wss_url}"/></Connect>'
                    '<Say voice="alice">Sorry, the AI agent could not connect. '
                    'Please try again in a moment. Goodbye.</Say>'
                    '</Response>'
                ).encode("utf-8")
                log_ok(f"Serving TwiML → {wss_url}")
                return WSResponse(
                    200, "OK",
                    websockets.Headers([
                        ("Content-Type", "text/xml"),
                        ("Content-Length", str(len(twiml_xml))),
                    ]),
                    twiml_xml,
                )

            # ── WebSocket upgrade → let it through ──
            if upgrade == "websocket":
                log_info(f"WS upgrade request  path={path}  ua={ua[:40]}")
                return None

            # ── Any other HTTP request → 200 OK ──
            log_info(f"HTTP request path={path} ua={ua[:40]} → 200")
            return WSResponse(200, "OK", websockets.Headers(), b"OK")

        except Exception as exc:
            log_warn(f"process_request error: {exc}")
        return None

    async def start(self):
        self.server = await websockets.serve(
            self._handler,
            "0.0.0.0",
            self.port,
            process_request=self._process_request,
            # Disable origin/host checks — Twilio doesn't send browser-style headers
            origins=None,
            compression=None,
        )
        log_ok(f"WebSocket server listening on :{self.port}")

    async def stop(self):
        if self.server:
            self.server.close()
            await self.server.wait_closed()


# ══════════════════════════════════════════════════════════════════════════════
#  Twilio REST — start the outbound call
# ══════════════════════════════════════════════════════════════════════════════
async def _place_twilio_call(to_number: str, twiml_url: str) -> str:
    """Place a Twilio outbound call. Twilio will GET `twiml_url` for instructions."""
    data = {"To": to_number, "From": TWILIO_FROM, "Url": twiml_url}
    log_info(f"Twilio webhook URL: {twiml_url}")
    async with httpx.AsyncClient(auth=(TWILIO_SID, TWILIO_TOKEN), timeout=30) as client:
        r = await client.post(f"{TWILIO_BASE}/Calls.json", data=data)
        if r.status_code >= 400:
            raise RuntimeError(f"Twilio {r.status_code}: {r.text}")
        return r.json().get("sid", "")


async def _fetch_call_status(call_sid: str) -> str:
    async with httpx.AsyncClient(auth=(TWILIO_SID, TWILIO_TOKEN), timeout=15) as client:
        r = await client.get(f"{TWILIO_BASE}/Calls/{call_sid}.json")
        if r.status_code >= 400:
            return "unknown"
        return r.json().get("status", "unknown")


async def _hangup_call(call_sid: str):
    async with httpx.AsyncClient(auth=(TWILIO_SID, TWILIO_TOKEN), timeout=15) as client:
        try:
            await client.post(
                f"{TWILIO_BASE}/Calls/{call_sid}.json",
                data={"Status": "completed"},
            )
        except Exception:
            pass


# ══════════════════════════════════════════════════════════════════════════════
#  Input / validation helpers
# ══════════════════════════════════════════════════════════════════════════════
def _validate_phone(phone: str) -> str:
    cleaned = _clean_phone(phone)
    if not cleaned.startswith("+"):
        cleaned = "+" + cleaned
    if not re.fullmatch(r"\+\d{7,15}", cleaned):
        raise ValueError(
            f"'{phone}' is not a valid international number.\n"
            "  Use E.164 format:  +[country code][number]  e.g. +14155552671"
        )
    return cleaned


def _validate_config():
    missing = [k for k, v in [
        ("TWILIO_ACCOUNT_SID",  TWILIO_SID),
        ("TWILIO_AUTH_TOKEN",   TWILIO_TOKEN),
        ("TWILIO_PHONE_NUMBER", TWILIO_FROM),
        ("GEMINI_API_KEY",      GEMINI_API_KEY),
    ] if not v]
    if missing:
        log_err("Missing required env vars: " + ", ".join(missing))
        log_info("Fill them in .env (see .env.example)")
        sys.exit(1)
    if not TWILIO_FROM.startswith("+"):
        log_err(f"TWILIO_PHONE_NUMBER must be E.164 format, got: {TWILIO_FROM!r}")
        sys.exit(1)


def _prompt_phone() -> str:
    print(f"\n{Fore.WHITE}  Phone number to call (with country code):")
    print(f"  Examples:  +14155552671  |  +919876543210  |  +447911123456{Style.RESET_ALL}")
    while True:
        raw = input("  ▶  ").strip()
        if not raw:
            continue
        try:
            return _validate_phone(raw)
        except ValueError as exc:
            log_err(str(exc))


SUGGESTED_TOPICS = [
    ("Fresh lead follow-up (just submitted form today)",
     "__OOUMPH__::" + FRESH_LEAD_CONTEXT),
    ("Warm lead re-engagement (submitted 3 days ago, no response)",
     "__OOUMPH__::" + WARM_LEAD_CONTEXT),
    ("Hot lead fast track (score above 75, book meeting fast)",
     "__OOUMPH__::" + HOT_LEAD_CONTEXT),
    ("Cold lead reactivation (submitted 2 weeks ago)",
     "__OOUMPH__::" + COLD_LEAD_CONTEXT),
    ("Post-demo follow-up (already had a call with Praveen)",
     "__OOUMPH__::" + POST_DEMO_CONTEXT),
    ("Invoice follow-up (existing client, pending payment)",
     "__OOUMPH__::" + INVOICE_CONTEXT),
    ("Concern / support call (listen to user's issue and help)",
     "__OOUMPH__::" + CONCERN_CONTEXT),
]


def _prompt_topic() -> tuple[str, str]:
    """Return (friendly_title, full_prompt_body)."""
    print(f"\n{Fore.WHITE}  What should the AI discuss on the call?{Style.RESET_ALL}")
    print(f"{Fore.CYAN}  Suggested topics:{Style.RESET_ALL}")
    for i, entry in enumerate(SUGGESTED_TOPICS, start=1):
        print(f"    {Fore.YELLOW}{i}{Style.RESET_ALL}. {entry[0]}")
    print(f"    {Fore.YELLOW}c{Style.RESET_ALL}. Custom topic (type your own)")
    while True:
        choice = input("\n  Pick a number or 'c' ▶  ").strip().lower()
        if choice == "c":
            while True:
                custom = input("  Enter your topic ▶  ").strip()
                if len(custom) >= 5:
                    return (custom, custom)
                log_warn("Please enter a more descriptive topic (at least 5 characters).")
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(SUGGESTED_TOPICS):
                title, body = SUGGESTED_TOPICS[idx]
                log_ok(f"Selected: {title}")
                return (title, body)
        log_warn(f"Please enter a number 1-{len(SUGGESTED_TOPICS)} or 'c' for custom.")


def _confirm(phone: str, title: str) -> bool:
    print(f"\n{Fore.CYAN}  ── Call Summary ───────────────────────────────")
    print(f"  Agent     :  {AGENT_NAME}")
    print(f"  Voice     :  {AGENT_VOICE}")
    print(f"  From      :  {TWILIO_FROM}")
    print(f"  Calling   :  {phone}")
    print(f"  Topic     :  {title}")
    print(f"  Max time  :  {MAX_CALL_MINUTES} minutes")
    print(f"  ───────────────────────────────────────────────{Style.RESET_ALL}")
    return input("\n  Start the call? [Y/n]  ").strip().lower() in ("", "y", "yes")


def _save_transcript(phone: str, topic_title: str, transcript: list, call_sid: str):
    fname = f"call_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    with open(fname, "w", encoding="utf-8") as f:
        json.dump({
            "call_sid":     call_sid,
            "phone_number": phone,
            "topic":        topic_title,
            "agent":        AGENT_NAME,
            "started_at":   datetime.now().isoformat(),
            "messages":     transcript,
        }, f, indent=2, ensure_ascii=False)
    log_ok(f"Transcript saved  →  {fname}")


# ══════════════════════════════════════════════════════════════════════════════
#  Main orchestrator
# ══════════════════════════════════════════════════════════════════════════════
async def make_call(phone: str, topic_title: str, topic_body: str):
    bridge = GeminiBridge(GEMINI_API_KEY, AGENT_NAME, topic_body, AGENT_VOICE)
    ws_srv = WSServer(bridge, WS_PORT)
    call_sid: str = ""

    try:
        log_step(1, f"Starting WebSocket server on port {WS_PORT}…")
        await ws_srv.start()

        log_step(2, "Opening public tunnel (cloudflared)…")
        wss_url = await _start_tunnel(WS_PORT)
        log_ok(f"Public URL:  {wss_url}")

        # Extract the public hostname for TwiML generation
        # wss_url = wss://xxx.trycloudflare.com/media → hostname = xxx.trycloudflare.com
        public_host = wss_url.replace("wss://", "").replace("ws://", "").split("/")[0]
        ws_srv.public_url = public_host
        twiml_url = f"https://{public_host}/twiml"

        log_step(3, "Opening Gemini Live session…")
        await bridge.start()
        log_ok("Gemini Live session open")

        log_step(4, f"Placing Twilio call to {phone}…")
        call_sid = await _place_twilio_call(phone, twiml_url)
        log_ok(f"Twilio call SID: {call_sid}")

        log_step(5, "Waiting for recipient to answer…")
        # Poll Twilio call status in parallel so we know what happened if the
        # WS never opens (voicemail, call rejected, busy, etc).
        async def _wait_for_ws_or_fail():
            while not ws_srv.connected_event.is_set():
                await asyncio.sleep(2)
                status = await _fetch_call_status(call_sid)
                print(f"\r  Twilio status: {status:<12}", end="", flush=True)
                if status in ("completed", "failed", "busy", "no-answer", "canceled"):
                    return status
                if status == "in-progress" and not ws_srv.connected_event.is_set():
                    # Twilio says the call is live, but our WebSocket never
                    # received the connection. This usually means Twilio
                    # couldn't reach our public URL.
                    pass
            print()
            return "answered"

        waiter = asyncio.create_task(_wait_for_ws_or_fail())
        ws_waiter = asyncio.create_task(ws_srv.connected_event.wait())
        done, pending = await asyncio.wait(
            [waiter, ws_waiter],
            timeout=120,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for t in pending:
            t.cancel()

        if not ws_srv.connected_event.is_set():
            final_status = waiter.result() if waiter in done else "timeout"
            print()
            log_err(f"Call ended before the Media Stream connected (Twilio status: {final_status})")
            if final_status in ("completed", "no-answer"):
                log_info("Likely cause: the recipient did not pick up, or the")
                log_info("call went to voicemail before Twilio could stream audio to us.")
                log_info("Fix: when your phone rings, answer it as fast as possible.")
            return
        print()
        log_ok("Call connected — conversation live")

        # NOW tell Gemini to speak — only after the phone is actually picked up,
        # otherwise the opening line is generated before the recipient can hear it.
        # Small grace period so Twilio's "trial account" pre-recording doesn't
        # talk over Alex.
        await asyncio.sleep(0.5)
        await bridge.trigger_opening()

        print(f"\n{Fore.WHITE}─── Live Conversation ─────────────────────────{Style.RESET_ALL}")
        print(f"{Fore.YELLOW}  ⚠  SPEAK INTO YOUR PHONE, NOT THIS TERMINAL.")
        print(f"     Typing here does nothing. Your voice on the phone is")
        print(f"     the only input Alex will hear.{Style.RESET_ALL}")
        print(f"{Fore.CYAN}  Press Ctrl-C to end the call gracefully.{Style.RESET_ALL}\n")

        # Run until the WS closes, the call ends, or max duration hit
        deadline = asyncio.get_event_loop().time() + MAX_CALL_MINUTES * 60

        async def _watch_call_status():
            while not ws_srv.closed_event.is_set():
                await asyncio.sleep(5)
                status = await _fetch_call_status(call_sid)
                if status in ("completed", "failed", "busy", "no-answer", "canceled"):
                    log_info(f"Twilio call status: {status}")
                    ws_srv.closed_event.set()
                    return
                if asyncio.get_event_loop().time() > deadline:
                    log_info(f"Max duration ({MAX_CALL_MINUTES} min) reached")
                    ws_srv.closed_event.set()
                    return

        watcher = asyncio.create_task(_watch_call_status())
        await ws_srv.closed_event.wait()
        watcher.cancel()

    finally:
        log_info("Cleaning up…")
        if call_sid:
            await _hangup_call(call_sid)
        await bridge.stop()
        await ws_srv.stop()
        _stop_tunnel()
        if bridge.transcript:
            _save_transcript(phone, topic_title, bridge.transcript, call_sid or "unknown")
        print(f"\n{Fore.CYAN}─── Call Ended ────────────────────────────────{Style.RESET_ALL}\n")


def main():
    print(BANNER)
    _validate_config()

    phone = _prompt_phone()
    topic_title, topic_body = _prompt_topic()
    if not _confirm(phone, topic_title):
        print(f"\n{Fore.YELLOW}  Call cancelled.{Style.RESET_ALL}\n")
        return

    print()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    main_task: Optional[asyncio.Task] = None

    def _sigint(sig, frame):
        log_warn("Ctrl-C — ending call gracefully…")
        if main_task and not main_task.done():
            main_task.cancel()

    signal.signal(signal.SIGINT, _sigint)

    async def _run():
        nonlocal main_task
        main_task = asyncio.current_task()
        await make_call(phone, topic_title, topic_body)

    try:
        loop.run_until_complete(_run())
    except (asyncio.CancelledError, KeyboardInterrupt):
        pass
    finally:
        loop.close()
        print(f"\n{Fore.CYAN}  Done. Have a great day!{Style.RESET_ALL}\n")


if __name__ == "__main__":
    main()