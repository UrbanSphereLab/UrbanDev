"""Grow the 23 islands of the report from their seeds and audit each one.

Run: python -m experiments.islands"""
from concurrent.futures import ProcessPoolExecutor

from island_harness.audit import check
from island_harness.land import generate

SEEDS = [812, 813, 814, *range(900, 920)]  # Islands 1 to 23


def island(seed):
    return check(generate(seed))


def main():
    print('island  seed  months  lots  roads  coverage  mix error  passed')
    passed = 0
    with ProcessPoolExecutor() as pool:
        for n, r in enumerate(pool.map(island, SEEDS), 1):
            print(f"{n:6}{r['seed']:6}{r['months']:8}{r['lots']:6}{r['roads']:7}{r['coverage']:10.1%}"
                  f"{r['mix_error']:11.3f}  {'yes' if r['passed'] else r['failures']}", flush=True)
            passed += r['passed']
    print(f'{passed} of {len(SEEDS)} islands pass')


if __name__ == '__main__':
    main()
