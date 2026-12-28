"""Trace natural surface drainage on an island plan before any earthworks.

Run python -m island_harness.watershed --city run/city.json --out run/drainage.json
The grid and coordinates use metres east, north and above mean sea level.
The result is for land reservation and conflict screening. It does not predict
flows, design stormwater capacity or include pipes, buildings, tides or rain.
"""
import argparse
from collections import Counter, deque
from hashlib import sha256
from heapq import heappop, heappush
import json
from itertools import pairwise
from math import ceil, cos, dist, hypot, inf, isfinite, pi, sin, sqrt
from pathlib import Path


def _route(terrain):
    """Priority flood from the ocean, then D8 with a flood-tree tie on flats.

    Every receiver precedes its source in flood order. This makes the graph
    acyclic even in closed depressions, and accumulation a single reverse pass.
    """
    n, z, size = terrain["n"], terrain["heights"], terrain["size"]
    if (n < 3 or len(z) != n*n or not isfinite(size) or size <= 0
            or not all(map(isfinite,z))):
        raise ValueError("Expected a finite square island grid")
    if max(z[:n]+z[-n:]+z[::n]+z[n-1::n]) > 0:
        raise ValueError("Island must have water on the entire border")
    # Sea-level inland pits are not outfalls. Only the ocean connected via
    # cardinal edges to the border can receive runoff.
    sea = bytearray(n*n)
    sea[0] = 1
    todo = deque([0])
    while todo:
        k = todo.popleft()
        for p in (k-1,k+1,k-n,k+n):
            if (0 <= p < n*n and not sea[p] and z[p] <= 0
                    and abs(k % n - p % n) <= 1):
                sea[p] = 1
                todo.append(p)

    land = [i for i, wet in enumerate(sea) if not wet]
    if not land:
        raise ValueError("No land in island grid")
    offsets = (-1,1,-n,n,-n-1,-n+1,n-1,n+1)
    directions = [(d, 1 if abs(d) in (1,n) else sqrt(.5)) for d in offsets]
    level = [inf]*(n*n)
    receiver = [-1]*(n*n)
    queue, order = [], []
    for k in land:
        for d in offsets:
            if sea[k+d]:
                level[k] = max(z[k],0)
                receiver[k] = k+d
                heappush(queue,(level[k],len(queue),k))
                break
    serial = len(queue)
    while queue:
        h, _, k = heappop(queue)
        order.append(k)
        for d in offsets:
            p = k+d
            if not sea[p] and level[p] == inf:
                level[p] = max(h,z[p])
                receiver[p] = k
                heappush(queue,(level[p],serial,p))
                serial += 1

    for k in order:
        steepest = 0
        for d, scale in directions:
            p = k+d
            grade = (level[k] - (0 if sea[p] else level[p])) * scale
            if grade > steepest:
                receiver[k], steepest = p, grade
    count = [0]*(n*n)
    for k in reversed(order):
        count[k] += 1
        count[receiver[k]] += count[k]
    if len(order) != len(land) or sum(count[k] for k in order if sea[receiver[k]]) != len(land):
        raise ValueError("Drainage does not conserve contributing area")
    return order, sea, level, receiver, count


def _outline(row):
    """Oriented bounds for the straight street reserves and rotated parcels."""
    if "points" in row:
        a, b = row["points"][0], row["points"][-1]
        dx,dy = b[0]-a[0], b[1]-a[1]
        length = hypot(dx,dy)
        return ((a[0]+b[0])/2,(a[1]+b[1])/2,dx/length,dy/length,
                length/2,row["width"]/2)
    return row["x"],row["y"],cos(row["yaw"]),sin(row["yaw"]),row["w"]/2,row["d"]/2


def _intersection(a,b,box):
    """Clip one segment to the box and locate the midpoint of the overlap."""
    x,y,c,s,w,d = box
    dx,dy = b[0]-a[0], b[1]-a[1]
    enter, leave = 0, 1
    for u,v,limit in ((c,s,w),(-s,c,d)):
        start = (a[0]-x)*u+(a[1]-y)*v
        delta = dx*u+dy*v
        if abs(delta) < 1e-10:
            if abs(start) > limit:
                return None
            continue
        p,q = (-limit-start)/delta, (limit-start)/delta
        enter,leave = max(enter,min(p,q)),min(leave,max(p,q))
        if enter > leave:
            return None
    f = (enter+leave)/2
    return round(a[0]+dx*f,3),round(a[1]+dy*f,3)


