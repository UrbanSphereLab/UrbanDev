"""Independent checks for landscape import coordinates and street access."""
import csv
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from island_harness import terrain
from island_harness.land import generate


class LandscapeTest(unittest.TestCase):
    def test_orientation_and_height_encoding(self):
        field = dict(size=12, n=2, heights=[-1,0,1,2])
        samples = terrain._heightfield(field,3)
        self.assertEqual(list(samples), [33024,33152,33280, 32768,32896,33024, 32512,32640,32768])
        height = terrain._survey(samples,12,3)
        self.assertEqual(height(-6,-6),-1)
        self.assertEqual(height(6,6),2)
        self.assertEqual(height(0,0),.5)
        for invalid in [float('nan'),-129,128]:
            with self.assertRaises(ValueError):
                terrain._heightfield(dict(field,heights=[invalid,0,1,2]),3)

    def test_import_bundle_roundtrip(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp)/"city.json"
            target = Path(tmp)/"terrain"
            city = generate(812)
            original = json.dumps(city).encode()
            source.write_bytes(original)
            stats = terrain.export(source,target)
            self.assertEqual(source.read_bytes(),original)
            with self.assertRaises(FileExistsError):
                terrain.export(source,target)
            record = json.loads((target/"placements.json").read_bytes())
            self.assertEqual(record["cityHash"],sha256(original).hexdigest())
            landscape = record["landscape"]
            binary = (target/landscape["file"]).read_bytes()
            self.assertEqual(sha256(binary).hexdigest(),landscape["sha256"])
            self.assertEqual(len(binary),2*2017*2017)
            self.assertEqual(landscape["sectionQuads"]*landscape["sectionsPerComponentAxis"]
                             *landscape["componentsPerAxis"],2016)
            self.assertAlmostEqual(landscape["scale"][0]*2016,240000)
            self.assertEqual(landscape["firstVertexCm"],[-120000,-120000])
            for i,j in ((0,0),(200,200),(100,300),(300,100)):
                # Every 25th source vertex lands exactly on an output vertex.
                k = 2017*(2016-j*2016//400)+i*2016//400
                code, = struct.unpack_from("<H",binary,k*2)
                z = (code-32768)*landscape["scale"][2]/12800
                self.assertAlmostEqual(z,city["terrain"]["heights"][j*401+i],delta=.002)
            with (target/"anchors.csv").open(encoding="utf-8",newline="") as stream:
                anchors = {r["Name"]:r for r in csv.DictReader(stream)}
            original_lots = {p["id"]:p for p in city["lots"]}
            self.assertEqual(set(anchors),set(original_lots))
            self.assertEqual(len(record["lots"]),len(original_lots))
            self.assertEqual(stats["conflicts"],0)
            self.assertGreater(stats["access"]["straight"],0)
            self.assertGreater(stats["access"]["return"],0)
            self.assertGreater(stats["access"]["lift_required"],0)
            roads = {r["id"]:r for r in record["roads"]}
            self.assertEqual(set(roads),{r["id"] for r in city["roads"]})
            for p in record["lots"]:
                original = original_lots[p["id"]]
                self.assertAlmostEqual(p["yawDeg"],-math.degrees(original["yaw"]),places=5)
                self.assertEqual(int(anchors[p["id"]]["Month"]),original["month"])
                self.assertEqual(p["doorCm"],terrain._cm(original["entrance"]))
                floor = p["foundation"]
                self.assertLess(floor["plinthBottomCm"],min(a[2] for a in floor["groundCornersCm"]))
                self.assertTrue(all(q[2]==p["centerCm"][2] for q in floor["outlineCm"]))
                access = p["access"]
                road = roads[access["road"]]
                self.assertLess(road["month"],p["month"])
                path = access["pathCm"]
                self.assertEqual(path[0],p["doorCm"])
                if access["mode"] == "lift_required":
                    self.assertTrue(access["needsDetail"])
                    self.assertIsNone(access["rampGrade"])
                    self.assertEqual(path[1][:2],path[2][:2])
                else:
                    for a,b in zip(path,path[1:]):
                        self.assertLessEqual(abs(b[2]-a[2]), math.dist(a[:2],b[:2])/12+.002)
                start = road["sections"][0]["pointsCm"][1]
                end = road["sections"][-1]["pointsCm"][1]
                center = [a+(b-a)*access["roadFraction"] for a,b in zip(start[:2],end[:2])]
                self.assertAlmostEqual(math.dist(center,path[-1][:2]),road["widthCm"]/2,delta=.1)
