"""Isolate game source failures without bypassing publication/integrity checks."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

GAMES = frozenset(('genshin', 'wuwa', 'hsr', 'zzz', 'nte', 'endfield', 'silverpalace', 'arknights'))
FILES = ('events.json', 'labels_ja.json', 'versions_ja.json')
MAX_SOURCE_SECONDS = 120
WIKI_DEFERRED = 75
WUWA_WIKI_RUNNER = Path('games/wuwa/wuwa_wiki_runner_v46.py')
WIKI_DEFER_SOURCES = {
    'wuwa': (WUWA_WIKI_RUNNER,),
    'hsr': (Path('games/hsr/wiki_hsr_import.py'), Path('games/hsr/wiki_hsr_gacha.py')),
}


def state_path():
    return Path(os.environ['RUNNER_TEMP']) / 'calendar-source-health.json'


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        f.write(data)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def output_json(path, data):
    atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode())


def load_state(path):
    return json.loads(path.read_text(encoding='utf-8'))


def init(root, state):
    baseline = {name: json.loads((root / name).read_bytes()) for name in FILES}
    output_json(state, {'baseline': baseline, 'failed': {}, 'wiki_held': []})


def note_failure(state, game, source):
    if game not in GAMES:
        raise ValueError('Unknown source game')
    status = load_state(state)
    status['failed'].setdefault(game, [])
    if source not in status['failed'][game]:
        status['failed'][game].append(source)
    output_json(state, status)
    print(f'::warning title=Calendar source paused::{game} source failed; keeping previous game data.',
          flush=True)


def run_source(root, state, game, command, timeout=MAX_SOURCE_SECONDS):
    if game in load_state(state)['failed']:
        print(f'Calendar source skipped: {game} already paused for this run.', flush=True)
        return False
    snapshot = {name: (root / name).read_bytes() for name in FILES}
    with subprocess.Popen(command, cwd=root, start_new_session=os.name == 'posix',
                          env={**os.environ, 'CALENDAR_ISOLATED_SOURCE': '1'}) as proc:
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Importers can spawn child readers; none may write after rollback.
            if os.name == 'posix':
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()
            proc.wait()
            rc = 124
    # Do not mask local/environment failures to start the reviewed command.
    if rc == 0:
        return True
    # Rate limiting is a narrowly scoped, validated no-write defer, not a
    # whole-game failure. Keep earlier official imports and allow later sources.
    if (rc == WIKI_DEFERRED and len(command) > 1
            and (root / command[1]).resolve() in
                {(root / path).resolve() for path in WIKI_DEFER_SOURCES.get(game, ())}
            and '--official-only' not in command[2:]
            and all((root / name).is_file() and (root / name).read_bytes() == data
                    for name, data in snapshot.items())):
        status = load_state(state)
        held = status.setdefault('wiki_held', [])
        if game not in held:
            held.append(game)
        output_json(state, status)
        print(f'::warning title=Calendar Wiki deferred::{game} Wiki access restricted; official updates retained.', flush=True)
        return True
    for name, data in snapshot.items():
        p = root / name
        if not p.exists() or p.read_bytes() != data:
            atomic_write(p, data)
    note_failure(state, game, Path(command[1]).name if len(command) > 1 else 'import')
    return False


def freeze_failed_games(root, state):
    saved = load_state(state)
    stopped = set(saved['failed'])
    if stopped:
        for name in FILES:
            path = root / name
            old, current = saved['baseline'][name], json.loads(path.read_bytes())
            if name == 'events.json':
                if not isinstance(old, list) or not isinstance(current, list):
                    raise ValueError('Invalid calendar event format; refusing to continue')
                merged = [row for row in current if row['game'] not in stopped]
                merged.extend(row for row in old if row['game'] in stopped)
                merged.sort(key=lambda row: (row['start'], row['game'], row['name']))
            else:
                if not isinstance(old, dict) or not isinstance(current, dict):
                    raise ValueError('Invalid calendar metadata format; refusing to continue')
                merged = dict(current)
                for game in sorted(stopped):
                    if game in old:
                        merged[game] = old[game]
                    else:
                        merged.pop(game, None)
            if merged != current:
                output_json(path, merged)
    # Publish only coarse status (no command output, URLs or private details).
    # The same payload may go unchanged for days and must not force a deploy.
    payload = {'schema': 1, 'stopped_games': sorted(stopped)}
    # A supplemental gacha collector must not roll back unrelated events.
    # Report held gacha sources separately from whole-game failures.
    gacha_report = state.parent / 'official-gacha-report.json'
    gacha_wiki_held=set()
    if gacha_report.is_file():
        report = json.loads(gacha_report.read_text(encoding='utf-8'))
        held = sorted(game for game, entry in report.get('games', {}).items()
                      if game in GAMES and isinstance(entry, dict)
                      and entry.get('status') == 'held' and game not in stopped)
        if held:
            payload['gacha_stopped_games'] = held
        ark=report.get('games',{}).get('arknights',{})
        if isinstance(ark,dict) and ark.get('wiki_status')=='held':
            gacha_wiki_held.add('arknights')
    wiki_held = sorted(((set(saved.get('wiki_held', [])) | gacha_wiki_held) & GAMES) - stopped)
    if wiki_held:
        payload['wiki_stopped_games'] = wiki_held
    path = root / 'update_status.json'
    if not path.exists() or json.loads(path.read_bytes()) != payload:
        output_json(path, payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('init')
    sub.add_parser('freeze')
    source = sub.add_parser('run')
    source.add_argument('game', choices=sorted(GAMES))
    source.add_argument('script')
    source.add_argument('args', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root, state = Path.cwd(), state_path()
    if args.action == 'init':
        init(root, state)
    elif args.action == 'freeze':
        freeze_failed_games(root, state)
    else:
        # Workflow may opt in only game-specific Python source scripts.
        script = (root / args.script).resolve()
        if (not script.is_relative_to(root / 'games' / args.game)
                or not script.is_file() or script.suffix != '.py'):
            parser.error('expected a Python source script in the selected game folder')
        run_source(root, state, args.game, [sys.executable, str(script), *args.args])


if __name__ == '__main__':
    main()
