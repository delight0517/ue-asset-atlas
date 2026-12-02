import hashlib
import os
import py_compile
import shutil

root = r"C:\Users\delig\Desktop\app dev\ue-asset-atlas"
fork = os.path.join(root, "work", "open-painter-fork")
p525_op = r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\portable\extensions\user_default\open_painter"
r52_op = r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.2\extensions\user_default\open_painter"

op_rels = [
    "properties/bake.py",
    "baking/pairing.py",
    "baking/cycles_baker.py",
    "baking/bake_manager.py",
    "baking/maps/utility.py",
    "geometry/provenance.py",
    "ui/bake_view.py",
    "ui/native.py",
    "ui/inspector.py",
    "painting/brush_bridge.py",
]

for rel in op_rels:
    src = os.path.join(fork, rel)
    py_compile.compile(src, doraise=True)
    for dst_base in (p525_op, r52_op):
        dst = os.path.join(dst_base, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
    h_src = hashlib.sha256(open(src, "rb").read()).hexdigest()
    h_525 = hashlib.sha256(open(os.path.join(p525_op, rel), "rb").read()).hexdigest()
    h_52 = hashlib.sha256(open(os.path.join(r52_op, rel), "rb").read()).hexdigest()
    assert h_src == h_525 == h_52, f"Mismatch on {rel}"
    print("OP_SYNC_OK", rel, h_src)

spm_src = os.path.join(root, "Integrations", "Blender", "substance_painter_mode.py")
py_compile.compile(spm_src, doraise=True)
spm_dsts = [
    r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.0\scripts\addons\substance_painter_mode.py",
    r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons\substance_painter_mode.py",
    r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\portable\scripts\addons\substance_painter_mode.py",
]
h_spm = hashlib.sha256(open(spm_src, "rb").read()).hexdigest()
for dst in spm_dsts:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(spm_src, dst)
    h_d = hashlib.sha256(open(dst, "rb").read()).hexdigest()
    assert h_spm == h_d, f"SPM mismatch {dst}"
print("SPM_SYNC_OK", h_spm)
