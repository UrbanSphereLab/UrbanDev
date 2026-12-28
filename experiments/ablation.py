"""Switch off one planning rule at a time on Islands 1 to 3 (Table 5).

Run: python -m experiments.ablation"""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import product
from pathlib import Path
from statistics import fmean

from island_harness import land
from island_harness.audit import check

LOTS = {812: 884, 813: 441, 814: 474}  # every variant gets the same number of sites as the full planner
STEP = '            if abs(level - _sample(t, a,b)) > 1.35:\n                continue\n'
NEED = 'horizon*p - count[k]'
VARIANTS = {
    'full planner': None,
    'bids ignore existing lots': (NEED, 'horizon*p'),
    'no entrance-step limit': (STEP, ''),
}


def planner(change):
    """Load the planner with one rule changed and the pool of sites cut to the shared size."""
    text = Path(land.__file__).read_text('utf-8')
    if change:
        assert text.count(change[0]) == 1
        text = text.replace(*change)
    env = {}
    exec(compile(text, land.__file__, 'exec'), env)
    every_site = env['_sites']

    def sites(t, xy, roads, rng):
        pool = every_site(t, xy, roads, rng)
        order = sorted((q['id'] for q in pool), key=lambda i: sha256(f"{t['seed']}:{i}".encode()).hexdigest())
        keep = set(order[:LOTS[t['seed']]])
        return [q for q in pool if q['id'] in keep]

    env['_sites'] = sites
    return env['generate']


def run(job):
    name, seed = job
    return check(planner(VARIANTS[name])(seed))


def main():
    jobs = list(product(VARIANTS, LOTS))
    with ProcessPoolExecutor() as pool:
        results = dict(zip(jobs, pool.map(run, jobs)))
    print(f"{'variant':28}passed  coverage  mix error")
    for name in VARIANTS:
        rows = [results[name, seed] for seed in LOTS]
        print(f"{name:28}{sum(r['passed'] for r in rows)} of 3{fmean(r['coverage'] for r in rows):10.1%}"
              f"{fmean(r['mix_error'] for r in rows):11.3f}")


if __name__ == '__main__':
    main()
