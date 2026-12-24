"""Make a .pk3 for CI out of what the repository already ships: q3dm1 from id Software's demo, under another
map name and in a file whose name says nothing. It proves the whole way from the maps folder to a running map
without anybody else's work in the repository. Nothing in the installer is executed: it is read as an archive.

usage: python3 -I tests/make-own-map.py <map name> <out.pk3>"""
import glob
import gzip
import io
import os
import sys
import tarfile
import zipfile

name, out = sys.argv[1], sys.argv[2]
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
demo = glob.glob(os.path.join(root, "include", "assets", "*-linuxq3ademo-*"))
assert len(demo) == 1, f"expected one demo installer, found {len(demo)}"
raw = open(demo[0], "rb").read()
payload = gzip.GzipFile(fileobj=io.BytesIO(raw[raw.index(b"\x1f\x8b\x08"):])).read()
tar = tarfile.open(fileobj=io.BytesIO(payload))
pak = next(m for m in tar.getmembers() if m.name.endswith("demoq3/pak0.pk3"))
src = zipfile.ZipFile(io.BytesIO(tar.extractfile(pak).read()))
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for ext in ("bsp", "aas"):
        z.writestr(f"maps/{name}.{ext}", src.read(f"maps/q3dm1.{ext}"))
print(f"{out}: maps/{name}.bsp and .aas, {os.path.getsize(out)} bytes")
