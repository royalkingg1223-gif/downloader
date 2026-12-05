"""Rasterize the two geometric primitives in icon.svg for platform icon containers."""
import math
import re
import struct
import zlib
from pathlib import Path
from xml.etree import ElementTree


def png(size, svg):
    rect, triangle = ElementTree.parse(svg).getroot()
    radius = float(rect.get("rx"))
    ax, ay, bx, by, cx, cy = map(float, re.findall(r"[\d.]+", triangle.get("d")))
    blue, dark = (bytes.fromhex(el.get("fill")[1:]) for el in (rect, triangle))
    rows = bytearray()
    for y in range(size):
        rows.append(0)
        py = (y + .5) * 256 / size
        for x in range(size):
            px = (x + .5) * 256 / size
            distance = math.hypot(max(radius-px, px-256+radius, 0), max(radius-py, py-256+radius, 0))
            alpha = max(0, min(255, round(255 * ((radius-distance)*size/256 + .5))))
            inside = ax <= px <= bx and ay+(by-ay)*(px-ax)/(bx-ax) <= py <= cy+(by-cy)*(px-cx)/(bx-cx)
            rows.extend(dark if inside else blue)
            rows.append(alpha)
    def chunk(tag, data):
        return struct.pack(">I", len(data))+tag+data+struct.pack(">I", zlib.crc32(tag+data))
    return (bytes.fromhex("89504e470d0a1a0a") + chunk(b"IHDR", struct.pack(">IIBBBBB",size,size,8,6,0,0,0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def generate(root):
    out = root / "build"
    out.mkdir(exist_ok=True)
    sizes = (16,32,48,64,128,256)
    images = [png(n, root/"packaging/icon.svg") for n in sizes]
    headers = bytearray(struct.pack("<HHH",0,1,len(images)))
    offset = 6+16*len(images)
    for size, data in zip(sizes,images):
        headers.extend(struct.pack("<BBBBHHII",size%256,size%256,0,0,1,32,len(data),offset))
        offset += len(data)
    (out/"app.ico").write_bytes(headers+b"".join(images))
    chunks = b"".join(tag+struct.pack(">I",len(img)+8)+img for tag,img in
                      zip((b"icp4",b"icp5",b"icp6",b"ic07",b"ic08"), [images[i] for i in (0,1,3,4,5)]))
    (out/"app.icns").write_bytes(b"icns"+struct.pack(">I",len(chunks)+8)+chunks)
