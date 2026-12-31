"""Validate and rebuild supported embedded spreadsheet pictures in memory."""
from collections import Counter
from copy import copy
from hashlib import sha256
from io import BytesIO
from pathlib import PurePosixPath
from posixpath import join, normpath
import re
from xml.etree import ElementTree

from openpyxl.drawing.fill import Blip
from openpyxl.drawing.geometry import Point2D, PositiveSize2D, PresetGeometry2D, Transform2D
from openpyxl.drawing.image import Image
from openpyxl.drawing.picture import PictureFrame
from openpyxl.drawing.spreadsheet_drawing import AbsoluteAnchor, OneCellAnchor, TwoCellAnchor
from PIL import Image as PillowImage

_DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_DRAW = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_EMBED = "{" + _OFFICE_REL + "}embed"
_LINK = "{" + _OFFICE_REL + "}link"
_FALSE = {"false", "0"}
_APPEARANCE_ERROR = "Unsupported workbook picture appearance"


def _children(node, namespace, allowed):
    found = {}
    for child in node:
        name = child.tag.removeprefix(namespace)
        if child.tag != namespace + name or name not in allowed or name in found:
            raise ValueError(_APPEARANCE_ERROR)
        found[name] = child
    return found


def _zero(value):
    return re.fullmatch(r"[+-]?0+(?:%|\.0+%)?", value) is not None


def _empty(node):
    return not node.attrib and not len(node)


def _check_extensions(node, *, uri, tag, attribute, values=None):
    if node.attrib:
        raise ValueError(_APPEARANCE_ERROR)
    for extension in node:
        if (extension.tag != _DRAW + "ext" or extension.attrib != {"uri": uri}
                or len(extension) != 1 or extension[0].tag != tag
                or set(extension[0].attrib) != {attribute} or len(extension[0])):
            raise ValueError(_APPEARANCE_ERROR)
        if values is not None and extension[0].get(attribute) not in values:
            raise ValueError(_APPEARANCE_ERROR)


def _check_transform(node):
    if (set(node.attrib) - {"rot", "flipH", "flipV"}
            or not re.fullmatch(r"[+-]?0+", node.get("rot", "0"))
            or any(node.get(axis, "0") not in _FALSE for axis in ("flipH", "flipV"))):
        raise ValueError("Rotated or flipped workbook pictures are unsupported")
    geometry = _children(node, _DRAW, {"off", "ext"})
    for name, part in geometry.items():
        keys = {"x", "y"} if name == "off" else {"cx", "cy"}
        if (len(part) or set(part.attrib) != keys
                or any(not re.fullmatch(r"[+-]?[0-9]{1,14}", value) for value in part.attrib.values())):
            raise ValueError(_APPEARANCE_ERROR)
        lower = -27273042329600 if name == "off" else 1
        if any(not lower <= int(value) <= 27273042316900 for value in part.attrib.values()):
            raise ValueError(_APPEARANCE_ERROR)


