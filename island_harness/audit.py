"""Check a finished city against its own ground: slopes, foundations, entrances and overlaps.

The audit reads only the final roads and lots, so it can judge a plan from any source.
Run: python -m island_harness.audit CITY.json"""

from collections import Counter, defaultdict
from math import atan2, ceil, cos, dist, hypot, sin
from pathlib import Path
import itertools, json, math, re, statistics, sys
from . import land as l, terrain as tr

# A city passes when none of these occur: steep roads, low or uneven foundations, high entrance
# steps, overlaps between lots, overlaps between lots and roads.
RULES = ('grade', 'low', 'relief', 'rise', 'LL', 'LR')
targets = dict(
    apartment=0.24,
    house=0.25,
    market=0.045,
    shop=0.095,
    cafe=0.064,
    office=0.071,
    workshop=0.057,
    warehouse=0.038,
    hotel=0.037,
    school=0.031,
    clinic=0.034,
    civic=0.038,
)
codes = dict(zip('AHMSCOWGPTKV', targets))
classes = {'A': 'arterial', 'C': 'collector', 'L': 'local'}


def req(test, label):
    if not test:
        raise ValueError(label)


def integer(a, lo, hi, lab):
    req(type(a) == int and lo <= a <= hi, lab)


def ends(r):
    return [tuple(r['points'][i][:2]) for i in (0, -1)]


def axis(r):
    a, b = ends(r)
    length = dist(a, b)
    return a, b, length, (b[0] - a[0]) / length, (b[1] - a[1]) / length


def box(q):
    u = cos(q['yaw'])
    v = sin(q['yaw'])
    return ((q['x'], q['y']), (u, v), (v, -u), q['w'] / 2, q['d'] / 2)


def footprint(t, x, y, w, d, yaw):
    u, v = cos(yaw), sin(yaw)
    z = [
        l._sample(t, x + u * i * w / 4 - v * j * d / 4, y + v * i * w / 4 + u * j * d / 4)
        for i in range(-2, 3)
        for j in range(-2, 3)
    ]
    return min(z), max(z)


def compact(c):
    roads = c['roads']
    ix = {r['id']: i for i, r in enumerate(roads)}
    rows = []
    for q in c['lots']:
        k = ix[q['road']]
        a, b, L, u, v = axis(roads[k])
        x, y = q['x'] - a[0], q['y'] - a[1]
        rows.append(
            [
                k,
                1,
                1 if u * y - v * x > 0 else -1,
                x * u + y * v,
                0,
                1,
                abs(u * y - v * x) - q['d'] / 2 - roads[k]['width'] / 2,
                q['w'],
                q['d'],
                next(i for i, n in codes.items() if n == q['kind']) + str(q['floors']),
                q['month'],
            ]
        )
    return dict(
        D=[[d['x'], d['y']] for d in c['districts']],
        R=[[*ends(r)[0], *ends(r)[1], r['class'][0].upper(), r['district'], r['month']] for r in roads],
        L=rows,
        ids=[[r['id'] for r in roads], [q['id'] for q in c['lots']]],
        styles=[q['style'] for q in c['lots']],
        doors=[q['entrance'][:2] for q in c['lots']],
    )


