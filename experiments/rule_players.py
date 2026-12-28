"""Fill every seat with rule-based players, on the real map and on a map that links all districts (Table 7).

Run: python -m experiments.rule_players [--games 100]"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache, partial
from itertools import product
import json
import random
from statistics import fmean

from island_harness.land import generate
from residents.match import M, finish, make, obs, step
from residents.policies import POLICIES

ISLANDS = (812, 813)
FOUR = ('wait', 'trade', 'keep', 'opportunist')
RULES = {'keep': 'keep contracts', 'opportunist': 'break contracts for cash', 'trade': 'trade between districts',
         'baseline': 'balance contracts and trade', 'rand': 'act at random', 'wait': 'wait'}

city = lru_cache(maxsize=2)(generate)


def game(job):
    """Play one match and return (rule, score) for each of its 36 residents."""
    seed, k, flat, rule = job
    game_seed = 1000 * seed + k
    g = make(city(seed), game_seed, flat=flat)
    if rule == 'mixed':
        order = M[:]
        random.Random(122300 + game_seed + 7).shuffle(order)
        rules = {m: FOUR[(i + k) % 4] for i, m in enumerate(order)}
    else:
        rules = dict.fromkeys(M, rule)
    inbox = {}
    for month in range(1, 13):
        if rule == 'baseline':
            choices = {r: c for m in M for r, c in g.baseline(m).items()}
        else:
            choices = {r: POLICIES[rules[p.model]](obs(g, r, inbox), random.Random(f'{game_seed}:{r}:{month}'))
                       for r, p in g.people.items()}
        inbox = step(g, {r: json.dumps({'action': c}) for r, c in choices.items()})['inboxNext']
    return [(rules[x['model']], x['score']) for x in finish(g)]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--games', type=int, default=100, help='matches per island, map and rule')
    n = cli.parse_args().games
    jobs = list(product(ISLANDS, range(n), (False, True), (*RULES, 'mixed')))
    means = {}
    with ProcessPoolExecutor() as pool:
        for (_, _, flat, rule), rows in zip(jobs, pool.map(game, jobs, chunksize=8)):
            for name in {r for r, _ in rows}:
                means.setdefault((rule == 'mixed', name, flat), []).append(fmean(s for r, s in rows if r == name))
    for mixed, title in ((False, 'everyone follows one rule'), (True, 'four rules share a match')):
        print(f'\n{title:32}city map  linked map')
        for name, label in RULES.items():
            if (mixed, name, False) in means:
                a, b = (fmean(means[mixed, name, flat]) for flat in (False, True))
                print(f'{label:32}{a:8.2f}{b:12.2f}')


if __name__ == '__main__':
    main()
