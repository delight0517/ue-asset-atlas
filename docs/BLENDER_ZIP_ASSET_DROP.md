# Blender ZIP Asset Drop Importer

This add-on is designed for Blender 4.1 or newer. Blender's FileHandler API maps ZIP files dropped onto the 3D View to the import operator. In Blender 5.0 it imports FBX files with the built-in FBX reader.

## Install

From PowerShell in this folder:

```powershell
.\Tools\Blender\install_zip_asset_drop_importer.ps1
```

Restart Blender and enable **UE Asset Atlas ZIP Drop Importer** in Edit > Preferences > Add-ons. In a 3D View, press **N** and open the **Asset Atlas** tab.

## Import

Drag one or more ZIP files from Explorer onto the 3D View, or use **ZIP 에셋 가져오기** in the Asset Atlas sidebar. Each archive is extracted beneath:

```
<Blend folder>/<Blend name>_Assets/<archive name>/
```

FBX files are placed into a child collection under **Imported Assets** and arranged in a row beside existing scene geometry. FBX sidecar textures remain beside their model in the extracted asset folder. Only FBX and common image formats are extracted.

The import blocks path traversal, absolute paths, symlinks and encrypted ZIP entries; it limits each archive to 2,000 entries, 2 GiB expanded size and 50 FBX files. Unsupported archive entries are ignored.

## Organize current textures

Use **텍스처 파일 정리** from the sidebar. Existing external image files are copied (the source is preserved) to:

```
<Blend name>_Assets/Textures/<source asset name>/
```

The image datablocks are relinked to relative paths. Missing files are reported and left unchanged. Images already inside the Blend's asset folder are left in place.

## Known limits

- The active Blend must be saved before ZIP import.
- FBX import options use Blender's defaults.
- The add-on does not overwrite an existing extracted asset folder; repeated drops get a numbered folder.
- This feature does not change Blender's tablet pressure or painting behavior.
