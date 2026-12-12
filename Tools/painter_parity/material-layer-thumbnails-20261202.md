# Execution card — Per-layer material thumbnails — 2026-12-02

- Project: ue-asset-atlas, Blender Painter integration. Canonical root C:\Users\delig\Desktop\app dev\ue-asset-atlas; branch main; baseline HEAD dc95a41655c0dea41f311fb6ac5469efba09f302.
- Owner/task: Codex session 01a22ba3-f09f-73c0-9dd7-6159aeb28b5e; BBS task bb-1ed3940e-7d69-4312-8d5f-7c73eed79cdd.
- Request: show a recognizable image thumbnail beside each material/fill layer so its content is visible in the stack. The current layer list uses only type icons.
- Exact owned files: work/open-painter-fork/ui/native.py and this card; generated UI evidence under work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/. If syncing the Open Painter extension, use only the two Blender 5.2 and 5.2.5 installed native.py targets after exact BBS authorization.
- Source preimage SHA-256: 4cf14a3173b7cb81daab66c5ef0bf400345495133cd6ca7cab085a70dc0d53b7.
- Behavior target: asset-applied material/fill layers retain a stable source preview reference; layer rows display that preview when available and fall back to the layer's Base Color image or color swatch, then the existing type icon.
- Acceptance: isolated Blender 5.2.5 demonstrates two different material layers with distinct row thumbnails, thumbnails remain associated after layer reordering/rename and reload, and no asset shelf previews or layer data are mutated by drawing. Preserve all unrelated dirty files and existing UI changes.


## Verified implementation — 2026-12-02

- Replaced Blender ID image preview datablocks with Blender's dedicated custom preview collection. Each layer preview is cached by its stable layer ID and a source signature; UI draw only reads an existing preview or queues creation. It does not write cache metadata to the layer.
- Blender 5.2.5 isolated GUI check created two disposable fill layers backed by distinct 4×4 Base Color images. The 3D workspace layer list displayed separate thumbnails beside “Fine Wood” and “Painted Steel”; both custom preview IDs were valid (1339, 1340). Source image dimensions stayed 4×4.
- The UI draw left the layer custom-property keys unchanged. Renaming the second layer retained its source and thumbnail. Reloading the Open Painter UI module regenerated both previews from their channel images. Layer reordering was not conclusively verified.
- Syntax check passed. Canonical source, Blender 5.2 Roaming, and Blender 5.2.5 Portable copies match SHA-256 `0183c77e8b2e7ba7a0c6689f3470d6787351d129fe03c747aebab260cb5af066`.
- GUI evidence: `work/painter-ui-visual-review-20261202/actual-atlas-mode-capture/layer-thumbnails-two-materials-20261202.png`. The scene was disposable and unsaved. Blender 5.0 was not updated in this slice; full Substance Painter parity remains open.


## Reorder acceptance — 2026-12-02

- A disposable Blender 5.2.5 LTS Painter scene created two fill layers with distinct source images and valid preview icons. Open Painter's actual `DOWN` layer operator moved the active “Painted Steel” row below “Fine Wood”.
- Before/after runtime evidence: IDs and preview IDs remained attached to their original layers; `Fine Wood → Source Fine Wood` and `Painted Steel → Source Painted Steel` associations were unchanged after order reversal (`REORDER_ASSOCIATION_OK True`).
- The post-move screenshot capture failed with VDM `capture_content_invalid` and interrupted the isolated session. Status confirmed the interruption; the session was stopped and its private profile removed. The existing pre-move GUI capture still directly shows two distinct material thumbnails and labels; after-move visual screenshot remains unverified.
- No source change was needed for reorder behavior. Current implementation verification remains limited to Blender 5.2.5; the feature is not claimed as cross-version or full Painter parity.
