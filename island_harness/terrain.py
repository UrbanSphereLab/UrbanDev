"""Export a surveyed town plan to Unreal Landscape R16 and centimetre anchors.

    python -m island_harness.terrain --city run/city.json --out run/terrain

The map preserves the natural relief. Earthworks, pavement and building plinths
are specified separately so they can be built in the appropriate month. No
building meshes or substitute assets are generated.
"""
import argparse
from array import array
from collections import Counter
import csv
import hashlib
import json
from math import atan2, ceil, cos, degrees, dist, floor, hypot, isfinite, sin
from pathlib import Path
import sys

from .land import _intersects

# 16 x 16 components, each with four 63 x 63 quad sections.
RESOLUTION = 2017
Z_SCALE = 50
LANDING = 1.5
DECK = .10
MAX_GRADE = 1/12  # Design target only, not an accessibility certification.


def _cm(point):
    x, y, z = point
    return [round(100*x, 3), round(-100*y, 3), round(100*z, 3)]


def _heading(a,b):
    return round(degrees(atan2(a[1]-b[1], b[0]-a[0])), 6)


def _heightfield(terrain, resolution=RESOLUTION):
    """North first, little endian, sea level at code 32768. No normalization."""
    n, z = terrain["n"], terrain["heights"]
    if (n < 2 or len(z) != n*n or not terrain["size"] > 0
            or not all(isfinite(h) and -128 <= h <= 32767/256 for h in z)):
        raise ValueError("Invalid grid or elevation outside Landscape encoding range")
    axis = []
    for k in range(resolution):
        x = (n-1)*k/(resolution-1)
        i = min(floor(x), n-2)
        axis.append((i, x-i))
    out = array("H")
    for j,v in reversed(axis):
        base = j*n
        for i,u in axis:
            k = base+i
            if u+v <= 1:
                h = z[k]*(1-u-v)+z[k+1]*u+z[k+n]*v
            else:
                h = z[k+n+1]*(u+v-1)+z[k+1]*(1-v)+z[k+n]*(1-u)
            out.append(32768 + round(h*12800/Z_SCALE))
    if out.itemsize != 2:
        raise RuntimeError("Expected 16-bit unsigned short")
    return out


def _survey(field,size,n=RESOLUTION):
    """Sample the exported grid, including quantization, for earthwork estimates."""
    scale = (n-1)/size

    def sample(x,y):
        a, b = (x+size/2)*scale, (size/2-y)*scale
        if not (0<=a<=n-1 and 0<=b<=n-1):
            raise ValueError("Plan outside the landscape")
        i, j = min(floor(a),n-2),min(floor(b),n-2)
        u, v, k = a-i,b-j,j*n+i
        h = (field[k]*(1-u)+field[k+1]*u)*(1-v)+(field[k+n]*(1-u)+field[k+n+1]*u)*v
        return (h-32768)*Z_SCALE/12800
    return sample


def _road(row, sample):
    points = row["points"]
    a, b = points[0], points[-1]
    length = dist(a[:2],b[:2])
    if length <= 0:
        raise ValueError("Zero length road")
    dx, dy = (b[0]-a[0])/length, (b[1]-a[1])/length
    half = row["width"]/2
    sections = []
    for x,y,z in points:
        # Left and right as seen from the start in the direction of travel.
        cross = [(x-dy*s,y+dx*s,z+DECK) for s in (half,0,-half)]
        sections.append(dict(pointsCm=list(map(_cm,cross)),
                             deckMinusGroundCm=[round(100*(h-sample(u,v)),2) for u,v,h in cross]))
    return dict(id=row["id"], district=row["district"], month=row["month"],
                depends=row.get("depends"), roadClass=row["class"], widthCm=100*row["width"],
                yawDeg=_heading(a,b), sections=sections)


def _foundation(lot, sample, u,v):
    """Return an oriented pad outline, perimeter heights and interior extrema."""
    w,d = lot["w"],lot["d"]
    nx,ny = ceil(w),ceil(d)
    grid = {}
    for i in range(nx+1):
        for j in range(ny+1):
            a,b = w*(i/nx-.5),d*(j/ny-.5)
            x,y = lot["x"]+u[0]*a+v[0]*b,lot["y"]+u[1]*a+v[1]*b
            grid[i,j] = (x,y,sample(x,y))
    corners = [grid[k] for k in ((0,ny),(nx,ny),(nx,0),(0,0))]
    level = lot["z"]
    minimum = min(p[2] for p in grid.values())
    maximum = max(p[2] for p in grid.values())
    return dict(outlineCm=[_cm((x,y,level)) for x,y,_ in corners],
                groundCornersCm=[_cm(p) for p in corners],
                plinthBottomCm=round((minimum-.15)*100,2),
                maxExposedCm=round(max(0,level-minimum)*100,2),
                maxCutCm=round(max(0,maximum-level)*100,2))


