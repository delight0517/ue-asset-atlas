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
    r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.3\scripts\addons\substance_painter_mode.py",
    r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\portable\scripts\addons\substance_painter_mode.py",
]
h_spm = hashlib.sha256(open(spm_src, "rb").read()).hexdigest()
for dst in spm_dsts:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(spm_src, dst)
    h_d = hashlib.sha256(open(dst, "rb").read()).hexdigest()
    assert h_spm == h_d, f"SPM mismatch {dst}"
print("SPM_SYNC_OK", h_spm)

spe_src = os.path.join(root, "Integrations", "Blender", "substance_painter_export.py")
py_compile.compile(spe_src, doraise=True)
spe_dsts = [
    r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.0\scripts\addons\substance_painter_export.py",
    r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons\substance_painter_export.py",
    r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.3\scripts\addons\substance_painter_export.py",
    r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\portable\scripts\addons\substance_painter_export.py",
]
h_spe = hashlib.sha256(open(spe_src, "rb").read()).hexdigest()
for dst in spe_dsts:
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(spe_src, dst)
    h_d = hashlib.sha256(open(dst, "rb").read()).hexdigest()
    assert h_spe == h_d, f"SPE mismatch {dst}"
print("SPE_SYNC_OK", h_spe)

sp_plugin_src = os.path.join(root, "Integrations", "SubstancePainter", "blender_live_link.py")
if os.path.isfile(sp_plugin_src):
    py_compile.compile(sp_plugin_src, doraise=True)
    sp_plugin_dst = r"C:\Users\delig\Documents\Adobe\Adobe Substance 3D Painter\python\plugins\blender_live_link.py"
    if os.path.isdir(os.path.dirname(os.path.dirname(sp_plugin_dst))):
        os.makedirs(os.path.dirname(sp_plugin_dst), exist_ok=True)
        shutil.copy2(sp_plugin_src, sp_plugin_dst)
        h_sp = hashlib.sha256(open(sp_plugin_src, "rb").read()).hexdigest()
        h_spd = hashlib.sha256(open(sp_plugin_dst, "rb").read()).hexdigest()
        assert h_sp == h_spd, f"SP plugin mismatch {sp_plugin_dst}"
        print("SP_PLUGIN_SYNC_OK", h_sp)

for extra_name in ("atlas_face_fill.py", "continuous_mesh_stitch.py","atlas_addon_hot_reload.py", "atlas_antigravity_chat.py"):
    extra_src = os.path.join(root, "Integrations", "Blender", extra_name)
    if os.path.isfile(extra_src):
        py_compile.compile(extra_src, doraise=True)
        h_extra = hashlib.sha256(open(extra_src, "rb").read()).hexdigest()
        for base_dir in (
            r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.0\scripts\addons",
            r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.2\scripts\addons",
            r"C:\Users\delig\AppData\Roaming\Blender Foundation\Blender\5.3\scripts\addons",
            r"C:\Users\delig\AppData\Local\Programs\Blender Foundation\Blender 5.2.5\blender-5.2.5-windows-x64\portable\scripts\addons",
        ):
            dst = os.path.join(base_dir, extra_name)
            os.makedirs(base_dir, exist_ok=True)
            shutil.copy2(extra_src, dst)
            assert hashlib.sha256(open(dst, "rb").read()).hexdigest() == h_extra
        print("EXTRA_SYNC_OK", extra_name, h_extra)
