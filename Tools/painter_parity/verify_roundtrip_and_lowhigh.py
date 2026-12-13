"""Headless Blender 5.2.5 verification for 1-click Low/High generation, baking, and lossless Blender <-> Substance Painter round-trip."""

import json
import os
import shutil
import tempfile
import addon_utils
import bpy


def _reset_clean():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon_utils.enable("bl_ext.user_default.open_painter", default_set=True, persistent=False)
    addon_utils.enable("substance_painter_mode", default_set=True, persistent=False)
    addon_utils.enable("substance_painter_export", default_set=True, persistent=False)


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


def test_origin_export_replace_instances_and_bridge_state():
    import math
    from mathutils import Euler, Vector
    import substance_painter_export as spe

    _reset_clean()
    prefs = spe._addon_prefs()
    assert prefs is not None
    orig_export_dir = prefs.export_dir
    orig_export_origin = prefs.export_at_origin
    orig_use_live = prefs.use_live_link

    try:
        with tempfile.TemporaryDirectory() as tmpdir:
            bridge_dir = os.path.join(tmpdir, "bridge")
            os.makedirs(bridge_dir, exist_ok=True)
            prefs.export_dir = bridge_dir
            prefs.export_at_origin = True
            prefs.use_live_link = False

            # Dedicated collection used both directly and as a Collection Instance
            col = bpy.data.collections.new("PropCollection")
            bpy.context.scene.collection.children.link(col)

            bpy.ops.mesh.primitive_cube_add(size=2.0, location=(5.0, -3.0, 2.0))
            prop = bpy.context.active_object
            prop.name = "PropPlaced"
            prop.rotation_euler = Euler((math.radians(15.0), math.radians(25.0), math.radians(45.0)), "XYZ")
            prop.scale = Vector((1.5, 2.0, 0.75))
            # Link solely inside PropCollection so Collection Instance includes it cleanly
            for c in list(prop.users_collection):
                c.objects.unlink(prop)
            col.objects.link(prop)

            mat = bpy.data.materials.new("M_Prop")
            mat.use_nodes = True
            prop.data.materials.append(mat)

            # Alt+D linked duplicate placed elsewhere in the world
            inst = bpy.data.objects.new("PropPlaced_Inst", prop.data)
            inst.location = Vector((12.0, 4.0, -1.0))
            inst.rotation_euler = Euler((0.0, 0.0, math.radians(-60.0)), "XYZ")
            inst.scale = Vector((0.8, 0.8, 0.8))
            bpy.context.scene.collection.objects.link(inst)

            # Collection Instance Empty pointing to PropCollection
            col_empty = bpy.data.objects.new("PropPlaced_ColInst", None)
            col_empty.empty_display_type = "PLAIN_AXES"
            col_empty.instance_type = "COLLECTION"
            col_empty.instance_collection = col
            col_empty.location = Vector((-4.0, 6.0, 1.0))
            col_empty.rotation_euler = Euler((0.0, 0.0, math.radians(90.0)), "XYZ")
            bpy.context.scene.collection.objects.link(col_empty)

            orig_prop_loc = prop.location.copy()
            orig_prop_rot = tuple(prop.rotation_euler)
            orig_prop_scale = prop.scale.copy()
            orig_inst_loc = inst.location.copy()
            orig_col_loc = col_empty.location.copy()

            # Select only PropPlaced and export with export_at_origin=True
            for o in bpy.context.scene.objects:
                o.select_set(False)
            prop.select_set(True)
            bpy.context.view_layer.objects.active = prop

            res_exp = bpy.ops.export_scene.substance_painter(
                "EXEC_DEFAULT",
                launch_painter=False,
                preflight_action="AS_IS",
                material_layout="SETS",
            )
            assert "FINISHED" in res_exp
            assert (prop.location - orig_prop_loc).length < 1e-4, "Original placed object moved during origin export"
            assert (prop.scale - orig_prop_scale).length < 1e-4

            exp_manifest_path = os.path.join(bridge_dir, "atlas_roundtrip_manifest.json")
            with open(exp_manifest_path, "r", encoding="utf-8") as f:
                exp_m = json.load(f)
            assert exp_m.get("export_at_origin") is True
            assert os.path.isfile(exp_m["mesh_path"])

            # Verify exported FBX geometry sits centered around local origin (0,0,0), NOT baked at (5,-3,2)
            verify_col = bpy.data.collections.new("_VerifyOriginFBX")
            bpy.context.scene.collection.children.link(verify_col)
            before_names = set(bpy.data.objects.keys())
            bpy.ops.import_scene.fbx(filepath=exp_m["mesh_path"])
            imported = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before_names and bpy.data.objects[n].type == "MESH"]
            assert len(imported) >= 1
            bbox_center = sum((imported[0].matrix_world @ Vector(corner) for corner in imported[0].bound_box), Vector((0, 0, 0))) / 8.0
            assert bbox_center.length < 0.05, f"Origin-exported FBX should center near (0,0,0), got {bbox_center}"
            for o in imported:
                bpy.data.objects.remove(o, do_unlink=True)
            bpy.data.collections.remove(verify_col)

            # Create an updated high-detail origin mesh FBX + textures mimicking Painter export back to Blender
            imp_dir = os.path.join(bridge_dir, "textures_from_painter", "PropPlaced")
            os.makedirs(imp_dir, exist_ok=True)
            bc_png = os.path.join(imp_dir, "M_Prop_BaseColor.png")
            nm_png = os.path.join(imp_dir, "M_Prop_Normal.png")
            _write_test_png(bc_png, (0.2, 0.7, 0.5, 1.0))
            _write_test_png(nm_png, (0.5, 0.5, 1.0, 1.0))

            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=1.0, location=(0.0, 0.0, 0.0))
            painted_src = bpy.context.active_object
            painted_src.name = "PropPlaced_PainterSrc"
            painted_src.data.materials.append(mat)
            updated_fbx = os.path.join(imp_dir, "PropPlaced_from_sp.fbx")
            for o in bpy.context.scene.objects:
                o.select_set(False)
            painted_src.select_set(True)
            bpy.ops.export_scene.fbx(filepath=updated_fbx, use_selection=True, object_types={"MESH"})
            bpy.data.objects.remove(painted_src, do_unlink=True)

            sp_manifest = os.path.join(imp_dir, "sp_roundtrip_manifest.json")
            with open(sp_manifest, "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "schema_version": 1,
                        "mesh_path": updated_fbx,
                        "normal_format": "OpenGL",
                        "export_dir": imp_dir,
                        "texture_sets": [
                            {"name": "M_Prop", "channels": {"basecolor": bc_png, "normal": nm_png}, "mesh_maps": {}, "layers": []}
                        ],
                    },
                    f,
                )

            # Re-select ONLY PropPlaced and invoke in-place instance replacement
            for o in bpy.context.scene.objects:
                o.select_set(False)
            prop.select_set(True)
            bpy.context.view_layer.objects.active = prop
            old_vert_count = len(prop.data.vertices)
            assert old_vert_count == 8

            res_rep = bpy.ops.import_scene.substance_painter_replace_instances("EXEC_DEFAULT")
            assert "FINISHED" in res_rep, f"Replace instances failed: {res_rep}"
            assert len(prop.data.vertices) > old_vert_count, "PropPlaced mesh was not replaced"
            assert prop.data == inst.data, "Alt+D instance did not keep shared replaced mesh"
            assert (prop.location - orig_prop_loc).length < 1e-4, "PropPlaced location shifted after replace"
            assert tuple(round(v, 3) for v in prop.rotation_euler) == tuple(round(v, 3) for v in orig_prop_rot)
            assert (prop.scale - orig_prop_scale).length < 1e-4, "PropPlaced scale distorted after replace"
            assert (inst.location - orig_inst_loc).length < 1e-4, "Alt+D instance location shifted"
            assert (col_empty.location - orig_col_loc).length < 1e-4, "Collection instance location shifted"

            # Verify live bridge telemetry & command handler
            state = spe._collect_atlas_bridge_state(bpy.context, probe_painter=False)
            assert state["ok"] is True
            assert state["total_affected_instances"] >= 3, f"Expected >=3 instances, got {state['total_affected_instances']}"
            assert len(state["pipeline_stages"]) == 5
            assert state["exchange"]["pbr_channels"].get("basecolor") == bc_png
            assert json.dumps(state)

            cmd_res = spe._exec_atlas_bridge_command("set_pref", {"key": "show_viewport_hud", "value": False})
            assert cmd_res["ok"] is True
            assert cmd_res["state"]["prefs"]["show_viewport_hud"] is False
            spe._exec_atlas_bridge_command("set_pref", {"key": "show_viewport_hud", "value": True})

            print("CHECK_ORIGIN_REPLACE_INSTANCES_AND_BRIDGE_OK")
    finally:
        prefs.export_dir = orig_export_dir
        prefs.export_at_origin = orig_export_origin
        prefs.use_live_link = orig_use_live


if __name__ == "__main__":
    test_lossless_export_and_import_roundtrip()
    test_origin_export_replace_instances_and_bridge_state()
    print("ALL_ROUNDTRIP_AND_LOWHIGH_CHECKS_PASSED")
