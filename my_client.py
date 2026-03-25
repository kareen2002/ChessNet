"""
AI 2025-2026 AI Course By Shay Bushinsky

Single-file client that:
- speaks Server2P protocol (OK / Setup / Time / Begin / moves / GameOver / Reset->Ready)
- keeps your board as {"W": set(), "B": set()}
- runs a real engine: evaluate + negamax(alpha-beta) + iterative deepening
- supports pawn moves: forward 1, forward 2 (double-step), diagonal captures, en-passant

Run:
  python my_client.py -w -p 9999
  python my_client.py -b -p 9999
"""

import argparse
import socket
import time

FILES = "abcdefgh"
INF = 10**9
global tournament

# ── protocol helpers ─────────────────────────────────────────────

def send_msg(sock: socket.socket, msg: str) -> None:
    data = (msg + "\n").encode("utf-8")
    sock.sendall(data)
    print(f"  >>> {msg}")

def recv_msg(sock: socket.socket) -> str:
    buf = b""
    while True:
        ch = sock.recv(1)
        if not ch:
            raise ConnectionError("Server closed the connection")
        if ch == b"\n":
            break
        buf += ch
    msg = buf.decode("utf-8").strip()
    print(f"  <<< {msg}")
    return msg

def recv_game_msg(sock: socket.socket) -> str:
    global tournament
    """
    Receive the next game message and handle control messages:
      - TournamentAccepted ... : ignore
      - Reset : reply Ready, return "Reset" so caller can reset its local state
    """
    while True:
        msg = recv_msg(sock)
        if msg.startswith("TournamentAccepted"):
            print(f"[server control: {msg}]")
            tournament = int(msg.split()[1])
            continue
        if msg == "Reset":
            send_msg(sock, "Ready")
            print("[reset/ready]")
            return "Reset"
        return msg

# ── board helpers ────────────────────────────────────────────────

def parse_setup_to_board(setup_line: str):
    # "Setup Wa2 Wb2 ... Bh7"
    parts = setup_line.split()
    assert parts[0] == "Setup"
    board = {"W": set(), "B": set()}
    for tok in parts[1:]:
        color = tok[0]   # W/B
        sq = tok[1:]     # a2
        board[color].add(sq)
    return board

def square_to_xy(sq: str):
    x = FILES.index(sq[0])
    y = int(sq[1]) - 1
    return x, y

def xy_to_square(x: int, y: int):
    return FILES[x] + str(y + 1)

def is_occ(board, sq: str) -> bool:
    return sq in board["W"] or sq in board["B"]

def file_of(sq: str) -> int:
    return FILES.index(sq[0])

def rank_of(sq: str) -> int:
    return int(sq[1]) - 1

# ── State + engine core ──────────────────────────────────────────



TT = {}  # hash -> (depth, score, flag, best_move)
EXACT, LOWER, UPPER = 0, 1, 2 


class State:
    def __init__(self, board, white_to_move=True, en_passant_sq=None):
        self.board = {"W": set(board["W"]), "B": set(board["B"])}
        self.white_to_move = white_to_move
        self.en_passant_sq = en_passant_sq


import random
random.seed(0)

Z_PIECE = {"W": [[random.getrandbits(64) for _ in range(8)] for _ in range(8)],
           "B": [[random.getrandbits(64) for _ in range(8)] for _ in range(8)]}
Z_TURN = random.getrandbits(64)
Z_EP_FILE = [random.getrandbits(64) for _ in range(8)]  # מספיק file ל-EP

def zobrist(st: State) -> int:
    h = 0
    for c in ("W", "B"):
        for sq in st.board[c]:
            x, y = square_to_xy(sq)
            h ^= Z_PIECE[c][x][y]
    if st.white_to_move:
        h ^= Z_TURN
    if st.en_passant_sq is not None:
        h ^= Z_EP_FILE[file_of(st.en_passant_sq)]
    return h

def isWinningState(st: State) -> bool:
    # White pawn on 8th rank (rank index 7)
    for sq in st.board["W"]:
        if rank_of(sq) == 7:
            return True , "W"

    # Black pawn on 1st rank (rank index 0)
    for sq in st.board["B"]:
        if rank_of(sq) == 0:
            return True,"B"

    return False,None

def is_passed_pawn(sq: str, st: State, is_white: bool) -> bool:
    f = file_of(sq)
    r = rank_of(sq)
    enemy = st.board["B"] if is_white else st.board["W"]

    for esq in enemy:
        ef = file_of(esq)
        er = rank_of(esq)
        if abs(ef - f) <= 1:
            if is_white and er > r:
                return False
            if (not is_white) and er < r:
                return False
    return True

