"""Headless Blender 5.2.5 verification for 1-click Low/High generation, baking, and lossless Blender <-> Substance Painter round-trip."""

import json
import os
import shutil
import tempfile
import addon_utils
import bpy


def _reset_clean():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon_utils.enable("bl_ext.user_default.open_painter", default_set=False, persistent=False)
    addon_utils.enable("substance_painter_mode", default_set=False, persistent=False)
    addon_utils.enable("substance_painter_export", default_set=False, persistent=False)


def _write_test_png(path: str, rgba: tuple[float, float, float, float], size: int = 16):
    img = bpy.data.images.new(os.path.basename(path), width=size, height=size, alpha=True)
    pixels = list(rgba) * (size * size)
    img.pixels.foreach_set(pixels)
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def test_low_high_and_easy_bake():
    _reset_clean()
    bpy.ops.mesh.primitive_cube_add(size=1.6, location=(0, 0, 0))
    low = bpy.context.active_object
    low.name = "CrateProp"

    # Ensure clean UVs on starting low mesh before high generation
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project()
    bpy.ops.object.mode_set(mode="OBJECT")

    # 1. Low -> High
    res_high = bpy.ops.paint.atlas_make_highpoly_from_low(
        "EXEC_DEFAULT", bevel_width_ratio=0.015, bevel_segments=2, subdiv_levels=1
    )
    assert "FINISHED" in res_high
    low_obj = bpy.data.objects.get("CrateProp_low")
    high_obj = bpy.data.objects.get("CrateProp_high")
    assert low_obj is not None and high_obj is not None, "Expected CrateProp_low and CrateProp_high"
    assert len(high_obj.modifiers) >= 2 and high_obj.users_collection[0].name == "Atlas_HighPoly"
    print("CHECK_LH_MAKE_HIGH_FROM_LOW_OK")

    # 2. High -> Low + Auto UV (from subdivided high mesh)
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    high_obj.select_set(True)
    bpy.context.view_layer.objects.active = high_obj

    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.9, location=(3.0, 0, 0))
    sculpt = bpy.context.active_object
    sculpt.name = "SculptBoulder_high"
    sub = sculpt.modifiers.new(name="Sub", type="SUBSURF")
    sub.levels = 2
    sub.render_levels = 2
    res_low = bpy.ops.paint.atlas_make_lowpoly_from_high(
        "EXEC_DEFAULT", target_tris=320, auto_uv=True
    )
    assert "FINISHED" in res_low
    boulder_low = bpy.data.objects.get("SculptBoulder_low")
    assert boulder_low is not None, "Expected SculptBoulder_low"
    assert len(boulder_low.data.polygons) <= 360, f"Too many faces after decimate: {len(boulder_low.data.polygons)}"
    assert len(boulder_low.data.uv_layers) >= 1, "Expected auto UV unwrap on SculptBoulder_low"
    assert boulder_low.users_collection[0].name == "Atlas_LowPoly"
    print("CHECK_LH_MAKE_LOW_FROM_HIGH_OK")

    # 3. Auto Pair & 1-Click Easy Bake All on CrateProp_low <- CrateProp_high at 512px
    for o in list(bpy.context.selected_objects):
        o.select_set(False)
    low_obj.select_set(True)
    bpy.context.view_layer.objects.active = low_obj

    res_pair = bpy.ops.paint.atlas_auto_pair_and_cage("EXEC_DEFAULT")
    assert "FINISHED" in res_pair
    ts = bpy.context.scene.open_painter.texture_sets[bpy.context.scene.open_painter.active_texture_set]
    assert ts.bake.selected_to_active is True
    assert any(ref.object == high_obj and ref.target == low_obj for ref in ts.bake.high_objects)

    res_bake = bpy.ops.paint.atlas_easy_bake_all("EXEC_DEFAULT", preset="GAME_READY", resolution="512")
    assert "FINISHED" in res_bake
    baked_kinds = {m.kind for m in ts.baked_maps if m.image is not None}
    for required in ("NORMAL", "AO", "CURVATURE", "HEIGHT", "THICKNESS", "WORLD_NORMAL"):
        assert required in baked_kinds, f"Missing baked map {required}; got {baked_kinds}"
    print("CHECK_LH_AUTO_PAIR_AND_BAKE_OK", sorted(baked_kinds))
    return low_obj


