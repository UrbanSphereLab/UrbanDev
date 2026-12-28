"""The resident game and the audit of a finished city."""
import json
import unittest

from island_harness.audit import check
from island_harness.land import generate
from residents.match import make, parse, play, prompt


class ResidentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.city = generate(813)

    def test_replies(self):
        self.assertEqual(parse('{"action":0}', 1), (0, ''))
        for bad in ('{"action":true}', '{"action":2}', '{"action":0,"action":1}', '{"action":0,"why":1}', 'wait'):
            self.assertEqual(parse(bad, 2), (None, ''))

    def test_match(self):
        game = make(self.city, 813)
        self.assertEqual(len(game.people), 36)
        self.assertIn('"month":1', prompt(game, 'r001', {}))
        results, months = play(game, lambda resident, text: '{"action":0,"message":"hello"}')
        self.assertEqual((len(months), len(results)), (12, 36))
        self.assertEqual({m['total'] for m in months}, {game.initial_total})
        self.assertTrue(any(m['inboxNext'] for m in months))

    def test_missing_replies(self):
        results, _ = play(make(self.city, 813), lambda resident, text: '')
        self.assertEqual({(r['valid'], r['score']) for r in results}, {(0, 0)})

    def test_flat_map(self):
        game = make(self.city, 813, flat=True)
        self.assertEqual({len(h['routes']) for h in game.hubs.values()}, {9})
        self.assertEqual({r['fare'] for h in game.hubs.values() for r in h['routes']}, {1})

    def test_audit(self):
        report = check(self.city)
        self.assertTrue(report['passed'])
        self.assertEqual((report['lots'], report['roads'], report['used'], report['buildable']), (441, 135, 193, 474))
        lot = self.city['lots'][0]
        moved = dict(self.city, lots=[dict(lot, id='L9999'), *self.city['lots']])
        self.assertGreater(check(moved)['failures']['LL'], 0)


if __name__ == '__main__':
    unittest.main()
