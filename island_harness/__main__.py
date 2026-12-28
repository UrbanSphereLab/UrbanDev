"""Run with python -m island_harness. All default operations are offline."""
import argparse
import json
from pathlib import Path

from .evaluate import Direct, digest, encode, evaluate, save
from .game import Game
from .land import generate


def example_models():
    return {f'{name}-{i+1:02d}':name for i,name in enumerate(
        (['balanced','trade','passive'] * 4)[:11])}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('stage', choices=['build','tasks','baseline','live','replay','demo'])
    cli.add_argument('--out', required=True, type=Path)
    cli.add_argument('--seed', type=int, default=812)
    cli.add_argument('--routes', type=Path, help='JSON object of display names to model routes')
    cli.add_argument('--base-url', help='OpenAI-compatible API root, including /v1')
    cli.add_argument('--rounds', type=int, default=12)
    cli.add_argument('--limit', type=int, default=0, help='Maximum POST count')
    args = cli.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    city_file = out/'city.json'
    if args.stage in ('demo','build'):
        if city_file.exists():
            cli.error('Choose a fresh directory to avoid overwriting a city')
        city = generate(args.seed)
        save(city_file, city)
        print(len(city['lots']), 'buildings in', city['months'], 'months')
        if args.stage == 'build':
            return
    city = json.loads(city_file.read_bytes())
    if args.stage in ('demo','tasks'):
        probe = Game(city, ['a','b'], seed=city['seed'], rounds=args.rounds)
        save(out/'tasks.json',dict(cityHash=digest(encode(city)), markets=probe.report()['markets'],
                                   sample=probe.observe('a')))
        if args.stage == 'tasks':
            return
    if args.stage in ('demo','baseline'):
        policies = example_models()
        evaluate(city, policies, out/'offline', policies=policies, rounds=args.rounds)
    elif args.stage == 'live':
        if not args.base_url or not args.routes:
            cli.error('live requires --base-url, --routes and --limit')
        routes = json.loads(args.routes.read_bytes())
        if not isinstance(routes,dict) or len(set(routes.values())) != len(routes):
            cli.error('one unique route per team')
        evaluate(city, routes, out/'match', provider=Direct(args.base_url),
                 limit=args.limit, rounds=args.rounds)
    else:
        root = out/'match'
        meta = json.loads((root/'manifest.json').read_bytes())
        report = evaluate(city,meta['routes'],root,rounds=meta['rounds'],seats=meta['seats'],replay=True)
        archived = json.loads((root/'report.json').read_bytes())
        if not all(archived[k] == v for k,v in report.items()):
            raise ValueError('replay mismatch')
        print('Reproduced settlement and events without network access.')


if __name__ == '__main__':
    main()
