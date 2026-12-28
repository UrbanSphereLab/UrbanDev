import json
from pathlib import Path
import tempfile
import unittest

from island_harness.evaluate import choices, Direct, evaluate
from island_harness.land import generate


class TestReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.city = generate(812)

    def test_transport(self):
        for url in ['http://example.net/v1', 'https://user@example.net', 'file:///tmp/x']:
            with self.assertRaises(ValueError):
                Direct(url)

    def test_malformed(self):
        obs = {'agents':[dict(id='r1',menu=['wait','buy'])]}
        def parse(raw):
            result = dict(model='x',choices=[dict(message=dict(content=raw))])
            return choices(result,obs,'provider/x')
        for payload in ('{"r1":0,"r1":1}', '{"r2":1}', 'injected {"r1":1}'):
            with self.assertRaises(ValueError):
                parse(payload)
        for payload in ('{"r1":true}', '{"r1":-1}', '{"r1":2}'):
            self.assertEqual(parse(payload),{})
        self.assertEqual(parse('{"r1":0}'),{'r1':0})

    def test_budget_stop_replays_without_requests(self):
        def exhausted(route, body):
            return {}, {'http':422, 'category':'global-budget'}
        with tempfile.TemporaryDirectory() as root:
            opts = dict(city=self.city, routes={'a':'a','b':'b'}, out=root, rounds=3)
            result = evaluate(**opts, provider=exhausted, limit=6)
            self.assertEqual(result['round'], 1)
            self.assertEqual(evaluate(**opts, replay=True), result)
            self.assertFalse((Path(root)/'002-000.json').exists())

    def test_receipts_and_replay(self):
        calls = []
        def provider(name,body):
            calls.append(name)
            if name=='b':
                return {},{'http':429}
            obs = json.loads(json.loads(body)['messages'][0]['content'].split('\n')[-1])
            raw = json.dumps({row['id']:0 for row in obs['agents']})
            return dict(model=name,choices=[dict(message=dict(content=raw))]),{'http':200}
        with tempfile.TemporaryDirectory() as root:
            opts = dict(city=self.city, routes={'a':'a','b':'b'}, out=root, rounds=2)
            with self.assertRaises(ValueError):
                evaluate(**opts,provider=provider,limit=3)
            self.assertFalse(calls)
            run = evaluate(**opts,provider=provider,limit=4)
            self.assertEqual(run['models'][1]['valid'],0)
            self.assertIsNone(run['models'][1]['score'])
            self.assertEqual(run,evaluate(**opts,replay=True))
            self.assertEqual(run,evaluate(**opts,provider=provider,limit=4))
            self.assertEqual(len(calls),4)
            (Path(root)/'001-000.json').write_text('{}')
            with self.assertRaises((KeyError,ValueError)):
                evaluate(**opts,provider=provider,limit=4)
            self.assertEqual(len(calls),4)
