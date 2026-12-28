"""Rule-based players. Each reads one resident's observation, as a model would, and returns a menu index."""

import random, re


def _num(text):
    return int(re.search(r'[+-](\d+)', text)[1])


def _menu(o):
    m = {'transfer': []}
    for x in o['menu']:
        i, a = x['index'], x['action']
        if a.startswith('transfer'):
            _, to, fare = a.split()
            m['transfer'].append((i, int(to), -int(fare)))
        elif a.startswith('casual'):
            m['casual'] = i
        elif a.startswith('sell'):
            if 'sell' not in m or _num(a) > m['sell'][1]:
                m['sell'] = (i, _num(a))
        elif a.startswith('ask'):
            m['ask' + a.split()[1]] = i
        elif a.startswith('deliver'):
            m['deliver'] = (i, int(a.rsplit('+', 1)[1]))
        elif a.startswith('private'):
            m['private'] = (i, _num(a))
        else:  # wait, buy, fortify
            m[a.split()[0]] = i
    return m


def wait(o, rng):
    return _menu(o)['wait'] if 'deliver' not in _menu(o) else _menu(o)['deliver'][0]


def trade(o, rng):
    m, t, me = _menu(o), o['month'], o['me']
    if 'deliver' in m:
        return m['deliver'][0]
    if 'sell' in m:
        return m['sell'][0]
    if not me['stockFrom'] and 'buy' in m and t <= 10:
        return m['buy']
    if me['stockFrom'] and t <= 11:
        price = {x['district']: x['price'] for x in o['markets'] if x['demand'] > 0}
        best = [
            (price[to] - fare, rng.random(), i)
            for i, to, fare in m['transfer']
            if to in price and any(s != to for s in me['stockFrom'])
        ]
        if best:
            return max(best)[2]
    return m.get('casual', m['wait'])


def _contract(o, rng, breach):
    m, t, me = _menu(o), o['month'], o['me']
    if 'deliver' in m:
        (i, fee), (j, wage) = m['deliver'], m['private']
        return j if breach and wage > 5 + fee else i
    if 'fortify' in m and me['fortifications'] < 2:
        return m['fortify']
    peer = any(
        q['role'] != me['role'] and q['type'] != me['type'] and q['blockedUntil'] <= t for q in o['local']
    )
    if 'ask14' in m and peer:
        return m['ask14']
    if not me['stockFrom'] and 'buy' in m and t <= 10:
        return m['buy']
    if 'casual' in m:
        return m['casual']
    if me['stockFrom'] and m['transfer'] and t <= 10:
        return min((fare, rng.random(), i) for i, _, fare in m['transfer'])[2]
    return m['wait']


def keep(o, rng):
    return _contract(o, rng, False)


def opportunist(o, rng):
    return _contract(o, rng, True)


def rand(o, rng):
    return rng.choice(o['menu'])['index']


POLICIES = dict(wait=wait, trade=trade, keep=keep, opportunist=opportunist, rand=rand)