def _curb(street, x, y):
    a,b = street[0],street[-1]
    dx,dy = b[0]-a[0],b[1]-a[1]
    f = ((x-a[0])*dx+(y-a[1])*dy)/(dx*dx+dy*dy)
    if not 0<=f<=1:
        raise ValueError("Entrance projects beyond street end")
    k = f*(len(street)-1)
    i = min(int(k),len(street)-2)
    z = street[i][2]*(1-k+i) + street[i+1][2]*(k-i)
    return z + DECK, f


def _access(lot, road, u, v, sample, obstacles):
    """Plan a 1.5 m walk from the door to the road reserve, with flat landings.

    Try a direct approach, then either side along the frontage. A connection
    requiring a lift or further conflict resolution is never tagged as a ramp.
    """
    x,y,z = lot["entrance"]
    points = road["points"]
    gap = (points[0][0]-x)*v[0] + (points[0][1]-y)*v[1] - road["width"]/2
    if gap <= LANDING:
        raise ValueError("Insufficient frontage for a landing")
    half = LANDING/2

    def place(a,b,h):
        return (x+u[0]*a+v[0]*b,y+u[1]*a+v[1]*b,h)

    def candidate(side):
        # Keep the horizontal return clear of both property sidelines.
        off = side*(lot["w"]/2-half-.1)
        end = place(off,gap,0)
        street, fraction = _curb(points,*end[:2])
        rise = z-street
        run = gap-LANDING + (abs(off)-LANDING if side else 0)
        grade = abs(rise)/run if run>0 else float("inf")
        path = [(x,y,z)]
        if grade > MAX_GRADE:
            if side:
                return None
            mode = "lift_required"
            path.extend([place(0,half,z),place(0,half,street)])
        elif not side:
            mode = "straight"
            path.append(place(0,LANDING,z))
        else:
            mode = "return"
            landing = street + rise*(gap-LANDING)/run
            path.extend([place(0,half,z),place(side*half,half,z),
                         place(off-side*half,half,landing),place(off,half,landing),
                         place(off,LANDING,landing)])
        path.append(place(off,gap,street))
        landings = [_cm(place(0,half,z))]
        if side:
            landings.append(_cm(place(off,half,landing)))
        elif mode == 'lift_required':
            landings.append(_cm(place(0,half,street)))
        # Compare the full width of each link with other lots and approaches.
        boxes = [(place(0,half,z)[:2],u,v,half,half)]
        if side:
            boxes.append((place(off,half,landing)[:2],u,v,half,half))
        terrain_deltas = []
        for a,b in zip(path,path[1:]):
            length = dist(a[:2],b[:2])
            if length < .0001:
                continue
            dx,dy = (b[0]-a[0])/length,(b[1]-a[1])/length
            mid = ((a[0]+b[0])/2,(a[1]+b[1])/2)
            boxes.append((mid,(dx,dy),(-dy,dx),length/2,half))
            steps = ceil(length/.5)
            for i in range(steps+1):
                p,q,h = [s+(t-s)*i/steps for s,t in zip(a,b)]
                for k in (-half,0,half):
                    terrain_deltas.append(h-sample(p-k*dy,q+k*dx))
        conflicts = sorted({ident for ident,box in obstacles
                            if any(_intersects(box,part,0) for part in boxes)})
        plan = dict(mode=mode, widthCm=150, landingsCm=landings, road=road["id"],
                    roadFraction=round(fraction,7),
                    doorMinusCurbCm=round(100*rise,2), pathCm=list(map(_cm,path)),
                    rampGrade=None if mode=="lift_required" else round(grade,6),
                    maxCutCm=round(-100*min(0,min(terrain_deltas)),2),
                    maxFillCm=round(100*max(0,max(terrain_deltas)),2),
                    conflicts=conflicts, needsDetail=bool(conflicts) or mode=="lift_required")
        return (bool(conflicts),mode=="lift_required",side!=0,grade),plan,boxes

    choices = [candidate(s) for s in (0,-1,1)]
    _, plan, boxes = min((c for c in choices if c), key=lambda c:c[0])
    return plan,boxes


def _lots(city, sample):
    roads = {r["id"]:r for r in city["roads"]}
    boxes = []
    for r in city["roads"]:
        a,b = r["points"][0][:2],r["points"][-1][:2]
        length = dist(a,b)
        dx,dy = (b[0]-a[0])/length,(b[1]-a[1])/length
        boxes.append((r["id"],(((a[0]+b[0])/2,(a[1]+b[1])/2),
                               (dx,dy),(-dy,dx),length/2,r["width"]/2)))
    for p in city["lots"]:
        c,s = cos(p["yaw"]),sin(p["yaw"])
        boxes.append((p["id"],((p["x"],p["y"]),(c,s),(s,-c),p["w"]/2,p["d"]/2)))
    for p in sorted(city["lots"],key=lambda p:(p["month"],p["id"])):
        road = roads[p["road"]]
        if road["month"]>=p["month"]:
            raise ValueError("Lot precedes its road")
        c,s = cos(p["yaw"]),sin(p["yaw"])
        u,v = (c,s),(s,-c)
        entry = p["entrance"]
        # Circumscribed circles cheaply reject distant potential conflicts.
        reach = hypot(p["w"]/2+2,dist(road["points"][0][:2],road["points"][-1][:2]))
        nearby = [(k,b) for k,b in boxes if k not in (p["id"],p["road"])
                  and dist(b[0],entry[:2]) < reach + hypot(b[3],b[4])]
        access, parts = _access(p, road, u, v, sample, nearby)
        boxes.extend((p["id"],part) for part in parts)
        yield dict(id=p["id"], district=p["district"], kind=p["kind"], style=p["style"],
                   month=p["month"], road=p["road"], floors=p["floors"],
                   centerCm=_cm((p["x"],p["y"],p["z"])), doorCm=_cm(entry),
                   sizeCm=[round(p[k]*100,3) for k in ("w","d","h")], yawDeg=round(-degrees(p["yaw"]),6),
                   foundation=_foundation(p,sample,u,v), access=access)


