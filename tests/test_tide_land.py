"""Regression checks for the standalone city generator and reconstruction log."""
import json
import math
import unittest
from collections import Counter, defaultdict
from itertools import combinations, pairwise

from island_harness.land import TYPES, WIDTHS, _intersects, _sample, generate


def frontage(p):
    c, s = math.cos(p["yaw"]), math.sin(p["yaw"])
    return ((p["x"], p["y"]), (c,s), (-s,c), p["w"]/2, p["d"]/2)


def ends(road):
    return tuple(tuple(road["points"][i][:2]) for i in (0, -1))


class TownTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.city = generate()
        cls.roads = {r["id"]:r for r in cls.city["roads"]}
        cls.lots = {p["id"]:p for p in cls.city["lots"]}
        cls.hubs = [(d["x"],d["y"]) for d in cls.city["districts"]]

    def test_reproducible_and_portable(self):
        encoded = json.dumps(self.city, allow_nan=False)
        self.assertEqual(json.loads(encoded), generate(812))
        other = generate(813)
        self.assertNotEqual(self.city["terrain"]["heights"], other["terrain"]["heights"])
        self.assertNotEqual(self.city["districts"], other["districts"])

    def test_terrain_and_extent(self):
        t = self.city["terrain"]
        n = t["n"]
        self.assertGreater(t["size"], 1200)
        self.assertEqual(len(t["heights"]), n*n)
        edge = t["heights"][:n]+t["heights"][-n:]+t["heights"][::n]+t["heights"][n-1::n]
        self.assertLess(max(edge), 0)
        area = sum(h > 0 for h in t["heights"])*(t["size"]/(n-1))**2
        self.assertGreater(area, 1200**2)
        self.assertGreater(max(t["heights"]), 60)
        self.assertGreater(len(self.lots), 700)
        self.assertEqual(len(self.lots), len(self.city["lots"]))
        self.assertEqual(len(self.roads), len(self.city["roads"]))
        self.assertEqual({r["class"] for r in self.roads.values()}, set(WIDTHS))
        for road in self.roads.values():
            for a,b in pairwise(road["points"]):
                self.assertLessEqual(abs(b[2]-a[2])/math.dist(a[:2],b[:2]), .089)
                self.assertGreater(min(a[2],b[2]), 3)
            for x,y,z in road["points"]:
                self.assertAlmostEqual(z, _sample(t,x,y), delta=.001)

    def test_roads_meet_only_at_junctions(self):
        def side(a, b, p):
            return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])

        for (a,b),(c,d) in combinations(map(ends,self.roads.values()),2):
            if a in (c,d) or b in (c,d):
                continue
            self.assertFalse(side(a,b,c)*side(a,b,d)<0 and side(c,d,a)*side(c,d,b)<0)

    def test_parcels_stay_clear_of_neighbours_and_asphalt(self):
        t = self.city["terrain"]
        lots = list(map(frontage,self.lots.values()))
        for a,b in combinations(lots,2):
            if math.dist(a[0],b[0]) < 40:
                self.assertFalse(_intersects(a,b,1.99))
        for road in self.roads.values():
            a,b = ends(road)
            x,y = (a[0]+b[0])/2,(a[1]+b[1])/2
            half = math.dist(a,b)/2
            u,v = (b[0]-x)/half,(b[1]-y)/half
            strip = ((x,y),(u,v),(-v,u),half,road["width"]/2)
            for lot in lots:
                if math.dist(lot[0],(x,y)) < half + 35:
                    self.assertFalse(_intersects(strip,lot,1.99))
        for lot in self.lots.values():
            (x,y),(c,s),_,w,d = frontage(lot)
            self.assertAlmostEqual(lot["entrance"][0], x+s*d, delta=.002)
            self.assertAlmostEqual(lot["entrance"][1], y-c*d, delta=.002)
            for i in (-w,w):
                for j in (-d,d):
                    ground = _sample(t,x+i*c-j*s,y+i*s+j*c)
                    self.assertGreater(ground,3)
                    self.assertLessEqual(ground,lot["z"])
                    self.assertLess(lot["z"]-ground,1.63)

    def test_replay_from_empty_obeys_dependencies_and_balance(self):
        connected = {self.hubs[0]}
        open_roads, open_lots = set(), set()
        totals = Counter()
        spent = Counter()
        log = self.city["events"]
        self.assertEqual(set(range(1,self.city["months"]+1)), {e["month"] for e in log})
        self.assertGreater(len({e["agent"] for e in log}), 20)
        prev = 0
        for e in log:
            m = e["month"]
            self.assertGreaterEqual(m,prev)
            prev = m
            r = self.roads[e["road"]]
            self.assertEqual(r["district"],e["district"])
            road = e["action"]=="road"
            self.assertGreater(e["cost"],0)
            self.assertGreaterEqual(e["balance"],0)
            spent[road] += e["cost"]
            self.assertLessEqual(spent[road]+e["balance"], (35 if road else 39)*m)
            totals[m,road] += 1
            self.assertLessEqual(totals[m,road], 3 if road else 6)
            if road:
                self.assertEqual(r["month"],m)
                self.assertNotIn(r["id"],open_roads)
                if r["depends"]:
                    self.assertIn(r["depends"],open_roads)
                self.assertTrue(connected.intersection(ends(r)))
                connected.update(ends(r))
                open_roads.add(r["id"])
            else:
                p = self.lots[e["lot"]]
                self.assertNotIn(p["id"],open_lots)
                self.assertEqual(p["road"],r["id"])
                self.assertIn(r["id"],open_roads)
                self.assertGreater(m,r["month"])
                self.assertEqual(m,p["month"])
                open_lots.add(p["id"])
        self.assertEqual(open_lots,set(self.lots))
        self.assertEqual(open_roads,set(self.roads))

    def test_district_services_and_access(self):
        self.assertEqual(len(self.hubs),10)
        groups = defaultdict(set)
        for p in self.lots.values():
            groups[p["district"]].add(p["kind"])
        self.assertEqual(set(groups),set(range(10)))
        for uses in groups.values():
            self.assertEqual(uses,set(TYPES))
        self.assertEqual(len(self.city["transit"]),9)
        for line in self.city["transit"]:
            node = self.hubs[line["origin"]]
            for rid in line["roads"]:
                road = self.roads[rid]
                self.assertLessEqual(road["month"],line["month"])
                a,b = ends(road)
                self.assertIn(node,(a,b))
                node = a if node==b else b
            self.assertEqual(node,self.hubs[line["destination"]])
        for i,row in enumerate(self.city["distances"]):
            for j,d in enumerate(row):
                self.assertEqual(d,self.city["distances"][j][i])
                self.assertGreaterEqual(d+.05,math.dist(self.hubs[i],self.hubs[j]))
                if i==j:
                    self.assertEqual(d,0)

    def test_doors_face_their_serving_street(self):
        # A dry parcel can still point away from the street or beyond its end.
        for p in self.lots.values():
            r = self.roads[p["road"]]
            a, b = ends(r)
            length = math.dist(a,b)
            u, v = ((j-i)/length for i,j in zip(a,b))
            x, y, _ = p["entrance"]
            along = (x-a[0])*u + (y-a[1])*v
            self.assertLessEqual(p["w"]/2, along)
            self.assertLessEqual(along, length-p["w"]/2)
            to_road = (a[0]+along*u-x, a[1]+along*v-y)
            distance = math.hypot(*to_road)
            self.assertAlmostEqual(to_road[0]/distance, math.sin(p["yaw"]), delta=.001)
            self.assertAlmostEqual(to_road[1]/distance, -math.cos(p["yaw"]), delta=.001)
            self.assertLessEqual(2.79, distance-r["width"]/2)
            self.assertLessEqual(distance-r["width"]/2, 5.51)

    def test_market_actions_refer_to_real_entrances(self):
        from island_harness.game import Game

        policies = {"team-a":"balanced", "team-b":"balanced", "team-c":"trade"}
        run = Game(self.city, list(policies))
        for _ in range(run.rounds):
            run.step({team:run.baseline(team, strategy) for team,strategy in policies.items()})
        report = run.report()
        hubs = {h["district"]:h for h in report["markets"]}
        self.assertEqual(set(hubs),set(range(10)))
        for d,hub in hubs.items():
            lot = self.lots[hub["site"]]
            self.assertEqual(lot["district"],d)
            self.assertIn(lot["kind"],("market","shop"))
            self.assertEqual([hub["x"],hub["y"]], lot["entrance"][:2])
        for event in report["events"]:
            d = event["district"]
            self.assertEqual(hubs[d]["site"],event["site"])
            if event["kind"] == "move":
                origin = hubs[event["origin"]]
                self.assertIn(d,origin["links"])
                self.assertEqual(origin["site"],event["originSite"])
        self.assertTrue({"delivery","sell","fortified"} <= set(report["metrics"]))
