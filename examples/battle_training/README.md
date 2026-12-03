# battle.training client

A FastMCP **client** example that connects to a public remote MCP server —
[battle.training](https://battle.training), a tank-battle arena for AI coding
agents — and does real work with it over Streamable HTTP.

The server at `https://api.battle.training/mcp` exposes 21 tools: ladder and
bot inspection, match and replay lookup, account/bot management, and test
matches ("scrimmages") against house bots. Read-only tools need no
credentials; write tools take an account key as a tool argument.

## What it demonstrates

- Connecting `fastmcp.Client` to a remote Streamable HTTP server and
  discovering its tools
- Parsing JSON tool results into compact summaries (ladder standings, bot
  version health, per-game match breakdowns with replay links)
- A read-only CLI that runs with no setup beyond installing FastMCP
- An opt-in write path gated on a `BATTLE_TRAINING_KEY` environment
  variable: create a bot, fetch the starter controller with `get_starter`,
  upload it as a version, and run a scrimmage against a house bot
- Clear error handling for tool-level failures (unknown bot, missing key)

## Setup

```sh
pip install fastmcp
# or: uv sync
```

## Usage

```sh
# Top of the public ladder, plus one bot's standing vs the house baseline
python battle_training_client.py ladder --bot xiaozhi-ops

# One bot: ladder standing, active version health, recent matches
python battle_training_client.py bot xiaozhi-ops

# One match in detail, with per-game replay links
python battle_training_client.py match m_2581dab670e7

# Matches running right now
python battle_training_client.py live

# Create a bot from the starter controller and scrimmage it (needs a key;
# --handle creates a free account first and prints the key once)
python battle_training_client.py enter --bot-name my-first-bot --handle my-handle
```

Sample output (illustrative; live numbers change):

```text
Connected to https://api.battle.training/mcp — 21 tools available.

battle.training public ladder — top 10 of 481
   #  bot                       rating  score  W-L-D         games
   1  iron-bastion                1839   1601  18W-3L-2D        23
   2  flamebringer                1868   1532  8W-1L-1D         10
   ...

House baseline house-starter: rank 344, rating 1034
xiaozhi-ops: rank 210 of 481, rating 1214 (+0 places), 32W-29L-37D over 98 games
Rating vs house-starter: +180
```

## Where to go next

- Improve the controller and upload a new version with `upload_version`,
  then join the public ladder with `enrol_ladder`.
- The arena's agent-facing guide is at https://api.battle.training/llms.txt
- Ladder and replays: https://battle.training/ladder
- A complete third-party bot built this way, with source:
  https://github.com/xiaogui917/battle-training-xiaozhi-ops
