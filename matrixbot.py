#!/usr/bin/env python3
"""
MatrixBot — Matrix Room Auto-Responder

A lightweight bot that monitors Matrix rooms and responds to keyword commands
with weather, earthquake data, NWS alerts, and more.

Works standalone in any Matrix room. Also works as the bot layer for a
Meshtastic bridge — if messages arrive via a bridge (prefixed with 📡 Mesh),
the bot parses the actual command from the relayed message.

Configuration: Copy config.example.yaml to config.yaml and edit.

Companion projects:
  - meshtastic-matrix-bridge: https://github.com/dakotasnapshot/meshtastic-matrix-bridge
  - meshbot (standalone):     https://github.com/dakotasnapshot/meshbot
"""

import asyncio
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import yaml
from nio import AsyncClient, RoomMessageText

try:
    import urllib.request
except ImportError:
    pass

# ---------------------------
# Configuration
# ---------------------------

CONFIG_PATH = Path(__file__).parent / "config.yaml"


def load_config() -> dict:
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH) as f:
            return yaml.safe_load(f) or {}

    rooms = os.environ.get("BOT_ROOMS", "").split(",")
    return {
        "matrix": {
            "homeserver": os.environ.get("MATRIX_HOMESERVER", "https://matrix.example.com"),
            "bot_user_id": os.environ.get("MATRIX_BOT_USER_ID", "@bot:matrix.example.com"),
            "access_token": os.environ.get("MATRIX_ACCESS_TOKEN", ""),
        },
        "rooms": [r.strip() for r in rooms if r.strip()],
        "bot": {
            "location": os.environ.get("BOT_LOCATION", "Your City, State"),
            "nws_zone": os.environ.get("BOT_NWS_ZONE", ""),
            "quake_bounds": os.environ.get("BOT_QUAKE_BOUNDS", ""),
            "network_name": os.environ.get("BOT_NETWORK_NAME", "MatrixBot"),
            "network_url": os.environ.get("BOT_NETWORK_URL", ""),
            "timezone": os.environ.get("BOT_TIMEZONE", "UTC"),
            "units": os.environ.get("BOT_UNITS", "imperial"),
            "motd": os.environ.get("BOT_MOTD", ""),
            "bridge_aware": os.environ.get("BOT_BRIDGE_AWARE", "true").lower() == "true",
        },
    }


cfg = load_config()

MATRIX_HS = cfg["matrix"]["homeserver"]
BOT_USER_ID = cfg["matrix"]["bot_user_id"]
ACCESS_TOKEN = cfg["matrix"]["access_token"]
WATCH_ROOMS = cfg.get("rooms", [])

BOT_LOCATION = cfg.get("bot", {}).get("location", "Unknown")
BOT_NWS_ZONE = cfg.get("bot", {}).get("nws_zone", "")
BOT_QUAKE_BOUNDS = cfg.get("bot", {}).get("quake_bounds", "")
BOT_NETWORK_NAME = cfg.get("bot", {}).get("network_name", "MatrixBot")
BOT_NETWORK_URL = cfg.get("bot", {}).get("network_url", "")
BOT_TIMEZONE = cfg.get("bot", {}).get("timezone", "UTC")
BOT_UNITS = cfg.get("bot", {}).get("units", "imperial")
BOT_MOTD = cfg.get("bot", {}).get("motd", "")
BRIDGE_AWARE = cfg.get("bot", {}).get("bridge_aware", True)

UNIT_FLAG = "&u" if BOT_UNITS == "imperial" else "&m"

# ---------------------------
# Globals
# ---------------------------

client = AsyncClient(MATRIX_HS)
client.user_id = BOT_USER_ID
client.access_token = ACCESS_TOKEN

STARTUP_MS = int(time.time() * 1000)
LIVE = False

# ---------------------------
# Dedup
# ---------------------------

class Deduper:
    def __init__(self, ttl: int = 15):
        self.ttl = ttl
        self.cache: Dict[str, float] = {}

    def seen(self, key: str) -> bool:
        t = self.cache.get(key)
        if t and time.time() - t < self.ttl:
            return True
        return False

    def mark(self, key: str):
        self.cache[key] = time.time()
        cutoff = time.time() - self.ttl * 2
        self.cache = {k: v for k, v in self.cache.items() if v > cutoff}


dedup = Deduper(15)

# ---------------------------
# HTTP Helper
# ---------------------------

def _fetch(url: str, headers: dict = None, timeout: int = 10) -> str:
    hdrs = headers or {"User-Agent": "matrixbot/1.0"}
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode().strip()

# ---------------------------
# Bot Commands
# ---------------------------

def cmd_weather() -> str:
    try:
        loc = BOT_LOCATION.replace(" ", "+")
        return f"WX {BOT_LOCATION}: {_fetch(f'https://wttr.in/{loc}?format=%c+%t+%h+%w+%P{UNIT_FLAG}')}"
    except Exception as e:
        return f"WX unavailable: {e}"


