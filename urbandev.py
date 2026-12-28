"""Grow Island 1, build its site and show it on a local web page. Nothing here goes online."""
import argparse
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
# The plan of Island 1 used in the report.
ISLAND_1 = '6f6860a929477699a77a8cefe4e87b9b6c50e1f920fc3ef52b6c4216dfcc05d5'


def run(*args):
    print('+ python', *args, flush=True)
    subprocess.run([sys.executable, '-B', '-X', 'utf8', *args], cwd=ROOT, check=True)


def build(dest):
    dest.mkdir(parents=True, exist_ok=False)
    city = dest / 'city.json'
    terrain = dest / 'landscape'
    base = dest / 'build'
    run('-m', 'island_harness', 'demo', '--seed', '812', '--out', dest)
    if sha256(city.read_bytes()).hexdigest() != ISLAND_1:
        raise SystemExit('The generated city differs from Island 1 of the report.')
    run('-m', 'island_harness.terrain', '--city', city, '--out', terrain)
    run('-m', 'island_harness.grading', '--terrain', terrain, '--out', base/'ground')
    run('-m', 'island_harness.watershed', '--city', city, '--out', base/'drainage.json')
    run('-m', 'island_harness.site', terrain, base, base/'site')
    shutil.copytree(ROOT/'web', dest/'public')
    run('-m', 'island_harness.export', dest, dest/'public/api/islands/812/town',
        '--planning', base/'site/planning.json')
    print('Site meshes:', base/'site')
    print('Web preview ready. Run the serve command with the same output directory.')


def preview(dest, port):
    public = dest/'public'
    if not (public/'api/islands/812/town/media.json').is_file():
        raise SystemExit('Run demo first with the same --out directory.')
    handler = partial(SimpleHTTPRequestHandler, directory=str(public))
    with ThreadingHTTPServer(('127.0.0.1', port), handler) as server:
        print(f'http://127.0.0.1:{server.server_port}/pipelines/island/812/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('demo', 'serve', 'test'))
    parser.add_argument('--out', type=Path, default=ROOT/'.local/demo')
    parser.add_argument('--port', type=int, default=18841)
    args = parser.parse_args()
    if not __debug__:
        parser.error('Checks require Python assertions. Omit -O and PYTHONOPTIMIZE.')
    if args.action == 'demo':
        build(args.out.resolve())
    elif args.action == 'serve':
        preview(args.out.resolve(), args.port)
    else:
        run('-m', 'unittest', 'discover', '-s', 'tests', '-v')


if __name__ == '__main__':
    main()
