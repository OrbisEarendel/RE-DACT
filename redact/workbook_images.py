"""Validate and rebuild supported embedded spreadsheet pictures in memory."""
from collections import Counter
from copy import copy
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from posixpath import join, normpath
import re
from xml.etree import ElementTree

from openpyxl.drawing.image import Image
from openpyxl.drawing.spreadsheet_drawing import AbsoluteAnchor, OneCellAnchor, TwoCellAnchor
from PIL import Image as PillowImage

_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def picture_manifest(archive, names, config):
    """Account for all picture references, including small or orphaned images."""
    media = {name for name in names if name.lower().startswith("xl/media/")}
    drawings = {name for name in names if re.fullmatch(r"xl/drawings/[^/]+\.xml", name)}
    rels = {name for name in names if name.startswith("xl/drawings/_rels/")}
    expected_rels = {f"xl/drawings/_rels/{PurePosixPath(name).name}.rels" for name in drawings}
    if (rels != expected_rels or any(name.startswith("xl/drawings/") and not name.endswith(".vml") for name in
                                      names - drawings - rels)):
        raise ValueError("Unsupported workbook drawing parts")

    picture_paths = Counter()
    for path in sorted(drawings):
        tree = ElementTree.fromstring(archive.read(path))
        rel_path = f"xl/drawings/_rels/{PurePosixPath(path).name}.rels"
        relationships = ElementTree.fromstring(archive.read(rel_path))
        targets = {}
        for rel in relationships:
            key = rel.get("Id")
            if (rel.tag != _REL + "Relationship" or rel.get("Type") != _OFFICE_REL + "/image"
                    or rel.get("TargetMode", "Internal") != "Internal" or not key or key in targets):
                raise ValueError("Unsupported workbook picture relationship")
            target = rel.get("Target", "")
            resolved = normpath(target[1:] if target.startswith("/") else join("xl/drawings", target))
            if resolved not in media:
                raise ValueError("Missing workbook picture")
            targets[key] = resolved
        used = set()
        for anchor in tree:
            if (tree.tag != _DRAWING + "wsDr" or anchor.tag not in {
                _DRAWING + kind for kind in ("oneCellAnchor", "twoCellAnchor", "absoluteAnchor")
            }):
                raise ValueError("Unsupported workbook drawing")
            if any(node.tag not in {_DRAWING + kind for kind in
                    ("from", "to", "pos", "ext", "pic", "clientData")} for node in anchor):
                raise ValueError("Unsupported workbook drawing")
            pics = anchor.findall(_DRAWING + "pic")
            blips = anchor.findall(".//" + _DRAW + "blip")
            if len(pics) != 1 or len(blips) != 1:
                raise ValueError("Unsupported workbook picture")
            blip = blips[0]
            key = blip.get("{" + _OFFICE_REL + "}embed")
            if key not in targets or blip.get("{" + _OFFICE_REL + "}link") is not None:
                raise ValueError("Unsupported workbook picture reference")
            used.add(key)
            picture_paths[targets[key]] += 1
            if picture_paths.total() > config.max_units:
                raise ValueError("Too many workbook pictures")
        if used != targets.keys():
            raise ValueError("Unused workbook picture relationship")

    if media != picture_paths.keys():
        raise ValueError("Unreferenced workbook media")
    expected = Counter()
    pixels = 0
    for path, count in picture_paths.items():
        data = archive.read(path)
        suffix = PurePosixPath(path).suffix.lower()
        with PillowImage.open(BytesIO(data)) as image:
            allowed = {"PNG": {".png"}, "JPEG": {".jpeg", ".jpg"}}
            if suffix not in allowed.get(image.format, set()) or getattr(image, "n_frames", 1) != 1:
                raise ValueError("Unsupported workbook image format")
            pixels += image.width * image.height * count
            if pixels > config.max_pixels:
                raise ValueError("Workbook image pixels exceed limit")
            image.verify()
        expected[sha256(data).digest()] += count
    return expected


def picture_bytes(image):
    return image.ref.getvalue()


def clean_png(data):
    """Normalise opaque pixels and remove source metadata."""
    with PillowImage.open(BytesIO(data)) as source:
        if ("A" in source.getbands() or "transparency" in source.info):
            if source.convert("RGBA").getchannel("A").getextrema() != (255, 255):
                raise ValueError("Transparent workbook pictures are unsupported")
        pixels = source.convert("RGB")
    clean = PillowImage.new("RGB", pixels.size)
    clean.paste(pixels)
    out = BytesIO()
    clean.save(out, format="PNG")
    return out.getvalue()


def rebuild_picture(image, data):
    """Keep anchor geometry and rebuild metadata such as the picture description."""
    anchor = image.anchor
    if isinstance(anchor, OneCellAnchor):
        placement = OneCellAnchor(_from=copy(anchor._from), ext=copy(anchor.ext))
    elif isinstance(anchor, TwoCellAnchor):
        placement = TwoCellAnchor(editAs=anchor.editAs, _from=copy(anchor._from), to=copy(anchor.to))
    elif isinstance(anchor, AbsoluteAnchor):
        placement = AbsoluteAnchor(pos=copy(anchor.pos), ext=copy(anchor.ext))
    else:
        raise ValueError("Unsupported workbook image anchor")
    output = Image(BytesIO(data))
    if output.format != "png" or (output.width, output.height) != (image.width, image.height):
        raise ValueError("Invalid rebuilt workbook picture")
    output.anchor = placement
    return output