def export(city_file, out):
    """Write a new independent import bundle. Never overwrite an existing one."""
    data = Path(city_file).read_bytes()
    city = json.loads(data)
    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    size = city["terrain"]["size"]
    field = _heightfield(city["terrain"])
    sample = _survey(field,size)
    roads = [_road(r,sample) for r in city["roads"]]
    lots = list(_lots(city,sample))
    values = Counter(p["access"]["mode"] for p in lots)
    summary = dict(roads=len(roads),lots=len(lots),access=dict(values),
                   conflicts=sum(bool(p["access"]["conflicts"]) for p in lots),
                   needsDetail=sum(p["access"]["needsDetail"] for p in lots),
                   maxGrade=max(p["access"]["rampGrade"] or 0 for p in lots),
                   maxPlinthCm=max(p["foundation"]["maxExposedCm"] for p in lots))
    if sys.byteorder == "big":
        field.byteswap()
    binary = field.tobytes()
    spacing = size*100/(RESOLUTION-1)
    manifest = dict(schema="island-landscape/1", seed=city["seed"], months=city["months"],
                    cityHash=hashlib.sha256(data).hexdigest(),
                    landscape=dict(file="island.r16",sha256=hashlib.sha256(binary).hexdigest(),
                                   resolution=RESOLUTION, scale=[spacing,spacing,Z_SCALE],
                                   firstVertexCm=[-50*size,-50*size], waterCm=0, waterCode=32768,
                                   sectionQuads=63, sectionsPerComponentAxis=2, componentsPerAxis=16),
                    summary=summary, roads=roads, lots=lots)
    out.mkdir(parents=True,exist_ok=False)
    (out/"island.r16").write_bytes(binary)
    (out/"placements.json").write_text(json.dumps(manifest,ensure_ascii=False,
                                       separators=(",",":"),allow_nan=False),encoding="utf-8")
    with (out/"anchors.csv").open("w",newline="",encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Name","Month","District","Road","Kind","Style","X","Y","Z","Yaw",
                         "Width","Depth","Height","DoorX","DoorY","DoorZ","Access","NeedsDetail"])
        for p in lots:
            writer.writerow([p["id"],p["month"],p["district"],p["road"],p["kind"],p["style"],
                             *p["centerCm"],p["yawDeg"],*p["sizeCm"],*p["doorCm"],
                             p["access"]["mode"],p["access"]["needsDetail"]])
    (out/"IMPORT.md").write_text(f"""# UE Landscape import

Use Landscape > Import from File with island.r16, unsigned little-endian
2017 x 2017, no Y flip. Use 63 quads per section, 2 x 2 sections per component,
16 x 16 components. Set scale to ({spacing:.9f}, {spacing:.9f}, {Z_SCALE}).
Place the landscape so its first vertex is at X = Y = {-50*size:g} cm
and the grid centre is at X = Y = 0. Landscape actor Z and sea level are 0 cm.
The first row is north. World centimetres = (100x, -100y, 100z) for source
metres. Height cm = (code - 32768) * {Z_SCALE} / 128. There is no water mesh.

placements.json carries the original file digest, the heightfield digest,
cross sections and pad details. anchors.csv has one row per building site.
All coordinates and dimensions are centimetres. Apply each row only from
its completion month. Author the asset pivot at the pad centre, with the
longitudinal frontage along local +X and the door facing local +Y. Apply
Yaw degrees about +Z. For a door-only asset, snap its threshold to DoorXYZ.
Keep original asset proportions and check fit before placing a reviewed model.

Road cross sections run left, centre, right, with finished deck 10 cm over
the centreline. Join and grade intersections before paving. Plinth outlines
start at the two front corners. Bottoms allow 15 cm below the surveyed low.
Access paths run from the entrance to the curb. Straight and return layouts
use a 150 cm width and 1:12 maximum design grade. Lift records indicate
reserved vertical travel and require individual design. Check conflicts
before construction. All are placement instructions, not walkability tests.
Terrain is resampled from the source grid. Cut/fill estimates do not deform
the natural terrain. landingsCm lists the centres of 150 cm square pads. Check slopes, drainage, footings, landings and collision
in-engine after final grading. No buildings or temporary meshes are included.
""",encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(export(args.city,args.out),indent=2))
