"""Coastal relief, contour-aware streets and budget-constrained town growth.

Coordinates and all lengths are metres. x east, y north, z above sea level.
Construction is an offline agent simulation. The rules here do not call any
language models, depend on Studio, or produce model evaluation evidence.
"""
from collections import Counter, defaultdict
from heapq import heappop, heappush
from itertools import pairwise
from math import atan2, ceil, cos, dist, exp, floor, hypot, pi, sin
from random import Random

SIZE, N = 2400, 401
STEP = SIZE / (N - 1)
HALF = SIZE / 2
WIDTHS = {"arterial": 14, "collector": 10, "local": 7}
# Built form and storey ranges. The upper end is reserved for transport hubs.
TYPES = {
    "apartment": (4, 10, "brick render concrete"),
    "house": (1, 3, "timber brick render"),
    "market": (1, 3, "steel brick limestone"),
    "shop": (2, 5, "render limestone brick"),
    "cafe": (1, 3, "timber render brick"),
    "office": (5, 15, "glass concrete limestone"),
    "workshop": (1, 3, "brick steel"),
    "warehouse": (1, 2, "steel concrete"),
    "hotel": (3, 9, "render glass limestone"),
    "clinic": (2, 5, "render concrete"),
    "school": (2, 5, "brick concrete"),
    "civic": (2, 5, "limestone brick"),
}


def _noise(rng, pitch):
    """Continuous lattice noise with zero derivative at sample boundaries."""
    n = ceil(SIZE / pitch) + 2
    grid = [[rng.uniform(-1, 1) for _ in range(n)] for _ in range(n)]
    axis = []
    for i in range(N):
        f = STEP*i / pitch
        t = f - int(f)
        axis.append((int(f), t*t*(3-2*t)))

    def sample(i, j):
        a, u = axis[i]
        b, v = axis[j]
        row, other = grid[b], grid[b+1]
        return ((row[a]*(1-u) + row[a+1]*u)*(1-v)
                + (other[a]*(1-u) + other[a+1]*u)*v)
    return sample


def _relief(seed):
    rng = Random(seed)
    swell, rock, gravel = [_noise(rng, k) for k in (178, 54, 19)]
    phase = rng.uniform(-pi, pi)
    heights = []
    for j in range(N):
        y = j*STEP-HALF
        for i in range(N):
            x = i*STEP-HALF
            # Tilted island spine, drowned valleys and small headlands.
            a, b = .94*x+.342*y, -.342*x+.94*y
            theta = atan2(b, a)
            grain = swell(i, j)
            fine = rock(i, j) + .32*gravel(i, j)
            radius = (916 + 104*sin(3*theta + phase) + 61*cos(5*theta-.35)
                      + 46*sin(8*theta+phase) + 82*grain + 24*fine)
            radius -= 204*exp(-((b+186)/151)**2) * max(0, min(1, a/540))
            radius -= 182*exp(-((a+115)/165)**2) * max(0, min(1, -b/435))
            shore = radius - hypot(.99*a, 1.16*b)
            if shore <= 0:
                heights.append(round(max(-46, shore*.14), 3))
                continue
            # Asymmetric high ground with a saddle, draining to a lower apron.
            ridge = b-202-54*sin(a/163 + .4)-27*grain
            hills = (108*exp(-((a+174)/271)**2-(ridge/149)**2)
                     + 54*exp(-((a-346)/163)**2-((ridge-33)/122)**2)
                     + 38*exp(-((a+465)/154)**2-((b+313)/177)**2))
            apron = 12 + 4.7*sin(a/204+.6)*cos(b/161) + 2.4*grain + .38*fine
            channel = 4.9*exp(-((b+176+41*sin(a/142))/84)**2)
            apron += 0.005*(b+250)-channel
            level = max(4.5, apron) + hills*(1 + .11*grain + .027*fine)
            # Ease into the beach profile without a cliff at the join.
            shore_grade = shore*.115
            heights.append(round(shore_grade*level/hypot(shore_grade, level), 3))
    return dict(seed=seed, size=SIZE, n=N, heights=heights)


