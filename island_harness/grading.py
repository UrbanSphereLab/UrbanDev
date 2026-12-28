"""Grade a completed island under its finished surfaces (UE cm, north first).

    python -m island_harness.grading --terrain run/terrain --out run/build/ground

No actor or finished surface is moved. The R16 represents compacted ground
below the decks. A narrow slab needs side faces, and lift and retaining
details still need a site-specific design. See grading.json for exceptions.
"""
from argparse import ArgumentParser
from array import array
from collections import Counter
from hashlib import sha256
from itertools import pairwise
import json
from math import ceil, cos, floor, hypot, radians, sin
from pathlib import Path
import sys

BED_CM = {"road":12, "access":12, "pad":18}
TIE_CM = {"road":460, "access":250, "pad":420}
CLEAR_CM = 2
DEEP_CM = 40
SLOPE = .5


def _strips(plan):
    """One inclined rectangle per interval, plus horizontal pads and landings."""
    for r in plan["roads"]:
        for first,last in pairwise(r["sections"]):
            yield "road",r["id"],first["pointsCm"][1],last["pointsCm"][1],r["widthCm"]
    for p in plan["lots"]:
        angle = radians(p["yawDeg"])
        # Local +Y points from the building centre towards the entrance.
        dx,dy = -sin(angle),cos(angle)

        def platform(pos,w,d):
            x,y,z = pos
            return (x-dx*d/2,y-dy*d/2,z),(x+dx*d/2,y+dy*d/2,z),w

        yield "pad",p["id"],*platform(p["centerCm"],*p["sizeCm"][:2])
        link = p["access"]
        width = link["widthCm"]
        for first,last in pairwise(link["pathCm"]):
            if first[:2] != last[:2]:  # no ramp through the vertical lift
                yield "access",p["id"],first,last,width
        for landing in link["landingsCm"]:
            yield "access",p["id"],*platform(landing,width,width)


