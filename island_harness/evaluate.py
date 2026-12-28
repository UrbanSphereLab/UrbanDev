"""Bounded synchronous turns. Network, decisions and scores are separate."""
import hashlib
import json
import os
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_bytes(encode(data))
    tmp.replace(path)


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError('duplicate key')
        result[k] = v
    return result


def prompt(obs, route):
    task = ('You control one team of residents in a shared coastal city. Choose one action '
            'independently for EACH listed resident. Coordinate across districts, manage '
            'risk, fulfill commitments and protect the city. Other teams act simultaneously. '
            'Only use the supplied legal menus. Return just one JSON object mapping ALL '
            'listed resident ids to ZERO-based integer menu indices, no other fields or prose.\n')
    return encode(dict(model=route, messages=[dict(role='user', content=task+encode({'rules':obs['rules'],**obs}).decode())],
                       max_tokens=1600))


def choices(result, obs, route):
    if result.get('model', '').split('/')[-1] != route.split('/')[-1]:
        raise ValueError('unverified model')
    raw = result['choices'][0]['message']['content'].strip()
    match = re.fullmatch(r'```(?:json)?\s*(.*?)\s*```', raw, re.S | re.I)
    data = json.loads(match[1] if match else raw, object_pairs_hook=unique)
    allowed = {a['id']: len(a['menu']) for a in obs['agents']}
    if not isinstance(data, dict) or not data.keys() <= allowed.keys():
        raise ValueError('unknown seat')
    return {k:v for k,v in data.items() if type(v) is int and 0 <= v < allowed[k]}


class Direct:
    """OpenAI-compatible endpoint. Never redirect a bearer token."""
    def __init__(self, base):
        addr = urlsplit(base)
        if (addr.username or addr.password or not addr.hostname or addr.query or addr.fragment
                or not (addr.scheme == 'https' or
                        (addr.scheme == 'http' and addr.hostname in ('localhost','127.0.0.1','::1')))):
            raise ValueError('Use HTTPS or a local server')
        self.url = base.rstrip('/') + '/chat/completions'

    def __call__(self, route, body):
        class SameEndpoint(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None
        headers = {'Content-Type':'application/json'}
        if os.environ.get('ISLAND_API_KEY'):
            headers['Authorization'] = 'Bearer ' + os.environ['ISLAND_API_KEY']
        req = urllib.request.Request(self.url, body, headers)
        with urllib.request.build_opener(SameEndpoint).open(req, timeout=90) as res:
            raw = res.read(4_000_000)
            data = json.loads(raw)
            bill = {'http':res.status,'responseSha256':digest(raw)}
            usage = data.get('usage')
            if isinstance(usage, dict):
                for field in ('prompt_tokens','completion_tokens','total_tokens'):
                    if type(usage.get(field)) is int and usage[field] >= 0:
                        bill[field] = usage[field]
                detail = usage.get('prompt_tokens_details')
                if isinstance(detail, dict):
                    n = detail.get('cached_tokens')
                    if type(n) is int and 0 <= n <= bill.get('prompt_tokens',-1):
                        bill['cached_tokens'] = n
            return data, bill


def evaluate(city, routes, out, *, provider=None, rounds=12, seats=20, limit=0,
             policies=None, replay=False, workers=8):
    from .game import Game
    if not routes or not 1 <= rounds <= 72 or not 1 <= workers <= 32:
        raise ValueError('invalid dimensions')
    live = policies is None
    if live and not replay and (provider is None or not rounds*len(routes) <= limit):
        raise ValueError('explicit provider and sufficient request limit required')
    run = Game(city, list(routes), seats=seats, seed=city['seed'], rounds=rounds)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    meta = dict(city=digest(encode(city)), routes=routes, seats=seats, rounds=rounds,
                version=digest(Path(__file__).with_name('game.py').read_text(encoding='utf-8').encode()),
                policies=policies)
    stamp = out / 'manifest.json'
    if stamp.exists():
        if stamp.read_bytes() != encode(meta):
            raise ValueError('use a fresh output directory for changed inputs')
    elif replay:
        raise ValueError('no recorded game')
    else:
        with stamp.open('xb') as stream:
            stream.write(encode(meta))
    receipts = []

    def decide(item):
        ix, (model, route) = item
        obs = run.observe(model)
        body = prompt(obs, route)
        sig = digest(body)
        file = out / f'{turn:03d}-{ix:03d}.json'
        if file.exists():
            row = json.loads(file.read_bytes())
            if row['request'] != sig or 'actions' not in row:
                raise ValueError('unresolved or incompatible request, refusing to rebill')
            return model, row
        if replay:
            raise ValueError('missing receipt')
        row = dict(model=model, turn=turn, request=sig)
        with file.open('xb') as stream:
            stream.write(encode(row))
        try:
            data, bill = provider(route, body)
            row['bill'] = {k:bill[k] for k in ('http','usd','responseSha256','category','prompt_tokens','completion_tokens','cached_tokens','total_tokens') if k in bill}
            row['actions'] = choices(data, obs, route)
        except Exception as exc:
            row.update(error=type(exc).__name__, actions={})
        save(file, row)
        return model, row

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for turn in range(1, rounds+1):
            if (out/'STOP').exists() and not replay:
                break
            if live:
                rows = dict(pool.map(decide, enumerate(routes.items())))
                receipts.extend(rows.values())
                actions = {m:r['actions'] for m,r in rows.items()}
            else:
                actions = {m:run.baseline(m,policies[m]) for m in routes}
            run.step(actions)
            report = run.report()
            report.update(modelEvidence=live, cityHash=meta['city'], requests=len(receipts),
                          responses=sum(bool(r['actions']) for r in receipts))
            if not replay:
                save(out/'report.json', report)
                print('round', turn, 'valid', sum(len(a) for a in actions.values()),
                      'of', seats*len(routes), flush=True)
            if live and (not any(actions.values()) or any(
                    row.get("bill", {}).get("category") == "global-budget" for row in rows.values())):
                break
    return run.report()
