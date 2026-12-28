"""Construct one continuous street deck and close its exposed edges.

Construction uses the same north-first centimetre coordinates as terrain.py.
Trim approaches into disjoint angular sectors, then triangulate each shared
junction once. A through road must not pass under a second copy of itself.
"""
from collections import defaultdict
from math import atan2, cos, dist, hypot, pi, sin, tan, ceil


def normal(t):
    a,b,c = t
    x,y,z = (b[i]-a[i] for i in range(3))
    u,v,w = (c[i]-a[i] for i in range(3))
    return (y*w-z*v,z*u-x*w,x*v-y*u)


def _approaches(plan):
    nodes = defaultdict(list)
    for road in plan['roads']:
        axis = [s['pointsCm'][1] for s in road['sections']]
        for end,points in enumerate((axis,list(reversed(axis)))):
            p,q = points[0],points[-1]
            nodes[tuple(p)].append(dict(id=road['id'],end=end,half=road['widthCm']/2,
                angle=atan2(q[1]-p[1],q[0]-p[0]),points=points))
    return nodes


def _section(arm, run):
    pts = arm['points']
    along = dist(pts[0][:2],pts[-1][:2])
    f = run/along*(len(pts)-1)
    i = min(len(pts)-2,int(f))
    t = f-i
    x,y,z = (a+(b-a)*t for a,b in zip(pts[i],pts[i+1]))
    h,angle = arm['half'],arm['angle']
    dx,dy = -sin(angle)*h,cos(angle)*h
    return ((x-dx,y-dy,z),(x+dx,y+dy,z))


def deck(plan):
    """Return unique, upward triangles, indexed by road and junction."""
    nodes = _approaches(plan)
    output = defaultdict(list)
    stretches = {}
    for idx,(center,arms) in enumerate(sorted(nodes.items())):
        cap = output['J%04d'%idx]
        arms.sort(key=lambda a:a['angle'])
        for i,arm in enumerate(arms):
            before,after = arms[i-1],arms[(i+1)%len(arms)]
            a = arm['angle']
            gap = min((a-before['angle'])%(2*pi),(after['angle']-a)%(2*pi))
            if len(arms)>1 and gap<.1:
                raise ValueError('Redesign near-parallel arms')
            run = max(arm['half'],before['half'],after['half'])/tan(min(.88,.29*gap)) if len(arms)>1 else 0.
            ends = _section(arm,run)
            arm.update(trim=run,ends=ends)
            stretches[arm['id'],arm['end']] = arm
            if run:
                cap.append((center,*ends))
        if len(arms)==1:
            del output['J%04d'%idx]
            continue
        for i,arm in enumerate(arms):
            nxt = arms[(i+1)%len(arms)]
            p,q = arm['ends'][1],nxt['ends'][0]
            begin = atan2(p[1]-center[1],p[0]-center[0])
            sweep = (atan2(q[1]-center[1],q[0]-center[0])-begin)%(2*pi)
            # Bend around the outside of a curve instead of drawing a chord
            # across the acute side of a hairpin. Triples share exact endpoints.
            steps = max(2,ceil(sweep/(pi/23)))
            prev = p
            for j in range(1,steps+1):
                point = q
                if j<steps:
                    f = j/steps
                    theta = begin+sweep*f
                    ra,rb = dist(center[:2],p[:2]),dist(center[:2],q[:2])
                    # Trace the union boundary of the two approach strips.
                    # Where rays look behind both arms round the outside kerb.
                    def radius(side,ang):
                        return side['half']/sin(min(pi/2,ang))
                    left = (theta-arm['angle'])%(2*pi)
                    right = (nxt['angle']-theta)%(2*pi)
                    r = min((1-f)*ra+f*rb,max(radius(arm,left),radius(nxt,right)))
                    tilt = (1-f)*(p[2]-center[2])/ra+f*(q[2]-center[2])/rb
                    point = (center[0]+r*cos(theta),center[1]+r*sin(theta),center[2]+r*tilt)
                cap.append((center,prev,point))
                prev = point
    for row in plan['roads']:
        group = row['id']
        start,end = (stretches[group,e] for e in (0,1))
        line = start['points']
        length = dist(line[0][:2],line[-1][:2])
        if start['trim']+end['trim']>=length-20:
            raise ValueError('Approach too short '+group)
        chain = [start['ends']]
        for i in range(1,len(line)-1):
            run = length*i/(len(line)-1)
            if start['trim']+2<run<length-end['trim']-2:
                chain.append(_section(start,run))
        chain.append(end['ends'][::-1])
        for (a,b),(c,d) in zip(chain,chain[1:]):
            output[group].extend([(a,c,d),(a,d,b)])
    return output