def _sample(t, x, y):
    """Linear on each of the two triangles of the terrain grid cell."""
    u, v = (x+HALF)/STEP, (y+HALF)/STEP
    i, j = floor(u), floor(v)
    if not (0 <= i < N-1 and 0 <= j < N-1):
        return -46
    u, v = u-i, v-j
    k = j*N+i
    h = t["heights"]
    if u+v < 1:
        return h[k]*(1-u-v) + h[k+1]*u + h[k+N]*v
    return h[k+N+1]*(u+v-1) + h[k+1]*(1-v) + h[k+N]*(1-u)


def _survey(t, a, b):
    """Reject wet road reserves and steep grades along and across the street."""
    length = dist(a, b)
    steps = ceil(length/5)
    dx, dy = (b[0]-a[0])/length, (b[1]-a[1])/length
    points = []
    grade = 0.
    for j in range(steps+1):
        x, y = [round(s+(e-s)*j/steps, 3) for s, e in zip(a, b)]
        z = _sample(t, x, y)
        if z < 3.5:
            return None
        for side in (-8, 8):
            bank = _sample(t, x+dy*side, y-dx*side)
            if bank < 3 or abs(bank-z) > .52:
                return None
        if points:
            grade = max(grade, abs(z-points[-1][2])*steps/length)
            if grade > .088:
                return None
        points.append([x, y, round(z, 3)])
    return dict(points=points, length=round(length, 2), grade=round(grade, 4))


def _streets(t, rng):
    # A continuous deformation of a planar network keeps every crossing explicit.
    angle = rng.uniform(.12, .48)
    phase = rng.uniform(0, 2*pi)
    xy = {}
    for i in range(-13, 14):
        for j in range(-13, 14):
            a, b = i*93, j*79
            u = a+51*sin(b/226+phase)+26*cos(a/164)+rng.uniform(-5, 5)
            v = b+44*sin(a/189)+23*sin(b/166+phase)+rng.uniform(-4, 4)
            x, y = u*cos(angle)-v*sin(angle), u*sin(angle)+v*cos(angle)
            if _sample(t, x, y) >= 3.5:
                xy[i, j] = round(x, 3), round(y, 3)
    links = {}
    for i, j in xy:
        for p in [(i+1, j), (i, j+1)]:
            if p in xy and (r := _survey(t, xy[i, j], xy[p])):
                links[(i, j), p] = r
    # Alternate diagonals across eroded block corners. Only one per cell.
    for i in range(-13, 13):
        for j in range(-13, 13):
            a, b, c, d = (i, j), (i+1, j), (i, j+1), (i+1, j+1)
            count = sum(edge in links for edge in ((a,b), (a,c), (b,d), (c,d)))
            if count >= 3:
                continue
            for left, right in ((a,d), (c,b)):
                if left in xy and right in xy and (r := _survey(t, xy[left], xy[right])):
                    links[left, right] = r
                    break
    # Leave interior courtyards and larger civic blocks. A spanning backbone
    # protects access even if the local through street is later omitted.
    parent = {k:k for k in xy}
    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    keep = set()
    for a, b in sorted(links, key=lambda e: links[e]["length"]*(1+links[e]["grade"]*3)):
        if find(a) != find(b):
            parent[find(a)] = find(b)
            keep.add((a,b))
        elif rng.random() < .66:
            keep.add((a,b))
    main = Counter(find(k) for k in xy).most_common(1)[0][0]
    xy = {k:v for k,v in xy.items() if find(k) == main}
    graph = defaultdict(dict)
    roads = []
    for a,b in sorted(keep):
        if a not in xy:
            continue
        r = links[a,b]
        r["id"] = f"R{len(roads)+1:04}"
        graph[a][b] = graph[b][a] = r
        roads.append((a,b,r))
    return xy, graph, roads


