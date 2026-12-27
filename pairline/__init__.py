"""Pairline: two-way voice and video calls between you and any coding agent.

Agents reach Pairline through one MCP server (pairline.mcp_server). Every tool
call is forwarded to a local daemon (pairline.daemon), which keeps one session
per agent. The voice and video call layers are built on top of the daemon.
"""

DEFAULT_DAEMON_URL = "http://127.0.0.1:7801"
