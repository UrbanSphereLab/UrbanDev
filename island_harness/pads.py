"""Closed foundation and pedestrian approach meshes, in world UE centimetres.

Use the original placements and the graded, north-first Landscape heightfield.
Each named solid is independent. Assign the lot's completion month downstream.
The 150 cm lift footprints remain empty pending actual lift design.
"""
from collections import defaultdict
from math import ceil, cos, dist, floor, hypot, radians, sin

BURY_CM = 8
MAX_LANDING_TILT = .0198


def _invert_if_needed(face):
    a,b,c = face[:3]
    signed = (b[0]-a[0])*(c[1]-a[1]) - (c[0]-a[0])*(b[1]-a[1])
    if abs(signed)<1e-6:
        raise ValueError("Degenerate top face")
    return face if signed>0 else tuple(reversed(face))


def _footing(meta, field, top):
    # Include all four support samples of every cell in the footprint's AABB.
    # Either landscape triangulation is bounded below by its lowest vertex.
    x0,y0 = meta["firstVertexCm"]
    sx,sy,sz = meta["scale"]
    n = meta["resolution"]
    x,y,z = zip(*(p for face in top for p in face))
    west,east = floor((min(x)-x0)/sx),ceil((max(x)-x0)/sx)
    north,south = floor((min(y)-y0)/sy),ceil((max(y)-y0)/sy)
    if min(west,north)<0 or max(east,south)>=n:
        raise ValueError("Footing outside Landscape")
    lowest = min(min(field[j*n+west:j*n+east+1]) for j in range(north,south+1))
    return min((lowest-32768)*sz/128,min(z))-BURY_CM


def _solid(top, bottom):
    """Triangulate a row of joined panels without internal vertical walls."""
    def lower(p):
        return (p[0],p[1],bottom)

    boundary = set()
    tris = []
    for panel in top:
        face = _invert_if_needed(panel)
        faces = [(face[0],b,c) for b,c in zip(face[1:],face[2:])]
        tris.extend(faces)
        tris.extend((lower(a),lower(c),lower(b)) for a,b,c in faces)
        for first,last in zip(face,face[1:]+face[:1]):
            if (last,first) in boundary:
                boundary.remove((last,first))
            else:
                boundary.add((first,last))
    for a,b in sorted(boundary):
        tris.extend(((a,lower(a),lower(b)),(a,lower(b),b)))
    return tris


def _road_height(road, point):
    # Profiles in placements.json have equal longitudinal spacing. Sample each
    # walk edge separately so a sloping street does not leave a curb lip.
    sections = road["sections"]
    x,y,_ = sections[0]["pointsCm"][1]
    last = sections[-1]["pointsCm"][1]
    dx,dy = last[0]-x,last[1]-y
    t = ((point[0]-x)*dx+(point[1]-y)*dy)/(dx*dx+dy*dy)
    if not 0<=t<=1:
        raise ValueError("Approach extends beyond road")
    index = t*(len(sections)-1)
    i = min(int(index),len(sections)-2)
    z0,z1 = [sections[j]["pointsCm"][1][2] for j in (i,i+1)]
    return z0+(index-i)*(z1-z0)


def _bins(a,b):
    for i in range(floor(min(a[0],b[0])/1000),floor(max(a[0],b[0])/1000)+1):
        for j in range(floor(min(a[1],b[1])/1000),floor(max(a[1],b[1])/1000)+1):
            yield i,j


def _boundary(network):
    """Cancel shared deck edges, including those crossing group boundaries."""
    from .streets import normal
    edges = set()
    for triangles in network.values():
        for tri in triangles:
            if normal(tri)[2]<=0:
                raise ValueError("Invalid street triangle")
            for a,b in zip(tri,tri[1:]+tri[:1]):
                if (b,a) in edges:
                    edges.remove((b,a))
                elif (a,b) in edges:
                    raise ValueError("Repeated street edge")
                else:
                    edges.add((a,b))
    index = defaultdict(list)
    for a,b in edges:
        for key in _bins(a,b):
            index[key].append((a,b))
    return index


