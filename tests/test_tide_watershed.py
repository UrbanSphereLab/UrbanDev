"""Natural drainage, footprint conflicts and reservation tests, without Studio."""
from hashlib import sha256
from itertools import combinations, pairwise
import json
from math import cos, dist, hypot, pi, sin
from pathlib import Path
import tempfile
import unittest

from island_harness.land import _sample, generate
from island_harness.watershed import _intersection, _outline, _route, export, plan


def bowl():
    z = [-1 if i in (0,6) or j in (0,6) else 3 for j in range(7) for i in range(7)]
    z[24],z[25] = -1,1
    return dict(terrain=dict(n=7,size=36,heights=z),roads=[],lots=[])


def clearance(x,y,row):
    if "width" in row:
        (ax,ay), (bx,by) = (row["points"][i][:2] for i in (0,-1))
        f = max(0,min(1,((x-ax)*(bx-ax)+(y-ay)*(by-ay))/((bx-ax)**2+(by-ay)**2)))
        return max(0,hypot(x-ax-f*(bx-ax),y-ay-f*(by-ay))-row["width"]/2)
    c,s = cos(row["yaw"]),sin(row["yaw"])
    dx,dy = x-row["x"],y-row["y"]
    return hypot(max(0,abs(dx*c+dy*s)-row["w"]/2),
                 max(0,abs(dx*s-dy*c)-row["d"]/2))


class DrainageTests(unittest.TestCase):
    def test_flat_plateau_and_interior_basin_do_not_drain_to_inland_water(self):
        island = bowl()
        order,sea,level,to,count = _route(island["terrain"])
        self.assertEqual(len(order),25)
        self.assertFalse(sea[24])
        self.assertEqual(level[24],3)
        seen = set()
        for k in order:
            self.assertTrue(sea[to[k]] or to[k] in seen)
            self.assertTrue(sea[to[k]] or level[to[k]] <= level[k])
            seen.add(k)
        self.assertEqual(sum(count[k] for k in seen if sea[to[k]]),25)
        self.assertEqual(plan(island,10000)["streams"],[])
        self.assertEqual(plan(island,36),plan(island,36))

    def test_invalid_region_and_segment_clipping(self):
        island = bowl()
        with self.assertRaises(ValueError):
            plan(island,0)
        for value in [1,float("nan")]:
            island["terrain"]["heights"][0] = value
            with self.assertRaises(ValueError):
                plan(island)
        box = (1,1,0,1,2,.5)
        self.assertEqual(_intersection((-2,0),(8,0),box),(1.,0.))
        self.assertIsNone(_intersection((-2,4),(8,4),box))

    def test_source_digest_and_exclusive_export(self):
        with tempfile.TemporaryDirectory() as root:
            file = Path(root)/"city.json"
            raw = json.dumps(bowl()).encode()
            file.write_bytes(raw)
            path = Path(root)/"out"/"drainage.json"
            summary = export(file,path,72)
            data = json.loads(path.read_bytes())
            self.assertEqual(summary,data["summary"])
            self.assertEqual(data["cityHash"],sha256(raw).hexdigest())
            with self.assertRaises(FileExistsError):
                export(file,path)
            self.assertEqual(file.read_bytes(),raw)


class TideDrainageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.city = generate(812)
        cls.report = plan(cls.city)
        cls.rows = {r["id"]:r for r in cls.city["roads"]+cls.city["lots"]}

    def test_no_channel_loops_or_double_counted_reaches(self):
        summary = self.report["summary"]
        self.assertEqual(summary["landCells"],summary["drainedCells"])
        self.assertEqual(summary["landCells"],sum(h>0 for h in self.city["terrain"]["heights"]))
        links = {}
        terminals = set()
        for out in self.report["outlets"]:
            pt = out["x"],out["y"]
            self.assertAlmostEqual(_sample(self.city["terrain"],*pt),0,delta=.001)
            terminals.add(pt)
        for reach in self.report["streams"]:
            self.assertGreaterEqual(reach["catchmentM2"],summary["thresholdM2"])
            for a,b in pairwise(map(tuple,reach["points"])):
                self.assertNotIn(a,links)
                links[a] = b
        self.assertEqual(set(links.values())-links.keys(),terminals)
        self.assertEqual(summary["channelM"],round(sum(dist(a,b) for a,b in links.items())))
        for k in links:
            cursor = k
            for _ in range(len(links)):
                cursor = links[cursor]
                if cursor in terminals:
                    break
            self.assertIn(cursor,terminals)

    def test_reserves_clear_and_review_flags_on_built_footprints(self):
        reserves,risks = self.report["reserves"],self.report["risks"]
        self.assertTrue(reserves)
        self.assertEqual(round(sum(pi*p["radiusM"]**2 for p in reserves)),
                         self.report["summary"]["reserveM2"])
        for a,b in combinations(reserves,2):
            self.assertGreater(hypot(a["x"]-b["x"],a["y"]-b["y"]),a["radiusM"]+b["radiusM"])
        for p in reserves:
            for row in self.rows.values():
                self.assertGreater(clearance(p["x"],p["y"],row),p["radiusM"])
        self.assertEqual(len({r["id"] for r in risks}),len(risks))
        self.assertTrue({"L0043","R0117"} <= {r["id"] for r in risks})
        for risk in risks:
            row = self.rows[risk["id"]]
            self.assertEqual(row["month"],risk["month"])
            self.assertEqual(row["district"],risk["district"])
            self.assertLess(clearance(risk["x"],risk["y"],row),.001)

    def test_proposed_routes_bypass_foundations_with_downhill_inverts(self):
        streams = {row["id"]:row["points"] for row in self.report["streams"]}
        envelopes = []
        for lot in self.city["lots"]:
            x,y,c,s,w,d = _outline(lot)
            envelopes.append((x+3.5*s,y-3.5*c,c,s,w,d+3.5))
        routes = self.report["diversions"]
        works = next(p for p in routes if "L0043" in p["lotIds"])
        self.assertIn("L0042",works["lotIds"])
        self.assertTrue({"R0117","R0118"} <= set(works["roadIds"]))
        self.assertIn("L0043",{r["id"] for r in self.report["risks"]})
        for p in routes:
            points = p["points"]
            original = streams[p["stream"]]
            self.assertLess(original.index(points[0]),original.index(points[-1]))
            self.assertEqual(p["stage"],"concept")
            self.assertEqual(len(points),len(p["groundM"]))
            self.assertEqual(len(points),len(p["bedM"]))
            self.assertAlmostEqual(p["bedM"][0]-p["bedM"][-1],p["fallM"])
            for (x,y),h,z in zip(points,p["groundM"],p["bedM"]):
                self.assertAlmostEqual(_sample(self.city["terrain"],x,y),h,delta=.001)
                self.assertLess(z,h)
            self.assertTrue(all(a>b for a,b in pairwise(p["bedM"])))
            margin = p["widthM"]/2-.002
            for x,y,c,s,w,d in envelopes:
                box = (x,y,c,s,w+margin,d+margin)
                self.assertFalse(any(_intersection(a,b,box) for a,b in pairwise(points)))
            touched = {road["id"] for road in self.city["roads"]
                       if any(_intersection(a,b,_outline(road)) for a,b in pairwise(points))}
            self.assertEqual(touched,set(p["roadIds"]))
            self.assertEqual(touched,{r["id"] for r in p["crossings"]})
            for crossing in p["crossings"]:
                self.assertTrue(crossing["needsDetail"])
                row = self.rows[crossing["id"]]
                self.assertLess(clearance(crossing["x"],crossing["y"],row),.001)
