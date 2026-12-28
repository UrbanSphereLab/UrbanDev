"""Geometry contracts for the foundation and entrance mesher."""
from array import array
from collections import Counter
from math import cos, dist, hypot, radians, sin
import unittest

from island_harness.land import generate
from island_harness.pads import _above_grade, _boundary, _walk, surfaces
from island_harness.streets import deck
from island_harness.terrain import _lots,_road


def normal(tri):
    a,b,c = tri
    x,y,z = [q-p for p,q in zip(a,b)]
    r,s,t = [q-p for p,q in zip(a,c)]
    return y*t-z*s,z*r-x*t,x*s-y*r


class PadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        city = generate(812)
        def sample(x,y):
            return 0
        cls.plan = dict(landscape=dict(resolution=2017,scale=[240000/2016]*2+[50],
                                       firstVertexCm=[-120000,-120000]),
                        lots=list(_lots(city,sample)),
                        roads=[_road(r,sample) for r in city["roads"]])
        cls.field = array("H",[32768])*2017**2
        cls.parts = dict(surfaces(cls.plan,cls.field))

    def test_all_sites_are_watertight(self):
        self.assertEqual(len(self.parts), 2*len(self.plan["lots"]))
        for name,tris in self.parts.items():
            directed = Counter((a,b) for tri in tris for a,b in zip(tri,tri[1:]+tri[:1]))
            for (a,b),count in directed.items():
                self.assertEqual(count,1,name)
                self.assertEqual(directed[b,a],1,name)
            self.assertLess(min(v[2] for tri in tris for v in tri),0)
            for tri in tris:
                self.assertGreater(hypot(*normal(tri)),1e-5,name)
        with self.assertRaises(ValueError):
            list(surfaces(self.plan,array("H",[32768])))

    def test_positive_roofs_and_open_lift_reservations(self):
        roads = {r["id"]:r for r in self.plan["roads"]}
        for lot in self.plan["lots"]:
            pad = self.parts["Pad_"+lot["id"]]
            top = [tri for tri in pad if normal(tri)[2]>0]
            self.assertEqual(len(top),2)
            self.assertEqual(set(v for t in top for v in t), set(map(tuple,lot["foundation"]["outlineCm"])))
            walk = self.parts["Walk_"+lot["id"]]
            path = lot["access"]["pathCm"]
            mode = lot["access"]["mode"]
            up = [tri for tri in walk if normal(tri)[2]>0]
            self.assertEqual(len(up),{"straight":4,"return":8,"lift_required":2}[mode])
            vertices = set(v for t in up for v in t)
            x,y,_ = lot["doorCm"]
            theta = radians(lot["yawDeg"])
            offsets = [-(a-x)*sin(theta)+(b-y)*cos(theta) for a,b,h in vertices]
            self.assertAlmostEqual(min(offsets),150 if mode=="lift_required" else 0,delta=.2)
            # The outer corners must each sit on the inclined street profile.
            road = roads[lot["road"]]
            curb = [p for p in vertices if hypot(p[0]-path[-1][0],p[1]-path[-1][1])<76]
            self.assertEqual(len(curb),2)
            for xx,yy,height in curb:
                profiles = [r["pointsCm"][1] for r in road["sections"]]
                best = None
                for a,b in zip(profiles, profiles[1:]):
                    dx,dy = b[0]-a[0],b[1]-a[1]
                    u = ((xx-a[0])*dx+(yy-a[1])*dy)/(dx*dx+dy*dy)
                    u = max(0,min(1,u))
                    distance = hypot(xx-a[0]-u*dx,yy-a[1]-u*dy)
                    candidate = (distance,a[2]+(b[2]-a[2])*u)
                    if best is None or candidate<best:
                        best = candidate
                self.assertAlmostEqual(best[0],road["widthCm"]/2,delta=.2)
                self.assertAlmostEqual(height,best[1],delta=.1)

    def test_kerb_matches_every_external_segment(self):
        network = deck(self.plan)
        index = _boundary(network)
        roads = {r["id"]:r for r in self.plan["roads"]}
        outlines = set()
        for group in network.values():
            for tri in group:
                for a,b in zip(tri,tri[1:]+tri[:1]):
                    if (b,a) in outlines:
                        outlines.remove((b,a))
                    else:
                        outlines.add((a,b))
        linked = dict(surfaces(self.plan,self.field,network=network))
        self.assertEqual(list(linked),list(self.parts))
        split = 0
        steep = set()
        for lot in self.plan["lots"]:
            name = lot["id"]
            self.assertEqual(linked["Pad_"+name],self.parts["Pad_"+name])
            tris = linked["Walk_"+name]
            edges = Counter((a,b) for tri in tris for a,b in zip(tri,tri[1:]+tri[:1]))
            self.assertTrue(all(n==edges[b,a]==1 for (a,b),n in edges.items()),name)
            top = {v for tri in tris if normal(tri)[2]>0 for v in tri}
            raw = _walk(lot,roads[lot["road"]],index)
            prior = {v for face in raw for v in face}
            # No footprint expansion, door-edge movement or lift filling.
            self.assertEqual({v[:2] for v in top},{v[:2] for v in prior})
            self.assertTrue(set(raw[0][:2])<=top)
            up = [tri for tri in tris if normal(tri)[2]>0]
            grades = [hypot(x,y)/z for x,y,z in map(normal,up)]
            if max(grades)>1/12+1e-6:
                steep.add(name)
            if lot["access"]["mode"]!="lift_required":
                self.assertLessEqual(max(grades[:2]),.0198+1e-8)
                if lot["access"]["mode"]=="return":
                    self.assertLessEqual(max(grades[4:6]),.0198+1e-8)
            if name=="L0043":
                self.assertAlmostEqual(max(grades),.0828602,delta=1e-6)
            goal = lot["access"]["pathCm"][-1]
            angle = radians(lot["yawDeg"])
            c,s = cos(angle),sin(angle)
            def position(p):
                return c*(p[0]-goal[0])+s*(p[1]-goal[1])
            curb = sorted((v for v in top if dist(v[:2],goal[:2])<76),key=position)
            self.assertEqual(set(curb),{v for v in prior if dist(v[:2],goal[:2])<76})
            self.assertGreaterEqual(len(curb),2,name)
            self.assertAlmostEqual(position(curb[-1])-position(curb[0]),150,delta=1e-6)
            split += len(curb)>2
            for a,b in zip(curb,curb[1:]):
                # A snapped chord spanning two different road triangles would
                # not lie on one single street edge in all three dimensions.
                self.assertEqual(edges[b,a],1,name)
                self.assertTrue(any(dist(p,a)+dist(a,b)+dist(b,q)-dist(p,q)<1e-7
                                    for p,q in outlines if abs(p[0]-a[0])<2200),name)
            if lot["access"]["mode"]=="lift_required":
                x,y,_ = lot["doorCm"]
                self.assertAlmostEqual(min((v[1]-y)*c-(v[0]-x)*s for v in top),150,delta=.2)
        self.assertGreater(split,200)
        self.assertEqual(steep,{"L0272","L0583","L0618","L0802"})
        with self.assertRaisesRegex(ValueError,"kerb"):
            list(surfaces(self.plan,self.field,network={}))

    def test_ground_ridge_under_changed_approach(self):
        meta = dict(firstVertexCm=(0,0),scale=(100,100,128),resolution=3)
        field = array("H",[32768])*9
        # The centre peak lies inside this triangle, away from its vertices.
        tri = ((10,10,5),(190,10,5),(100,190,5))
        self.assertTrue(_above_grade(tri,meta,field))
        field[4] += 6
        self.assertFalse(_above_grade(tri,meta,field))
        # The opposite diagonal can hide a ridge even in a single cell.
        field[0] += 6
        self.assertFalse(_above_grade(((0,80,5),(80,0,5),(90,0,5)),meta,field))