WIN_SCORE = 1_000_000


def evaluate(st: State) -> int:
    
    material = 0
    advancement = 0
    wpassed = 0
    passed = 0

    if st.white_to_move:
        # white pawns
        for sq in st.board["W"]:
            # rankOf(sq) -> y coordinate (0..7)
            advancement += rank_of(sq)
        # black pawns
        for sq in st.board["B"]:
            advancement -= (7 - rank_of(sq))
        material = len(st.board["W"]) - len(st.board["B"])
    else:
        # white pawns
        for sq in st.board["W"]:
            # rankOf(sq) -> y coordinate (0..7)
            advancement -= rank_of(sq)
        # black pawns
        for sq in st.board["B"]:
            advancement += (7 - rank_of(sq))
        material = len(st.board["B"]) - len(st.board["W"])

    for sq in st.board["W"]:
        if is_passed_pawn(sq, st, True):
            wpassed += 1
    for sq in st.board["B"]:
        if is_passed_pawn(sq, st, False):
            wpassed -= 1
    if st.white_to_move:
        passed = wpassed
    else:
        passed = -wpassed

    return 100 * material + 50 * passed + 10 * advancement


def generate_moves_state(st: State):
    moves = []
    side = "W" if st.white_to_move else "B"
    enemy_side = "B" if side == "W" else "W"
    my = st.board[side]
    enemy = st.board[enemy_side]

    direction = 1 if side == "W" else -1
    start_rank = 1 if side == "W" else 6

    for src in my:
        x, y = square_to_xy(src)

        # forward 1
        ny = y + direction
        if 0 <= ny <= 7:
            dst = xy_to_square(x, ny)
            if not is_occ(st.board, dst):
                moves.append(src + dst)

                # forward 2
                if y == start_rank:
                    ny2 = y + 2 * direction
                    if 0 <= ny2 <= 7:
                        dst2 = xy_to_square(x, ny2)
                        if not is_occ(st.board, dst2):
                            moves.append(src + dst2)

        # diagonal captures
        for df in (-1, 1):
            cx = x + df
            cy = y + direction
            if 0 <= cx <= 7 and 0 <= cy <= 7:
                cap_sq = xy_to_square(cx, cy)
                if cap_sq in enemy:
                    moves.append(src + cap_sq)

        # en-passant (as you had it)
        if st.en_passant_sq is not None:
            ep_x, ep_y = square_to_xy(st.en_passant_sq)
            if abs(x - ep_x) == 1 and ((side == "W" and y == 4) or (side == "B" and y == 3)):
                target_y = y + direction
                if 0 <= target_y <= 7:
                    target_sq = xy_to_square(ep_x, target_y)
                    moves.append(src + target_sq)

    return moves

def update_en_passant_after_move(move: str) -> str | None:
    src, dst = move[:2], move[2:]
    sx, sy = square_to_xy(src)
    dx, dy = square_to_xy(dst)
    if sx == dx and abs(dy - sy) == 2:
        mid_y = (sy + dy) // 2
        return xy_to_square(sx, mid_y)
    return None

def apply_move_state(st: State, move: str):
    side = "W" if st.white_to_move else "B"
    enemy = "B" if side == "W" else "W"
    src, dst = move[:2], move[2:]

    # detect EP capture
    is_ep = False
    if st.en_passant_sq is not None:
        sx, sy = square_to_xy(src)
        dx, dy = square_to_xy(dst)
        ex, ey = square_to_xy(st.en_passant_sq)
        direction = 1 if side == "W" else -1
        if abs(dx - sx) == 1 and (dy - sy) == direction and dx == ex:
            if not is_occ(st.board, dst):
                is_ep = True

    if is_ep:
        st.board[side].discard(src)
        st.board[side].add(dst)

        dx, dy = square_to_xy(dst)
        cap_y = dy - 1 if side == "W" else dy + 1
        if 0 <= cap_y <= 7:
            cap_sq = xy_to_square(dx, cap_y)
            st.board[enemy].discard(cap_sq)
    else:
        st.board[side].discard(src)
        st.board[side].add(dst)
        st.board[enemy].discard(dst)

    st.en_passant_sq = update_en_passant_after_move(move)
    st.white_to_move = not st.white_to_move


