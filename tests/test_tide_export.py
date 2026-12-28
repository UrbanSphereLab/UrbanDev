import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from island_harness.evaluate import digest, save
from island_harness.export import export
from island_harness.review import Hold


class TestTownExport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name)
        self.dest = self.run/'public'
        save(self.run/'city.json', dict(seed=812,months=184))
        self.key = digest((self.run/'city.json').read_bytes())
        for live,name in enumerate(('offline','match')):
            folder = self.run/name
            folder.mkdir()
            save(folder/'report.json', dict(modelEvidence=bool(live),cityHash=self.key,responses=0))
            save(folder/'private.json', dict(test=1))

    def test_plan_only(self):
        export(self.run, self.dest)
        self.assertEqual({p.name for p in self.dest.iterdir()},
                         {'media.json','match.json','offline.json','city.json'})
        self.assertEqual(json.loads((self.dest/'media.json').read_bytes()),
                         dict(cityHash=self.key, views=[], match=True, blocked=True))
        with self.assertRaises(FileExistsError):
            export(self.run,self.dest)

    def test_site_layers_are_opt_in_and_tied_to_city(self):
        path = self.run/'planning.json'
        details = dict(cityHash=self.key, summary=dict(cityHash=self.key), paths=[], lifts=[], approaches={},
                       drainage=dict(cityHash=self.key,schema='island-drainage/1'))
        for target in (details,details['summary'],details['drainage']):
            target['cityHash'] = 'other'
            save(path,details)
            with self.assertRaises(ValueError):
                export(self.run,self.dest,planning=path)
            self.assertFalse(self.dest.exists())
            target['cityHash'] = self.key
        save(path,dict(details,private=True))
        export(self.run,self.dest,planning=path)
        self.assertEqual(json.loads((self.dest/'planning.json').read_bytes()),details)

    def test_block_cuts_have_separate_filenames_and_require_matching_review(self):
        def reviewed(batch,output,approval):
            self.assertEqual(approval,self.run/'decision.json')
            output.mkdir()
            (output/'street.png').write_bytes(b'street')
            return dict(cityHash=self.key,scope='block_views',lot='L0043',
                        receipt_sha256=digest(b'capture'),review_sha256=digest(b'review'),
                        frames=[dict(name='street',file='street.png',sha256=digest(b'street'))])
        with patch('island_harness.export.publish',side_effect=reviewed):
            export(self.run,self.dest,block=self.run/'new',approval=self.run/'decision.json')
        view, = json.loads((self.dest/'media.json').read_bytes())['views']
        self.assertEqual(view['scope'],'block_views')
        self.assertEqual(view['receiptHash'], digest(b'capture'))
        self.assertEqual(view['reviewHash'], digest(b'review'))
        self.assertEqual(view['file'],'block-street-'+digest(b'street')[:16]+'.png')
        review=json.loads((self.dest/'block-review.json').read_bytes())
        self.assertEqual(review['frames'][0]['file'],view['file'])
        self.assertEqual((self.dest/view['file']).read_bytes(),b'street')
        self.assertEqual(view['sha256'],digest(b'street'))
        self.assertEqual(view['bytes'],len(b'street'))
        self.assertFalse((self.dest/'street.png').exists())
        bad = self.run/'bad'
        with self.assertRaises(Hold):
            export(self.run,bad,block=self.run/'new')
        self.assertFalse(bad.exists())

    def test_closed_on_missing_or_mixed_evidence(self):
        with self.assertRaises(Hold):
            export(self.run,self.dest,self.run/'unknown-batch')
        self.assertFalse(self.dest.exists())
        save(self.run/'match/report.json', dict(modelEvidence=False,cityHash=self.key))
        with self.assertRaises(ValueError):
            export(self.run,self.dest)
        self.assertFalse(self.dest.exists())