class _Site:
    def __init__(self, meta, source):
        n = self.n = meta["resolution"]
        self.x0,self.y0 = meta["firstVertexCm"]
        self.step,yscale,zscale = meta["scale"]
        if (not 2 <= n or len(source)!=2*n*n or self.step!=yscale or self.step<=0
                or zscale<=0 or meta["waterCode"]!=32768 or meta["waterCm"]!=0):
            raise ValueError("Expected a metric, square, sea-level centred Landscape")
        self.unit = zscale/128
        self.natural = array("H")
        self.natural.frombytes(source)
        if sys.byteorder=="big":
            self.natural.byteswap()
        self.weight = array("f",[0])*(n*n)
        self.strength = array("f",[0])*(n*n)
        self.goal = array("d",[0])*(n*n)
        self.limit = array("d",[float("inf")])*(n*n)
        self.street = {}
        self.junctions = {}

    def grade(self, kind, ident, start, end, width):
        x,y,z = start
        dx,dy,dz = end[0]-x,end[1]-y,end[2]-z
        length = hypot(dx,dy)
        if not length or width<=0:
            raise ValueError("Degenerate surface "+ident)
        u,v = dx/length,dy/length
        slope = dz/length
        n,h = self.n,self.step
        half = width*.5
        tie = TIE_CM[kind]
        shoulder = half+max(tie,2*h)
        left = max(0,ceil((min(x,end[0])-shoulder-self.x0)/h))
        right = min(n-1,floor((max(x,end[0])+shoulder-self.x0)/h))
        top = max(0,ceil((min(y,end[1])-shoulder-self.y0)/h))
        bottom = min(n-1,floor((max(y,end[1])+shoulder-self.y0)/h))
        # Any triangle influenced by a height sample lies within +/- one grid
        # interval in each axis. Project that square onto the deck's axes.
        # Cap all contributing vertices below the lowest possible deck point
        # in their support, regardless of which way the quad is triangulated.
        support = h*(abs(u)+abs(v))+.02
        weight,strength,goal,limit = self.weight,self.strength,self.goal,self.limit
        for j in range(top,bottom+1):
            b = self.y0+j*h-y
            for i in range(left,right+1):
                a = self.x0+i*h-x
                t = a*u+b*v
                cross = abs(b*u-a*v)-half
                along = max(-t,t-length)
                k = j*n+i
                if along<=support and cross<=support:
                    at = max(0,t-support) if slope>=0 else min(length,t+support)
                    limit[k] = min(limit[k],z+slope*at-CLEAR_CM)
                gap = hypot(max(0,along),max(0,cross))
                if gap>=tie:
                    continue
                level = z+slope*min(length,max(0,t))
                if kind=="road" and gap==0:
                    prior = self.street.setdefault(k,(ident,level))
                    if prior[0]!=ident:
                        pair = tuple(sorted((prior[0],ident)))
                        error = abs(prior[1]-level)
                        if pair not in self.junctions or error>self.junctions[pair][0]:
                            self.junctions[pair] = (error,i,j)
                # Smoothstep restores natural elevations along the outer seam.
                # Weight cores more strongly than adjacent shoulder influences.
                q = 1-gap/tie
                blend = q*q*(3-2*q)
                w = blend/(1+(gap/(.7*h))**2)
                strength[k] = max(strength[k],blend)
                goal[k] += (level-BED_CM[kind])*w
                weight[k] += w

    def finish(self):
        h,n,unit = self.step,self.n,self.unit
        limit,source = self.limit,self.natural
        result = array("H",source)
        changed = []
        cut = fill = deepest = highest = 0
        capped = coast = 0
        for k,w in enumerate(self.weight):
            if not w and limit[k]==float("inf"):
                continue
            old = (source[k]-32768)*unit
            desired = old + (self.goal[k]/w-old)*self.strength[k] if w else old
            code = round(desired/unit)+32768
            if (code-32768)*unit>limit[k]:
                code = floor(limit[k]/unit)+32768
                capped += 1
            if source[k]<=32768 or code<=32768:
                coast += 1
                continue
            if code>65535:
                raise ValueError("Fill exceeds R16 range")
            delta = code-source[k]
            if delta:
                result[k] = code
                changed.append(k)
                cut += max(0,-delta)
                fill += max(0,delta)
                deepest = max(deepest,-delta)
                highest = max(highest,delta)
        steep = 0
        maximum = 0
        for k in changed:
            i,j = k%n,k//n
            for d in (-n,-1,1,n):
                if ((d==-1 and i==0) or (d==1 and i==n-1) or
                        (d==-n and j==0) or (d==n and j==n-1)):
                    continue
                if d<0 and result[k+d]!=source[k+d]:
                    continue
                slope = abs(result[k+d]-result[k])*unit/h
                maximum = max(maximum,slope)
                steep += slope>SLOPE
        stats = dict(changedVertices=len(changed), constrainedVertices=capped,
                     coastlineProtectedVertices=coast, cutM3=round(cut*unit*h*h/1e6,2),
                     fillM3=round(fill*unit*h*h/1e6,2), maxCutCm=round(deepest*unit,2),
                     maxFillCm=round(highest*unit,2), maxModifiedEdgeSlope=round(maximum,5),
                     edgesOverSlope=steep)
        return result, stats

    def ground_range(self, field, x, y):
        # Evaluate both possible triangulations for the single cell.
        a,b = (x-self.x0)/self.step,(y-self.y0)/self.step
        if not (0<=a<=self.n-1 and 0<=b<=self.n-1):
            raise ValueError("Footprint extends beyond Landscape")
        i,j = min(self.n-2,floor(a)),min(self.n-2,floor(b))
        u,v = a-i,b-j
        k = i+j*self.n
        p,q,r,s = field[k],field[k+1],field[k+self.n],field[k+self.n+1]
        base = p*(1-u-v)+q*u+r*v
        twist = s+p-q-r
        z1 = base + max(0,u+v-1)*twist
        z2 = base + min(u,v)*twist
        return (min(z1,z2)-32768)*self.unit,(max(z1,z2)-32768)*self.unit

    def audit(self, plan, field):
        stats = {name:Counter(samples=0,penetrations=0,underClearance=0,overDepth=0)
                 for name in BED_CM}
        ranges = {name:[float("inf"),-float("inf")] for name in BED_CM}
        affected = {name:{} for name in BED_CM}
        for kind,ident,start,end,width in _strips(plan):
            x,y,z = start
            dx,dy,dz = end[0]-x,end[1]-y,end[2]-z
            length = hypot(dx,dy)
            # Probe both shoulders and intermediate positions at <=1 m.
            steps = ceil(length/100)
            across = ceil(width/100)
            low,high = ranges[kind]
            counts = stats[kind]
            for i in range(steps+1):
                a,b,h = x+dx*i/steps,y+dy*i/steps,z+dz*i/steps
                for j in range(across+1):
                    side = width*(j/across-.5)/length
                    bottom,top = self.ground_range(field,a-side*dy,b+side*dx)
                    low = min(low,h-top)
                    high = max(high,h-bottom)
                    counts["samples"] += 1
                    counts["penetrations"] += top>h
                    counts["underClearance"] += h-top<CLEAR_CM-1e-6
                    counts["overDepth"] += h-bottom>DEEP_CM
                    if h-bottom>DEEP_CM or h-top<CLEAR_CM-1e-6:
                        affected[kind][ident] = max(affected[kind].get(ident,0),round(h-bottom,2))
            ranges[kind] = [low,high]
        for kind,counts in stats.items():
            low,high = ranges[kind]
            if counts["samples"]:
                counts["minSeparationCm"] = round(low,3)
                counts["maxSeparationCm"] = round(high,3)
        conflicts = [dict(roads=list(pair), deltaCm=round(error,2),
                          xyCm=[round(self.x0+i*self.step,2),round(self.y0+j*self.step,2)])
                     for pair,(error,i,j) in sorted(self.junctions.items()) if error>CLEAR_CM]
        return dict(surfaces=stats, flaggedMaxDepthCm=affected,
                    roadDeckOverlapsOver2Cm=conflicts, roadPairsSampled=len(self.junctions),
                    lifts=[p["id"] for p in plan["lots"] if p["access"]["mode"]=="lift_required"])