def _picture_blip(picture):
    """Accept only picture properties that the canonical frame can preserve."""
    parts = _children(picture, _DRAWING, {"nvPicPr", "blipFill", "spPr"})
    if set(parts) != {"nvPicPr", "blipFill", "spPr"} or set(picture.attrib) - {"macro", "fPublished"}:
        raise ValueError(_APPEARANCE_ERROR)

    info = _children(parts["nvPicPr"], _DRAWING, {"cNvPr", "cNvPicPr"})
    if set(info) != {"cNvPr", "cNvPicPr"} or parts["nvPicPr"].attrib:
        raise ValueError(_APPEARANCE_ERROR)
    metadata = info["cNvPr"]
    if metadata.get("hidden", "0") not in _FALSE:
        raise ValueError("Hidden workbook pictures are unsupported")
    if set(metadata.attrib) - {"id", "name", "descr", "title", "hidden"}:
        raise ValueError(_APPEARANCE_ERROR)
    for node in _children(metadata, _DRAW, {"extLst", "hlinkClick", "hlinkHover"}).values():
        if node.tag == _DRAW + "extLst":
            _check_extensions(node, uri="{FF2B5EF4-FFF2-40B4-BE49-F238E27FC236}",
                              tag="{http://schemas.microsoft.com/office/drawing/2014/main}creationId",
                              attribute="id")
        elif len(node):
            raise ValueError(_APPEARANCE_ERROR)
    locks = _children(info["cNvPicPr"], _DRAW, {"picLocks"})
    if set(info["cNvPicPr"].attrib) - {"preferRelativeResize"} or any(len(node) for node in locks.values()):
        raise ValueError(_APPEARANCE_ERROR)

    fill = parts["blipFill"]
    fills = _children(fill, _DRAW, {"blip", "srcRect", "stretch"})
    if (not {"blip", "stretch"} <= fills.keys() or set(fill.attrib) - {"dpi", "rotWithShape"}
            or not re.fullmatch(r"\+?0+", fill.get("dpi", "0"))
            or fill.get("rotWithShape", "1") not in {"true", "false", "1", "0"}):
        raise ValueError(_APPEARANCE_ERROR)
    stretch = fills["stretch"]
    rectangles = _children(stretch, _DRAW, {"fillRect"})
    if stretch.attrib:
        raise ValueError(_APPEARANCE_ERROR)
    for rect in (fills.get("srcRect"), rectangles.get("fillRect")):
        if rect is not None and (len(rect) or set(rect.attrib) - {"l", "t", "r", "b"}
                                 or any(not _zero(value) for value in rect.attrib.values())):
            raise ValueError("Cropped or inset workbook pictures are unsupported")
    blip = fills["blip"]
    if set(blip.attrib) - {_EMBED, _LINK, "cstate"}:
        raise ValueError(_APPEARANCE_ERROR)
    for node in _children(blip, _DRAW, {"extLst"}).values():
        _check_extensions(node, uri="{28A0092B-C50C-407E-A947-70E740481C1C}",
                          tag="{http://schemas.microsoft.com/office/drawing/2010/main}useLocalDpi",
                          attribute="val", values=_FALSE)

    shape = parts["spPr"]
    shape_parts = _children(shape, _DRAW, {"xfrm", "prstGeom", "noFill", "ln", "effectLst"})
    if set(shape.attrib) - {"bwMode"} or shape.get("bwMode", "auto") != "auto":
        raise ValueError(_APPEARANCE_ERROR)
    preset = shape_parts.get("prstGeom")
    if preset is None or preset.attrib != {"prst": "rect"} or any(
        not _empty(node) for node in _children(preset, _DRAW, {"avLst"}).values()
    ):
        raise ValueError(_APPEARANCE_ERROR)
    if "xfrm" in shape_parts:
        _check_transform(shape_parts["xfrm"])
    if any(not _empty(shape_parts[name]) for name in ("noFill", "effectLst") if name in shape_parts):
        raise ValueError(_APPEARANCE_ERROR)
    if "ln" in shape_parts:
        line = shape_parts["ln"]
        if (len(line) != 1 or line[0].tag != _DRAW + "noFill" or not _empty(line[0])
                or set(line.attrib) - {"w", "cap", "cmpd", "algn"}):
            raise ValueError(_APPEARANCE_ERROR)
    return blip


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
            nodes = _children(anchor, _DRAWING, {"from", "to", "pos", "ext", "pic", "clientData"})
            if "pic" not in nodes:
                raise ValueError("Unsupported workbook picture")
            client_data = nodes.get("clientData")
            if client_data is not None and (len(client_data) or
                    set(client_data.attrib) - {"fLocksWithSheet", "fPrintsWithSheet"} or
                    client_data.get("fPrintsWithSheet", "1") not in {"true", "1"}):
                raise ValueError(_APPEARANCE_ERROR)
            blip = _picture_blip(nodes["pic"])
            key = blip.get(_EMBED)
            if key not in targets or blip.get(_LINK) is not None:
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


def rebuild_picture(image, data, picture_id):
    """Keep validated geometry and rebuild the rest of the picture frame."""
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
    frame = PictureFrame()
    frame.nvPicPr.cNvPr.id = picture_id
    frame.nvPicPr.cNvPr.name = f"Image {picture_id}"
    frame.nvPicPr.cNvPr.descr = "Picture"
    frame.blipFill.blip = Blip(cstate="print")
    frame.spPr.prstGeom = PresetGeometry2D(prst="rect")
    frame.spPr.ln = None
    transform = anchor.pic.spPr.xfrm
    if transform is not None and (transform.off is not None or transform.ext is not None):
        offset = Point2D(transform.off.x, transform.off.y) if transform.off is not None else None
        size = PositiveSize2D(transform.ext.cx, transform.ext.cy) if transform.ext is not None else None
        frame.spPr.xfrm = Transform2D(off=offset, ext=size)
    placement.pic = frame
    output.anchor = placement
    return output