def _match(left,right,index,name):
    """Clip the oriented kerb to the approach width. Never bridge a missing span."""
    width = dist(left[:2],right[:2])
    c,s = [(b-a)/width for a,b in zip(left[:2],right[:2])]

    def local(point):
        dx,dy = point[0]-left[0],point[1]-left[1]
        return c*dx+s*dy,c*dy-s*dx

    nearby = {edge for i,j in _bins(left,right)
              for x in range(i-1,i+2) for y in range(j-1,j+2)
              for edge in index.get((x,y),())}
    spans = []
    for a,b in nearby:
        lo,da = local(a)
        hi,db = local(b)
        start,end = max(0.,lo),min(width,hi)
        if end-start<1e-7:
            continue
        # Placement and profile rounding can move a kerb by a fraction of
        # a millimetre. Reject a different street or a real gap over 1 cm.
        t,u = (start-lo)/(hi-lo),(end-lo)/(hi-lo)
        if max(abs(da+(db-da)*v) for v in (t,u))>1:
            continue
        p = a if lo>=0 else tuple(x+t*(y-x) for x,y in zip(a,b))
        q = b if hi<=width else tuple(x+u*(y-x) for x,y in zip(a,b))
        spans.append((start,end,p,q))
    cursor = 0.
    chain = []
    for start,end,p,q in sorted(spans):
        if abs(cursor-start)>1e-6 or (chain and dist(chain[-1],p)>1e-6):
            raise ValueError("Discontinuous or ambiguous kerb at "+name)
        if not chain:
            chain.append(p)
        chain.append(q)
        cursor = end
    if abs(cursor-width)>1e-6:
        raise ValueError("Incomplete kerb at "+name)
    return chain


def _grade(tri):
    from .streets import normal
    x,y,z = normal(tri)
    if z<=0:
        raise ValueError("Inverted apron")
    return hypot(x,y)/z


def _fan(a,b,chain,pivot):
    return [(a,b,chain[pivot])]+[(a if i<pivot else b,r,l)
                                  for i,(l,r) in enumerate(zip(chain,chain[1:]))]


def _apron(a,b,chain):
    """Keep the landing edge intact. Choose the least steep triangulation."""
    options = [_fan(a,b,chain,i) for i in range(len(chain))]
    return min(options,key=lambda parts:max(map(_grade,parts)))


def _relax(top,mode):
    """Redistribute rise without moving the door, footprint or kerb.

    The door landing and return landing share a small pitch toward the
    street. Their connecting ramp remains a plane. For each possible fan
    diagonal, minimise the worst face grade over the exit landing height.
    """
    if mode=="lift_required":
        return top
    count = 3 if mode=="return" else 1
    quads = top[:count]
    faces = [t for q in quads for t in (q[:3],(q[2],q[3],q[0]))]
    faces = list(map(_invert_if_needed,faces))
    grade = max(map(_grade,faces+top[count:]))
    if grade<=1/12:
        return top
    door = quads[0][0][2]
    a,b = quads[-1][3],quads[-1][2]
    width = dist(a[:2],b[:2])
    run = dist(quads[1][0][:2],quads[1][1][:2]) if count==3 else 0
    # Each fan triangle following the base has one ordered kerb segment.
    chain = [top[count+1][2]]+[tri[1] for tri in top[count+1:]]

    def candidate(delta,pivot):
        # Project the rise onto (run,width), then cap the landing tilt.
        tilt = delta*width/(run*run+width*width)
        rise = width*max(-MAX_LANDING_TILT,min(MAX_LANDING_TILT,tilt))
        heights = {p:door+rise for p in quads[0][2:]}
        if run:
            heights.update({p:door+delta-rise for p in quads[-1][:2]})
            heights[a] = heights[b] = door+delta
        tris = [tuple((*p[:2],heights.get(p,p[2])) for p in tri)
                for tri in faces+_fan(a,b,chain,pivot)]
        return max(map(_grade,tris)),tris

    best = top
    bound = hypot(run,width)*grade if run else width*MAX_LANDING_TILT
    for pivot in range(len(chain)):
        # The worst grade is convex for each fan. The landing tilt cap
        # only increases the gradient beyond the unconstrained minimum.
        lo,hi = -bound,bound
        for _ in range(40):
            l,r = (2*lo+hi)/3,(lo+2*hi)/3
            if candidate(l,pivot)[0]<candidate(r,pivot)[0]:
                hi = r
            else:
                lo = l
        score,tris = candidate((lo+hi)/2,pivot)
        if score<grade:
            grade,best = score,tris
    return best