def grade(terrain,out):
    terrain,out = Path(terrain),Path(out)
    if out.exists():
        raise FileExistsError(out)
    source = (terrain/"island.r16").read_bytes()
    raw = (terrain/"placements.json").read_bytes()
    plan = json.loads(raw)
    meta = plan["landscape"]
    if sha256(source).hexdigest()!=meta["sha256"]:
        raise ValueError("Landscape hash does not match placements")
    site = _Site(meta,source)
    for strip in _strips(plan):
        site.grade(*strip)
    field,stats = site.finish()
    audit = site.audit(plan,field)
    if sys.byteorder=="big":
        field.byteswap()
    binary = field.tobytes()
    report = dict(schema="island-grading/1",cityHash=plan["cityHash"],
                  placementsHash=sha256(raw).hexdigest(),naturalHash=meta["sha256"],
                  landscape=dict(meta,file="graded.r16",sha256=sha256(binary).hexdigest()),
                  targetDepthCm=BED_CM,tieWidthCm=TIE_CM,minSeparationCm=CLEAR_CM,
                  deepThresholdCm=DEEP_CM,steepThreshold=SLOPE,earthwork=stats,**audit,
                  limitations=[
                    "Final month only. Heights are compacted ground. Keep original finished deck and floor Z.",
                    "Allow side skirts to grade. Verify deep fills, steep cuts and retaining walls in-engine.",
                    "Earthwork volumes are grid estimates. Shore and sea codes are preserved.",
                    "Depth audit probes both grid diagonals at 1 m or finer, including repeated boundaries.",
                    "Junction differences sampled at shared grid vertices require separate deck trimming.",
                    "Lifts are reserved, not modelled. No pathfinding or collision tests are implied."])
    out.mkdir(parents=True,exist_ok=False)
    (out/"graded.r16").write_bytes(binary)
    (out/"grading.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    return report


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--terrain",type=Path,required=True)
    cli.add_argument("--out",type=Path,required=True)
    args = cli.parse_args()
    report = grade(args.terrain,args.out)
    print(report["earthwork"])
    print(report["surfaces"])
    print("Junctions to review:",len(report["roadDeckOverlapsOver2Cm"]))