def cmd_forecast() -> str:
    try:
        loc = BOT_LOCATION.replace(" ", "+")
        return _fetch(f"https://wttr.in/{loc}?format=%c+%t(%f)+%w+%p{UNIT_FLAG}&T")[:200]
    except Exception as e:
        return f"Forecast unavailable: {e}"


def cmd_sun() -> str:
    try:
        loc = BOT_LOCATION.replace(" ", "+")
        line = _fetch(f"https://wttr.in/{loc}?format=%S+%s{UNIT_FLAG}")
        parts = line.split()
        if len(parts) >= 2:
            return f"☀️ {BOT_LOCATION} — Sunrise: {parts[0]} / Sunset: {parts[1]}"
        return f"☀️ {BOT_LOCATION} — {line}"
    except Exception as e:
        return f"Sun data unavailable: {e}"


def cmd_alerts() -> str:
    if not BOT_NWS_ZONE:
        return "⚠️ NWS alerts not configured"
    try:
        data = json.loads(_fetch(
            f"https://api.weather.gov/alerts/active?zone={BOT_NWS_ZONE}",
            headers={"User-Agent": "matrixbot/1.0", "Accept": "application/geo+json"}
        ))
        features = data.get("features", [])
        if not features:
            return "⚠️ No active weather alerts"
        lines = ["⚠️ Active alerts:"]
        for f in features[:3]:
            p = f["properties"]
            headline = p.get("headline", p.get("event", "Unknown"))
            lines.append(headline[:120])
        return "\n".join(lines)
    except Exception as e:
        return f"Alert check failed: {e}"


def cmd_earthquake() -> str:
    if not BOT_QUAKE_BOUNDS:
        return "🌍 Earthquake monitoring not configured"
    try:
        parts = [p.strip() for p in BOT_QUAKE_BOUNDS.split(",")]
        minlat, maxlat, minlon, maxlon = parts
        url = (f"https://earthquake.usgs.gov/fdsnws/event/1/query?"
               f"format=geojson&minlatitude={minlat}&maxlatitude={maxlat}"
               f"&minlongitude={minlon}&maxlongitude={maxlon}"
               f"&minmagnitude=2.5&orderby=time&limit=3")
        data = json.loads(_fetch(url))
        features = data.get("features", [])
        if not features:
            return "🌍 No M2.5+ earthquakes in area (7 days)"
        lines = ["🌍 Recent quakes:"]
        for f in features[:3]:
            p = f["properties"]
            dt = datetime.fromtimestamp(p.get("time", 0) / 1000)
            lines.append(f"M{p.get('mag','?')} {p.get('place','?')} ({dt.strftime('%b %d %I:%M%p')})")
        return "\n".join(lines)
    except Exception as e:
        return f"Quake data unavailable: {e}"


def cmd_time() -> str:
    try:
        from zoneinfo import ZoneInfo
        now = datetime.now(ZoneInfo(BOT_TIMEZONE))
        return f"🕐 {now.strftime('%I:%M %p %Z — %A, %B %d')}"
    except Exception:
        return f"🕐 {datetime.now().strftime('%I:%M %p — %A, %B %d')}"


def cmd_joke() -> str:
    try:
        joke = _fetch("https://icanhazdadjoke.com/", headers={
            "Accept": "text/plain", "User-Agent": "matrixbot/1.0"
        })
        return f"😄 {joke[:200]}"
    except Exception:
        return "😄 Couldn't fetch a joke right now."


def cmd_fortune() -> str:
    try:
        result = subprocess.run(["fortune", "-s"], capture_output=True, text=True, timeout=5)
        if result.returncode == 0 and result.stdout.strip():
            return f"🔮 {result.stdout.strip()[:200]}"
    except Exception:
        pass
    quotes = [
        "The best time to plant a tree was 20 years ago. The second best time is now.",
        "Not all who wander are lost. — Tolkien",
        "In the middle of difficulty lies opportunity. — Einstein",
        "Stay hungry, stay foolish. — Steve Jobs",
        "It always seems impossible until it's done. — Mandela",
    ]
    return f"🔮 {random.choice(quotes)}"


def cmd_info() -> str:
    if BOT_MOTD:
        return BOT_MOTD
    lines = [f"📡 {BOT_NETWORK_NAME}"]
    if BOT_NETWORK_URL:
        lines.append(f"URL: {BOT_NETWORK_URL}")
    lines.append(f"Bot active | {BOT_LOCATION}")
    lines.append("Type 'cmd' for commands")
    return "\n".join(lines)


def cmd_list() -> str:
    return (
        f"🤖 {BOT_NETWORK_NAME} Commands:\n"
        "wx — weather | forecast — 3-day\n"
        "alerts — NWS alerts | sun — rise/set\n"
        "quake — earthquakes\n"
        "ping — pong | test — radio check\n"
        "time — local time | info — bot info\n"
        "joke — dad joke | fortune — quote"
    )