def _above_grade(tri,meta,field):
    """Check all potential contact extrema for either Landscape diagonal."""
    ox,oy = meta["firstVertexCm"]
    sx,sy,sz = meta["scale"]
    n = meta["resolution"]
    grid = [((x-ox)/sx,(y-oy)/sy,z) for x,y,z in tri]
    edges = list(zip(grid,grid[1:]+grid[:1]))

    def clear(x,y,z):
        i,j = min(n-2,floor(x)),min(n-2,floor(y))
        u,v = x-i,y-j
        k = j*n+i
        a,b,c,d = field[k],field[k+1],field[k+n],field[k+n+1]
        twist = a+d-b-c
        high = a+(b-a)*u+(c-a)*v+max(max(0,u+v-1)*twist,min(u,v)*twist)
        return z>(high-32768)*sz/128

    # A linear height difference is extremal at a vertex of the overlay.
    # Include approach corners, intersections and interior grid points.
    for (x,y,z),(u,v,w) in edges:
        if not clear(x,y,z):
            return False
        for a,b in ((x,u),(y,v),(x+y,u+v),(x-y,u-v)):
            for k in range(floor(min(a,b))+1,ceil(max(a,b))):
                t = (k-a)/(b-a)
                if not clear(x+t*(u-x),y+t*(v-y),z+t*(w-z)):
                    return False
    from .streets import normal
    nx,ny,nz = normal(grid)
    xx,yy,_ = zip(*grid)
    for i in range(ceil(min(xx)),floor(max(xx))+1):
        for j in range(ceil(min(yy)),floor(max(yy))+1):
            if all((b[0]-a[0])*(j-a[1])>=(b[1]-a[1])*(i-a[0]) for a,b in edges):
                x,y,z = grid[0]
                if not clear(i,j,z-((i-x)*nx+(j-y)*ny)/nz):
                    return False
    return True


def _walk(lot, road, index=None):
    """Lay out panels in a door-centred frame with local +Y towards the curb."""
    access = lot["access"]
    w = access["widthCm"]
    h = w/2
    path = access["pathCm"]
    angle = radians(lot["yawDeg"])
    c,s = cos(angle),sin(angle)
    left,right = lot["foundation"]["outlineCm"][:2]
    x,y,z = [(a+b)/2 for a,b in zip(left,right)]

    def local(point):
        dx,dy = point[0]-x,point[1]-y
        return dx*c+dy*s,dy*c-dx*s

    def p(u,v,level):
        return (x+u*c-v*s,y+u*s+v*c,level)

    def band(u,v,level):
        return p(u-h,v,level),p(u+h,v,level)

    def panel(first,last):
        return first[0],first[1],last[1],last[0]

    off,gap = local(path[-1])
    finish = path[-1][2]
    def approach(u,level):
        start,end = band(u,w,level),band(u,gap,finish)
        if index is None:
            curb = tuple((a,b,_road_height(road,(a,b))) for a,b,_ in end)
            return [panel(start,curb)]
        return _apron(*start,_match(*end,index,lot["id"]))

    mode = access["mode"]
    if gap<=w or max(map(abs,local(path[0])))>.2:
        raise ValueError("Invalid door or frontage "+lot["id"])
    if mode=="lift_required":
        # Stop at the *outside* of the reserved opening. There is deliberately
        # no slab between the upper door threshold and the lower lift stop.
        return approach(0,finish)
    top = panel(band(0,0,z),band(0,w,z))
    if mode=="straight":
        return [top]+approach(0,z)
    if mode!="return" or abs(off)<=w:
        raise ValueError("Unknown approach geometry "+lot["id"])
    turn = access["landingsCm"][1][2]
    near = h if off>0 else -h
    far = off-near
    along = (p(near,0,z),p(far,0,turn),p(far,w,turn),p(near,w,z))
    return [top,along,panel(band(off,0,turn),band(off,w,turn))]+approach(off,turn)


def surfaces(plan, field, network=None):
    """Yield (name, triangles), ordered by construction month then lot id.

    Pass streets.deck(plan) for exact junction heights and kerb splits.
    Without a deck, use the original longitudinal profiles for previews.
    """
    meta = plan["landscape"]
    if len(field)!=meta["resolution"]**2:
        raise ValueError("Unexpected Landscape sample count")
    roads = {r["id"]:r for r in plan["roads"]}
    index = _boundary(network) if network is not None else None
    for lot in sorted(plan["lots"],key=lambda p:(p["month"],p["id"])):
        top = [tuple(map(tuple,lot["foundation"]["outlineCm"]))]
        bottom = min(lot["foundation"]["plinthBottomCm"],_footing(meta,field,top))
        yield "Pad_"+lot["id"],_solid(top,bottom)
        walk = _walk(lot,roads[lot['road']],index)
        if index is not None:
            candidate = _relax(walk,lot["access"]["mode"])
            if candidate is not walk and all(_above_grade(t,meta,field) for t in candidate):
                walk = candidate
        yield "Walk_"+lot["id"],_solid(walk,_footing(meta,field,walk))
