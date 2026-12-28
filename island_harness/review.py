"""Offline publication of explicitly reviewed UE entrance and street photographs.

Run python -m island_harness.review PROJECT/Saved/Frames-TIME NEW_DIRECTORY
[--approval review.json]. A trusted independent reviewer supplies a decision
bound to the raw receipt and each allowed frame. Local file hashes anchor
versions, they cannot authenticate authors or judge visual quality.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
from tempfile import TemporaryDirectory
import zlib


class Hold(ValueError):
    """This capture batch cannot be published."""


def _require(condition, reason):
    if not condition:
        raise Hold(reason)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read(path):
    _require(path.is_file() and not path.is_symlink(), f"Missing or linked {path.name}")
    return path.read_bytes()


def _unique(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "Duplicate JSON key")
    return obj


def _json(data):
    return json.loads(data, object_pairs_hook=_unique)


def _approval(path, receipt_hash, scope="entrance"):
    data = _read(path)
    decision = _json(data)
    _require(decision["reviewer"] == "visual_qa" and decision["scope"] == scope,
             "Independent scope-specific review required")
    _require(decision["verdict"] == "approved"
             and decision["release_allowed"] is True
             and decision["photorealism_passed"] is True, "Not approved for publication")
    _require(decision["receipt_sha256"] == receipt_hash, "Review refers to a different receipt")
    allowed = decision["approved_frames"]
    _require(isinstance(allowed, dict) and allowed, "No explicitly approved frames")
    _require(not set(allowed).intersection(decision.get("rejected_frames", ())),
             "Conflicting approval")
    return allowed, _sha(data)


def _png(data):
    # Check the full PNG envelope, including CRCs and the terminal chunk.
    _require(data.startswith(b"\x89PNG\r\n\x1a\n") and data[8:16] == b"\0\0\0\rIHDR"
             and struct.unpack_from(">II", data, 16) == (3840, 2160), "Expected a 4K UE capture")
    offset, compressed = 8, 0
    while offset < len(data):
        length, tag = struct.unpack_from(">I4s", data, offset)
        end = offset + 8 + length
        crc = struct.unpack_from(">I", data, end)[0]
        _require(zlib.crc32(memoryview(data)[offset+4:end]) == crc, "PNG checksum mismatch")
        _require(tag not in (b"acTL", b"fcTL", b"fdAT"), "Expected a still image")
        if tag == b"IDAT":
            compressed += length
        offset = end + 4
        if tag == b"IEND":
            _require(not length and compressed and offset == len(data), "Invalid PNG end")
            return
    raise Hold("PNG is incomplete")


def _credits(glb, source):
    """Tie the attribution to both embedded, unaltered reference JPEGs."""
    _require(glb[:4] == b"glTF" and source["sha256"] == _sha(glb), "Entrance mismatch")
    length = struct.unpack_from("<I", glb, 12)[0]
    meta = _json(glb[20:20+length])
    binary = memoryview(glb)[28+length:]
    extras = meta["nodes"][0]["extras"]
    _require(extras["credit"] == source["attribution"] and extras["license"] == source["license_url"],
             "Credit mismatch")
    photos = source["photos"]
    _require(len(photos) == len({p["sha256"] for p in photos}) == 2,
             "Two distinct references required")
    # glTF exporters interleave normal and metallic/roughness maps with
    # the photographs. Only count referenced base colours on the geometry.
    referenced = {p["material"] for m in meta["meshes"] for p in m["primitives"]}
    colors = set()
    for i in referenced:
        port = meta["materials"][i]["pbrMetallicRoughness"]["baseColorTexture"]
        _require(port.get("texCoord", 0) == 0, "Reference UV set changed")
        image = meta["images"][meta["textures"][port["index"]]["source"]]
        view = meta["bufferViews"][image["bufferView"]]
        start = view.get("byteOffset", 0)
        end = start + view["byteLength"]
        _require(0 <= start < end <= len(binary) and view.get("buffer", 0) == 0
                 and image["mimeType"] == "image/jpeg", "Invalid embedded photograph")
        colors.add(_sha(binary[start:end]))
    _require(colors == {p["sha256"] for p in photos}, "Photographic textures changed")
    public = []
    for photo in photos:
        _require(photo["license"] == extras["license"]
                 and photo["page"].startswith("https://commons.wikimedia.org/wiki/File:"),
                 "Unverified source photograph")
        public.append({k: photo[k] for k in ("page", "sha256", "author", "license")})
    _require(extras["references"] == ", ".join(p["page"] for p in public), "Source links changed")
    surfaces = _json(extras.get("surfaces", "{}"))
    _require(surfaces == source.get("surfaces", {}), "Surface provenance changed")
    return {**{k: source[k] for k in ("sampling_place", "attribution", "license_url", "change")},
            "photos": public, "surfaces": surfaces}


def _proof(project, stage):
    art = project / "SourceArt"
    scene = _json(_read(art / "scene.json"))
    city = _read(project.parent / "city.json")
    lot = scene["lot"]
    _require(stage["cityHash"] == scene["cityHash"] == _sha(city)
             and stage["lot"] == lot and lot in _json(city)["lots"], "City or lot changed")
    config = json.dumps([scene["assets"], scene["views"]]).encode()
    _require(scene["id"] == lot["id"] + "v" + _sha(config)[:10]
             and stage["target"] == "/Game/Town/" + scene["id"]
             and stage["engine"].startswith("5."), "UE scene mismatch")
    cameras = {name: dict(eye=eye, look=look, horizontal_fov=fov)
               for name, (eye, look, fov) in scene["views"].items()}
    _require(cameras == stage["cameras"] and
             {"street", "oblique", "detail", "relit"} <= cameras.keys(), "Incomplete cameras")
    _require(stage["assets"].keys() == scene["assets"].keys()
             and "entrance" in scene["assets"], "Different asset set")
    proof = {}
    for name, asset in scene["assets"].items():
        _require(re.fullmatch(r"[a-zA-Z0-9_-]+", name), "Unsafe asset name")
        glb = _read(art / (name + ".glb"))
        capture = stage["assets"][name]
        _require(capture["sha256"] == asset["sha256"] == _sha(glb)
                 and capture["meshes"] and capture["textures"] > 0, "Missing or changed UE asset")
        if name == "entrance":
            source = _credits(glb, _json(_read(project.parent / "entrance" / "source.json")))
        else:
            _require(name.startswith("ph_") or name == "Pavement", "Missing asset attribution")
            slug = "concrete_floor_02" if name == "Pavement" else name[3:]
            source = dict(author="Poly Haven", license="CC0", page="https://polyhaven.com/a/" + slug)
        proof[name] = dict(source, sha256=asset["sha256"])
    return proof


def _block_proof(project, stage):
    """Bind an independent street-view review to the exact assembled neighbourhood."""
    art = project / "SourceArt"
    layout = _read(art / "Block/layout.json")
    kit = _json(layout)
    site = _json(_read(art / "building.json"))
    civil = _json(_read(art / "site.json"))
    ground = stage["ground"]
    _require(stage["engine"].startswith("5.") and
             re.fullmatch(r"/Game/Town/Coast_[0-9a-f]{12}", stage["target"])
             and stage["lot"] == site["workshop"] and stage["lot"]["id"] == "L0043",
             "Unexpected UE block")
    _require(_sha(layout) == stage["layoutHash"] == site["block"]
             and ground["cityHash"] == kit["cityHash"] == stage["cityHash"]
             == civil["cityHash"] == site["cityHash"]
             and ground["sha256"] == civil["landscape"] == kit["landscape"]
             and ground["differences"] == 0, "Different layout or terrain")
    _require(kit["cameras"] == stage["cameras"] and
             {"street","context","shutter","reverse","cafe"} <= kit["cameras"].keys(),
             "Block views missing")
    _require(set(kit["buildings"]) == set(civil["visibleLots"]) ==
             {k for k,r in kit["items"].items() if r["type"] == "building"} | {"L0043"}
             and {"Paving","Frontage","Utility","Props","Landings","Freight","Shutter"}
             <= kit["items"].keys() == stage["block"].keys(), "Block kit incomplete")
    proof = {}
    for name, item in kit["items"].items():
        _require(re.fullmatch(r"[A-Za-z0-9_]+", name), "Invalid kit name")
        record = stage["block"][name]
        if "collision" in item:
            _require(item["collision"] in ("imported", "none", "surface")
                     and item["collision"] == record.get("collision"), "Block collision changed")
        _require(0 < record["count"] == len(item["poses"]) and
                 item["sha256"] == record["sha256"] == _sha(_read(art/"Block"/(name+".glb"))),
                 "Block asset changed")
        proof[name] = dict(sha256=item["sha256"],count=record["count"])
    geometry = dict(civil["meshes"], Workshop=site["shell"], Entrance=site["entrance"], Dock=site["dock"])
    _require(geometry.keys() == stage["assets"].keys(), "Missing civil or workshop assets")
    if __package__:
        from .ue_collision import verify_workshop
    else:
        from ue_collision import verify_workshop
    try:
        verify_workshop(kit, stage["assets"])
    except ValueError as exc:
        raise Hold(str(exc)) from exc
    for name, item in geometry.items():
        _require(re.fullmatch(r"[A-Za-z0-9_]+", name), "Invalid site asset name")
        model = _read(art/(name+".glb"))
        _require(item["sha256"] == stage["assets"][name]["sha256"] == _sha(model),
                 "Different civil or workshop asset")
        proof[name] = _credits(model,item) if name == "Entrance" else dict(sha256=item["sha256"])
    return proof


def _check_series(batch, receipt):
    """Verify extra samples in the same shot, keeping them out of the release."""
    keys = {"ranges", "diagnosticFrames", "diagnosticsReleaseAllowed"}
    if keys.isdisjoint(receipt):
        return
    _require(keys <= receipt.keys() and receipt["diagnosticsReleaseAllowed"] is False,
             "Incomplete or publishable diagnostics")
    spans = receipt["ranges"]
    samples = receipt["diagnosticFrames"]
    _require(isinstance(spans,dict) and spans.keys() == receipt["stage"]["cameras"].keys()
             and isinstance(samples,list) and samples, "Invalid continuity manifest")
    folder = batch / "timecheck"
    _require(folder.is_dir() and not folder.is_symlink()
             and folder.resolve() == batch.resolve() / "timecheck", "Linked diagnostic directory")
    expected = {}
    start = 0
    for f in receipt["frames"]:
        name = f["name"]
        span = spans[name]
        _require(isinstance(span,list) and len(span)==2 and all(type(t) is int for t in span)
                 and span[0]==start and span[1]-start in (1,5), "Invalid camera range")
        for offset in range(1,span[1]-start):
            expected[name,offset] = start+offset
        start = span[1]
    _require(len(samples)==len(expected), "Incomplete continuity series")
    for row in samples:
        name, offset, number = row["name"], row["offset"], row["number"]
        _require(type(number) is int and type(offset) is int and
                 expected.pop((name,offset),None)==number, "Unexpected diagnostic sample")
        file = f"{name}-{offset}.png"
        _require(row["file"]=="timecheck/"+file, "Unexpected diagnostic path")
        raw = _read(folder / file)
        _require(_sha(raw)==row["sha256"], "Diagnostic changed after capture")
        _png(raw)


def _collect(batch, approval):
    project = batch.parent.parent
    if approval is None:
        approval = batch / "review.json"
        if not approval.exists():
            approval = project.parent / "review-ue.json"
    data = _read(batch / "receipt.json")
    receipt = _json(data)
    stage = receipt["stage"]
    scope = "block_views" if "block" in stage else "entrance"
    allowed, audit = _approval(approval, _sha(data), scope)
    proof = _block_proof(project, stage) if scope == "block_views" else _proof(project, stage)
    cameras = stage["cameras"]
    frames = receipt["frames"]
    _require(len(frames) == len(cameras) == len({f["sha256"] for f in frames})
             and {f["name"] for f in frames} == set(cameras)
             and allowed.keys() <= cameras.keys(), "Incomplete or ambiguous capture")
    chosen = {}
    for f in frames:
        name = f["name"]
        _require(re.fullmatch(r"[a-z][a-z0-9_-]*", name) and f["camera"] == cameras[name],
                 "Camera mismatch")
        png = _read(batch / (name+".png"))
        _require(_sha(png) == f["sha256"], "Frame changed after capture")
        _png(png)
        if name in allowed:
            _require(allowed[name] == f["sha256"], "Frame changed after review")
            chosen[name] = png
    _check_series(batch, receipt)
    info = dict(scope=scope, whole_building=False, lot=stage["lot"]["id"],
                cityHash=stage["cityHash"], engine=stage["engine"], source=proof,
                reviewer="visual_qa", receipt_sha256=_sha(data), review_sha256=audit,
                frames=[dict(name=k, file=k+".png", sha256=_sha(v)) for k,v in chosen.items()])
    return info, chosen


def publish(batch, output, approval=None):
    """Only copy the already validated bytes, into a new publication directory."""
    batch, output = Path(batch), Path(output)
    _require(not output.exists() and not output.is_symlink(), "Use a new publication directory")
    try:
        info, chosen = _collect(batch, Path(approval) if approval is not None else None)
    except (OSError, KeyError, IndexError, TypeError, AttributeError, struct.error,
            json.JSONDecodeError, UnicodeError) as exc:
        raise Hold("Missing or malformed evidence") from exc
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as staging:
        folder = Path(staging) / "approved"
        folder.mkdir()
        for name, data in chosen.items():
            (folder / (name+".png")).write_bytes(data)
        (folder / "review.json").write_text(json.dumps(info, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
        folder.rename(output)
    return info


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("batch", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--approval", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(publish(args.batch, args.output, args.approval), ensure_ascii=False))
    except (Hold, OSError, ValueError) as error:
        parser.exit(1, f"hold: {error}\n")
