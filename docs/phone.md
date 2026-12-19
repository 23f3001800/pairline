# Real phone calls (SIP)

Status: **ready in code, not connected** (19 Dec 2026). Needs a LiveKit
project with SIP and a phone number, which need sign-ups and payment.

## How a phone call reaches the agent

```text
Caller's phone ─► number at a SIP provider (Twilio / Telnyx / Plivo …)
                    │  SIP trunk: the call's audio over the internet
                    ▼
               LiveKit SIP ─► dispatch rule: new room "call-…" per call
                    ▼
               voice worker joins (same agent as the browser):
               Gemini STT → LangGraph orchestrator → Amazon Polly
```

The worker joins every new room, and `AgentSession` treats a phone caller like
a browser caller, so the agent code doesn't change.

## What we checked on AWS (19 Dec, ap-southeast-2, FREE plan)

- Amazon Connect: AccessDenied (`connect:ListInstances`).
- Amazon Chime SDK Voice Connector (AWS SIP trunking): AccessDenied.
- Chime SDK phone numbers: "not supported in this AWS Region".

So an AWS phone number isn't an option on this plan. We use a SIP provider and
LiveKit instead.

## Steps

1. **LiveKit Cloud project** (free tier includes some SIP minutes; check its
   pricing page). Note its URL, API key and secret, and its **SIP URI** (Project
   settings). The local `livekit-server --dev` has no SIP; self-hosting SIP
   needs the separate `livekit-sip` service and Redis.
2. **Phone number** from a SIP provider. An Australian number needs an address
   and ID documents; a US number is quicker for testing. Create an Elastic SIP
   trunk (Twilio) or SIP connection (Telnyx) whose origination/termination URI
   is your LiveKit SIP URI, with a username and password.
3. **Point .env at the cloud project**: `LIVEKIT_URL=wss://….livekit.cloud`,
   `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, and `SIP_TRUNK_USERNAME`,
   `SIP_TRUNK_PASSWORD` (the same credentials as the provider's trunk).
4. **Create the LiveKit trunk and dispatch rule**, dry run first:

   ```sh
   uv run --env-file .env python -m scripts.setup_phone +61200000000
   uv run --env-file .env python -m scripts.setup_phone +61200000000 --apply
   ```

5. Run the voice worker against the cloud project and call the number.

## Safety and cost guards in `scripts/setup_phone.py`

- Refuses a trunk with neither a password nor an IP allow list: an open trunk
  lets anyone place calls into it at your cost.
- Max call length 10 minutes, ring timeout 30 seconds.
- Refuses `--apply` against the local dev server.

## Differences on the phone

- Audio is 8 kHz narrowband, so speech-to-text is a little less accurate;
  spelling out order numbers ("A, one, zero, zero, one") helps.
- Caller ID arrives as a participant attribute (`sip.phoneNumber`). It can be
  spoofed, so the agent still asks for the order email.
- Captions and the specialist strip are only in the browser; on the phone the
  caller just hears the agent.

## India (+91 numbers)

LiveKit's own phone numbers are US-only, so an Indian number comes from an
Indian licensed provider, connected to LiveKit over a SIP trunk. LiveKit has
quickstarts for **Vobiz** and **Plivo**; **Exotel** also offers SIP.

Rules that differ from the US:

- **KYC.** Indian numbers (DIDs) need KYC with the provider (Department of
  Telecommunications rules). Check whether they accept an individual (PAN /
  Aadhaar) or need business documents before paying.
- **Calls must stay in India.** Point the provider's trunk at LiveKit's India
  SIP endpoint, `<sip-subdomain>.india.sip.livekit.cloud`, not the global one.
  LiveKit documents general region pinning as Scale-plan; confirm with LiveKit
  support whether the India SIP endpoint works on the free Build plan.
- **Cost.** Usually a monthly number fee plus per-minute charges; prices are
  quoted per provider. Compare before buying.

Setup is the same script, with an Indian number:

```sh
uv run --env-file .env python -m scripts.setup_phone +91XXXXXXXXXX          # dry run
uv run --env-file .env python -m scripts.setup_phone +91XXXXXXXXXX --apply
```

For Indian callers, set `CHIME_POLLY_VOICE=Kajal` (Amazon Polly's Indian
English neural voice) in `.env`.