def fit_junctions(groups, meta, field):
    """Cut the road bed back under newly created junction fans.

    An R16 vertex influences the surrounding four cells. Separate those
    squares from each triangle on its three edge normals and the grid axes,
    then cap the vertex against the plane continued over that square. Either
    landscape cell diagonal is safe because the grade plane is affine.
    """
    from math import floor
    n = meta['resolution']
    ox,oy = meta['firstVertexCm']
    step,sy,sz = meta['scale']
    if sy!=step or len(field)!=n*n:
        raise ValueError('Invalid surface grid')
    unit = sz/128
    affected = set()
    cut = 0
    for name,triangles in groups.items():
        if not name.startswith('J'):
            continue
        for tri in triangles:
            x,y,z = normal(tri)
            if z<=0:
                raise ValueError('Reversed or empty junction face')
            dx,dy = -x/z,-y/z
            bounds = []
            for a,b in zip(tri,tri[1:]+tri[:1]):
                l,m = a[1]-b[1],b[0]-a[0]
                bounds.append((l,m,l*a[0]+m*a[1]-step*(abs(l)+abs(m))-.01))
            a,b,c = tri[0]
            xs,ys,_ = zip(*tri)
            for j in range(ceil((min(ys)-oy)/step)-1, floor((max(ys)-oy)/step)+2):
                for i in range(ceil((min(xs)-ox)/step)-1, floor((max(xs)-ox)/step)+2):
                    u,v = ox+i*step,oy+j*step
                    if any(l*u+m*v<bound for l,m,bound in bounds):
                        continue
                    if not 0<=i<n or not 0<=j<n:
                        raise ValueError('Junction off map')
                    # Terrain interpolation uses barycentric weights, so it
                    # suffices to limit each vertex at its own XY location.
                    code = 32768+floor((c+dx*(u-a)+dy*(v-b)-4)/unit)
                    key = j*n+i
                    if code<field[key]:
                        if code<=32768:
                            raise ValueError('Wet intersection')
                        cut += field[key]-code
                        field[key] = code
                        affected.add(key)
    return dict(cutVertices=len(affected),cutM3=round(cut*unit*step*step/1e6,3))


def solids(groups, meta, field):
    """Give the network a continuous skirting, without faces inside joints."""
    from .pads import _footing
    boundary = {}
    for name,triangles in groups.items():
        for tri in triangles:
            if normal(tri)[2]<=0:
                raise ValueError('Invalid road triangle '+name)
            for a,b in zip(tri,tri[1:]+tri[:1]):
                if (b,a) in boundary:
                    del boundary[b,a]
                elif (a,b) in boundary:
                    raise ValueError('Duplicate edge')
                else:
                    boundary[a,b] = name
    # A common lower edge at each shared vertex prevents vertical cracks.
    bottom = {}
    sides = defaultdict(list)
    for a,b in boundary:
        z = _footing(meta,field,[(a,b)])
        for p in (a,b):
            bottom[p] = min(z,bottom.get(p,z))
    for (a,b),name in boundary.items():
        c,d = (*a[:2],bottom[a]),(*b[:2],bottom[b])
        sides[name].extend([(a,c,d),(a,d,b)])
    for name,triangles in groups.items():
        yield name,triangles+sides[name]
