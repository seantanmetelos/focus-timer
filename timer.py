#!/usr/bin/env python3
"""Focus Timer — a Pomodoro timer for the terminal. No dependencies."""

import time
import sys
import os
import json
from datetime import date, datetime
from pathlib import Path

# ── Platform keyboard input ──────────────────────────────────────────────────

if sys.platform == 'win32':
    import msvcrt

    def _enable_ansi():
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleMode(kernel32.GetStdHandle(-11), 7)

    def get_key():
        if msvcrt.kbhit():
            ch = msvcrt.getch()
            return ch.decode('utf-8', errors='ignore').lower()
        return None
else:
    import select, tty, termios

    def _enable_ansi():
        pass

    def get_key():
        if select.select([sys.stdin], [], [], 0)[0]:
            old = termios.tcgetattr(sys.stdin)
            try:
                tty.setraw(sys.stdin.fileno())
                return sys.stdin.read(1).lower()
            finally:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old)
        return None

# ── ANSI helpers ─────────────────────────────────────────────────────────────

R  = '\033[91m'   # red
G  = '\033[92m'   # green
Y  = '\033[93m'   # yellow
B  = '\033[94m'   # blue
C  = '\033[96m'   # cyan
BD = '\033[1m'    # bold
DM = '\033[2m'    # dim
RS = '\033[0m'    # reset

def clear():
    print('\033[H\033[J', end='', flush=True)

# ── Config ───────────────────────────────────────────────────────────────────

WORK_MIN        = 25
SHORT_BREAK_MIN = 5
LONG_BREAK_MIN  = 15
LONG_EVERY      = 4   # long break after every N work sessions

LOG_FILE = Path(__file__).parent / 'sessions.json'

# ── States ───────────────────────────────────────────────────────────────────

IDLE  = 'idle'
WORK  = 'work'
SHORT = 'short_break'
LONG  = 'long_break'

LABELS = {
    IDLE:  'READY',
    WORK:  'FOCUS',
    SHORT: 'SHORT BREAK',
    LONG:  'LONG BREAK',
}

COLORS = {
    IDLE:  C,
    WORK:  G,
    SHORT: B,
    LONG:  B,
}

# ── Session log ───────────────────────────────────────────────────────────────

def load_log():
    if LOG_FILE.exists():
        try:
            return json.loads(LOG_FILE.read_text())
        except Exception:
            pass
    return []

def save_log(log):
    LOG_FILE.write_text(json.dumps(log, indent=2))

def append_session(log, duration_min):
    log.append({
        'date': date.today().isoformat(),
        'time': datetime.now().strftime('%H:%M'),
        'minutes': duration_min,
    })
    save_log(log)

def today_stats(log):
    today = date.today().isoformat()
    sessions = [s for s in log if s['date'] == today]
    return len(sessions), sum(s['minutes'] for s in sessions)

# ── Rendering ─────────────────────────────────────────────────────────────────

BAR_WIDTH = 32

def progress_bar(elapsed, total, color):
    filled = int(BAR_WIDTH * elapsed / total) if total else 0
    bar = '█' * filled + '░' * (BAR_WIDTH - filled)
    return f'{color}[{bar}]{RS}'

def fmt_time(seconds):
    m, s = divmod(max(0, seconds), 60)
    return f'{m:02d}:{s:02d}'

def render(state, paused, remaining, total_secs, sessions_done, log):
    clear()
    color = COLORS[state]
    label = LABELS[state]
    n_sessions, total_min = today_stats(log)

    # Header
    print(f'\n  {BD}🍅 Focus Timer{RS}')
    print(f'  {DM}Today: {n_sessions} sessions · {total_min} min focused{RS}\n')

    # Mode badge
    badge = f'{label}  ·  {"PAUSED" if paused else ""}' if paused else label
    print(f'  {color}{BD}◉  {badge}{RS}')

    # Session counter
    pos = sessions_done % LONG_EVERY
    dots = '●' * pos + '○' * (LONG_EVERY - pos)
    print(f'  {DM}Session #{sessions_done + 1}   {dots} → long break{RS}\n')

    # Big clock
    print(f'  {color}{BD}    {fmt_time(remaining)}{RS}\n')

    # Progress bar
    elapsed = total_secs - remaining
    print(f'  {progress_bar(elapsed, total_secs, color)}\n')

    # Controls
    if state == IDLE:
        print(f'  {DM}[s] Start   [d] Daily summary   [q] Quit{RS}')
    elif paused:
        print(f'  {DM}[r] Resume   [n] Skip   [q] Quit{RS}')
    else:
        print(f'  {DM}[p] Pause   [n] Skip   [q] Quit{RS}')

