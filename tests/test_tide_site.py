"""Checks for street intersections and the UE site import package."""
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import hypot
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from island_harness.land import generate
from island_harness.site import layer, mesh, prepare
from island_harness.streets import deck, fit_junctions, normal, solids
from island_harness.terrain import _road


def _plan():
    """Three approaches and one entrance facing the kerb on the north side."""
    def arm(name, x, y):
        row = {"id": name, "width": 7, "month": 1, "district": 0, "class": "local",
               "points": [(0, 0, 2), (x/2, y/2, 2), (x, y, 2)]}
        return _road(row, lambda u, v: 1)

    outline = [[-1900, -800, 220], [-1100, -800, 220],
               [-1100, -1600, 220], [-1900, -1600, 220]]
    lot = dict(id="L0001", road="R0001", month=2, yawDeg=0,
               foundation=dict(outlineCm=outline, plinthBottomCm=85),
               access=dict(widthCm=150, mode="straight", rampGrade=1/30,
                           pathCm=[[-1500, -800, 220], [-1500, -650, 220], [-1500, -350, 210]]))
    return dict(cityHash=sha256(b"example").hexdigest(),
                landscape=dict(resolution=101, scale=[100, 100, 128], firstVertexCm=[-5000, -5000],
                               waterCm=0, waterCode=32768, file="island.r16",
                               sha256=sha256(b"natural").hexdigest()),
                roads=[arm("R0001", -30, 0), arm("R0002", 30, 0), arm("R0003", 0, -30)],
                lots=[lot])


def _edges(groups):
    for name, triangles in groups.items():
        for tri in triangles:
            for a, b in zip(tri, tri[1:]+tri[:1]):
                yield (a, b), name


class StreetsTest(unittest.TestCase):
    def test_every_812_approach_shares_one_complete_edge_with_its_junction(self):
        roads = [_road(r, lambda x, y: 0) for r in generate(812)["roads"]]
        groups = deck(dict(roads=roads))
        nodes = defaultdict(list)
        for road in roads:
            for end in (0, -1):
                p = tuple(road["sections"][end]["pointsCm"][1])
                nodes[p].append(road["id"])
        junctions = {k: v[0][0] for k, v in groups.items() if k.startswith("J")}
        self.assertEqual(Counter(junctions.values()), Counter(k for k, v in nodes.items() if len(v)>1))
        self.assertEqual(set(groups)-set(junctions), {r["id"] for r in roads})
        # Check winding on the exported float32 triangles too. A short edge
        # that survives in double precision could collapse far from the origin.
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"Deck.glb"
            info = mesh(path, groups.items(), 430)
            blob = path.read_bytes()
        start = 28+struct.unpack_from("<I", blob, 12)[0]
        tri = struct.Struct("<3f20x3f20x3f20x")
        self.assertEqual(len(blob)-start, tri.size*sum(map(len, groups.values())))
        for name, rows in groups.items():
            first, count = info["groups"][name]
            self.assertEqual(count, len(rows))
            for i, t in enumerate(rows, first):
                self.assertGreater(normal(t)[2], 0, name)
                x, _, z, u, _, v, a, _, b = tri.unpack_from(blob, start+tri.size*i)
                self.assertGreater((v-z)*(a-x)-(u-x)*(b-z), 0, name)
        edges = {}
        for edge, name in _edges(groups):
            self.assertNotIn(edge, edges, name)
            edges[edge] = name
        seams = defaultdict(list)
        for (a, b), name in edges.items():
            other = edges.get((b, a))
            if name in junctions and other != name:
                center = junctions[name]
                if center in (a, b):
                    self.fail("Open radial edge at "+name)
                if other:
                    seams[center].append(other)
        for center in junctions.values():
            self.assertCountEqual(seams[center], nodes[center])

    def test_skirting_only_around_boundary_with_shared_vertical_edges(self):
        plan = _plan()
        groups = deck(plan)
        top = dict(_edges(groups))
        external = [(a, b) for a, b in top if (b, a) not in top]
        field = [32768+100]*101**2
        field[46*101+35] -= 15
        parts = dict(solids(groups, plan["landscape"], field))
        self.assertEqual(sum(len(parts[k])-len(v) for k, v in groups.items()), 2*len(external))
        edges = Counter(edge for edge, name in _edges(parts))
        self.assertEqual(set(edges.values()), {1})
        unmatched = [(a, b) for a, b in edges if (b, a) not in edges]
        self.assertTrue(all(max(a[2], b[2]) <= 92 for a, b in unmatched))
        self.assertEqual({a[2] for a, b in unmatched}, {77, 92})
        self.assertCountEqual([(a[:2], b[:2]) for a, b in unmatched],
                              [(a[:2], b[:2]) for a, b in external])

    def test_junction_cut_preserves_slope_and_unaffected_samples(self):
        meta = dict(resolution=11, firstVertexCm=[-500, -500], scale=[100, 100, 64])
        field = [32768+600]*121
        tri = ((0, 0, 210), (200, 0, 230), (0, 200, 200))
        groups = {"J1": [tri], "R1": [tuple((x-300, y-300, z) for x, y, z in tri)]}
        result = fit_junctions(groups, meta, field)
        self.assertEqual(field[5*11+5], 32768+2*(210-4))
        self.assertEqual(field[6*11+6], 32768+2*(215-4))
        self.assertEqual(field[4*11+4], 32768+2*(205-4))
        self.assertEqual(field[2*11+2], 32768+600)
        self.assertEqual(result["cutVertices"], sum(v < 32768+600 for v in field))
        self.assertAlmostEqual(result["cutM3"], sum(32768+600-v for v in field)*.005)
        self.assertEqual(fit_junctions(groups, meta, field), dict(cutVertices=0, cutM3=0))

    def test_unsafe_street_geometry_is_rejected(self):
        for x, y in ((100, 0), (3000, 10)):
            plan = _plan()
            plan["roads"][-1]["sections"][-1]["pointsCm"][1] = [x, y, 210]
            with self.subTest(endpoint=(x,y)), self.assertRaises(ValueError):
                deck(plan)
        for x, z, order in ((0, 3, 1), (5000, 210, 1), (0, 210, -1)):
            tri = ((x, 0, z), (x+100, 0, z), (x, 100, z))[::order]
            with self.subTest(tri=tri), self.assertRaises(ValueError):
                fit_junctions({"J1": [tri]}, _plan()["landscape"], [32768+500]*101**2)


class SiteTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_glb_coordinates_orientation_normals_uvs_and_ranges(self):
        path = self.root/"Roads.glb"
        a, b, c, d = (-100, 200, 300), (400, 200, 300), (400, 600, 350), (-100, 200, 25)
        info = mesh(path, [("road", [(a,b,c)]), ("wall", [(a,d,b)])], 400)
        self.assertEqual(info["boundsCm"], [[-100, 200, 25], [400, 600, 350]])
        self.assertEqual(info["groups"], {"road": [0, 1], "wall": [1, 1]})
        data = path.read_bytes()
        magic, version, length, size, kind = struct.unpack_from("<4sIII4s", data)
        self.assertEqual((magic, version, length, size%4, kind), (b"glTF", 2, len(data), 0, b"JSON"))
        spec = json.loads(data[20:20+size])
        self.assertEqual(spec["meshes"][0]["primitives"][0]["attributes"],
                         dict(POSITION=0, NORMAL=1, TEXCOORD_0=2))
        self.assertEqual(spec["bufferViews"][0]["byteStride"], 32)
        self.assertEqual([(s["byteOffset"],s["componentType"],s["count"]) for s in spec["accessors"]],
                         [(0,5126,6), (12,5126,6), (24,5126,6)])
        self.assertEqual(struct.unpack_from("<I4s", data, 20+size), (192, b"BIN\0"))
        verts = list(struct.iter_unpack("<8f", data[28+size:]))
        self.assertEqual([p[:3] for p in verts], [(4,3.5,6), (4,3,2), (-1,3,2),
                                                  (4,3,2), (-1,.25,2), (-1,3,2)])
        for tri in (verts[:3], verts[3:]):
            axis = normal(tri)
            for p in tri:
                self.assertAlmostEqual(hypot(*p[3:6]), 1)
                self.assertAlmostEqual(sum(x*y for x,y in zip(axis, p[3:6]))/hypot(*axis), 1)
            uv = [(p[6], p[7], 0) for p in tri]
            self.assertGreater(abs(normal(uv)[2]), 0)

    def test_mesh_rejects_bad_groups_before_writing(self):
        path = self.root/"Roads.glb"
        a,b,c = (0,0,0), (100,0,0), (100,100,0)
        for groups in ([("r", [])], [("r", [(a,a,c)])], [("r", [(a,b,c)])]*2):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                mesh(path, groups, 400)
            self.assertFalse(path.exists())

    def _inputs(self):
        plan = _plan()
        terrain = self.root/"terrain"
        ground = self.root/"build"/"ground"
        terrain.mkdir()
        ground.mkdir(parents=True)
        raw = json.dumps(plan).encode()
        (terrain/"placements.json").write_bytes(raw)
        samples = [32768+100]*101**2
        samples[50*101+50] = 32768+300
        binary = struct.pack("<10201H", *samples)
        (ground/"graded.r16").write_bytes(binary)
        grade = dict(cityHash=plan["cityHash"], placementsHash=sha256(raw).hexdigest(),
                     naturalHash=plan["landscape"]["sha256"],
                     landscape=dict(plan["landscape"], file="graded.r16", sha256=sha256(binary).hexdigest()))
        (ground/"grading.json").write_bytes(json.dumps(grade).encode())
        return terrain, ground.parent, grade

    def test_reproducible_package_keeps_provisional_ground_and_digests(self):
        terrain, build, grade = self._inputs()
        flow = dict(cityHash=grade["cityHash"], diversions=[])
        (build/"drainage.json").write_bytes(json.dumps(flow).encode())
        first, second = self.root/"a", self.root/"b"
        info = prepare(terrain, build, first)
        self.assertEqual(info, prepare(terrain, build, second))
        self.assertEqual(info, json.loads((first/"site.json").read_bytes()))
        self.assertEqual((info["roads"], info["junctions"], info["lots"]), (3,1,1))
        self.assertEqual(set(info["meshes"]), {"Roads", "Pads", "Walks"})
        for name, obj in info["meshes"].items():
            self.assertEqual(obj["sha256"], sha256((first/(name+".glb")).read_bytes()).hexdigest())
            self.assertEqual(obj["triangles"], sum(n for i,n in obj["groups"].values()))
        for f in first.iterdir():
            self.assertEqual(f.read_bytes(), (second/f.name).read_bytes())
        old = (build/"ground"/"graded.r16").read_bytes()
        new = (first/"graded.r16").read_bytes()
        report = json.loads((first/"grading.json").read_bytes())
        self.assertEqual(grade["landscape"]["sha256"], sha256(old).hexdigest())
        self.assertEqual(report["provisionalGroundHash"], sha256(old).hexdigest())
        self.assertEqual(report["landscape"]["sha256"], sha256(new).hexdigest())
        self.assertEqual(info["landscape"], sha256(new).hexdigest())
        self.assertEqual(report["junctionAdjustment"]["cutVertices"], 1)
        self.assertEqual(struct.unpack_from("<H", new, len(new)//2-1)[0], 32768+206)
        planning = json.loads((first/"planning.json").read_bytes())
        self.assertEqual(planning["drainage"], flow)
        self.assertEqual(planning["paths"], [])
        with self.assertRaises(FileExistsError):
            prepare(terrain, build, first)

    def test_input_mismatches_leave_no_partial_package(self):
        terrain, build, grade = self._inputs()
        out = self.root/"out"
        ground = build/"ground"
        binary = (ground/"graded.r16").read_bytes()
        changed_grid = dict(firstVertexCm=[-4800,-5000], scale=[100,100,64], resolution=100,
                            waterCode=32778, waterCm=10)
        for key in ("cityHash", "placementsHash", "naturalHash", *changed_grid,
                    "binary", "truncated", "drainage"):
            bad = json.loads(json.dumps(grade))
            data = binary
            if key in changed_grid:
                bad["landscape"][key] = changed_grid[key]
            elif key == "binary":
                data = b"\0\0"+binary[2:]
            elif key == "truncated":
                data = binary[:-2]
                bad["landscape"]["sha256"] = sha256(data).hexdigest()
            elif key == "drainage":
                (build/"drainage.json").write_bytes(b'{"cityHash":"other"}')
            else:
                bad[key] = "other"
            (ground/"graded.r16").write_bytes(data)
            (ground/"grading.json").write_bytes(json.dumps(bad).encode())
            with self.subTest(cause=key):
                with self.assertRaises(ValueError):
                    prepare(terrain, build, out/key)
                self.assertFalse((out/key).exists())

    def test_planning_uses_steepest_upward_face_even_when_centerline_is_flat(self):
        plan = _plan()
        plan["lots"][0]["access"].update(mode="lift_required", rampGrade=0)
        a,b,c,d = (0,0,10), (300,0,10), (0,300,40), (0,0,100)
        result = layer(plan, [("Walk_L0001", [(a,b,c), (a,d,b)])])
        self.assertEqual(result["lifts"], ["L0001"])
        self.assertEqual(result["approaches"]["L0001"]["gradePct"], 10)
        self.assertEqual(result["approaches"]["L0001"]["outlines"], [[[0,0],[3,0],[0,-3]]])
        self.assertEqual(result["paths"], [dict(id="L0001", maxGradePct=10,
                                                maxGradeAtCm=[100,100,20], centerlineGrade=0)])


if __name__ == "__main__":
    unittest.main()