def _near(x,y,r,box):
    a,b,c,s,w,d = box
    u,v = x-a,y-b
    dx = max(0,abs(u*c+v*s)-w)
    dy = max(0,abs(v*c-u*s)-d)
    return dx*dx + dy*dy <= r*r


def _risks(boxes,edges):
    # Keep one representative location per impacted street or parcel, at the
    # largest upstream area. A segment can intersect even with both ends outside.
    risks = []
    for row,(x,y,c,s,w,d) in boxes:
        rx,ry = abs(c)*w+abs(s)*d, abs(s)*w+abs(c)*d
        for area,a,b in edges:
            if (max(a[0],b[0]) < x-rx or min(a[0],b[0]) > x+rx or
                    max(a[1],b[1]) < y-ry or min(a[1],b[1]) > y+ry):
                continue
            point = _intersection(a,b,(x,y,c,s,w,d))
            if point:
                risks.append(dict(kind="road" if "points" in row else "lot",
                                  id=row["id"],month=row["month"],district=row["district"],
                                  x=point[0],y=point[1],catchmentM2=area))
                break
    return sorted(risks,key=lambda r:(-r["catchmentM2"],r["id"]))


def _reserves(terrain,boxes,active,xy,area,depth):
    """Reserve low-gradient green pockets on channels outside future construction."""
    n,z = terrain["n"],terrain["heights"]
    pitch = terrain["size"]/(n-1)
    occupied = []
    for row,(x,y,c,s,w,d) in boxes:
        if "points" not in row:
            # Include the frontage between door and curb, up to 7 m.
            x,y,d = x+3.5*s,y-3.5*c,d+3.5
        occupied.append((x,y,c,s,w,d))
    result = []
    # Prioritize natural hollows then large contributing catchments. These
    # are approximate landscape envelopes, not proposed excavation profiles.
    for k in sorted(active,key=lambda k:(-depth(k),-area(k),k)):
        x,y = xy(k)
        if z[k] < 2 or any(dist((x,y),(p["x"],p["y"])) < 85 for p in result):
            continue
        for radius in (18,12,9):
            margin = ceil(radius/pitch)
            if min(k%n,k//n,n-1-k%n,n-1-k//n) < margin:
                continue
            levels = [z[k+i+j*n] for i in range(-margin,margin+1)
                      for j in range(-margin,margin+1)]
            if min(levels) < 1.5 or max(levels)-min(levels) > .16*radius:
                continue
            if any(_near(x,y,radius+1.5,box) for box in occupied):
                continue
            result.append(dict(x=x,y=y,radiusM=radius,catchmentM2=area(k),
                               spillDepthM=round(depth(k),3),
                               kind="detention" if depth(k) >= .1 else "swale"))
            break
    return result


def _bypass(start,end,obstacles,ground):
    """Shortest descending path via visible corners of offset building envelopes."""
    # The planning strip extends 1.25 m from the centreline. Route slightly
    # farther out so that bends stay clear of buildings at full width.
    blocks = [(x,y,c,s,w+1.25,d+1.25) for x,y,c,s,w,d in obstacles]
    nodes = [start,end]
    for x,y,c,s,w,d in blocks:
        for u,v in ((-1,-1),(-1,1),(1,1),(1,-1)):
            a,b = u*(w+.75),v*(d+.75)
            p = [round(x+a*c-b*s,3),round(y+a*s+b*c,3)]
            if (dist(start,p)+dist(p,end) <= dist(start,end)+32 and
                    not any(_near(*p,0,box) for box in blocks)):
                nodes.append(p)
    costs = {0:0}
    previous = {}
    queue = [(0,0)]
    heights = [ground(*p) for p in nodes]
    while queue:
        cost,i = heappop(queue)
        if i == 1:
            result = [end]
            while i:
                i = previous[i]
                result.append(nodes[i])
            return result[::-1]
        if cost > costs[i]:
            continue
        for j,p in enumerate(nodes):
            rise = heights[j]-heights[i]
            length = dist(nodes[i],p)
            value = cost+length+max(0,rise)*15
            if (length < .2 or rise > .22 or value >= costs.get(j,inf)
                    or value+dist(p,end)>dist(start,end)+32):
                continue
            if any(_intersection(nodes[i],p,box) for box in blocks):
                continue
            costs[j],previous[j] = value,i
            heappush(queue,(value,j))
    return None


def _profile(route,ground,roads):
    """Sample the proposed invert along the strip. Reject impractical cuts."""
    points = [route[0]]
    for a,b in pairwise(route):
        count = ceil(dist(a,b)/2)
        for i in range(1,count+1):
            points.append([round(u+(v-u)*i/count,3) for u,v in zip(a,b)])
    crossings = []
    for row,box in roads:
        overlap = [p for a,b in pairwise(points) if (p:=_intersection(a,b,box))]
        if overlap:
            x,y = overlap[len(overlap)//2]
            crossings.append(dict(id=row["id"],x=x,y=y,month=row["month"],
                                  needsDetail=True))
    levels = [round(ground(*p),3) for p in points]
    bed = []
    for i,(p,h) in enumerate(zip(points,levels)):
        # Leave progressively deeper space approaching a future covered link.
        # These are layout assumptions. Crossing structures need final design.
        depth = .30
        for (row,box) in roads:
            if not any(r["id"]==row["id"] for r in crossings):
                continue
            x,y,c,s,w,d = box
            a,b = p[0]-x,p[1]-y
            gap = hypot(max(0,abs(a*c+b*s)-w),max(0,abs(b*c-a*s)-d))
            depth = max(depth,.9-.04*gap)
        proposed = h-depth
        if i:
            run = dist(p,points[i-1])
            proposed = min(proposed,bed[-1]-.005*run)
            if bed[-1]-proposed > .12*run:
                return None
        if h-proposed > 1.5 or proposed < .5:
            return None
        bed.append(round(proposed,3))
    return dict(points=points,groundM=levels,bedM=bed,crossings=crossings,
                roadIds=[p["id"] for p in crossings],widthM=2.5,
                lengthM=round(sum(dist(a,b) for a,b in pairwise(points)),2),
                fallM=round(bed[0]-bed[-1],3),
                maxCutM=round(max(h-z for h,z in zip(levels,bed)),3))


def _diversions(streams,boxes,ground):
    """Preserve all natural paths. Propose separate, gravity-fed detours."""
    lots = [(row,box) for row,box in boxes if "points" not in row]
    roads = [(row,box) for row,box in boxes if "points" in row]
    result, used = [],set()
    for stream in streams:
        points = stream["points"]
        # Limit visibility tests to objects near this reach.
        left,right = min(p[0] for p in points)-40,max(p[0] for p in points)+40
        bottom,top = min(p[1] for p in points)-40,max(p[1] for p in points)+40

        def nearby(box):
            x,y,c,s,w,d = box
            r = hypot(w,d)
            return x+r >= left and x-r <= right and y+r >= bottom and y-r <= top

        hits,obstacles = {},[]
        for row,box in lots:
            if not nearby(box):
                continue
            x,y,c,s,w,d = box
            # Safeguard the foundation and the whole frontage to its curb.
            obstacles.append((x+3.5*s,y-3.5*c,c,s,w,d+3.5))
            for i,(a,b) in enumerate(pairwise(points)):
                if _intersection(a,b,box):
                    hits.setdefault(row["id"],[]).append(i)
        if not hits or used.intersection(hits):
            continue
        first = min(min(edges) for edges in hits.values())
        last = max(max(edges) for edges in hits.values())
        if not first or last+2 >= len(points):
            continue
        start = max(0,first-3)
        end = min(last+3,len(points)-1)
        tail = points[end:min(end+2,len(points))]
        # Do not introduce an unplanned road crossing. Retain the approach
        # to the original receiving channel, including its junction segment.
        crossings = []
        for row,box in roads:
            if not nearby(box):
                continue
            if any(_intersection(a,b,box) for a,b in pairwise(points[start:end+len(tail)])):
                crossings.append((row,box))
            else:
                obstacles.append(box)
        if len(tail)>1 and any(_intersection(*tail,(x,y,c,s,w+1.25,d+1.25))
                               for x,y,c,s,w,d in obstacles):
            tail = tail[:1]
        route = _bypass(points[start],points[end],obstacles,ground)
        if route is None:
            continue
        profile = _profile(route+tail[1:],ground,crossings)
        if profile is None:
            continue
        # Distinct proposals cannot overlap each other. Leave such cases in
        # the original risk list for coordinated design at a larger scale.
        if any(dist(a,b)<4 for p in result for a in p["points"] for b in profile["points"]):
            continue
        involved = [row for row,_ in boxes if row["id"] in hits or row["id"] in profile["roadIds"]]
        result.append(dict(id=f"D{len(result)+1:03d}",stream=stream["id"],
                           lotIds=sorted(hits),month=min(r["month"] for r in involved),
                           stage="concept",**profile))
        used.update(hits)
    return result


def plan(city, threshold=12000):
    """Report the network above an upstream area threshold, in square metres."""
    if not isfinite(threshold) or threshold <= 0:
        raise ValueError("Expected a positive catchment threshold")
    t = city["terrain"]
    n,size,z = t["n"],t["size"],t["heights"]
    step = size/(n-1) if n > 1 else 0
    order,sea,level,receiver,count = _route(t)

    def xy(k):
        return [round(a*step-size/2,3) for a in (k%n,k//n)]

    def area(k):
        return round(count[k]*step**2,3)

    def depth(k):
        return level[k]-z[k]

    def shore(k,p):
        # Intersect the terminal D8 edge with the sea-level contour.
        # On a NE/SW diagonal the terrain triangulation changes halfway.
        a,b = xy(k),xy(p)
        h,g = z[k],z[p]
        if abs(p-k)==n+1:
            direction = 1 if p>k else -1
            middle = (z[k+direction]+z[k+n*direction])*.5
            mid = [(u+v)*.5 for u,v in zip(a,b)]
            if middle>0:
                a,h = mid,middle
            else:
                b,g = mid,middle
        f = h/(h-g) if h>0 else 0
        return [round(u+(v-u)*f,3) for u,v in zip(a,b)]

    active = [k for k in order if count[k]*step**2 >= threshold]
    incoming = Counter(receiver[k] for k in active)
    streams, outlets, edges = [], [], []
    # Split paths at confluences; no downstream reach is duplicated.
    for head in active:
        if incoming[head] == 1:
            continue
        k, points = head,[xy(head)]
        while True:
            p = receiver[k]
            end = shore(k,p) if sea[p] else xy(p)
            edges.append((area(k),points[-1],end))
            points.append(end)
            if sea[p]:
                outlets.append(dict(x=end[0],y=end[1],catchmentM2=area(k)))
                break
            if incoming[p] > 1:
                break
            k = p
        streams.append(dict(id=f"W{len(streams)+1:03d}",points=points,catchmentM2=area(k)))
    boxes = [(row,_outline(row)) for row in city["roads"]+city["lots"]]
    risks = _risks(boxes,sorted(edges,reverse=True))
    reserves = _reserves(t,boxes,active,xy,area,depth)
    def ground(x,y):
        a,b = (x+size/2)/step,(y+size/2)/step
        i,j = int(a),int(b)
        u,v,k = a-i,b-j,j*n+i
        if u+v <= 1:
            return z[k]*(1-u-v)+z[k+1]*u+z[k+n]*v
        return z[k+n+1]*(u+v-1)+z[k+1]*(1-v)+z[k+n]*(1-u)

    diversions = _diversions(streams,boxes,ground)
    summary = dict(diversions=len(diversions),divertedLots=sum(len(p["lotIds"]) for p in diversions),
                   crossingReviews=sum(len(p["crossings"]) for p in diversions),
                   cellM=step,landCells=len(order),landM2=round(len(order)*step**2),
                   drainedCells=sum(count[k] for k in order if sea[receiver[k]]),
                   thresholdM2=threshold,streams=len(streams),outlets=len(outlets),
                   channelM=round(sum(dist(a,b) for _,a,b in edges)),
                   filledCells=sum(depth(k)>0 for k in order),
                   maxFillM=round(max(map(depth,order)),3),
                   roadRisks=sum(r["kind"]=="road" for r in risks),
                   lotRisks=sum(r["kind"]=="lot" for r in risks),
                   reserves=len(reserves),reserveM2=round(sum(pi*r["radiusM"]**2 for r in reserves)),
                   detention=sum(r["kind"]=="detention" for r in reserves),
                   swales=sum(r["kind"]=="swale" for r in reserves))
    return dict(schema="island-drainage/1",summary=summary,streams=streams,
                outlets=outlets,risks=risks,reserves=reserves,diversions=diversions,
                basis="Natural terrain, D8 routing on a priority-filled grid before grading. "
                      "East and north in metres. One flag per affected footprint. "
                      "Diversions are separate upstream-to-downstream reservation centre lines. "
                      "Invert levels are conceptual. Recheck final grades and covered links. "
                      "No rainfall, tide or capacity model.")


def export(city_file,out,threshold=12000):
    data = Path(city_file).read_bytes()
    result = plan(json.loads(data),threshold)
    result["cityHash"] = sha256(data).hexdigest()
    path = Path(out)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x",encoding="utf-8") as f:
        json.dump(result,f,ensure_ascii=False,allow_nan=False,separators=(",",":"))
    return result["summary"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--city",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--threshold-m2",type=float,default=12000)
    args = parser.parse_args()
    print(json.dumps(export(args.city,args.out,args.threshold_m2),indent=2))
