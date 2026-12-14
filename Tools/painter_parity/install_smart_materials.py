"""Add the smart materials to an installed Atlas Material Studio without replacing it.

python install_smart_materials.py <installed addons dir> <target dir>

The installed atlas_material_studio.py and atlas_painter_layers.py keep their own
version: only the few lines that connect the smart materials are inserted. Pass a
scratch folder as target to stage and test, or the addons dir itself to install
(the previous files are copied next to the scratch backup first).
"""

import os
import shutil
import sys
import tempfile

SOURCE = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Integrations", "Blender"))

HOOK = '''def smart():
    """The smart materials shipped next to this file (it imports this module)."""
    module = importlib.import_module("atlas_smart_materials")
    if module.ams is not sys.modules[__name__]:
        module = importlib.reload(module)  # an add-on update reloaded this module
    return module


def register():
    global _thumbs
    sys.modules.setdefault("atlas_material_studio", sys.modules[__name__])
    smart().register()
'''

EDITS = {
    "atlas_material_studio.py": (
        ("def register():\n    global _thumbs\n", HOOK),
        ("def unregister():\n    global _thumbs\n",
         "def unregister():\n    global _thumbs\n    smart().unregister()\n"),
    ),
    "atlas_painter_layers.py": (
        ('bpy.ops.wm.call_menu(name="AMS_MT_smart")', 'bpy.ops.ams.smart_picker("INVOKE_DEFAULT")'),
        ("    _draw_opacity(layout.box(), yp, layer)\n",
         "    ams.smart().draw_settings(layout, context, layer)\n    _draw_opacity(layout.box(), yp, layer)\n"),
        ('    box = layout.box()\n    row = box.row(align=True)\n    row.prop(mask, "enable"',
         '    ams.smart().draw_settings(layout, context, layer)\n'
         '    box = layout.box()\n    row = box.row(align=True)\n    row.prop(mask, "enable"'),
        ('        layout.label(text="위에 얹기 (원본은 그대로)")\n',
         '        layout.operator_context = "INVOKE_DEFAULT"\n'
         '        layout.operator("ams.smart_picker", text="스마트 머티리얼 (미리보기)…", icon="MATERIAL")\n'
         '        layout.label(text="위에 얹기 (원본은 그대로)")\n'),
    ),
}


def patched(path, edits):
    with open(path, encoding="utf-8", newline="") as handle:
        text = handle.read()
    newline = "\r\n" if "\r\n" in text else "\n"
    text = text.replace("\r\n", "\n")
    if "ams.smart" in text or "def smart():" in text:
        return None  # already connected
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"{os.path.basename(path)}: expected one {old!r}, found {text.count(old)}")
        text = text.replace(old, new)
    compile(text, path, "exec")
    return text.replace("\n", newline)


def main():
    installed, target = (os.path.abspath(p) for p in sys.argv[1:3])
    # Everything is prepared first: a mismatch leaves the target untouched.
    texts = {name: patched(os.path.join(installed, name), edits) for name, edits in EDITS.items()}
    os.makedirs(target, exist_ok=True)
    backup = tempfile.mkdtemp(prefix="ams_backup_")
    for name, text in texts.items():
        destination = os.path.join(target, name)
        if text is None:
            if os.path.abspath(installed) != target:
                shutil.copy2(os.path.join(installed, name), destination)
            continue
        if os.path.isfile(destination):
            shutil.copy2(destination, os.path.join(backup, name))
        with open(destination, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
    shutil.copy2(os.path.join(SOURCE, "atlas_smart_materials.py"), target)
    shutil.copytree(os.path.join(SOURCE, "atlas_smart_previews"),
                    os.path.join(target, "atlas_smart_previews"), dirs_exist_ok=True)
    print("installed into", target)
    print("previous files in", backup)


main()
