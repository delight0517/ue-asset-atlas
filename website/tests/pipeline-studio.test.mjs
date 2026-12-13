import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { contractVersion, init, moduleId } from "../dist/modules/pipeline-studio.js";

const ROOT = path.resolve(import.meta.dirname, "..");

test("index.html mounts #pipeline-studio-root and registers stylesheet", () => {
  const html = fs.readFileSync(path.join(ROOT, "dist", "index.html"), "utf8");
  assert.match(html, /id="pipeline-studio-root"/);
  assert.match(html, /data-module-style="pipeline-studio"/);
});

test("pipeline-studio module satisfies hot reload contract and renders connected bridge state", async () => {
  assert.equal(contractVersion, 1);
  assert.equal(moduleId, "pipeline-studio");

  const listeners = new Map();
  const rootEl = {
    innerHTML: "",
    contains: () => true,
    addEventListener(type, fn) {
      listeners.set(type, fn);
    },
    removeEventListener(type, fn) {
      if (listeners.get(type) === fn) listeners.delete(type);
    },
  };

  const prevDoc = globalThis.document;
  globalThis.document = {
    hidden: false,
    getElementById(id) {
      return id === "pipeline-studio-root" ? rootEl : null;
    },
  };

  try {
    const sampleState = {
      ok: true,
      blender_connected: true,
      painter_live_link: true,
      export_dir: "C:\\Users\\delig\\Documents\\AtlasPainterBridge",
      installed_blenders: [{ label: "Blender 5.2.5 Portable", exe: "blender.exe" }],
      blender_state: {
        blender_version: "5.2.5",
        active_object: "Prop_Crate",
        total_affected_instances: 3,
        selected_count: 1,
        has_sp_mode: true,
        view_channel: "MATERIAL",
        high_poly_companions: ["Prop_Crate_high"],
        prefs: {
          export_at_origin: true,
          replace_selected_on_import: true,
          use_live_link: true,
          show_viewport_hud: true,
        },
        selected_items: [
          {
            name: "Prop_Crate",
            mesh_name: "Prop_Crate_Mesh",
            has_uv: true,
            uv_layers: ["UVMap"],
            poly_count: 24,
            location: [5.0, -2.0, 0.0],
            rotation_deg: [0.0, 0.0, 45.0],
            scale: [1.5, 1.5, 1.5],
            material_slots: [{ name: "M_Crate", has_pbr: true, channels: ["basecolor", "normal"], normal_format: "OPENGL", udim: false }],
          },
        ],
        instances: [
          { name: "Prop_Crate", mesh_name: "Prop_Crate_Mesh", is_active: true, is_selected: true, is_collection_instance: false, location: [5, -2, 0] },
          { name: "Prop_Crate.001", mesh_name: "Prop_Crate_Mesh", is_active: false, is_selected: false, is_collection_instance: false, location: [8, 1, 0] },
          { name: "ColInst_Crate", mesh_name: "Prop_Crate_Mesh", is_active: false, is_selected: false, is_collection_instance: true, location: [-3, 4, 0] },
        ],
        exchange: {
          fbx: { exists: true, size_kb: 42.5 },
          high_fbx: { exists: true, size_kb: 188.0 },
          unreal_glb: { exists: true, size_kb: 96.2 },
          pbr_channels: { basecolor: "C:\\Users\\delig\\Documents\\AtlasPainterBridge\\textures_from_painter\\Prop_Crate\\Prop_Crate_basecolor.png" },
          mesh_maps: {},
          texture_sets: [],
        },
        pipeline_stages: [
          { id: "selection", title: "1. 씬 · 인스턴스", status: "ready", summary: "Prop_Crate (총 3개)", detail: "UV 정상" },
          { id: "origin", title: "2. 원점 · 트랜스폼", status: "ready", summary: "원점(0,0,0) 로컬 ON", detail: "임시 복사본만 원점 정렬" },
          { id: "painter", title: "3. 베이크 · 섭페", status: "ready", summary: "Painter Live Link ON", detail: "하이폴리 1개" },
          { id: "replace", title: "4. 제자리 교체", status: "ready", summary: "대상 3개 제자리 교체", detail: "PBR 채널 1개" },
          { id: "unreal", title: "5. 언리얼 GLB", status: "ready", summary: "UE5 GLB 가능", detail: "OpenGL Normal" },
        ],
      },
    };

    const instance = init(
      {
        disablePolling: true,
        fetchImpl: async url => ({
          async json() {
            assert.match(url, /\/__api\/blender_bridge\/status$/);
            return sampleState;
          },
        }),
      },
      { highlightedCol: "origin" }
    );

    await new Promise(resolve => setTimeout(resolve, 15));

    assert.equal(instance.canReload(), true);
    assert.deepEqual(instance.snapshot(), {
      autoPoll: true,
      selectedBlenderExe: "",
      highlightedCol: "origin",
      lightbox: null,
    });
    assert.match(rootEl.innerHTML, /Blender 5\.2\.5 · :29877/);
    assert.match(rootEl.innerHTML, /Prop_Crate\.001/);
    assert.match(rootEl.innerHTML, /ColInst_Crate/);
    assert.match(rootEl.innerHTML, /Prop_Crate_basecolor\.png/);

    instance.dispose();
    assert.equal(listeners.size, 0);
  } finally {
    globalThis.document = prevDoc;
  }
});