def negamax(st: State, depth: int, alpha: int, beta: int, deadline: float) -> int:

    # --- terminal check (כמו שהיה אצלך) ---
    iswin, winner = isWinningState(st)
    if iswin:
        return -WIN_SCORE

    # --- time cutoff ---
    if time.perf_counter() >= deadline:
        return evaluate(st)

    # --- depth cutoff ---
    if depth == 0:
        return evaluate(st)

    alpha_orig = alpha

    # --- TT probe ---
    key = zobrist(st)
    entry = TT.get(key)

    if entry is not None:
        tt_depth, tt_score, tt_flag, tt_move = entry

        if tt_depth >= depth:
            if tt_flag == EXACT:
                return tt_score
            elif tt_flag == LOWER:
                alpha = max(alpha, tt_score)
            elif tt_flag == UPPER:
                beta = min(beta, tt_score)

            if alpha >= beta:
                return tt_score

    # --- generate moves ---
    moves = generate_moves_state(st)
    if not moves:
        return -WIN_SCORE

    # --- move ordering: TT move first ---
    if entry is not None:
        tt_move = entry[3]
        if tt_move in moves:
            moves.remove(tt_move)
            moves.insert(0, tt_move)

    best = -INF
    best_move_found = moves[0]

    for mv in moves:

        if time.perf_counter() >= deadline:
            break

        nxt = State(st.board, st.white_to_move, st.en_passant_sq)
        apply_move_state(nxt, mv)

        score = -negamax(nxt, depth - 1, -beta, -alpha, deadline)

        if score > best:
            best = score
            best_move_found = mv

        if score > alpha:
            alpha = score

        if alpha >= beta:
            break

    # --- TT store ---
    flag = EXACT
    if best <= alpha_orig:
        flag = UPPER
    elif best >= beta:
        flag = LOWER

    TT[key] = (depth, best, flag, best_move_found)

    return best

def move_heuristic(st: State, move: str) -> int:
    src, dst = move[:2], move[2:]
    sx, sy = square_to_xy(src)
    dx, dy = square_to_xy(dst)
    side = "W" if st.white_to_move else "B"
    score = 0

    #Immediate win (promotion)
    if side == "W" and dy == 7:
        return WIN_SCORE
    if side == "B" and dy == 0:
        return WIN_SCORE


    # capture?
    if dst in st.board["W"] or dst in st.board["B"]:
        score += 100

    # en-passant?
    if st.en_passant_sq is not None:
        sx, sy = square_to_xy(src)
        dx, dy = square_to_xy(dst)
        ex, ey = square_to_xy(st.en_passant_sq)
        direction = 1 if st.white_to_move else -1
        if abs(dx - sx) == 1 and dy - sy == direction and dx == ex:
            score += 150

    # double-step
    sy = square_to_xy(src)[1]
    dy = square_to_xy(dst)[1]
    if abs(dy - sy) == 2:
        score += 10

    #Prefer pushing a passed pawn (cheap check)
    # (we check passed-ness at the source square; good enough for ordering)
    if is_passed_pawn(dst, st, side == "W"):
        score += 70
    
    #the higher the rank the higher the score
    if side == "W":
        score += sy * 10
    else:   
        score += (7-sy)*10

    # check if destination can be captured next move
    enemy = "B" if side == "W" else "W"

    for dx_offset in (-1, 1):
        ef = dx + dx_offset

        if side == "W":
            er = dy + 1      # black pawn would be here
        else:
            er = dy - 1      # white pawn would be here

        if 0 <= ef <= 7 and 0 <= er <= 7:
            to_check = xy_to_square(ef, er)
            if to_check in st.board[enemy]:
                score -= 50

    # check if THIS move allows enemy to capture your pawn by en-passant next move
    # (this can only happen if you just played a double-step)
    ep_sq = update_en_passant_after_move(move) 
    if ep_sq is not None:
        ep_x, ep_y = square_to_xy(ep_sq)

        # your pawn must have landed exactly one rank beyond the passed square
        if side == "W":
            # black captures en-passant from rank 4 (y=3) to ep_sq (y=2)
            enemy_rank = 3  # y=3
        else:
            # white captures en-passant from rank 5 (y=4) to ep_sq (y=5)
            enemy_rank = 4  # y=4

        for fx in (-1, 1):
            ex = ep_x + fx
            if 0 <= ex <= 7:
                enemy_sq = xy_to_square(ex, enemy_rank)
                if enemy_sq in st.board[enemy]:
                    score -= 50

    return score

