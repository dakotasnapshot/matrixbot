# 🤖 MatrixBot — Matrix Room Auto-Responder

Maintained personally by [Dakota Cole (@dakotasnapshot)](https://github.com/dakotasnapshot).

A lightweight Python bot for [Matrix](https://matrix.org/) rooms. Responds to keyword commands with weather, earthquake data, NWS alerts, and more.

**Bridge-aware** — works standalone in any Matrix room, and also recognizes commands relayed through a [Meshtastic bridge](https://github.com/dakotasnapshot/meshtastic-matrix-bridge). Set up the bridge for Meshtastic relay, then add MatrixBot to the same rooms for auto-responses — they work together seamlessly.

No cloud services. No API keys required.

## How It Fits Together

```
┌──────────────┐         ┌────────────┐         ┌──────────────┐
│  Meshtastic  │◄───────►│   Bridge   │◄───────►│    Matrix    │◄──── MatrixBot
│  Radio       │  mesh   │ (optional) │  relay  │    Room      │  (auto-responds)
└──────────────┘         └────────────┘         └──────────────┘
```

**Three ways to use it:**
1. **MatrixBot only** — auto-responder in any Matrix room (no Meshtastic needed)
2. **Bridge + MatrixBot** — Meshtastic relay with auto-responses to mesh AND Matrix users
3. **MeshBot only** — standalone bot directly on the mesh (no Matrix needed) → see [meshbot](https://github.com/dakotasnapshot/meshbot)

## Commands

Type `cmd` to see all commands:

| Command | Description |
|---------|-------------|
| `cmd` / `commands` | List all commands |
| `wx` / `weather` | Current weather (temp, humidity, wind, pressure) |
| `forecast` | 3-day weather forecast |
| `alerts` / `nws` | Active NWS weather alerts |
| `sun` / `sunrise` / `sunset` | Sunrise and sunset times |
| `quake` / `eq` | Recent earthquakes from USGS |
| `ping` | Connectivity test ("pong 🏓") |
| `test` | Radio check confirmation |
| `time` | Current local time |
| `whoami` | Show sender info |
| `info` / `motd` | Bot / network info |
| `joke` | Random dad joke |
| `fortune` | Random quote |

## Quick Start

### Prerequisites

- Python 3.10+
- A Matrix account for the bot
- Internet connection (for weather/earthquake APIs)

### Installation

```bash
git clone https://github.com/dakotasnapshot/matrixbot.git
cd matrixbot

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp config.example.yaml config.yaml
# Edit config.yaml
```

### Configuration

```yaml
matrix:
  homeserver: "https://matrix.example.com"
  bot_user_id: "@bot:matrix.example.com"
  access_token: "syt_your_token_here"

rooms:
  - "!room_id:matrix.example.com"

bot:
  location: "Cushing, OK"
  nws_zone: "OKC081"
  quake_bounds: "33.5, 37.5, -103, -94.5"
  network_name: "OKMesh"
  timezone: "America/Chicago"
  units: "imperial"
  bridge_aware: true    # Parse commands from Meshtastic bridge messages
```

#### Getting a Matrix Access Token

```bash
curl -s -X POST "https://matrix.example.com/_matrix/client/r0/login" \
  -H "Content-Type: application/json" \
  -d '{"type":"m.login.password","user":"bot","password":"your_password"}' \
  | python3 -c "import sys,json; print(json.load(sys.stdin)['access_token'])"
```

### Run

```bash
# Direct
python matrixbot.py

# As a systemd service
sudo cp systemd/matrixbot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now matrixbot
```

## Bridge-Aware Mode

When `bridge_aware: true`, MatrixBot automatically parses commands from bridged messages:

```
📡 Mesh [ch0] !abc123 (snr=10): wx     →  recognizes "wx"
(dakota) wx                              →  recognizes "wx"
wx                                       →  recognizes "wx" (direct Matrix message)
```

This means mesh users get bot responses through the bridge without any extra setup. The bridge relays the message to Matrix, MatrixBot responds in the room, and the bridge relays the response back to mesh.

## Data Sources

All free, no API keys required:

| Data | API |
|------|-----|
| Weather & Forecast | [wttr.in](https://wttr.in) |
| Sunrise/Sunset | [wttr.in](https://wttr.in) |
| Earthquakes | [USGS FDSNWS](https://earthquake.usgs.gov/fdsnws/event/1/) |
| Weather Alerts | [NWS API](https://api.weather.gov/) |
| Dad Jokes | [icanhazdadjoke.com](https://icanhazdadjoke.com/) |

## Related Projects

| Repo | What it does |
|------|-------------|
| **[meshtastic-matrix-bridge](https://github.com/dakotasnapshot/meshtastic-matrix-bridge)** | Bidirectional Meshtastic ⇄ Matrix relay |
| **[meshbot](https://github.com/dakotasnapshot/meshbot)** | Standalone Meshtastic auto-responder (no Matrix) |
| **matrixbot** (this repo) | Matrix room auto-responder (works with or without bridge) |

## License

MIT — see [LICENSE](LICENSE).

## Credits

- Built with [matrix-nio](https://github.com/poljar/matrix-nio)
- Made for the [OKMesh](https://okmesh.org) community 📡
