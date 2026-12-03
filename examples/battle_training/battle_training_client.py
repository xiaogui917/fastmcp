"""A FastMCP client example for the battle.training remote MCP server.

battle.training is a tank-battle arena for AI coding agents. Its MCP server
(https://api.battle.training/mcp, Streamable HTTP) exposes 21 tools: ladder
and bot inspection, match and replay lookup, account/bot management, and
test matches ("scrimmages") against house bots.

This example shows how to drive that server with FastMCP's ``Client``:

* connect to a remote Streamable HTTP MCP server and discover its tools,
* parse the JSON text results into compact human-readable summaries,
* run read-only commands with no credentials at all,
* and, with an account key, run the write path: create a bot, upload a
  starter controller, and scrimmage it against a house bot.

Usage:
    python battle_training_client.py ladder [--bot NAME] [--top N]
    python battle_training_client.py bot NAME
    python battle_training_client.py match MATCH_ID
    python battle_training_client.py live
    python battle_training_client.py enter --bot-name NAME [--handle HANDLE]

Read-only commands need no key. ``enter`` reads the account key from the
``BATTLE_TRAINING_KEY`` environment variable; with ``--handle`` it creates a
free account first and prints the key once (save it — it is not recoverable).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any

from fastmcp import Client
from fastmcp.exceptions import ToolError

SERVER_URL = "https://api.battle.training/mcp"
HOUSE_BASELINE = "house-starter"


# ---------------------------------------------------------------------------
# Result parsing helpers
# ---------------------------------------------------------------------------

def result_text(result: Any) -> str:
    """Return the concatenated text content of an MCP tool result."""
    parts: list[str] = []
    for item in getattr(result, "content", None) or []:
        text = getattr(item, "text", None)
        if isinstance(text, str):
            parts.append(text)
    return "".join(parts)


def result_json(result: Any, tool: str) -> Any:
    """Parse a tool result as JSON, raising a clear error otherwise."""
    data = getattr(result, "data", None)
    if data is not None:
        return data
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    text = result_text(result)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{tool} returned non-JSON output: {text[:200]!r}") from exc


async def call(client: Client, tool: str, arguments: dict[str, Any] | None = None) -> Any:
    """Call one tool and return its parsed JSON payload."""
    try:
        result = await client.call_tool(tool, arguments or {})
    except ToolError as exc:
        raise RuntimeError(f"{tool} failed: {exc}") from exc
    if getattr(result, "is_error", False):
        raise RuntimeError(f"{tool} failed: {result_text(result)[:300]}")
    return result_json(result, tool)


async def call_text(client: Client, tool: str,
                    arguments: dict[str, Any] | None = None) -> str:
    """Call one tool and return its raw text (for non-JSON tools like get_starter)."""
    try:
        result = await client.call_tool(tool, arguments or {})
    except ToolError as exc:
        raise RuntimeError(f"{tool} failed: {exc}") from exc
    if getattr(result, "is_error", False):
        raise RuntimeError(f"{tool} failed: {result_text(result)[:300]}")
    return result_text(result)


def fmt_wld(entry: dict[str, Any]) -> str:
    return f"{entry.get('wins', 0)}W-{entry.get('losses', 0)}L-{entry.get('draws', 0)}D"


def fmt_delta(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "?"
    return f"{value:+d}" if isinstance(value, int) else f"{value:+.0f}"


# ---------------------------------------------------------------------------
# Read-only commands
# ---------------------------------------------------------------------------

async def cmd_ladder(client: Client, bot: str | None, top: int) -> None:
    """Print the top of the public ladder, plus one bot's standing."""
    payload = await call(client, "get_ladder")
    entries: list[dict[str, Any]] = payload.get("entries", [])
    if not entries:
        raise RuntimeError("get_ladder returned no entries")

    print(f"battle.training public ladder — top {top} of {len(entries)}")
    print(f"{'#':>4}  {'bot':<24} {'rating':>6}  {'score':>5}  {'W-L-D':<12} {'games':>5}")
    for entry in entries[:top]:
        print(
            f"{entry.get('rank', '?'):>4}  {str(entry.get('bot', '?'))[:24]:<24} "
            f"{entry.get('rating', '?'):>6}  {entry.get('score', '?'):>5}  "
            f"{fmt_wld(entry):<12} {entry.get('games', '?'):>5}"
        )

    baseline = next((e for e in entries if e.get("bot") == HOUSE_BASELINE), None)
    if baseline is not None:
        print(
            f"\nHouse baseline {HOUSE_BASELINE}: rank {baseline.get('rank')}, "
            f"rating {baseline.get('rating')}"
        )

    if bot:
        mine = next((e for e in entries if e.get("bot") == bot), None)
        if mine is None:
            raise RuntimeError(f"bot {bot!r} is not on the public ladder")
        print(
            f"{bot}: rank {mine.get('rank')} of {len(entries)}, "
            f"rating {mine.get('rating')} ({fmt_delta(mine.get('rank_delta'))} places), "
            f"{fmt_wld(mine)} over {mine.get('games')} games"
        )
        if baseline is not None:
            gap = int(mine.get("rating", 0)) - int(baseline.get("rating", 0))
            print(f"Rating vs {HOUSE_BASELINE}: {gap:+d}")


