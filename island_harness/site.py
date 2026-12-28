"""Prepare the final ground, pavement, footings and approaches for UE 5.6.

Use with 'python -m island_harness.site TERRAIN BUILD OUTPUT'. The original
grading pass is never overwritten. The three GLBs have world-space pivots.
UE assigns independently sourced PBR materials at import time.
"""
import argparse
from array import array
from hashlib import sha256
import json
from math import floor, hypot
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

from .pads import surfaces
from .streets import deck, fit_junctions, normal, solids


def _record(path):
    return json.loads(path.read_bytes())


def _bytes(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()


def mesh(path, groups, tile_cm):
    """Write flat-faced triangles in glTF metres, +Y up. Keep logical ranges."""
    data = bytearray()
    ranges = {}
    cursor = 0
    write = struct.Struct('<8f').pack
    lo,hi = [float('inf')]*3,[-float('inf')]*3
    for name,triangles in groups:
        first = cursor
        for tri in triangles:
            raw = normal(tri)
            mag = hypot(*raw)
            if mag < .01:
                raise ValueError('Degenerate mesh '+name)
            x,y,z = (k/mag for k in raw)
            # Project the side walls onto their dominant plane and keep UV
            # magnitudes small for half precision static mesh channels.
            axis = max(range(3),key=lambda k: abs(raw[k]))
            u,v = ((1,2),(0,2),(0,1))[axis]
            a,b = floor(tri[0][u]/tile_cm),floor(tri[0][v]/tile_cm)
            for p in reversed(tri):  # the UE -> glTF axis swap changes winding
                point = (p[0]/100,p[2]/100,p[1]/100)
                data.extend(write(*point,x,z,y,p[u]/tile_cm-a,p[v]/tile_cm-b))
                for k,c in enumerate(point):
                    lo[k] = min(lo[k],c)
                    hi[k] = max(hi[k],c)
            cursor += 1
        if first == cursor or name in ranges:
            raise ValueError('Missing or repeated mesh '+name)
        ranges[name] = [first,cursor-first]
    name = path.stem
    accessors = [dict(bufferView=0,componentType=5126,byteOffset=k,count=3*cursor,type=t)
                 for k,t in ((0,'VEC3'),(12,'VEC3'),(24,'VEC2'))]
    accessors[0].update(min=lo,max=hi)
    spec = dict(asset=dict(version='2.0',generator='Island harness'), scene=0,
                scenes=[dict(nodes=[0])],nodes=[dict(mesh=0,name=name)],
                meshes=[dict(name=name,primitives=[dict(attributes=dict(POSITION=0,NORMAL=1,TEXCOORD_0=2))])],
                buffers=[dict(byteLength=len(data))],
                bufferViews=[dict(buffer=0,byteLength=len(data),byteStride=32,target=34962)],
                accessors=accessors)
    header = _bytes(spec)
    header += b' '*(-len(header)%4)
    blob = (struct.pack('<4sIII4s',b'glTF',2,28+len(header)+len(data),len(header),b'JSON')
            +header+struct.pack('<I4s',len(data),b'BIN\0')+data)
    path.write_bytes(blob)
    return dict(sha256=sha256(blob).hexdigest(),triangles=cursor,groups=ranges,
                boundsCm=[[round(c*100,3) for c in (pt[0],pt[2],pt[1])] for pt in (lo,hi)])


def layer(plan, walks):
    """The planning page reports actual triangle gradients, not just centre lines."""
    items = {p['id']:p for p in plan['lots']}
    flags, lifts, approaches = [], [], {}
    for name,triangles in walks:
        lot = items[name.split('_')[1]]
        if lot['access']['mode']=='lift_required':
            lifts.append(lot['id'])
        edges = set()
        worst = 0
        for tri in triangles:
            x,y,z = normal(tri)
            if z<=0:
                continue
            for a,b in zip(tri,tri[1:]+tri[:1]):
                if (b,a) in edges:
                    edges.remove((b,a))
                else:
                    edges.add((a,b))
            slope = hypot(x,y)/z
            if slope>worst:
                worst = slope
                pos = [round(sum(ax)/3,3) for ax in zip(*tri)]
        # Trace only the pavement up to a reserved lift. A centreline
        # through the gap would falsely suggest a passable connection.
        def point(p):
            return [round(p[0]/100,3),round(-p[1]/100,3)]
        links = dict(edges)
        outlines = []
        if len(links)!=len(edges):
            raise ValueError('Non-manifold approach '+name)
        while links:
            a = b = min(links)
            outline = []
            while True:
                outline.append(point(b))
                b = links.pop(b)
                if a==b:
                    break
            outlines.append(outline)
        info = lot['access']
        approaches[lot['id']] = dict(gradePct=round(100*worst,5),mode=info['mode'],
            riseCm=info.get('doorMinusCurbCm'),outlines=outlines)
        if worst>1/12+1e-6:
            flags.append(dict(id=lot['id'],maxGradePct=round(100*worst,5),maxGradeAtCm=pos,
                              centerlineGrade=lot['access']['rampGrade']))
    return dict(paths=flags,lifts=lifts,approaches=approaches)


def prepare(terrain, build, out):
    if out.exists():
        raise FileExistsError(out)
    raw = (terrain/'placements.json').read_bytes()
    plan = json.loads(raw)
    grade = _record(build/'ground/grading.json')
    binary = (build/'ground/graded.r16').read_bytes()
    meta = grade['landscape']
    source = plan['landscape']
    # Grading changes the samples, never the coordinate frame. Road skirts
    # use the grading transform while foundations use the original one.
    grid = ('firstVertexCm','scale','resolution','waterCm','waterCode')
    if (grade['cityHash']!=plan['cityHash'] or grade['placementsHash']!=sha256(raw).hexdigest()
            or not source.get('sha256') or grade.get('naturalHash')!=source['sha256']
            or any(key not in source or meta.get(key)!=source[key] for key in grid)
            or sha256(binary).hexdigest()!=meta['sha256']):
        raise ValueError('Mismatched grading and placement data')
    field = array('H',binary)
    if sys.byteorder=='big':
        field.byteswap()
    triangles = deck(plan)
    grade['provisionalGroundHash'] = meta['sha256']
    grade['junctionAdjustment'] = fit_junctions(triangles,meta,field)
    grades = {}
    for key,rows in triangles.items():
        slopes = [hypot(x,y)/z for x,y,z in map(normal,rows)]
        grades[key] = round(100*max(slopes),4)
    grade['steepDecksPct'] = {k:v for k,v in grades.items() if v>10}
    walks = list(surfaces(plan,field,network=triangles))
    paving = list(solids(triangles,meta,field))
    if sys.byteorder=='big':
        field.byteswap()
    r16 = field.tobytes()
    meta['sha256'] = sha256(r16).hexdigest()
    out.parent.mkdir(exist_ok=True,parents=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        dst = Path(tmp)/'data'
        dst.mkdir()
        (dst/'graded.r16').write_bytes(r16)
        (dst/'grading.json').write_bytes(_bytes(grade))
        info = dict(cityHash=plan['cityHash'],landscape=meta['sha256'],
                    roads=len(plan['roads']),junctions=len(triangles)-len(plan['roads']),
                    lots=len(plan['lots']),maxDeckGradePct=max(grades.values()),meshes={})
        for name,parts,tile in [('Roads',paving,430),('Pads',walks[::2],400),('Walks',walks[1::2],400)]:
            info['meshes'][name] = mesh(dst/(name+'.glb'),parts,tile)
        (dst/'site.json').write_bytes(_bytes(info))
        if (build/'drainage.json').exists():
            flow = _record(build/'drainage.json')
            if flow['cityHash']!=plan['cityHash']:
                raise ValueError('Drainage from a different city')
            summary = {k:v for k,v in info.items() if k!='meshes'}
            planning = dict(cityHash=plan['cityHash'],drainage=flow,summary=summary,
                            **layer(plan,walks[1::2]))
            (dst/'planning.json').write_bytes(_bytes(planning))
        dst.rename(out)
    return info


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('terrain','build','out'):
        parser.add_argument(name,type=Path)
    info = prepare(**vars(parser.parse_args()))
    print({name:row['triangles'] for name,row in info['meshes'].items()})