def _paths(source, graph, slope_factor=2):
    costs, prev = {source:0}, {}
    queue = [(0,source)]
    while queue:
        cost, a = heappop(queue)
        if cost > costs[a]:
            continue
        for b, road in graph[a].items():
            price = cost + road["length"]*(1 + road["grade"]*slope_factor)
            if price < costs.get(b, float("inf")):
                costs[b], prev[b] = price, a
                heappush(queue,(price,b))
    return costs, prev


def _plan(xy, graph, roads):
    """Place ten centers by network accessibility. Trunks follow shared paths."""
    center = min(xy, key=lambda p: hypot(*xy[p])-26*len(graph[p]))
    hubs, costs, parents = [], [], []
    for i in range(10):
        p = center if not i else max(xy, key=lambda k:
            min(c[k] for c in costs)*(.50 + .125*len(graph[k])))
        hubs.append(p)
        cost, prev = _paths(p, graph)
        costs.append(cost)
        parents.append(prev)
    use = Counter()
    transit = []
    for i in range(1, 10):
        for j in range(i):
            stop = hubs[i]
            route = []
            while stop != hubs[j]:
                other = parents[j][stop]
                road_id = graph[stop][other]["id"]
                use[road_id] += 1
                route.append(road_id)
                stop = other
            if j == 0:
                transit.append(dict(id=f"B{i}", origin=i, destination=0, roads=route))
    names = ["潮心", "海棠", "青榆", "松坡", "桦庭", "柳台", "鹿桥", "杉谷", "柏市", "石园"]
    districts = [dict(id=i, name=names[i], x=xy[p][0], y=xy[p][1]) for i,p in enumerate(hubs)]
    for a,b,r in roads:
        usage = use[r["id"]]
        tier = "arterial" if usage >= 6 else "collector" if usage >= 1 else "local"
        i = min(range(10), key=lambda j: costs[j][a]+costs[j][b])
        r.update({"class":tier, "width":WIDTHS[tier], "district":i,
                  "access":round((costs[i][a]+costs[i][b])/2,1)})
    distances = [[round(c[p], 2) for p in hubs] for c in (_paths(k, graph, 0)[0] for k in hubs)]
    return districts, transit, center, distances

def _project(box, axis):
    center, u, v, w, d = box
    a, b = axis
    m = center[0]*a+center[1]*b
    half = abs(a*u[0]+b*u[1])*w + abs(a*v[0]+b*v[1])*d
    return m-half, m+half


def _intersects(a, b, setback):
    for axis in (a[1], a[2], b[1], b[2]):
        low, high = _project(a, axis)
        start, end = _project(b, axis)
        if high+setback < start or end+setback < low:
            return False
    return True