def show_summary(log):
    clear()
    today = date.today().isoformat()
    sessions = [s for s in log if s['date'] == today]

    print(f'\n  {BD}📊 Daily Summary — {today}{RS}\n')

    if not sessions:
        print(f'  {DM}No sessions yet today. Press [s] to start one!{RS}')
    else:
        total = sum(s['minutes'] for s in sessions)
        hrs = total / 60
        print(f'  Sessions completed : {BD}{len(sessions)}{RS}')
        print(f'  Total focus time   : {BD}{total} min{RS}  ({hrs:.1f} h)\n')
        for s in sessions:
            print(f'  {DM}  {s["time"]}  ·  {s["minutes"]} min{RS}')

    print(f'\n  {DM}Press any key to go back...{RS}')
    while get_key() is None:
        time.sleep(0.05)

# ── Main loop ─────────────────────────────────────────────────────────────────

def duration_for(state):
    return {WORK: WORK_MIN, SHORT: SHORT_BREAK_MIN, LONG: LONG_BREAK_MIN}.get(state, WORK_MIN) * 60

def run():
    _enable_ansi()

    log             = load_log()
    state           = IDLE
    paused          = False
    sessions_done   = 0
    total_secs      = WORK_MIN * 60
    remaining       = total_secs
    segment_start   = None   # monotonic time when current unpaused segment began
    segment_base    = total_secs  # remaining seconds at the start of that segment
    running         = True
    last_render     = -1.0   # force first render immediately

    def start_phase(new_state):
        nonlocal state, total_secs, remaining, segment_start, segment_base, paused
        state         = new_state
        total_secs    = duration_for(new_state)
        remaining     = total_secs
        segment_base  = total_secs
        segment_start = time.monotonic()
        paused        = False

    def do_pause():
        nonlocal paused, segment_base, segment_start
        paused        = True
        segment_base  = remaining   # freeze here
        segment_start = None

    def do_resume():
        nonlocal paused, segment_start
        paused        = False
        segment_start = time.monotonic()

    while running:
        now = time.monotonic()

        # ── Recompute remaining from wall clock (avoids drift) ────────────────
        if state != IDLE and not paused and segment_start is not None:
            remaining = segment_base - int(now - segment_start)
            if remaining <= 0:
                remaining = 0
                print('\a', end='', flush=True)
                if state == WORK:
                    sessions_done += 1
                    append_session(log, WORK_MIN)
                    start_phase(LONG if sessions_done % LONG_EVERY == 0 else SHORT)
                else:
                    start_phase(WORK)

        # ── Render at 1 Hz (or immediately after a key action) ────────────────
        if now - last_render >= 1.0:
            render(state, paused, remaining, total_secs, sessions_done, log)
            last_render = now

        # ── Non-blocking key check ────────────────────────────────────────────
        key = get_key()
        if key:
            if key == 'q':
                running = False

            elif key == 's' and state == IDLE:
                start_phase(WORK)
                last_render = -1.0

            elif key == 'p' and state != IDLE and not paused:
                do_pause()
                last_render = -1.0

            elif key == 'r' and paused:
                do_resume()
                last_render = -1.0

            elif key == 'n' and state != IDLE:
                if state == WORK:
                    sessions_done += 1
                    start_phase(LONG if sessions_done % LONG_EVERY == 0 else SHORT)
                else:
                    start_phase(WORK)
                last_render = -1.0

            elif key == 'd' and state == IDLE:
                show_summary(log)
                last_render = -1.0

        time.sleep(0.05)   # 20 Hz poll; renders happen at 1 Hz

    clear()
    _, total_min = today_stats(log)
    print(f'\n  {BD}Goodbye! You focused for {total_min} min today. Keep it up. 🍅{RS}\n')

if __name__ == '__main__':
    run()