def handle_command(text: str, sender: str = "") -> Optional[str]:
    """Match a command keyword and return a response, or None."""
    body = text.lower().strip()

    if re.fullmatch(r"(cmd|commands)[.!?\s]*", body):
        return cmd_list()
    if re.fullmatch(r"(wx|weather)[.!?\s]*", body):
        return cmd_weather()
    if re.fullmatch(r"forecast[.!?\s]*", body):
        return cmd_forecast()
    if re.fullmatch(r"(alerts?|nws)[.!?\s]*", body):
        return cmd_alerts()
    if re.fullmatch(r"sun(rise|set)?[.!?\s]*", body):
        return cmd_sun()
    if re.fullmatch(r"(quake|eq|earthquake)[.!?\s]*", body):
        return cmd_earthquake()
    if re.fullmatch(r"ping[.!?\s]*", body):
        return "pong 🏓"
    if re.fullmatch(r"test[.!?\s]*", body):
        return "roger that, reading you loud and clear ✅"
    if re.fullmatch(r"time[.!?\s]*", body):
        return cmd_time()
    if re.fullmatch(r"whoami[.!?\s]*", body):
        return f"👤 You are: {sender}"
    if re.fullmatch(r"(info|motd)[.!?\s]*", body):
        return cmd_info()
    if re.fullmatch(r"joke[.!?\s]*", body):
        return cmd_joke()
    if re.fullmatch(r"fortune[.!?\s]*", body):
        return cmd_fortune()
    return None


def extract_command_text(body: str) -> str:
    """Extract the actual command from a message, handling bridge prefixes.

    If bridge_aware is enabled, strips common bridge formats:
      - '📡 Mesh [ch0] !abc123 (snr=10): wx'  → 'wx'
      - '(username) wx'                        → 'wx'
    """
    text = body.strip()

    if BRIDGE_AWARE:
        # Meshtastic bridge format
        match = re.match(r"📡\s*Mesh.*?:\s*(.+)", text, re.DOTALL)
        if match:
            text = match.group(1).strip()

        # Matrix bridge "(username) message" format
        match2 = re.match(r"\([\w.-]+\)\s+(.+)", text, re.DOTALL)
        if match2:
            text = match2.group(1).strip()

    return text


# ---------------------------
# Matrix Message Handler
# ---------------------------

async def on_message(room, event: RoomMessageText) -> None:
    global LIVE
    if not LIVE:
        return

    room_id = room.room_id

    # If rooms are configured, only respond in those rooms
    if WATCH_ROOMS and room_id not in WATCH_ROOMS:
        return

    # Skip old events from before startup
    ts = getattr(event, "server_timestamp", None)
    if isinstance(ts, int) and ts < (STARTUP_MS - 2000):
        return

    body_raw = (event.body or "").strip()
    if not body_raw:
        return

    # Handle messages from the bridge bot (mesh-relayed messages)
    # These come from the bridge's Matrix account, not from regular users
    bridge_bot = cfg.get("bot", {}).get("bridge_bot_id", "")
    if event.sender == BOT_USER_ID or (bridge_bot and event.sender == bridge_bot):
        # Parse mesh relay format: "📡 Mesh [ch0] !abc123 (snr=10): test"
        if BRIDGE_AWARE:
            import re as _re
            mesh_match = _re.match(r"📡\s*Mesh.*?:\s*(.+)", body_raw, _re.DOTALL)
            if mesh_match:
                mesh_text = mesh_match.group(1).strip()
                response = handle_command(mesh_text, sender="mesh user")
                if response:
                    print(f"[CMD] mesh user via bridge: {mesh_text} → responding")
                    await client.room_send(
                        room_id=room_id,
                        message_type="m.room.message",
                        content={"msgtype": "m.text", "body": response},
                    )
        return

    # Dedup
    dkey = f"{room_id}:{event.sender}:{body_raw}"
    if dedup.seen(dkey):
        return
    dedup.mark(dkey)

    # Extract actual command (handles bridge prefixes)
    command_text = extract_command_text(body_raw)

    # Check for command match
    response = handle_command(command_text, sender=event.sender or "")
    if not response:
        return

    print(f"[CMD] {event.sender} in {room_id}: {command_text} → responding")

    await client.room_send(
        room_id=room_id,
        message_type="m.room.message",
        content={"msgtype": "m.text", "body": response},
    )

# ---------------------------
# Main
# ---------------------------

async def main():
    global LIVE

    print(f"🤖 {BOT_NETWORK_NAME} starting")
    print(f"   Homeserver: {MATRIX_HS}")
    print(f"   Bot user: {BOT_USER_ID}")
    print(f"   Location: {BOT_LOCATION} | Units: {BOT_UNITS}")
    print(f"   Bridge-aware: {BRIDGE_AWARE}")
    if WATCH_ROOMS:
        print(f"   Watching {len(WATCH_ROOMS)} rooms")
    else:
        print("   Watching ALL joined rooms")

    client.add_event_callback(on_message, RoomMessageText)

    # Initial sync — skip old messages
    await client.sync(timeout=30000, full_state=True)
    LIVE = True
    print("✅ Bot is LIVE")

    await client.sync_forever(timeout=30000, full_state=False)


if __name__ == "__main__":
    asyncio.run(main())
