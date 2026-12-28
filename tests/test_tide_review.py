"""Synthetic, offline approval and mutation cases. No project media is used."""
import hashlib
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from island_harness.review import Hold, publish


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(file, obj):
    raw = json.dumps(obj).encode()
    file.write_bytes(raw)
    return sha(raw)


def _png(i):
    def chunk(key, data):
        return struct.pack(">I", len(data))+key+data+struct.pack(">I",zlib.crc32(key+data))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR",struct.pack(">IIBBBBB",3840,2160,1,0,0,0,0))
            + chunk(b"IDAT",zlib.compress((b"\0"+bytes([i])*480)*2160))
            + chunk(b"IEND",b""))


def _asset(art, source, pbr=False, ports=(0,1)):
    records = [dict(page=f"https://commons.wikimedia.org/wiki/File:Test-{i}",
                    author="Test", license="CC0", sha256=sha(bytes([i]))) for i in (0,1)]
    extra = dict(credit="Test",license="CC0",references=", ".join(p["page"] for p in records))
    order = [2, 1, 3, 0] if pbr else [0, 1]
    surfaces = {}
    if pbr:
        surfaces = {"wood":{"tile_m":2,"license":"CC0"}}
        extra["surfaces"] = json.dumps(surfaces)
    meta = dict(nodes=[dict(extras=extra)],
                images=[dict(bufferView=i,mimeType="image/jpeg") for i in order],
                textures=[dict(source=order.index(i)) for i in range(len(order))],
                meshes=[dict(primitives=[dict(material=i) for i in (0,1)])],
                materials=[dict(pbrMetallicRoughness=dict(baseColorTexture=dict(index=i)))
                           for i in ports],
                bufferViews=[dict(byteOffset=i,byteLength=1) for i in range(len(order))])
    desc = json.dumps(meta).encode()
    glb = b"glTF" + bytes(8) + struct.pack("<I",len(desc)) + b"JSON" + desc + bytes(8) + bytes(range(len(order)))
    (art/"entrance.glb").write_bytes(glb)
    save(source,dict(sha256=sha(glb), photos=records, license_url="CC0",
                     attribution="Test", sampling_place="Test site", change="Modelled",
                     surfaces=surfaces,private_metadata="do not publish"))
    return {"entrance":dict(sha256=sha(glb),position=[0,0,0],yaw=0)}


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        self.art = root / "stage/SourceArt"
        self.batch = root / "stage/Saved/Frames-test"
        self.output = root / "published"
        self.source = root / "entrance/source.json"
        self.approval = self.batch / "review.json"
        self.receipt = self.batch / "receipt.json"
        for path in (self.art, self.batch, self.source.parent):
            path.mkdir(parents=True)
        assets = _asset(self.art, self.source)
        lot = dict(id="L0001", kind="workshop")
        city = save(root/"city.json", dict(lots=[lot]))
        views = {name:[[i,150,160],[0,0,82],51]
                 for i,name in enumerate(("street","oblique","detail","relit"))}
        scene = lot["id"]+"v"+sha(json.dumps([assets,views]).encode())[:10]
        save(self.art/"scene.json",dict(lot=lot, cityHash=city, views=views,assets=assets,id=scene))
        cameras = {}
        frames = []
        for i,(name,(xyz,look,fov)) in enumerate(views.items()):
            cameras[name] = dict(eye=xyz,look=look,horizontal_fov=fov)
            raw = _png(i)
            (self.batch/(name+".png")).write_bytes(raw)
            frames.append(dict(name=name,sha256=sha(raw),camera=cameras[name]))
        stage = dict(lot=lot,cityHash=city,engine="5.6",target="/Game/Town/"+scene,
                     cameras=cameras,assets={"entrance":dict(sha256=assets["entrance"]["sha256"],
                                                             meshes=[{}],textures=2)})
        self.capture = dict(stage=stage,frames=frames)
        self.review = dict(reviewer="visual_qa",scope="entrance",verdict="approved",
                           release_allowed=True,photorealism_passed=True,
                           receipt_sha256=save(self.receipt,self.capture),
                           approved_frames={"street":frames[0]["sha256"]})

    def held(self):
        with self.assertRaises(Hold):
            publish(self.batch,self.output)
        self.assertFalse(self.output.exists())

    def series(self):
        folder = self.batch/'timecheck'
        folder.mkdir()
        samples, spans = [], {}
        start = 0
        for f in self.capture['frames']:
            name = f['name']
            end = start+(5 if name=='street' else 1)
            spans[name] = [start,end]
            for offset in range(1,end-start):
                file = f'timecheck/{name}-{offset}.png'
                raw = _png(offset+7)
                (self.batch/file).write_bytes(raw)
                samples.append(dict(name=name,offset=offset,number=start+offset,file=file,sha256=sha(raw)))
            start = end
        self.capture.update(ranges=spans,diagnosticFrames=samples,diagnosticsReleaseAllowed=False)
        save(self.approval,dict(self.review,receipt_sha256=save(self.receipt,self.capture)))
        return samples

    def test_continuity_frames_are_checked_and_never_published(self):
        samples = self.series()
        path = self.batch/samples[2]['file']
        raw = path.read_bytes()
        path.write_bytes(_png(55))
        self.held()
        path.unlink()
        self.held()
        path.write_bytes(raw)
        publish(self.batch,self.output)
        self.assertEqual(sorted(p.name for p in self.output.iterdir()),['review.json','street.png'])

    def test_continuity_requires_exact_frame_coverage(self):
        samples = self.series()
        def reject(**changes):
            receipt_sha = save(self.receipt,dict(self.capture,**changes))
            save(self.approval,dict(self.review,receipt_sha256=receipt_sha))
            self.held()
        reject(diagnosticsReleaseAllowed=True)
        reject(diagnosticFrames=samples[:-1])
        reject(diagnosticFrames=[samples[1],*samples[1:]])
        reject(ranges=dict(self.capture['ranges'],street=[0,4]))
        for change in (dict(offset=True),dict(number=0),dict(name='oblique'),
                       dict(file='timecheck/../street.png')):
            reject(diagnosticFrames=[dict(samples[0],**change),*samples[1:]])
        del self.capture['diagnosticFrames']
        reject()

    def test_default_deny_and_decision_fields(self):
        self.held()
        for key,value in (("scope","building"),("reviewer","generator"),("verdict","rework"),
                          ("release_allowed",1),("photorealism_passed",False),
                          ("approved_frames",{}),("receipt_sha256","0"*64),
                          ("approved_frames",{"street":"0"*64}),
                          ("approved_frames",{"../street":"0"*64}),("rejected_frames",["street"])):
            with self.subTest(field=key):
                save(self.approval,dict(self.review,**{key:value}))
                self.held()

    def test_only_explicitly_approved_frames(self):
        save(self.root/"review-ue.json",self.review)
        (self.batch/"unlisted.png").write_bytes(b"not a frame")
        data = publish(self.batch,self.output)
        self.assertEqual(sorted(p.name for p in self.output.iterdir()),["review.json","street.png"])
        self.assertEqual(data["scope"],"entrance")
        self.assertFalse(data["whole_building"])
        self.assertEqual(data["source"]["entrance"]["sampling_place"],"Test site")
        self.assertNotIn("private_metadata",json.dumps(data))
        self.assertEqual((self.output/"street.png").read_bytes(),_png(0))
        with self.assertRaises(Hold):
            publish(self.batch,self.output)

    def test_any_stale_input_holds_the_batch(self):
        save(self.approval,self.review)
        for path in (self.batch/"street.png",self.batch/"relit.png",
                     self.art/"entrance.glb",self.receipt,self.root/"city.json"):
            with self.subTest(path=path):
                old = path.read_bytes()
                path.write_bytes(old+b" ")
                self.held()
                path.write_bytes(old)
        credits = json.loads(self.source.read_bytes())
        credits["photos"][0]["sha256"] = "f"*64
        save(self.source,credits)
        self.held()

    def test_incomplete_repeated_or_mislabeled_views(self):
        for key in ("missing","duplicate","camera","bad_crc"):
            copy = json.loads(json.dumps(self.capture))
            frames = copy["frames"]
            if key=="missing":
                frames.pop()
            elif key=="duplicate":
                frames[1] = frames[0]
            elif key=="camera":
                frames[2]["camera"]["eye"][0] += 1
            else:
                path = self.batch/"relit.png"
                invalid = path.read_bytes()[:-1]+b"x"
                path.write_bytes(invalid)
                frames[-1]["sha256"] = sha(invalid)
            save(self.approval,dict(self.review,receipt_sha256=save(self.receipt,copy)))
            self.held()

    def test_pbr_uses_only_the_two_referenced_base_colors(self):
        from island_harness.review import _credits
        def check():
            return _credits((self.art/"entrance.glb").read_bytes(),
                            json.loads(self.source.read_bytes()))

        _asset(self.art,self.source,pbr=True)
        self.assertEqual(check()["surfaces"]["wood"]["tile_m"], 2)
        # Even edits outside the two colour photographs invalidate the GLB.
        model = self.art/"entrance.glb"
        model.write_bytes(model.read_bytes()[:-1]+b"x")
        with self.assertRaises(Hold):
            check()
        for ports in ((0,0),(0,2),(1,3)):
            _asset(self.art,self.source,pbr=True,ports=ports)
            with self.assertRaises(Hold):
                check()


if __name__=="__main__":
    unittest.main()