def iterative_deepening(st: State, max_time_ms: int) -> str:
    deadline = time.perf_counter() + max(0.01, max_time_ms / 1000.0)
    best_move = "exit"
    depth = 1

    while time.perf_counter() < deadline:
        moves = generate_moves_state(st)
        moves.sort(key=lambda mv: move_heuristic(st, mv), reverse=True)
        if not moves:
            return "exit"

        best_score = -INF
        for mv in moves:
            nxt = State(st.board, st.white_to_move, st.en_passant_sq)
            apply_move_state(nxt, mv)
            iswin, winner = isWinningState(nxt)
            if iswin:
               return mv

            score = -negamax(nxt, depth - 1, -INF, INF, deadline)
            if time.perf_counter() >= deadline:
                break

            if score > best_score:
                best_score = score
                best_move = mv

        depth += 1
    print(f"[depth: {depth}]")
    return best_move

# ── handshake ────────────────────────────────────────────────────

def do_handshake(sock: socket.socket):
    send_msg(sock, "OK")

    setup = recv_msg(sock)
    board = parse_setup_to_board(setup)
    send_msg(sock, "OK")

    time_msg = recv_msg(sock)
    send_msg(sock, "OK")

    parts = time_msg.split()
    raw = int(parts[1]) if len(parts) > 1 else 1000
    time_ms = raw * 1000 if raw <= 120 else raw

    print("[handshake complete]")
    return board, time_ms

# ── game loop ────────────────────────────────────────────────────

def play(sock: socket.socket, initial_board, time_ms: int, my_side: str):

    remaining_ms = time_ms

    def budget_per_move(st: State, remaining: int) -> int:
        est_moves_left = 24
        b = remaining // est_moves_left
        return max(20, min(b, 1500)) 

    st = State(initial_board, white_to_move=True, en_passant_sq=None)

    while True:
        msg = recv_game_msg(sock)
        print(f"msg is {msg}")

        if msg == "Reset":
            st = State(initial_board, white_to_move=True, en_passant_sq=None)
            continue

        if msg.startswith("GameOver"):
            print(f"[game over: {msg}]")
            continue

        if msg == "exit":
            print("[opponent resigned]")
            continue

        if msg == "Begin":
            if my_side == "W":
                start = time.perf_counter()
                budget = budget_per_move(st, remaining_ms)
                mv = iterative_deepening(st, budget)
                elapsed = int((time.perf_counter() - start) * 1000)
                remaining_ms = max(0, remaining_ms - elapsed)
                send_msg(sock, mv)
                print("1")
                if mv != "exit":
                    print("2")
                    apply_move_state(st, mv)
                    print("3")
                    iswin, winner = isWinningState(st)
                    print("4")
                    if iswin:
                        send_msg(sock, "exit")
                        break

            continue

        # opponent move (4 chars)
        if len(msg) == 4 and msg[0].isalpha():
            apply_move_state(st, msg)  # IMPORTANT: apply opponent move msg
            iswin, winner = isWinningState(st)
            if iswin:
               break


            my_turn = (st.white_to_move and my_side == "W") or ((not st.white_to_move) and my_side == "B")
            if my_turn:
                start = time.perf_counter()
                budget = budget_per_move(st, remaining_ms)
                mv = iterative_deepening(st, budget)
                elapsed = int((time.perf_counter() - start) * 1000)
                remaining_ms = max(0, remaining_ms - elapsed)
                send_msg(sock, mv)
                if mv != "exit":
                    apply_move_state(st, mv)
                    iswin, winner = isWinningState(st)
                    if iswin:
                        send_msg(sock, "exit")
                        break
                        

            continue

        print(f"[info: {msg}]")

# ── main ─────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Server2P pawn-chess client (negamax + iterative deepening)")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-w", action="store_true", help="Play as WHITE")
    group.add_argument("-b", action="store_true", help="Play as BLACK")
    parser.add_argument("-p", "--port", type=int, required=True, help="Server port")
    parser.add_argument("--host", default="127.0.0.1", help="Server host")
    args = parser.parse_args()

    my_side = "W" if args.w else "B"
    print(f"=== Client | side={'WHITE' if my_side=='W' else 'BLACK'} | server={args.host}:{args.port} ===\n")

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((args.host, args.port))
    print(f"[connected to {args.host}:{args.port}]")
    try:   
      board, time_ms = do_handshake(sock)
      msg = recv_game_msg(sock) 
      t = tournament
      while(t > 0):
         play(sock, board, time_ms, my_side)
         if my_side=="W":
           my_side="B"
         else:
           my_side="W"
         t-=1
    except ConnectionError as e:
        print(f"[connection lost: {e}]")
    finally:
        sock.close()
        print("[socket closed]")

if __name__ == "__main__":
    main()