def test_lossless_export_and_import_roundtrip():
    low_obj = test_low_high_and_easy_bake()

    with tempfile.TemporaryDirectory(prefix="sp_roundtrip_test_") as tmp_dir:
        # Prepare a multi-material UDIM mesh copy for export test
        export_dir = os.path.join(tmp_dir, "export_pkg")
        mat_a = bpy.data.materials.new("TrimMetal")
        mat_b = bpy.data.materials.new("PaintedWood")
        low_obj.data.materials.clear()
        low_obj.data.materials.append(mat_a)
        low_obj.data.materials.append(mat_b)

        # Push one UV corner >= 1.2 so UDIM detection activates cleanly
        uv = low_obj.data.uv_layers.active
        uv.data[0].uv = (1.25, 0.5)

        for o in list(bpy.context.selected_objects):
            o.select_set(False)
        low_obj.select_set(True)
        bpy.context.view_layer.objects.active = low_obj

        res_exp = bpy.ops.export_scene.substance_painter(
            "EXEC_DEFAULT", launch_painter=False, export_dir_override=export_dir
        )
        assert "FINISHED" in res_exp

        atlas_manifest_path = os.path.join(export_dir, "atlas_roundtrip_manifest.json")
        assert os.path.isfile(atlas_manifest_path), "Missing atlas_roundtrip_manifest.json"
        with open(atlas_manifest_path, "r", encoding="utf-8") as f:
            exp_manifest = json.load(f)

        assert os.path.isfile(exp_manifest["mesh_path"]), "Low FBX missing"
        assert os.path.isfile(exp_manifest["high_mesh_path"]), "Companion _high FBX missing"
        assert exp_manifest["use_udim"] is True, "Expected UDIM flag True"
        assert exp_manifest["material_slots"] == ["TrimMetal", "PaintedWood"], exp_manifest["material_slots"]
        assert "NORMAL" in exp_manifest["baked_maps"] and os.path.isfile(exp_manifest["baked_maps"]["NORMAL"])
        print("CHECK_SP_EXPORT_LOSSLESS_PACKAGE_OK")

        # 5. Simulate lossless Substance Painter export back -> Blender via sp_roundtrip_manifest.json
        imp_dir = os.path.join(tmp_dir, "from_painter")
        os.makedirs(imp_dir, exist_ok=True)
        files_a = {
            "base_color": os.path.join(imp_dir, "TrimMetal_BaseColor.png"),
            "metallic": os.path.join(imp_dir, "TrimMetal_Metallic.png"),
            "roughness": os.path.join(imp_dir, "TrimMetal_Roughness.png"),
            "normal": os.path.join(imp_dir, "TrimMetal_Normal_DirectX.png"),
            "height": os.path.join(imp_dir, "TrimMetal_Height.png"),
            "ao": os.path.join(imp_dir, "TrimMetal_AO.png"),
            "opacity": os.path.join(imp_dir, "TrimMetal_Opacity.png"),
            "emissive": os.path.join(imp_dir, "TrimMetal_Emissive.png"),
        }
        files_b = {
            "base_color": os.path.join(imp_dir, "PaintedWood_BaseColor.png"),
            "roughness": os.path.join(imp_dir, "PaintedWood_Roughness.png"),
            "normal": os.path.join(imp_dir, "PaintedWood_Normal.png"),
        }
        for fp in list(files_a.values()) + list(files_b.values()):
            _write_test_png(fp, (0.6, 0.3, 0.2, 1.0))

        baked_ao_imp = os.path.join(imp_dir, "TrimMetal_mesh_AO.png")
        baked_curv_imp = os.path.join(imp_dir, "TrimMetal_mesh_Curvature.png")
        _write_test_png(baked_ao_imp, (0.8, 0.8, 0.8, 1.0))
        _write_test_png(baked_curv_imp, (0.5, 0.5, 0.5, 1.0))

        fake_spp = os.path.join(imp_dir, "CrateProp.spp")
        with open(fake_spp, "wb") as f:
            f.write(b"SP_TEST_PROJECT")

        sp_manifest_path = os.path.join(imp_dir, "sp_roundtrip_manifest.json")
        with open(sp_manifest_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "schema_version": 1,
                    "spp_path": fake_spp,
                    "mesh_path": exp_manifest["mesh_path"],
                    "normal_format": "DirectX",
                    "use_udim": False,
                    "export_dir": imp_dir,
                    "texture_sets": [
                        {
                            "name": "TrimMetal",
                            "channels": files_a,
                            "mesh_maps": {"AO": baked_ao_imp, "CURVATURE": baked_curv_imp},
                            "layers": [{"name": "Metal Base", "type": "FILL", "visible": True, "has_mask": False}],
                        },
                        {
                            "name": "PaintedWood",
                            "channels": files_b,
                            "mesh_maps": {},
                            "layers": [],
                        },
                    ],
                },
                f,
                indent=2,
            )

        res_imp = bpy.ops.import_scene.substance_painter_textures("EXEC_DEFAULT", filepath=fake_spp)
        assert "FINISHED" in res_imp
        assert low_obj.get("sp_project_path") == fake_spp
        assert len(low_obj.data.materials) == 2

        m_metal = low_obj.data.materials[0]
        m_wood = low_obj.data.materials[1]
        assert m_metal.name == "TrimMetal" and m_wood.name == "PaintedWood"
        node_types = {n.bl_idname for n in m_metal.node_tree.nodes}
        assert "ShaderNodeMix" in node_types, "Missing AO Multiply node"
        assert "ShaderNodeSeparateColor" in node_types and "ShaderNodeCombineColor" in node_types, "Missing DirectX->OpenGL G invert"
        assert "ShaderNodeNormalMap" in node_types and "ShaderNodeBump" in node_types
        bsdf = next(n for n in m_metal.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled")
        assert bsdf.inputs["Alpha"].is_linked, "Missing Opacity -> Alpha link"
        assert bsdf.inputs["Emission Color"].is_linked, "Missing Emissive link"
        assert m_wood.node_tree.nodes, "Second Texture Set PaintedWood not populated"

        # Verify Open Painter Texture Set synced imported baked mesh maps + Fill layer
        ts = bpy.context.scene.open_painter.texture_sets[bpy.context.scene.open_painter.active_texture_set]
        assert any(l.name == "TrimMetal_SP" for l in ts.layers), "Open Painter layer not created from roundtrip"
        assert any(m.kind == "AO" and m.image and m.image.filepath_raw == baked_ao_imp or (m.image and "TrimMetal_mesh_AO" in m.image.name) for m in ts.baked_maps)
        print("CHECK_SP_IMPORT_LOSSLESS_ROUNDTRIP_OK")


if __name__ == "__main__":
    test_lossless_export_and_import_roundtrip()
    print("ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED")