def _sites(t, xy, roads, rng):
    # Street and parcel envelopes in the same spatial bins. Do not put houses
    # in the elbow of a bend or in the path of a street scheduled for later.
    bins = defaultdict(list)

    def cells(box):
        lo, hi = _project(box, (1,0))
        bottom, top = _project(box, (0,1))
        for i in range(floor((lo-3)/48), floor((hi+3)/48)+1):
            for j in range(floor((bottom-3)/48), floor((top+3)/48)+1):
                yield (i,j)

    def insert(box):
        for k in cells(box):
            bins[k].append(box)

    frontages = []
    for a,b,r in roads:
        x, y = xy[a]
        dx, dy = xy[b][0]-x, xy[b][1]-y
        length = hypot(dx,dy)
        u, v = (dx/length, dy/length), (-dy/length, dx/length)
        insert(((x+dx/2,y+dy/2),u,v,length/2 + r["width"]/2,r["width"]/2))
        for side in (-1,1):
            frontages.append((x,y,r,length,u,v,side))
    rng.shuffle(frontages)
    # Transit frontages get first choice at irregular junctions.
    frontages.sort(key=lambda f: -f[2]["width"])
    sites = []
    for x,y,r,length,u,v,side in frontages:
        cursor = rng.uniform(9,14)
        while length-cursor > 22:
            w = round(min(length-cursor-10,rng.uniform(11,23)),1)
            d = round(rng.uniform(11.5,21),1)
            offset = r["width"]/2+rng.uniform(2.8,5.5)
            s = cursor+w/2
            cursor += w + rng.uniform(2.5,5.2)
            a, b = x+u[0]*s, y+u[1]*s
            cx = round(a + v[0]*side*(offset+d/2), 3)
            cy = round(b + v[1]*side*(offset+d/2), 3)
            box = ((cx,cy),u,v,w/2,d/2)
            if any(_intersects(box, other,2) for k in cells(box) for other in bins[k]):
                continue
            # Sample the entire footprint and street access, not just its center.
            zs = [_sample(t, cx+u[0]*i*w/4+v[0]*j*d/4, cy+u[1]*i*w/4+v[1]*j*d/4)
                  for i in range(-2,3) for j in range(-2,3)]
            if min(zs)<3.2 or max(zs)-min(zs)>1.55:
                continue
            level = round(max(zs)+.07,3)
            if abs(level - _sample(t, a,b)) > 1.35:
                continue
            insert(box)
            yaw = atan2(side*u[1], side*u[0])
            sites.append(dict(x=cx, y=cy, z=level, w=w, d=d, yaw=round(yaw,7),
                              entrance=[round(a+v[0]*side*offset,3),
                                        round(b+v[1]*side*offset,3), level],
                              district=r["district"], road=r["id"],
                              id=f"L{len(sites)+1:04}"))
    return sites


def _open_streets(roads, center, rng):
    """Trunk and municipal engineers compete for a shared monthly grant."""
    built, funded = {center}, {}
    events = []
    balance = 0
    remaining = list(roads)
    age = Counter()
    month = 0
    while remaining:
        month += 1
        balance += 28 + rng.randrange(8)
        proposals = []
        for a,b,r in remaining:
            if a not in built and b not in built:
                continue
            age[r["id"]] += 1
            cost = ceil(r["length"]*r["width"]*(1+r["grade"]*4)/95)
            branch = "transit" if r["class"] != "local" else "streets"
            utility = (r["width"]*3 + age[r["id"]]*.72 - r["access"]*.025
                       + 4*int(a in built and b in built))
            proposals.append((-utility, cost, r["id"], branch, a, b, r))
        if not proposals and remaining:
            raise ValueError("Disconnected streets")
        slots = {"transit":2, "streets":2}
        commissioned = set()
        for _,cost,rid,agent,a,b,r in sorted(proposals):
            if slots[agent] < 1 or balance < cost or len(commissioned)>=3:
                continue
            balance -= cost
            slots[agent] -= 1
            commissioned.add(rid)
            upstream = a if a in built else b
            r.update(month=month, depends=funded.get(upstream), cost=cost)
            for node in (a,b):
                funded.setdefault(node, rid)
            events.append(dict(month=month, agent=agent, action="road",
                               district=r["district"], road=rid, cost=cost, balance=balance))
        built.update(funded)
        remaining = [(a,b,r) for a,b,r in remaining if r["id"] not in commissioned]
    return events