def expand(obj, t, archive=False):
    req(isinstance(obj, dict) and ('ids' not in obj or archive), 'Use only D R L keys')
    d, roads, rows = (obj[k] for k in ('D', 'R', 'L'))
    req(0 < len(d) <= 100 and 0 < len(roads) <= 1200 and 0 < len(rows) <= 4000, 'empty or oversized arrays')
    ds = [dict(id=i, x=x, y=y, name=f'D{i}') for i, (x, y) in enumerate(d)]
    graph = defaultdict(dict)
    rs = []
    lots = []
    events = []
    for i, row in enumerate(roads):
        label = f'R[{i}]'
        req(len(row) == 7, label + ' needs 7 fields')
        x, y, X, Y, cl, h, m = row
        integer(h, 0, len(d) - 1, label + ' district')
        integer(m, 1, 9999, label + ' month')
        req(
            cl in classes and max(map(abs, [x, y, X, Y])) <= 1200 and (x, y) != (X, Y),
            label + ' class or endpoints',
        )
        a, b = (x, y), (X, Y)
        L = dist(a, b)
        steps = ceil(L / 5)
        pts = []
        grade = 0
        for j in range(steps + 1):
            p, q = [round(s + (f - s) * j / steps, 3) for s, f in zip(a, b)]
            z = l._sample(t, p, q)
            if j:
                grade = max(grade, abs(z - prev) * steps / L)
            prev = round(z, 3)
            pts.append([p, q, round(z, 3)])
        k = classes[cl]
        rid = obj['ids'][0][i] if archive else f'R{i+1:04}'
        r = dict(
            id=rid,
            district=h,
            points=pts,
            width=l.WIDTHS[k],
            length=round(L, 2),
            grade=round(grade, 4),
            month=m,
            **{'class': k},
        )
        rs.append(r)
        graph[a][b] = graph[b][a] = r
        events.append(dict(action='road', month=m, district=h, road=rid))
    for j, row in enumerate(rows):
        label = f'L[{j}]'
        req(len(row) == 11, label + ' needs 11 fields')
        first, n, side, s, pitch, count, gap, w, dep, pattern, m = row
        integer(first, 0, len(rs) - 1, label + ' first road')
        integer(n, 1, len(rs) - first, label + ' road range')
        integer(count, 1, 500, label + ' count')
        integer(m, 1, 9999, label + ' month')
        req(
            side in (-1, 1)
            and 0 < w <= 100
            and 0 < dep <= 100
            and abs(gap) < 200
            and len(lots) + n * count <= 5000,
            label + ' bad dimensions/side or >5000 lots',
        )
        parts = pattern.split(',')
        for idx in range(first, first + n):
            r = rs[idx]
            a, b, L, u, v = axis(r)
            yaw = atan2(side * v, side * u)
            for i in range(count):
                station = s + pitch * i
                offset = r['width'] / 2 + gap

                def xy(o):
                    return [
                        round(a[0] + u * station - v * side * o, 3),
                        round(a[1] + v * station + u * side * o, 3),
                    ]

                x, y = xy(offset + dep / 2)
                req(max(abs(x), abs(y)) <= 2400, label + ' coordinate outside guard')
                z = round(footprint(t, x, y, w, dep, yaw)[1] + 0.07, 3)
                tok = parts[i % len(parts)].strip()
                req(
                    re.fullmatch('[AHMSCOWGPTKV][1-9][0-9]?', tok), label + ' invalid use/storeys ' + tok[:12]
                )
                kind = codes[tok[0]]
                floors = int(tok[1:])
                index = len(lots)
                lid = obj['ids'][1][index] if archive else f'L{index+1:04}'
                style = obj['styles'][index] if archive else l.TYPES[kind][2].split()[0]
                lot = dict(
                    id=lid,
                    x=x,
                    y=y,
                    z=z,
                    yaw=round(yaw, 7),
                    entrance=(obj['doors'][index] if archive else xy(offset)) + [z],
                    w=w,
                    d=dep,
                    kind=kind,
                    floors=floors,
                    style=style,
                    h=round(
                        floors * (4.8 if kind in ('market', 'workshop', 'warehouse') else 3.15) + 0.45, 2
                    ),
                    month=m,
                    district=r['district'],
                    road=r['id'],
                )
                lots.append(lot)
                events.append(
                    dict(action='build', lot=lid, month=m, district=r['district'], road=r['id'], kind=kind)
                )
    hubs = [(h['x'], h['y']) for h in ds]
    mat = []
    for a in hubs:
        cost = l._paths(a, graph, 0)[0]
        mat.append([round(cost[b], 2) if b in cost else None for b in hubs])
    return dict(
        seed=t['seed'],
        terrain=t,
        districts=ds,
        roads=rs,
        lots=lots,
        months=max(e['month'] for e in events),
        events=sorted(events, key=lambda e: e['month']),
        transit=[],
        distances=mat,
    )


