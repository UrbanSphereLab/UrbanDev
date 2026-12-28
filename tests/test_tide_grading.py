"""Independent grading checks on small synthetic landscapes."""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
import unittest

from island_harness.grading import grade


class GradingTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.n = 41
        self.src = [32768+10*256 for _ in range(self.n**2)]
        for i in range(self.n):
            self.src[i] = 32760
            self.src[i+self.n] = 32768
        self.plan = dict(cityHash="demo", landscape=dict(resolution=self.n,scale=[100,100,50],
                         firstVertexCm=[-2000,-2000],waterCm=0,waterCode=32768),roads=[],lots=[])

    def run_grade(self):
        raw = pack("<%dH"%len(self.src),*self.src)
        self.plan["landscape"]["sha256"] = sha256(raw).hexdigest()
        (self.home/"island.r16").write_bytes(raw)
        (self.home/"placements.json").write_text(json.dumps(self.plan),encoding="utf-8")
        folder = self.home/"result"
        result = grade(self.home,folder)
        self.assertEqual(raw,(self.home/"island.r16").read_bytes())
        data = (folder/"graded.r16").read_bytes()
        self.assertEqual(result["landscape"]["sha256"],sha256(data).hexdigest())
        self.assertEqual(result,json.loads((folder/"grading.json").read_bytes()))
        with self.assertRaises(FileExistsError):
            grade(self.home,folder)
        return result,unpack("<%dH"%len(self.src),data)

    def test_blank_and_bad_source(self):
        report,out = self.run_grade()
        self.assertEqual(out,tuple(self.src))
        self.assertEqual(report["earthwork"]["changedVertices"],0)
        (self.home/"island.r16").write_bytes(b"broken")
        with self.assertRaises(ValueError):
            grade(self.home,self.home/"other")

    def test_crossing_preserves_lowest_deck_and_tapers(self):
        def link(ident,a,b):
            return dict(id=ident,widthCm=400,sections=[dict(pointsCm=[p,p,p]) for p in [a,b]])
        self.plan["roads"] = [
            link("R1",[-1800,0,1100],[1800,0,1100]),
            link("R2",[0,-1600,960],[0,1600,1000])]
        report,out = self.run_grade()
        def at(x,y):
            return (out[(20+y)*self.n+20+x]-32768)*50/128
        self.assertAlmostEqual(at(-12,0),1088,delta=.2)
        self.assertTrue(1000 < at(-12,4) < 1088)
        self.assertEqual(at(-12,10),1000)
        self.assertLess(at(0,0),980)
        self.assertEqual(tuple(self.src[:82]),out[:82])
        self.assertGreater(report["earthwork"]["coastlineProtectedVertices"],0)
        self.assertGreater(report["earthwork"]["cutM3"],0)
        self.assertGreater(report["earthwork"]["fillM3"],0)
        self.assertEqual(report["roadDeckOverlapsOver2Cm"][0]["roads"],["R1","R2"])
        self.assertEqual(report["surfaces"]["road"]["underClearance"],0)
        self.assertGreater(report["surfaces"]["road"]["overDepth"],0)

    def test_rotated_building_and_vertical_lift(self):
        self.plan["lots"] = [dict(id="L1",centerCm=[0,0,1150],sizeCm=[1400,800,300],
                                 yawDeg=90,access=dict(widthCm=150,mode="lift_required",
                                 pathCm=[[-400,0,1150],[-475,0,1150],[-475,0,985],[-880,0,985]],
                                 landingsCm=[[-475,0,1150],[-475,0,985]]))]
        report,out = self.run_grade()
        self.assertEqual(report["lifts"],["L1"])
        self.assertAlmostEqual((out[25*self.n+20]-32768)*50/128,1132,delta=.2)
        self.assertLess((out[20*self.n+15]-32768)*50/128,985)
        for key in ("pad","access"):
            self.assertGreater(report["surfaces"][key]["samples"],0)
            self.assertEqual(report["surfaces"][key]["penetrations"],0)
            self.assertIn("L1",report["flaggedMaxDepthCm"][key])