def _develop(sites, roads, districts, rng):
    """District agents observe unmet capacity and bid for a limited work crew.

    Housing seeks residents, commercial agents seek local footfall and the
    public office compares service catchments. Only serviced sites can win.
    There is one shared supply of materials, with no borrowing from future turns.
    """
    links = {r["id"]:r for a,b,r in roads}
    pending = defaultdict(list)
    for site in sites:
        road = links[site["road"]]
        pending[road["month"]+1].append(site)
    ready = defaultdict(list)
    events = []
    inventory = [Counter() for _ in districts]
    capacity = Counter(lot["district"] for lot in sites)
    for district in districts:
        district["targetHomes"] = int(capacity[district["id"]]*.49)
    targets = dict(apartment=.24, house=.25, market=.045, shop=.095, cafe=.064,
                   office=.071, workshop=.057, warehouse=.038, hotel=.037,
                   school=.031, clinic=.034, civic=.038)
    teams = {"housing":["apartment","house"],
             "commerce":["shop","market","office","cafe","hotel"],
             "industry":["warehouse","workshop"], "public":["clinic","school","civic"]}
    completed = month = balance = 0
    while completed < len(sites):
        month += 1
        balance += 31 + rng.randrange(8)
        for lot in pending[month]:
            ready[lot["district"]].append(lot)
        bids = []
        for i, options in ready.items():
            if not options:
                continue
            count = inventory[i]
            # Price the most accessible available plot, including a bonus for
            # waiting sites so that expensive cliff-edge sites do not starve.
            def desirability(lot):
                r = links[lot["road"]]
                return r["width"]-.028*r["access"]+.26*(month-r["month"])
            site = max(options,key=desirability)
            road = links[site["road"]]
            horizon = min(capacity[i], 4 + count.total() + len(options)*.26)
            urgency = {k: horizon*p - count[k] for k,p in targets.items()}
            for k in ("market","school","clinic","civic","shop","workshop","cafe"):
                if count[k]==0 and count.total() >= 2:
                    urgency[k] += 1.47
            if i==0:
                urgency["office"] += 1.5
            if road["class"]=="local":
                urgency["house"] += .5
            else:
                urgency["apartment"] += .7
                urgency["market"] += .4
            if count["house"]+count["apartment"]==0:
                urgency["house"] += 8
            for team, kinds in teams.items():
                kind = max(kinds, key=lambda k:urgency[k])
                cost = ceil(site["w"]*site["d"]/58) + (2 if team!="housing" else 0)
                benefit = urgency[kind] + (month-road["month"])*.08 + rng.random()*.2
                bids.append((-benefit,i,team,kind,cost,site))
        used = set()
        for _,i,team,k,cost,lot in sorted(bids):
            if i in used or balance<cost or len(used)>=6:
                continue
            used.add(i)
            balance -= cost
            inventory[i][k] += 1
            ready[i].remove(lot)
            road = links[lot["road"]]
            low, high, styles = TYPES[k]
            dense = road["class"]=="arterial" or road["access"]<170
            floors = rng.randint(low, high if dense else (low+high)//2)
            story = 4.8 if k in ("warehouse","workshop","market") else 3.15
            lot.update(kind=k, style=rng.choice(styles.split()), floors=floors,
                       h=round(floors*story+.45,2), month=month, cost=cost)
            events.append(dict(month=month, agent=f"{team}-{i}", action="build",
                               district=i, lot=lot["id"], road=lot["road"], kind=k,
                               cost=cost, balance=balance))
            completed += 1
    return events


def generate(seed=812):
    """Return a deterministic scene and its construction history, starting empty."""
    terrain = _relief(seed)
    rng = Random(seed)
    xy, graph, edges = _streets(terrain, rng)
    districts, transit, center, distances = _plan(xy, graph, edges)
    lots = _sites(terrain, xy, edges, rng)
    events = _open_streets(edges, center, rng)
    events.extend(_develop(lots, edges, districts, rng))
    roads = [r for a,b,r in edges]
    by_id = {r["id"]:r for r in roads}
    for line in transit:
        line["month"] = max(by_id[rid]["month"] for rid in line["roads"])
    events.sort(key=lambda e:e["month"])
    roads.sort(key=lambda r:r["month"])
    lots.sort(key=lambda lot:lot["month"])
    return dict(seed=seed, terrain=terrain, districts=districts, distances=distances,
                roads=roads, lots=lots, transit=transit, events=events, months=events[-1]["month"])