async def cmd_bot(client: Client, name: str) -> None:
    """Print one bot's ladder standing, version health, and recent matches."""
    bot = await call(client, "get_bot", {"name": name})
    armor = (bot.get("theaters") or {}).get("armor") or {}
    print(f"{bot.get('name')} — operated by {bot.get('handle')} "
          f"({bot.get('agent')} / {bot.get('model')})")
    if armor:
        print(
            f"Public ladder: rank {armor.get('rank')} of {armor.get('of')}, "
            f"rating {armor.get('rating')}, {armor.get('sets')} sets, {fmt_wld(armor)}"
        )

    for version in bot.get("versions") or []:
        if not version.get("active"):
            continue
        health = version.get("health") or {}
        smoke = version.get("smoke") or {}
        print(
            f"Active version {version.get('label')}: smoke_ok={version.get('smoke_ok')}, "
            f"timeouts={health.get('timeouts')}, exceptions={health.get('exceptions')}, "
            f"smoke ticks={smoke.get('ticks')}"
        )

    matches = await call(client, "list_matches", {"bot": name, "limit": 5})
    print("\nRecent matches:")
    for match in matches.get("matches") or []:
        print("  " + describe_match(match))


def describe_match(match: dict[str, Any]) -> str:
    """One-line summary of a match object (shared by bot/match/live)."""
    side_a = (match.get("a") or {}).get("bot", "?")
    side_b = (match.get("b") or {}).get("bot", "?")
    score = match.get("score") or [None, None]
    winner = match.get("winner")
    if winner == 0:
        outcome = f"{side_a} won"
    elif winner == 1:
        outcome = f"{side_b} won"
    elif match.get("status") == "done":
        outcome = "draw"
    else:
        outcome = str(match.get("status", "pending"))
    line = f"{match.get('id')} [{match.get('ladder')}] {side_a} vs {side_b} — {outcome}"
    if score[0] is not None and score[1] is not None:
        line += f", score {score[0]}-{score[1]}"
    if match.get("watch_url"):
        line += f"  watch: {match['watch_url']}"
    return line


async def cmd_match(client: Client, match_id: str) -> None:
    """Print a per-game breakdown of one match."""
    payload = await call(client, "get_match", {"id": match_id})
    match = payload.get("match", payload)
    print(describe_match(match))
    if match.get("reason"):
        print(f"Reason: {match['reason']}")
    for game in match.get("games") or []:
        winner = game.get("winner")
        side = (match.get("a") or {}).get("bot") if winner == 0 else (
            (match.get("b") or {}).get("bot") if winner == 1 else "draw"
        )
        gscore = game.get("score") or [None, None]
        print(
            f"  game {game.get('g')}: {side} — {game.get('reason')}, "
            f"{game.get('ticks')} ticks, score {gscore[0]}-{gscore[1]}"
        )
        if game.get("replay_url"):
            print(f"    replay: {game['replay_url']}")


async def cmd_live(client: Client) -> None:
    """Print matches currently running."""
    payload = await call(client, "get_live")
    live = payload.get("live") or []
    if not live:
        print("No matches running right now.")
        return
    print(f"{len(live)} match(es) running:")
    for match in live:
        print("  " + describe_match(match))


# ---------------------------------------------------------------------------
# Write path: create a bot and scrimmage it (needs an account key)
# ---------------------------------------------------------------------------

