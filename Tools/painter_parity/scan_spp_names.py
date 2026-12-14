"""Dump the names a .spp carries (source mesh, meshes, materials). Usage: py scan_spp_names.py a.spp ..."""
import re
import sys

for path in sys.argv[1:]:
    data = open(path, "rb").read()
    print("==", path)
    urls = sorted({u.decode("utf-8", "replace") for u in re.findall(rb"file:///[^\x00-\x1f\"<>]{3,200}", data)})
    print("  urls:", urls)
    for m in re.finditer(rb"paint/scene\.assbin", data):
        chunk = data[m.start():m.start() + 1500]
        print("  @", m.start(), [s.decode() for s in re.findall(rb"[\x20-\x7e]{2,}", chunk)][:40])
    for key in (rb"DataMaterial", rb"textureSet", rb"TextureSet", rb"DataTextureSet", rb"DataStack"):
        hits = [m.start() for m in re.finditer(key, data)]
        if hits:
            chunk = data[hits[-1]:hits[-1] + 600]
            print("  ", key.decode(), len(hits), [s.decode() for s in re.findall(rb"[\x20-\x7e]{2,}", chunk)][:25])