def audit(c, target):
    t = c['terrain']
    rs = c['roads']
    lots = c['lots']
    ds = c['districts']
    n = len(lots)
    by = {r['id']: r for r in rs}
    adj = defaultdict(set)
    obs = []
    groups = defaultdict(list)
    fail = defaultdict(list)
    counts = Counter()

    def flag(key, id):
        counts[key] += 1
        if len(fail[key]) < 5:
            fail[key].append(id)

    for r in rs:
        a, b, L, u, v = axis(r)
        adj[a].add(b)
        adj[b].add(a)
        obs.append(
            (r['id'], (((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), (u, v), (-v, u), L / 2, r['width'] / 2))
        )
        zz = [l._sample(t, *p[:2]) for p in r['points']]
        if max(abs(round(x, 3) - y) for x, y in itertools.pairwise(zz)) * (len(zz) - 1) / L > 0.088:
            flag('grade', r['id'])
        if l._survey(t, a, b) is None:
            flag('roadSurvey', r['id'])
    todo = [(ds[0]['x'], ds[0]['y'])]
    seen = set()
    while todo:
        a = todo.pop()
        if a not in seen:
            seen.add(a)
            todo.extend(adj[a] - seen)
    bins = defaultdict(list)

    def insert(key, b):
        (x, y), u, v, w, h = b
        r = hypot(w, h) + 2
        cells = [
            (i, j)
            for i in range(math.floor((x - r) / 50), math.floor((x + r) / 50) + 1)
            for j in range(math.floor((y - r) / 50), math.floor((y + r) / 50) + 1)
        ]
        known = set()
        for k in cells:
            for ident, other in bins[k]:
                if ident in known:
                    continue
                known.add(ident)
                if key.startswith('L') and l._intersects(b, other, 1.99):
                    flag('clearance', key + '/' + ident)
                    if l._intersects(b, other, 0):
                        flag('LL' if ident.startswith('L') else 'LR', key + '/' + ident)
            bins[k].append((key, b))

    for id, b in obs:
        insert(id, b)
    for q in lots:
        r = by[q['road']]
        a, b, L, u, v = axis(r)
        id = q['id']
        x, y = q['x'], q['y']
        s = (x - a[0]) * u + (y - a[1]) * v
        if a in seen:
            counts['connected'] += 1
        groups[r['id'], (y - a[1]) * u - (x - a[0]) * v > 0].append((s, q['kind'], q['floors']))
        if q['month'] <= r['month']:
            flag('early', id)
        if q['month'] < r['month']:
            counts['strictBefore'] += 1
        if not l.TYPES[q['kind']][0] <= q['floors'] <= l.TYPES[q['kind']][1]:
            flag('storeys', id)
        lo, hi = footprint(t, x, y, q['w'], q['d'], q['yaw'])
        if lo < 3.2:
            flag('low', id)
        if hi - lo > 1.55:
            flag('relief', id)
        if abs(q['z'] - l._sample(t, a[0] + u * s, a[1] + v * s)) > 1.35:
            flag('rise', id)
        else:
            if lo >= 3.2 and hi - lo <= 1.55:
                counts['inBounds'] += 1
        bb = box(q)
        insert(id, bb)
        obs.append((id, bb))
        ex, ey = q['entrance'][:2]
        if 0 <= s <= L and (a[0] + s * u - ex) * bb[2][0] + (a[1] + s * v - ey) * bb[2][1] > 0:
            counts['faces'] += 1
        else:
            flag('back', id)
    for q in sorted(lots, key=lambda p: (p['month'], p['id'])):
        r = by[q['road']]
        id = q['id']
        _, u, v, _, _ = box(q)
        try:
            if q['month'] <= r['month']:
                raise ValueError('date')
            nearby = [
                (k, b)
                for k, b in obs
                if k not in (id, r['id'])
                and dist(b[0], q['entrance'][:2]) < hypot(q['w'] / 2 + 2, dist(*ends(r))) + hypot(b[3], b[4])
            ]
            path, parts = tr._access(q, r, u, v, lambda x, y: l._sample(t, x, y), nearby)
            obs.extend((id, p) for p in parts)
            counts[path['mode']] += 1
            if path['conflicts']:
                flag('conflicts', id)
            if not path['needsDetail']:
                counts['access'] += 1
        except ValueError:
            flag('accessError', id)
    pairs = [p for g in groups.values() for p in itertools.pairwise(sorted(g))]
    mix = Counter(q['kind'] for q in lots)
    cells = sorted({(math.floor((q['x'] + 1200) / 50), math.floor((q['y'] + 1200) / 50)) for q in lots})
    tv = lambda mix: (
        sum(abs(mix[k] / mix.total() - v / sum(targets.values())) for k, v in targets.items()) / 2
        if mix
        else 1
    )
    return dict(
        lots=n,
        target=target,
        roads=len(rs),
        districts=len(ds),
        hubsReached=sum((h['x'], h['y']) in seen for h in ds),
        counts=counts,
        examples=fail,
        mix=mix,
        tv=tv(mix),
        districtTV=statistics.mean(
            tv(Counter(q['kind'] for q in lots if q['district'] == h['id'])) for h in ds
        ),
        repeats=sum(p[1:] == q[1:] for p, q in pairs),
        neighbors=len(pairs),
        cells=cells,
    )


def buildable(t):
    """Return the 50 m cells whose centre can carry a 16 m foundation."""
    cells = set()
    for i in range(48):
        for j in range(48):
            lo, hi = footprint(t, i * 50 - 1175, j * 50 - 1175, 16, 16, 0)
            if lo >= 3.2 and hi - lo <= 1.55:
                cells.add((i, j))
    return cells


def check(city):
    """Rebuild the city from its compact plan, audit it and summarise the result."""
    a = audit(expand(compact(city), city['terrain'], True), len(city['lots']))
    cells = buildable(city['terrain'])
    used = len(cells & set(map(tuple, a['cells'])))
    failures = {k: a['counts'].get(k, 0) for k in RULES}
    return dict(
        seed=city['seed'],
        months=city['months'],
        lots=a['lots'],
        roads=a['roads'],
        access=a['counts']['access'],
        used=used,
        buildable=len(cells),
        coverage=used / len(cells),
        mix_error=a['districtTV'],
        failures=failures,
        passed=not any(failures.values()),
    )


if __name__ == '__main__':
    print(json.dumps(check(json.loads(Path(sys.argv[1]).read_bytes())), indent=2))
