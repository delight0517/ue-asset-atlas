# Blender + Unreal Scene Drop Bridge

## What is supported

- In Blender, drop ZIP archives on the 3D View. The existing ZIP importer extracts FBX/images, imports the FBX scene, organizes external textures beside the saved Blend, and now connects recognized PBR maps to Principled BSDF material inputs.
- In Unreal Editor, drag a ZIP or a `.blend` file from Explorer onto the Level Viewport. The plugin's `UEditorAssetSubsystem` external-file extraction hook imports the source and returns the resulting scene Blueprint to the viewport drop pipeline.
- ZIPs may contain multiple FBX scene files and image maps. Each FBX is imported as a scene Blueprint so mesh components and their hierarchy can be dropped together.
- A `.blend` file is exported through Blender's background FBX exporter and imported through Unreal's FBX Scene factory. The Blender source is copied into the project's `Saved/AssetAtlasDrop` folder and is not edited.

## Unreal installation

Copy the packaged `BlackLionAssetArchive` plugin folder into the Unreal project's `Plugins` folder, enable it in the `.uproject` or Plugins UI, regenerate project files if prompted, then build the project with Unreal Engine 5.8. The common plugin package is Win64/UE 5.8; no particular game project is included or modified by this feature.

## PBR filename matching

Recognized suffixes (case-insensitive) include:

- Base color: `_BaseColor`, `_Base_Color`, `_Albedo`, `_Diffuse`, `_Color`, `_Diff`, `_BC`.
- Normal: `_Normal`, `_NormalGL`, `_NormalDX`, `_Nrm`.
- Scalar maps: `_Roughness`, `_Rough`, `_Metallic`, `_Metalness`, `_Metal`, `_AO`, `_Occlusion`, `_AmbientOcclusion`.
- Packed maps: `_ORM` and `_ARM` use R=AO, G=Roughness, B=Metallic; `_MRA` uses R=Metallic, G=Roughness, B=AO.

Image groups are matched to imported materials using their normalized base names. If a scene has only one texture group, that group can be applied to its material slots. Unreal texture import sets color data to sRGB and normal/scalar data to linear; normal textures use normal-map compression. In Blender, base color is sRGB and normal/roughness/metal/AO are Non-Color. AO is multiplied into base color in Blender because Principled BSDF has no separate AO input.

The importer only connects channels represented by files in the archive. It does not generate missing albedo, roughness, metallic, or AO data. When several differently named materials/maps cannot be matched confidently, inspect the imported material before use.

## Blender detection for `.blend` drops

The plugin checks `BLENDER_EXE`, then standard Windows install paths for Blender 5.0, 4.5, 4.4, and 4.3. Set `BLENDER_EXE` to the full `blender.exe` path if detection fails, then restart Unreal Editor so the process sees the environment change.

## Archive safety and storage

Unreal accepts ZIPs up to 2 GiB on disk and up to 2,000 files, rejects absolute/traversal paths, extracts only FBX/Blend/common image formats, and caps a single extracted file at 512 MiB and the archive's extracted files at 4 GiB. Extracted source files remain in the project's `Saved/AssetAtlasDrop` for reproducible reimport. Imported UE assets are organized under `/Game/AssetAtlas/Drop/<archive-name>`.

## Verification

- Blender 5.0.1 background smoke-imported the supplied industrial-metal ZIP and verified a normal texture node linked to Principled BSDF.
- Unreal Engine 5.8 `BuildPlugin` succeeded for the complete plugin on Win64 (Editor Development, Game Development and Shipping).
- No consumer Unreal project was selected. Direct Explorer-to-Level-Viewport drop, placement in a user's level, and rendered visual/material review still need verification in the target project.

## Supplied archive contents

The three previously supplied archives each contain one FBX plus one matching `_normal.jpg`; they do not contain Base Color, Roughness, Metallic, AO, or packed ORM maps. The add-on will connect the provided normal maps, but cannot create the channels that are not present.