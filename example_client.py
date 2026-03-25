"""
AI 2025-2026 AI Course By Shay Bushinsky

example_client.py  –  Minimal demo client for the Server2P chess relay server.
===================================================================
Usage:
    python example_client.py -w -p 8888      # connect as WHITE
    python example_client.py -b -p 8888      # connect as BLACK

Behaviour:
    WHITE  – plays e2e3, then resigns.
    BLACK  – waits for White's move, responds e7e6, then resigns.

Protocol summary (newline-framed TCP):
    1. Client connects and sends "OK"
    2. Server sends "Setup …"  → client replies "OK"
    3. Server sends "Time N"   → client replies "OK"
    4. Server sends "Begin" to WHITE only  → game loop starts
    5. Moves are 4-char strings like "e2e3" relayed between players
    6. Sending "exit" = resignation
    7. After the game the server sends "GameOver …" then "Reset"
       → client replies "Ready" (needed for multi-game / tournament mode)
"""

import argparse
import socket
import sys


# ── helpers ──────────────────────────────────────────────────────

def send_msg(sock: socket.socket, msg: str) -> None:
    """Send a newline-terminated message."""
    data = (msg + "\n").encode()
    sock.sendall(data)
    print(f"  >>> {msg}")


def recv_msg(sock: socket.socket) -> str:
    """Receive one newline-terminated message (blocking)."""
    buf = b""
    while True:
        ch = sock.recv(1)
        if not ch:
            raise ConnectionError("Server closed the connection")
        if ch == b"\n":
            break
        buf += ch
    msg = buf.decode().strip()
    print(f"  <<< {msg}")
    return msg


def recv_game_msg(sock: socket.socket) -> str:
    """
    Receive the next *game* message, transparently handling server
    control messages that can arrive at any time:
      - "TournamentAccepted N"  → just log it
      - "Reset"                 → reply "Ready" (round barrier)
    Returns the first non-control message (a move, Begin, GameOver, exit …).
    """
    while True:
        msg = recv_msg(sock)
        if msg.startswith("TournamentAccepted"):
            print(f"[server control: {msg}]")
            continue
        if msg == "Reset":
            send_msg(sock, "Ready")
            print("[reset/ready – waiting for next round]")
            continue
        return msg


# ── handshake ────────────────────────────────────────────────────

def do_handshake(sock: socket.socket) -> None:
    """
    Perform the 3-step handshake the server expects from every client.
        Client  →  "OK"
        Server  →  "Setup Wa2 Wb2 … Bh7"   Client  →  "OK"
        Server  →  "Time 30"                Client  →  "OK"
    """
    # Step 1 – announce readiness
    send_msg(sock, "OK")

    # Step 2 – receive board setup, acknowledge
    setup = recv_msg(sock)          # e.g. "Setup Wa2 Wb2 … Bh7"
    send_msg(sock, "OK")

    # Step 3 – receive time control, acknowledge
    time_msg = recv_msg(sock)       # e.g. "Time 30"
    send_msg(sock, "OK")

    print("[handshake complete]")


# ── game logic ───────────────────────────────────────────────────

def play_as_white(sock: socket.socket) -> None:
    """WHITE: receive 'Begin', play e2e3, then resign."""

    msg = recv_game_msg(sock)       # "Begin" (skips any control msgs)
    assert msg == "Begin", f"Expected 'Begin', got '{msg}'"

    # Make our one move
    send_msg(sock, "e2e3")

    # Wait for Black's reply (the server relays it to us)
    opponent_move = recv_game_msg(sock)  # e.g. "e7e6" or could be "exit"
    print(f"[opponent played: {opponent_move}]")

    # Resign
    send_msg(sock, "exit")

    # Server will send GameOver to both sides
    gameover = recv_game_msg(sock)  # e.g. "GameOver BLACK plies=2"
    print(f"[game over: {gameover}]")


def play_as_black(sock: socket.socket) -> None:
    """BLACK: wait for White's move, respond e7e6, then resign."""

    # The server relays White's move to us
    opponent_move = recv_game_msg(sock)  # e.g. "e2e3"
    print(f"[opponent played: {opponent_move}]")

    # Make our one move
    send_msg(sock, "e7e6")

    # Wait for White's next action (could be a move or "exit")
    msg = recv_game_msg(sock)
    if msg.startswith("GameOver"):
        # White resigned before we needed to; game already ended
        print(f"[game over: {msg}]")
        return

    print(f"[opponent played: {msg}]")

    # Our turn – resign
    send_msg(sock, "exit")

    gameover = recv_game_msg(sock)  # "GameOver …"
    print(f"[game over: {gameover}]")


# ── post-game sync (needed for tournament / endless mode) ────────

def post_game_sync(sock: socket.socket) -> None:
    """
    After GameOver the server sends "Reset".
    recv_game_msg handles this automatically (replies "Ready"),
    so we just need to trigger one more read to consume it.
    If the server already closed, we catch the error gracefully.
    """
    try:
        recv_game_msg(sock)  # will handle Reset→Ready internally
    except ConnectionError:
        pass  # server may close after single game


# ── main ─────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Demo chess client for Server2P")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-w", action="store_true", help="Play as WHITE")
    group.add_argument("-b", action="store_true", help="Play as BLACK")
    parser.add_argument("-p", "--port", type=int, required=True,
                        help="Server port to connect to")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Server host (default: 127.0.0.1)")
    args = parser.parse_args()

    side = "WHITE" if args.w else "BLACK"
    print(f"=== Example Client  |  side={side}  "
          f"|  server={args.host}:{args.port} ===\n")

    # Connect
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((args.host, args.port))
    print(f"[connected to {args.host}:{args.port}]")

    try:
        do_handshake(sock)

        if args.w:
            play_as_white(sock)
        else:
            play_as_black(sock)

        # Keep connection alive for post-game Reset/Ready exchange
        post_game_sync(sock)

    except ConnectionError as e:
        print(f"[connection lost: {e}]")
    finally:
        sock.close()
        print("[socket closed]")


if __name__ == "__main__":
    main()