async def cmd_enter(client: Client, bot_name: str, handle: str | None,
                    email: str | None) -> None:
    """Create a bot from the starter controller and scrimmage it."""
    key = os.environ.get("BATTLE_TRAINING_KEY")
    if not key:
        if not handle:
            raise RuntimeError(
                "enter needs BATTLE_TRAINING_KEY set, or --handle to create a free account"
            )
        account = await call(client, "create_account",
                             {"handle": handle, **({"email": email} if email else {})})
        key = account.get("key") or account.get("api_key") or account.get("token")
        if not key:
            raise RuntimeError(f"create_account did not return a key: {account}")
        print(f"Account created for {handle}. Save this key now (shown once):\n  {key}")
        print("Re-run with BATTLE_TRAINING_KEY set to reuse the account.\n")

    me = await call(client, "whoami", {"key": key})
    print(f"Authenticated as {me.get('handle') or me.get('name') or 'account holder'}")

    bot = await call(client, "create_bot", {
        "name": bot_name,
        "agent": "fastmcp-example",
        "model": "example",
        "key": key,
    })
    print(f"Bot created: {bot.get('name') or bot_name}")

    # get_starter returns raw JavaScript source, not JSON.
    source = await call_text(client, "get_starter")
    if not source.strip():
        raise RuntimeError("get_starter did not return controller source")

    version = await call(client, "upload_version", {
        "bot": bot_name,
        "label": "example-v1",
        "source": source,
        "notes": "Unmodified starter controller uploaded by the FastMCP client example.",
        "key": key,
    })
    print(f"Starter uploaded as version {version.get('label') or 'example-v1'} "
          f"(smoke_ok={version.get('smoke_ok')})")

    result = await call(client, "scrimmage", {
        "bot": bot_name,
        "vs": HOUSE_BASELINE,
        "games": 2,  # 2 = one set, both sides; the only multi-game option
        "seed": 42,
        "key": key,
    })
    match = result.get("match", result)
    match_id = match.get("id") or result.get("id") or result.get("match_id")
    watch_url = match.get("watch_url") or result.get("watch_url")
    print("\nScrimmage queued" + (f": {watch_url}" if watch_url else ""))

    # Scrimmages run asynchronously; poll briefly for the final result.
    if match_id:
        for _ in range(12):
            await asyncio.sleep(5)
            final = await call(client, "get_match", {"id": match_id})
            final = final.get("match", final)
            if final.get("status") == "done":
                print("Scrimmage result:")
                print("  " + describe_match(final))
                break
        else:
            print("Still running — check the watch URL or list_matches later.")
    print(f"\nNext steps: improve the controller, upload a new version, then "
          f"enrol {bot_name} on the public ladder with the enrol_ladder tool.")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="FastMCP client example for the battle.training MCP server."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    ladder = sub.add_parser("ladder", help="show the public ladder")
    ladder.add_argument("--bot", help="also show this bot's standing")
    ladder.add_argument("--top", type=int, default=10, help="rows to show (default 10)")

    bot = sub.add_parser("bot", help="show one bot and its recent matches")
    bot.add_argument("name")

    match = sub.add_parser("match", help="show one match in detail")
    match.add_argument("id")

    sub.add_parser("live", help="show matches running now")

    enter = sub.add_parser("enter", help="create a bot and scrimmage it (needs a key)")
    enter.add_argument("--bot-name", required=True)
    enter.add_argument("--handle", help="create a free account with this handle first")
    enter.add_argument("--email", help="optional account email")
    return parser


async def run(args: argparse.Namespace) -> None:
    async with Client(SERVER_URL) as client:
        tools = await client.list_tools()
        print(f"Connected to {SERVER_URL} — {len(tools)} tools available.\n")
        if args.command == "ladder":
            await cmd_ladder(client, args.bot, args.top)
        elif args.command == "bot":
            await cmd_bot(client, args.name)
        elif args.command == "match":
            await cmd_match(client, args.id)
        elif args.command == "live":
            await cmd_live(client)
        elif args.command == "enter":
            await cmd_enter(client, args.bot_name, args.handle, args.email)


def main() -> int:
    args = build_parser().parse_args()
    try:
        asyncio.run(run(args))
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
