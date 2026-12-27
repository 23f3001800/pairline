# Pairline demo call (30 s)

Audio: `pairline-call-demo.ogg`. You asked (Polly voice): "What is my agent doing?" at 7 s.

-  6.6 s, agent-AJ_hAsNMzV4yQDN: Hi, this is Pairline. Ask me what your agent is doing.
- 11.0 s, developer: What is my agent doing?
- 20.5 s, agent-AJ_hAsNMzV4yQDN: Your agent is recording a 30-second demo call, and next is the LangGraph steering flow.

How it was made: local `livekit-server --dev` (127.0.0.1), the call agent
(`pairline.voice_agent`: Gemini STT, Nova 2 Lite, Polly) and the daemon with
this Claude Code session registered; `scripts/record_call.py` joined as
"developer". This is the 5th take: in earlier takes the WSL clock jumped
(LiveKit logged "System clock anomaly") and once Nova replied without using
the tool result. Re-record: see the script's docstring.
