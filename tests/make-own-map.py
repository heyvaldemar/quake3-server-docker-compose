"""Make a .pk3 for CI with a map written here from nothing: one closed, empty room and one place to start. No byte
of it comes from the game or from anybody's map: id Software's agreement forbids changing its files (licenses/).
It is there for the server to load, not for people to play: it has no textures, no light and nothing to see.

The format is the engine's own, "IBSP" version 46: a header, then 17 tables (lumps), little-endian. The server
needs entities, shaders, planes, nodes, leafs, brushes and one model; the rest may be empty.
https://github.com/ioquake/ioq3/blob/main/code/qcommon/qfiles.h

usage: python3 -I tests/make-own-map.py <map name> <out.pk3>"""
import os
import struct
import sys
import zipfile

LUMPS = ["entities", "shaders", "planes", "nodes", "leafs", "leafsurfaces", "leafbrushes", "models", "brushes",
         "brushsides", "drawverts", "drawindexes", "fogs", "surfaces", "lightmaps", "lightgrid", "visibility"]
SOLID = 1
WIDE, HIGH, WALL = 256, 256, 16
LOW, TOP = (-WIDE - WALL, -WIDE - WALL, -WALL), (WIDE + WALL, WIDE + WALL, HIGH + WALL)


def room():
    """Six solid boxes: each side of the outer box in turn, one wall thick."""
    for axis in range(3):
        below, above = list(TOP), list(LOW)
        below[axis], above[axis] = LOW[axis] + WALL, TOP[axis] - WALL
        yield LOW, tuple(below)
        yield tuple(above), TOP


def bsp():
    lump = dict.fromkeys(LUMPS, b"")
    lump["entities"] = (b'{\n"classname" "worldspawn"\n"message" "an empty room made by CI"\n}\n'
                        b'{\n"classname" "info_player_deathmatch"\n"origin" "0 0 32"\n}\n\0')
    lump["shaders"] = struct.pack("<64s2i", b"textures/ci/wall", 0, SOLID)
    for number, (low, top) in enumerate(room()):
        lump["leafbrushes"] += struct.pack("<i", number)
        lump["brushes"] += struct.pack("<3i", number * 6, 6, 0)
        # The engine reads a box's bounds off its sides in this order: -x +x -y +y -z +z.
        for side in range(6):
            axis, sign = side // 2, 1 if side % 2 else -1
            normal = [0.0, 0.0, 0.0]
            normal[axis] = float(sign)
            lump["planes"] += struct.pack("<4f", *normal, sign * (top if sign > 0 else low)[axis])
            lump["brushsides"] += struct.pack("<2i", number * 6 + side, 0)
    # One node, and both its sides are leaf 0, which holds all six boxes.
    lump["nodes"] = struct.pack("<3i6i", 0, -1, -1, *LOW, *TOP)
    lump["leafs"] = struct.pack("<2i6i4i", 0, 0, *LOW, *TOP, 0, 0, 0, 6)
    lump["models"] = struct.pack("<6f4i", *LOW, *TOP, 0, 0, 0, 6)

    at, table, body = 8 + 8 * len(LUMPS), b"", b""
    for name in LUMPS:
        table += struct.pack("<2i", at + len(body), len(lump[name]))
        body += lump[name] + b"\0" * (-len(lump[name]) % 4)
    return b"IBSP" + struct.pack("<i", 46) + table + body


if __name__ == "__main__":
    name, out = sys.argv[1], sys.argv[2]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"maps/{name}.bsp", bsp())
    print(f"{out}: maps/{name}.bsp, an empty room, {os.path.getsize(out)} bytes")
