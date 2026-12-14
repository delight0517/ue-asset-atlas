<#
.SYNOPSIS
UE Asset Atlas dedicated AI Auto Router (PC AI Account Router 127.0.0.1:18880, OpenRouter Auto, Ollama, and UI-aware Guide).
Pure-ASCII encoding for guaranteed compatibility under Windows PowerShell 5.1 UTF-8/CP949 without BOM.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$RequestFile
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$GuideJson = @'
{"sep":" \u00b7 ","status_builtin":"Atlas \ub0b4\uc7a5 \uac00\uc774\ub4dc","err_no_req":"\uc694\uccad \ud30c\uc77c\uc744 \ucc3e\uc744 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.","err_no_msg":"\uc9c8\ubb38\uc744 \uc785\ub825\ud574 \uc8fc\uc138\uc694.","err_no_orkey":"OpenRouter API Key\ub97c \uc785\ub825\ud558\uac70\ub098 OPENROUTER_API_KEY \ud658\uacbd\ubcc0\uc218\ub97c \uc124\uc815\ud574 \uc8fc\uc138\uc694.","pc_prefix_fmt":"*(PC AI Router {0}/{1} \uc5f0\uacb0 \uac10\uc9c0\ub428 \u2014 \ub0b4\uc7a5 Atlas \uc2e4\uc2dc\uac04 UI \uac00\uc774\ub4dc\ub85c \uc989\uc2dc \uc751\ub2f5\ud569\ub2c8\ub2e4)*\n\n","manual_context":"You are the built-in AI assistant & interactive guide for \"UE Asset Atlas\" (Unified Rust Desktop App + Unreal Engine 5.8 + Blender & Substance 3D Painter Bridge).\nAlways answer concisely and accurately in the user's language (Korean by default).\nCRITICAL RULE: For EVERY feature question, structure your answer clearly with:\n1. UI \uc704\uce58 (Exact location in Atlas app or Blender panel/menu/shortcut)\n2. \uc0ac\uc6a9 \ubc29\ubc95 (Step-by-step instructions)\n3. \uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc (Exactly what happens to the meshes/UVs/textures/app, including Ctrl+Z undo)\n\nOnly cite real verified features below:\n\n1. Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c (\uac1c\ubcc4 & \ud1b5\ud569 \uadf8\ub8f9) [Atlas UI: #z0-floor-scale-card / Step 08]\n   - Blender UI \uc704\uce58: 3D Viewport \uc6b0\uce21 N \ud328\ub110 > Atlas Z=0 \ud0ed, \ub610\ub294 Object Mode \ub2e8\ucd95\ud0a4 Ctrl + Alt + Shift + Z (\ud035 \uba54\ub274).\n   - \ub450 \uac00\uc9c0 \ubaa8\ub4dc:\n     (a) \uac1c\ubcc4 \uc624\ube0c\uc81d\ud2b8 \uac01\uac01 (Individual Z=0): \uc5ec\ub7ec \uc624\ube0c\uc81d\ud2b8\ub97c \uc120\ud0dd\ud574\ub3c4 \uac01\uac01 \uc790\uae30 \uc790\uc2e0\ub9cc\uc758 \ucd5c\uc800 \ubc14\ub2e5\uba74(min Z)\uc744 \uae30\uc900\uc73c\ub85c \uc0bc\uc544 \ubc14\ub2e5\uc774 Z=0\uc5d0 \ub531 \ubd99\uc740 \ucc44 \ud06c\uae30 \uc870\uc808.\n     (b) \ud1b5\ud569 \uadf8\ub8f9 \ud558\ub098\ub85c (House / Group Z=0): \uc9d1(\uc9c0\ubd95\u00b7\ubcbd\u00b7\ucc3d\ubb38\u00b7\ubc14\ub2e5\uc7ac \ub4f1 \uc5ec\ub7ec \ud30c\uce20)\ucc98\ub7fc \uc5ec\ub7ec \uc624\ube0c\uc81d\ud2b8(+\uc790\uc2dd)\ub97c \uc120\ud0dd\ud558\uba74 \ud569\uc0b0 \ubc14\uc6b4\ub529 \ubc15\uc2a4 \ucd5c\uc800\uc810\uc744 \ud558\ub098\uc758 \ubc14\ub2e5 \ud53c\ubc97\uc73c\ub85c \uc0bc\uc544 \uc804\uccb4 \ube44\uc728\u00b7\ud30c\ud2b8 \uac04 \uc0c1\ub300 \uc704\uce58\ub97c \uc644\ubcbd\ud788 \uc720\uc9c0\ud55c \ucc44 \ub3d9\uc2dc\uc5d0 \ub298\ub9ac\uac70\ub098 \uc904\uc774\uace0 \ubc14\ub2e5\uc744 Z=0\uc5d0 \uace0\uc815. \ubd80\ubaa8+\uc790\uc2dd \uc911\ubcf5 \uc2a4\ucf00\uc77c \ubc29\uc9c0.\n   - \ucd94\uac00 \ub3c4\uad6c: \ud504\ub9ac\uc14b(0.5x~2x), XYZ \ucd95\ubcc4 \ubc30\uc728, \ubaa9\ud45c \ub192\uc774(m) \uae30\uc900 \ub9de\ucd94\uae30, \uc9c0\uae08 \ubc14\ub2e5 Z=0\uc73c\ub85c \uc815\ub82c, Apply Scale (Ctrl+A) \uc635\uc158.\n2. \ud50c\ub7ec\uadf8\uc778 \uccb4\ud06c\ubc15\uc2a4 \uc124\uce58 & \uc790\ub3d9 \ud65c\uc131\ud654 [Atlas UI: #step01-plugin-manager / Step 01]\n   - \uccb4\ud06c \ud6c4 [\uc120\ud0dd \uc124\uce58/\ud65c\uc131\ud654] \ub610\ub294 [\uc804\uccb4 \uc77c\uad04 \uc124\uce58]. Blender 4.x/5.0/5.2/5.3 \ud56b\ub9ac\ub85c\ub4dc \uc9c0\uc6d0.\n3. Blender <-> Substance 3D Painter \ube0c\ub9bf\uc9c0 [Atlas UI: #step02-send-painter, #step03-import-drop / Step 02~03]\n   - Blender N \ud328\ub110 > Seam & Painter > Send to Painter (Ctrl+Alt+Shift+E) / \uac00\uc838\uc624\uae30(Ctrl+Alt+Shift+I) \ubc0f \ubdf0\ud3ec\ud2b8 \ub4dc\ub86d.\n4. Seam \uc218\uc815 & \uc790\ub3d9 \uc7ac\uc5b8\ub7a9/\ub9ac\ubca0\uc774\ud0b9 [Atlas UI: #step04-seam-autobake / Step 04]\n   - Edit Mode Ctrl+Alt+Shift+U. \uc0c8 UV\uc5d0 \ub9de\ucdb0 \ud14d\uc2a4\ucc98 1\uc7a5 \uc790\ub3d9 \ub9ac\ubca0\uc774\ud0b9 (Ctrl+Z \ubcf5\uad6c \uac00\ub2a5).\n5. \ud3ec\ud1a0\uc0f5 Ctrl+T 4\ubcc0 \ucf00\uc774\uc9c0 \ubcc0\ud615 [Atlas UI: #step05-ctrl-t-cage / Step 05]\n   - Edit Mode Ctrl+Alt+Shift+T. \ub4dc\ub798\uadf8, G/S/R, V/X/Y/Z \ud3c9\uba74 \uc804\ud658, Enter \ud655\uc815.\n6. \ud14d\uc2a4\ucc98 \uadf8\ub8f9 \uceec\ub7ec \uc544\uc6c3\ub77c\uc778 [Atlas UI: #step06-group-outline / Step 06]\n7. UV Editor \uc5f0\ub3d9 (Auto Tex, \uba74 \uc0c9\uc0c1 \uac15\uc870, 3D \uc120\ud0dd, \uc810 \ub179\uc774\uae30/\uc0ad\uc81c) [Atlas UI: #step01-plugin-manager / Step 01]\n8. Edit Mode 4\ud0a4 \uad6c\uba4d(Hole/Border) \uc120\ud0dd [Atlas UI: #step01-plugin-manager / Step 01]\n9. UCupaint & \uc12d\ud398 \ubaa8\ub4dc / Principled Baker [Atlas UI: #step07-ucupaint / Step 07]\n10. \ucee4\uc2a4\ud140 \ud50c\ub7ec\uadf8\uc778 Export & \ub2e4\ub978 PC \ub3d9\uae30\ud654 [Atlas UI: #blender-profile-sync / SYNC \uce74\ub4dc]\n11. Unreal Ocean \uc2e4\ud589 & \uc5c5\ub370\uc774\ud2b8 \ubc14 [Atlas UI: #launch-ocean-btn / \uc0c1\ub2e8 \ud5e4\ub354]\n12. Solid View \ubc18\ud22c\uba85 + \ud074\ub9ad \ubd88\uac00 \uacf5\uac04 \uc874 (Ghost Zone) [Atlas UI: #solid-ghost-zone-card / Step 09]\n   - Blender UI: 3D Viewport \uc6b0\uce21 N \ud328\ub110 > Atlas Ghost \ud0ed, \ub610\ub294 Object Mode Ctrl+Alt+Shift+G.\n   - \uae30\ub2a5: Solid View\uc5d0\uc11c\ub3c4 \uc9c0\uc815\ud55c \uc624\ube0c\uc81d\ud2b8\ub97c \ubc18\ud22c\uba85 GPU \uc624\ubc84\ub808\uc774\ub85c \ud45c\uc2dc\ud558\uba74\uc11c hide_select=True\ub85c \ud074\ub9ad \ubd88\uac00 \ucc98\ub9ac\ud574 \uc548\ucabd \uc624\ube0c\uc81d\ud2b8\ub9cc \uc790\uc720\ub86d\uac8c \uc791\uc5c5 \uac00\ub2a5. \uc0c8 \uacf5\uac04 \ubc15\uc2a4(Z=0) \uc0dd\uc131, \ud22c\uba85\ub3c4/\uc0c9\uc0c1 \uc870\uc808, \uac1c\ubcc4 \uc7a0\uae08 \ud574\uc81c\u00b7\ubcf5\uc6d0 \uc9c0\uc6d0.\n13. 1\ud074\ub9ad \uceec\ub809\uc158 Instance Offset \uc9c0\uc815 [Atlas UI: #col-offset-card / Step 10]\n   - Blender UI: 3D Viewport \uc6b0\uce21 N \ud328\ub110 > Atlas Offset \ud0ed, \ub610\ub294 Ctrl+Alt+Shift+O.\n   - \uae30\ub2a5: \uc6d0\ubcf8 \uc624\ube0c\uc81d\ud2b8\ub97c (0,0,0)\uc73c\ub85c \uc62e\uae30\uc9c0 \uc54a\uace0 \ubc14\uc6b4\ub529 \ubc15\uc2a4 \ubc14\ub2e5 \uc815\uc911\uc559/\uc815\uc911\uc559/\uc55e\ucabd \uc911\uc559/Z=0 \ud22c\uc601\uc744 \uacc4\uc0b0\ud574 3D \ucee4\uc11c \uc774\ub3d9 + collection.instance_offset \uc124\uc815\uc744 1\ud074\ub9ad \uc644\ub8cc. \ud14c\uc2a4\ud2b8\uc6a9 Collection Instance \uc0dd\uc131 \ubc0f (0,0,0) \ucd08\uae30\ud654 \uc9c0\uc6d0.","targets":{"sidepanel":{"re":"side.?panel|\uc0ac\uc774\ub4dc.*\ud328\ub110|\uc791\uc5c5.*\ud45c\uc2dc\uc904|taskbar|yasb|stardesk|\uc6b0\uce21.*\ubc14|\ud3ec\ucee4\uc2a4.*\ubc14","ui_target":"#side-panel","ui_label":"Windows \uc0ac\uc774\ub4dc \ud328\ub110 \u00b7 YASB MCP"},"ghost":{"re":"\ubc18\ud22c\uba85|\uace0\uc2a4\ud2b8|ghost|\ud074\ub9ad.*\uc548|\ud074\ub9ad.*\uc7a0\uae08|\ud074\ub9ad.*\ubd88\uac00|\uacf5\uac04.*\uc9c0\uc815|\ud22c\uba85|solid.*view","ui_target":"#solid-ghost-zone-card","ui_label":"Step 09 \u00b7 Solid View \ubc18\ud22c\uba85 \uacf5\uac04 \uc874"},"offset":{"re":"instance\\s*offset|\uc624\ud504\uc14b|\uc778\uc2a4\ud134\uc2a4|\uceec\ub809\uc158.*\ud53c\ubc97|\ucee4\uc11c.*\uc624\ud504\uc14b|\ubb38.*\ud53c\ubc97","ui_target":"#col-offset-card","ui_label":"Step 10 \u00b7 1\ud074\ub9ad \uceec\ub809\uc158 Instance Offset"},"z0":{"re":"z=0|z0|\ubc14\ub2e5.*\uc2a4\ucf00\uc77c|\uc2a4\ucf00\uc77c|scale|\ub192\uc774|\uc9d1.*\uc804\uccb4|\ud1b5\ud569.*\uadf8\ub8f9|\uac1c\ubcc4.*\uc624\ube0c\uc81d\ud2b8","ui_target":"#z0-floor-scale-card","ui_label":"Step 08 \u00b7 Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c"},"sync":{"re":"export|import|\ubc88\ub4e4|\ub2e4\ub978\\s*pc|\ub2e4\ub978\\s*\ucef4|\ub3d9\uae30\ud654|sync|\uc2a4\uce94|\ubc31\uc5c5","ui_target":"#blender-profile-sync","ui_label":"SYNC \u00b7 \ud50c\ub7ec\uadf8\uc778 Export/\uc801\uc6a9"},"ucupaint":{"re":"ucupaint|\uc720\ud050|\ub808\uc774\uc5b4|\uc12d\ud398\\s*\ubaa8\ub4dc|baker|\ubca0\uc774\ucee4","ui_target":"#step07-ucupaint","ui_label":"Step 07 \u00b7 UCupaint \ub808\uc774\uc5b4\u00b7\ub9c8\uc2a4\ud06c"},"outline":{"re":"\uc544\uc6c3\ub77c\uc778|outline|\uac19\uc740\\s*\ud14d\uc2a4\ucc98|\uadf8\ub8f9\\s*\uc0c9\uc0c1","ui_target":"#step06-group-outline","ui_label":"Step 06 \u00b7 \ud14d\uc2a4\ucc98 \uceec\ub7ec \uc544\uc6c3\ub77c\uc778"},"cage":{"re":"\ucf00\uc774\uc9c0|ctrl\\+t|4\ubcc0|\ubcc0\ud615","ui_target":"#step05-ctrl-t-cage","ui_label":"Step 05 \u00b7 \ud3ec\ud1a0\uc0f5 Ctrl+T \ucf00\uc774\uc9c0"},"seam":{"re":"seam|\uc2ec|\ub9ac\ubca0\uc774\ud06c|autobake|\uc7ac\uc5b8\ub7a9|\ub9ac\ubca0\uc774\ud0b9","ui_target":"#step04-seam-autobake","ui_label":"Step 04 \u00b7 Seam \uc790\ub3d9 \ub9ac\ubca0\uc774\ud0b9"},"drop":{"re":"\ub4dc\ub86d|drop|\uac00\uc838\uc624|importer|\\.blend","ui_target":"#step03-import-drop","ui_label":"Step 03 \u00b7 \ub4dc\ub86d \uc784\ud3ec\ud2b8 \ube0c\ub9bf\uc9c0"},"painter":{"re":"\uc12d\ud398|\ud398\uc778\ud130|painter|\ubcf4\ub0b4","ui_target":"#step02-send-painter","ui_label":"Step 02 \u00b7 Blender \u2194 Painter"},"ocean":{"re":"\uc5c5\ub370\uc774\ud2b8|update|ocean|\uc624\uc158|\uc5b8\ub9ac\uc5bc|\uc1fc\ub8f8|\uc2e0\uaddc","ui_target":"#launch-ocean-btn","ui_label":"\uc0c1\ub2e8 \ubc14 \u00b7 Unreal Ocean & \uc5c5\ub370\uc774\ud2b8"},"step01":{"re":"\uc124\uce58|\ud50c\ub7ec\uadf8\uc778|\ud65c\uc131\ud654|4\ud0a4|\uad6c\uba4d|hole|uv|\uc810 \ub179\uc774\uae30|\uba74 \uc0c9\uc0c1|3d \uc120\ud0dd","ui_target":"#step01-plugin-manager","ui_label":"Step 01 \u00b7 \ud50c\ub7ec\uadf8\uc778 \uccb4\ud06c\ub9ac\uc2a4\ud2b8"},"default":{"re":"","ui_target":"#tutorial","ui_label":"Atlas \uae30\ub2a5 \ud29c\ud1a0\ub9ac\uc5bc \uc804\uccb4"}},"patterns":{"hole":"4\ud0a4|4\ubc88|hole|\uad6c\uba4d|border|\ub9e5\uc2a4","uv":"uv|\uc5b8\ub7a9|unwrap|\uc810 \ub179\uc774\uae30|\uba74 \uc0c9\uc0c1|\uac15\uc870|3d \uc120\ud0dd|\ud14d\uc2a4\ucc98","shortcuts":"seam|\uc2ec|\ub9ac\ubca0\uc774\ud06c|autobake|\uc7ac\uc5b8\ub7a9|\uc12d\ud398|\ud398\uc778\ud130|painter|\ub2e8\ucd95\ud0a4","plugins":"\uc124\uce58|\ud50c\ub7ec\uadf8\uc778|\ud65c\uc131\ud654|ucupaint|\ub808\uc774\uc5b4|\ub9c8\uc2a4\ud06c|\uc544\uc6c3\ub77c\uc778"},"replies":{"sidepanel":{"ui_target":"#side-panel","ui_label":"Windows \uc0ac\uc774\ub4dc \ud328\ub110 \u00b7 YASB MCP","reply":"\ud83e\ude9f **Windows \uc0ac\uc774\ub4dc \ud328\ub110 \u00b7 YASB \ud3ec\ucee4\uc2a4 \ubc14 / MCP**\n\n\ud83d\udccd **UI \uc704\uce58**: **Atlas \uc571** \uc0c1\ub2e8 `\uc0ac\uc774\ub4dc \ud328\ub110 \u00b7 YASB` \uba54\ub274 \ub610\ub294 `#side-panel` \uc139\uc158\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n1. **[\u2b07\ufe0f \uc0ac\uc774\ub4dc \ud328\ub110 + YASB MCP \ub2e4\uc6b4\ub85c\ub4dc (.zip)]** \ub610\ub294 **[\u26a1 \uc774 PC\uc5d0 \ubc14\ub85c \uc124\uce58 & \uc801\uc6a9]** \ud074\ub9ad.\n2. \uc6b0\uce21/\uc88c\uce21/\ud558\ub2e8 \uc704\uce58, \uac00\ub4dc \uc815\ucc45(`always_visible` / `dock_autohide` / `stardesk_guard`), `sideAutoHide`, YASB \uc2dc\uc791\u00b7\uc0c8\ub85c\uace0\uce68\uc744 \uc6d0\ud074\ub9ad\uc73c\ub85c \uc81c\uc5b4\ud569\ub2c8\ub2e4.\n3. **`MCP \uc124\uc815 \ubcf5\uc0ac`**\ub85c `yasb-focus-mcp/server.py`\ub97c AI \ud074\ub77c\uc774\uc5b8\ud2b8\uc5d0 \uc5f0\uacb0\ud569\ub2c8\ub2e4."},"ghost":{"ui_target":"#solid-ghost-zone-card","ui_label":"Step 09 \u00b7 Solid View \ubc18\ud22c\uba85 \uacf5\uac04 \uc874","reply":"\ud83d\udc7b **Solid View \ubc18\ud22c\uba85 + \ud074\ub9ad \ubd88\uac00 \uacf5\uac04 \uc874 (Atlas Ghost)**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571**: `Step 01` \uccb4\ud06c\ub9ac\uc2a4\ud2b8 `\ud83d\udc7b Solid View \ubc18\ud22c\uba85 + \ud074\ub9ad \uc7a0\uae08 \uacf5\uac04 \uc874` + `Step 09` \uce74\ub4dc\n\u2022 **Blender**: 3D Viewport \uc6b0\uce21 **`N` \ud0a4 \u2192 `Atlas Ghost` \ud0ed** (\ube60\ub978 \uba54\ub274: **`Ctrl + Alt + Shift + G`**)\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n1. \uacf5\uac04 \uac00\uc774\ub4dc\ub85c \uc4f8 \ubc15\uc2a4\u00b7\ubcbd\u00b7\uad6c\uc5ed \uc624\ube0c\uc81d\ud2b8\ub97c \uc120\ud0dd \ud6c4 **`\uc120\ud0dd \uc624\ube0c\uc81d\ud2b8 \u2192 \ubc18\ud22c\uba85\u00b7\ud074\ub9ad\uc7a0\uae08`** \ud074\ub9ad.\n2. \ube48 \uacf5\uac04\uc5d0 \ubc14\ub85c \ub9cc\ub4e4\ub824\uba74 X/Y/Z \uce58\uc218\ub97c \uc785\ub825\ud574 **`\uc0c8 \ubc18\ud22c\uba85 \uacf5\uac04 \uc874 \uc0dd\uc131`** \ud074\ub9ad.\n3. \ubaa9\ub85d\uc5d0\uc11c **`\ud83d\udd12/\ud83d\udd13`** \ubc84\ud2bc\uc73c\ub85c \uc5b8\uc81c\ub4e0 \uc7a0\uae08 \ud574\uc81c\u00b7\uc7ac\uc7a0\uae08\ud558\uac70\ub098 **`\u21a9\ufe0f`**\ub85c \uc77c\ubc18 \uc624\ube0c\uc81d\ud2b8 \ubcf5\uc6d0.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 **Solid View \ubaa8\ub4dc \uadf8\ub300\ub85c**\uc5d0\uc11c\ub3c4 \uc9c0\uc815 \uc624\ube0c\uc81d\ud2b8\ub9cc \ubc18\ud22c\uba85 GPU \uc0c9\uba74\uc73c\ub85c \ube44\uccd0 \ubcf4\uc774\uba70, **`hide_select=True`**\uac00 \uc801\uc6a9\ub418\uc5b4 \ub9c8\uc6b0\uc2a4 \ud074\ub9ad\uc774 \ub6ab\uace0 \uc9c0\ub098\uac00 **\uc548\ucabd \uc624\ube0c\uc81d\ud2b8\ub9cc \uc120\ud0dd\u00b7\ud3b8\uc9d1**\ud560 \uc218 \uc788\uc2b5\ub2c8\ub2e4."},"offset":{"ui_target":"#col-offset-card","ui_label":"Step 10 \u00b7 1\ud074\ub9ad \uceec\ub809\uc158 Instance Offset","reply":"\ud83d\udccc **1\ud074\ub9ad \uceec\ub809\uc158 Instance Offset \uc9c0\uc815 (\uc6d0\ubcf8 \uc774\ub3d9 \uc5c6\uc74c)**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571**: `Step 01` \uccb4\ud06c\ub9ac\uc2a4\ud2b8 `\ud83d\udccc 1\ud074\ub9ad \uceec\ub809\uc158 Instance Offset` + `Step 10` \uce74\ub4dc\n\u2022 **Blender**: 3D Viewport \uc6b0\uce21 **`N` \ud0a4 \u2192 `Atlas Offset` \ud0ed** (\ube60\ub978 \uba54\ub274: **`Ctrl + Alt + Shift + O`**)\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n1. \ubb38/\uac00\uad6c \ub4f1 \uc6d0\ubcf8 \uceec\ub809\uc158\uc758 \uc624\ube0c\uc81d\ud2b8(\ub610\ub294 Edit Mode\uc758 \ubc14\ub2e5 \uba74/\uc810)\ub97c \uc120\ud0dd\ud569\ub2c8\ub2e4.\n2. \uae30\uc900\uc810(`\ubc14\ub2e5 \uc815\uc911\uc559`, `3D \uc815\uc911\uc559`, `\ubc14\ub2e5 \uc55e\ucabd \uc911\uc559`, `Z=0 \ud22c\uc601`)\uc744 \uace0\ub978 \ub4a4 **`1\ud074\ub9ad \ucee4\uc11c+Offset \uc9c0\uc815`** \ud074\ub9ad.\n3. (\uc120\ud0dd) **`\uc6d0\uc810\uc5d0 \uc778\uc2a4\ud134\uc2a4 \uc0dd\uc131`**\uc73c\ub85c \uc124\uc815\ub41c \ud53c\ubc97\uc774 \uc81c\ub300\ub85c \uc7a1\ud614\ub294\uc9c0 \uc989\uc2dc \ud655\uc778.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 **\uc6d0\ubcf8 \uc624\ube0c\uc81d\ud2b8\ub97c (0,0,0)\uc73c\ub85c \uc62e\uae30\uc9c0 \uc54a\uace0** \uc120\ud0dd\ud55c \uae30\uc900\uc810\uc5d0 3D \ucee4\uc11c\ub97c \ub193\uc74c\uacfc \ub3d9\uc2dc\uc5d0 \uceec\ub809\uc158\uc758 `Instance Offset` \uc88c\ud45c\ub97c \uc790\ub3d9 \uae30\ub85d\ud569\ub2c8\ub2e4. (Scene \ub8e8\ud2b8\uba74 \uc804\uc6a9 \uceec\ub809\uc158 \uc790\ub3d9 \ubb36\uc74c \uc9c0\uc6d0)"},"z0":{"ui_target":"#z0-floor-scale-card","ui_label":"Step 08 \u00b7 Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c","reply":"\ud83d\udcd0 **Blender Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c (\uac1c\ubcc4 & \ud1b5\ud569 \uadf8\ub8f9)**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571**: `Step 01` \uccb4\ud06c\ub9ac\uc2a4\ud2b8\uc758 `\ud83d\udcd0 Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c` + `Step 08` \uce74\ub4dc\n\u2022 **Blender**: 3D Viewport \uc6b0\uce21 **`N` \ud0a4 \u2192 `Atlas Z=0` \ud0ed** (\ube60\ub978 \uba54\ub274: Object Mode\uc5d0\uc11c **`Ctrl + Alt + Shift + Z`**)\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n1. **\uac01 \uc624\ube0c\uc81d\ud2b8\ub97c \uc790\uae30 \ubc14\ub2e5(`Z=0`) \uae30\uc900\uc73c\ub85c \uac01\uac01 \ud06c\uae30 \uc870\uc808\ud560 \ub54c**\n   \u2022 \uae30\uc900 \ubaa8\ub4dc\ub97c **`\uac1c\ubcc4 \uc624\ube0c\uc81d\ud2b8 \uac01\uac01 (Individual Z=0)`** \uc73c\ub85c \uc120\ud0dd \ud6c4 \ud504\ub9ac\uc14b(`0.5x~2x`), \uc9c1\uc811 \ubc30\uc728, \ub610\ub294 **`\ubaa9\ud45c \ub192\uc774(m) \uae30\uc900 \ub9de\ucd94\uae30`** \uc2e4\ud589.\n2. **\uc9d1(\ubcbd\u00b7\uc9c0\ubd95\u00b7\ucc3d\ubb38\u00b7\ubc14\ub2e5 \ub4f1)\ucc98\ub7fc \uc5ec\ub7ec \uc624\ube0c\uc81d\ud2b8\ub97c \ud558\ub098\uc758 \ub369\uc5b4\ub9ac\ucc98\ub7fc \ud0a4\uc6b0\uba74\uc11c \uc804\uccb4 \ubc14\ub2e5\uc744 `Z=0`\uc5d0 \ub9de\ucd9c \ub54c**\n   \u2022 \uc9d1 \ud30c\uce20(\ub610\ub294 \ubd80\ubaa8 Empty \ud3ec\ud568)\ub97c \uc5ec\ub7ec \uac1c \uc120\ud0dd\ud55c \ub4a4 \uae30\uc900 \ubaa8\ub4dc\ub97c **`\ud1b5\ud569 \uadf8\ub8f9 \ud558\ub098\ub85c (House / Group Z=0)`** \ub85c \ub450\uace0 \ubc30\uc728\u00b7\ubaa9\ud45c \ub192\uc774\ub97c \uc801\uc6a9.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 **\uac1c\ubcc4 \ubaa8\ub4dc**: \uc120\ud0dd\ub41c \uac01 \uc624\ube0c\uc81d\ud2b8\ub9c8\ub2e4 \uc6d4\ub4dc \uba54\uc26c \uc815\uc810\uc758 \ucd5c\uc800 Z(`min Z`)\ub97c \uc575\ucee4\ub85c \uc0bc\uc544 \ud655\ub300\u00b7\ucd95\uc18c\ud55c \ub4a4 \ubc14\ub2e5\uc744 \uc815\ud655\ud788 **`Z=0.0m`**\uc5d0 \uace0\uc815\ud569\ub2c8\ub2e4.\n\u2022 **\ud1b5\ud569 \uadf8\ub8f9 \ubaa8\ub4dc**: \uc120\ud0dd\ud55c \ubaa8\ub4e0 \uc624\ube0c\uc81d\ud2b8(+\uc790\uc2dd)\uc758 \ud569\uc0b0 \ubc14\uc6b4\ub529 \ubc15\uc2a4 \ubc11\uba74 \uc911\uc559\uc744 \uacf5\ud1b5 \ud53c\ubc97\uc73c\ub85c \uc2a4\ucf00\uc77c\ud574 **\uc9c0\ubd95/\ubcbd/\ubb38 \uc774\uc74c\uc0c8\uac00 \uc5b4\uae0b\ub098\uc9c0 \uc54a\uace0** \uc804\uccb4 \ucd5c\uc800\uba74\uc774 `Z=0`\uc5d0 \ub531 \ub9de\uc2b5\ub2c8\ub2e4. (`Apply Scale` \uc635\uc158 \uc2dc `Ctrl+A`\uae4c\uc9c0 \uc790\ub3d9 \uc801\uc6a9)"},"hole":{"ui_target":"#step01-plugin-manager","ui_label":"Step 01 \u00b7 \ud50c\ub7ec\uadf8\uc778 \uccb4\ud06c\ub9ac\uc2a4\ud2b8","reply":"\ud83d\udd73\ufe0f **Edit Mode 4\ud0a4 \uad6c\uba4d(Hole) \uc120\ud0dd**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571**: `Step 01` \uccb4\ud06c\ub9ac\uc2a4\ud2b8 `Edit Mode 4\ud0a4 \uad6c\uba4d(Hole) \uc120\ud0dd`\n\u2022 **Blender**: Edit Mode\uc5d0\uc11c \uc22b\uc790 **`4` \ud0a4** (\ub610\ub294 `Select > Select Holes / Borders (4)`)\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n\u2022 Edit Mode\uc5d0\uc11c `1`(\uc810), `2`(\uc120), `3`(\uba74)\ucc98\ub7fc **`4` \ud0a4**\ub97c \ub204\ub978 \ub4a4, \uc5f4\ub9b0 \uad6c\uba4d \ud14c\ub450\ub9ac\uac00 \uc120\ud0dd\ub418\uba74 **`F` \ud0a4**\ub85c \uad6c\uba4d\uc744 \uba54\uc6b0\uc138\uc694.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 3ds Max\uc758 Border\ucc98\ub7fc \uba54\uc26c\uc5d0\uc11c \ub2eb\ud788\uc9c0 \uc54a\uace0 \ub6ab\ub824 \uc788\ub294 \ubaa8\ub4e0 \uacbd\uacc4 \uc5e3\uc9c0(`Boundary Edge`)\ub9cc \ud55c \ubc88\uc5d0 \uc120\ud0dd\ub429\ub2c8\ub2e4."},"uv":{"ui_target":"#step01-plugin-manager","ui_label":"Step 01 \u00b7 UV Editor \uc5f0\ub3d9 \uae30\ub2a5","reply":"\ud83c\udfa8 **UV Editor \uc5f0\ub3d9 \uae30\ub2a5 (Auto Tex \u00b7 \uba74 \uc0c9\uc0c1 \uac15\uc870 \u00b7 3D \uc810 \uc815\ub9ac)**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Blender**: **UV Editor \uc0c1\ub2e8 \ud5e4\ub354 \uc6b0\uce21** (`Auto Tex`, `\uba74 \uc0c9\uc0c1 \uac15\uc870`, `3D \uc120\ud0dd`, `\uc810 \ub179\uc774\uae30`, `\uc810 \uc0ad\uc81c`)\n\u2022 **Atlas \uc571**: `Step 01`\uc758 `UV Editor \uc120\ud0dd \uc624\ube0c\uc81d\ud2b8 \ud14d\uc2a4\ucc98 \uc790\ub3d9 \ud45c\uc2dc`\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n\u2022 \uc624\ube0c\uc81d\ud2b8 \uc120\ud0dd \uc2dc **Auto Tex**\uac00 Color/Normal/Roughness/Metallic \ud14d\uc2a4\ucc98\ub97c \ub744\uc6b0\uace0, \uc774\uc0c1\ud55c UV \uc810/\uba74\uc744 \uace0\ub978 \ub4a4 **`3D \uc120\ud0dd` \u00b7 `\uba74 \uc0c9\uc0c1 \uac15\uc870` \u00b7 `\uc810 \ub179\uc774\uae30` \u00b7 `\uc810 \uc0ad\uc81c`**\ub97c \ub204\ub985\ub2c8\ub2e4.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 **`\uba74 \uc0c9\uc0c1 \uac15\uc870`**: UV\uc5d0\uc11c \uc120\ud0dd\ud55c \uba74\uc774 \uc2e4\uc81c 3D \ubdf0\ud3ec\ud2b8 Edit Mode\uc5d0\uc11c\ub3c4 \uc2dc\uc548 \uc0c9\uc73c\ub85c \uc2e4\uc2dc\uac04 \uac15\uc870\ub429\ub2c8\ub2e4.\n\u2022 **`3D \uc120\ud0dd / \uc810 \ub179\uc774\uae30 / \uc810 \uc0ad\uc81c`**: UV Editor\uc5d0\uc11c \uc2e4\uc81c 3D \ubaa8\ub378 \ubc84\ud14d\uc2a4\ub85c \ud3ec\ucee4\uc2a4\ud558\uace0 Dissolve/Delete\ub85c \ubc14\ub85c \uc815\ub9ac\ud569\ub2c8\ub2e4."},"sync":{"ui_target":"#blender-profile-sync","ui_label":"SYNC \u00b7 \ud50c\ub7ec\uadf8\uc778 Export/\uc801\uc6a9","reply":"\ud83d\udce6 **\ube14\ub80c\ub354 \ucee4\uc2a4\ud140 \ud50c\ub7ec\uadf8\uc778 Export & \ub2e4\ub978 PC \uc801\uc6a9**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571**: \ud29c\ud1a0\ub9ac\uc5bc \uadf8\ub9ac\ub4dc \uc544\ub798 **`SYNC \u00b7 \ub2e4\ub978 PC/\ube14\ub80c\ub354 \ub3d9\uae30\ud654`** \uce74\ub4dc (`#blender-profile-sync`)\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n1. **[\ud83d\udd0d \ub0b4 \ube14\ub80c\ub354 \uc2a4\uce94]** \ud074\ub9ad \ud6c4 \uc62e\uae38 \uc560\ub4dc\uc628\u00b7\uc775\uc2a4\ud150\uc158\u00b7\ud658\uacbd\uc124\uc815\uc744 \uccb4\ud06c.\n2. **[\ud83d\udce4 \uc120\ud0dd \ud56d\ubaa9 Export (.zip)]** \ud074\ub9ad (`Documents\\UEAssetAtlas\\BlenderBundles` \uc800\uc7a5).\n3. \ub2e4\ub978 PC \uc571\uc5d0\uc11c **[\ud83d\udce5 .zip \ubc88\ub4e4 \ubc14\ub85c \uc801\uc6a9]**\uc73c\ub85c \ud574\ub2f9 `.zip` \uc120\ud0dd.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 \ub300\uc0c1 PC\uc758 \uac10\uc9c0\ub41c \ubaa8\ub4e0 Blender(4.x/5.x)\uc5d0 \uc560\ub4dc\uc628\uacfc `userpref` \ud658\uacbd\uc124\uc815\uc774 \uc790\ub3d9 \uc124\uce58\u00b7\ud65c\uc131\ud654\ub429\ub2c8\ub2e4."},"ocean":{"ui_target":"#launch-ocean-btn","ui_label":"\uc0c1\ub2e8 \ubc14 \u00b7 Ocean & \uc5c5\ub370\uc774\ud2b8","reply":"\ud83d\udd04 **\uc571 \uc5c5\ub370\uc774\ud2b8 & Unreal Ocean \uacbd\ub7c9 \uc2e4\ud589**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571 \ucd5c\uc0c1\ub2e8 \ud5e4\ub354 \ubc14**: `[\ud83c\udf0a Unreal Ocean \uc2e4\ud589 (\uacbd\ub7c9)]` \u00b7 \uc5c5\ub370\uc774\ud2b8 \ub4dc\ub86d\ub2e4\uc6b4 \u00b7 `[\ud83d\udd04 \uc5c5\ub370\uc774\ud2b8 \ud655\uc778]`\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n\u2022 \uc1fc\ub8f8 \ud655\uc778 \uc2dc **[\ud83c\udf0a Unreal Ocean \uc2e4\ud589 (\uacbd\ub7c9)]** \ud074\ub9ad. \uc5c5\ub370\uc774\ud2b8 \uc815\ucc45 \ub4dc\ub86d\ub2e4\uc6b4 \uc124\uc815 \ud6c4 **[\ud83d\udd04 \uc5c5\ub370\uc774\ud2b8 \ud655\uc778]** \uc2e4\ud589.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 \ud3c9\uc18c UE 5.8\uc744 \ub744\uc6b0\uc9c0 \uc54a\uc544 \ub9ac\uc18c\uc2a4\ub97c \uc808\uc57d\ud558\uba70, \uc5c5\ub370\uc774\ud2b8 \ud655\uc778\uc740 6\uc2dc\uac04 \uce90\uc2dc \ud6c4 \uc218\ub3d9 \ud074\ub9ad \uc2dc \uc989\uc2dc \ubc18\uc601\ub429\ub2c8\ub2e4."},"cage":{"ui_target":"#step05-ctrl-t-cage","ui_label":"Step 05 \u00b7 Ctrl+T \ucf00\uc774\uc9c0","reply":"\ud83d\udcd0 **\ud3ec\ud1a0\uc0f5 Ctrl+T 4\ubcc0 \ucf00\uc774\uc9c0 \ubcc0\ud615**\n\n\ud83d\udccd **UI \uc704\uce58**\n\u2022 **Atlas \uc571**: `Step 05` \uce74\ub4dc / **Blender**: Edit Mode **`Ctrl + Alt + Shift + T`**\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**\n\u2022 \ubaa8\uc11c\ub9ac\u00b7\ubcc0 \ub4dc\ub798\uadf8 \ub610\ub294 `G`(\uc774\ub3d9)\u00b7`S`(\ud06c\uae30)\u00b7`R`(\ud68c\uc804), `V/X/Y/Z` \ud3c9\uba74 \uc804\ud658 \ud6c4 **`Enter`** \ud655\uc815(`Esc` \ucde8\uc18c).\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 \uc120\ud0dd\ud55c \uba54\uc26c\uc5d0 \uc790\uc720\ubcc0\ud615 \ucf00\uc774\uc9c0\uac00 \uc0dd\uaca8 \uc5ec\ub7ec \uc815\uc810\uc758 \ube44\uc728\u00b7\uae30\uc6b8\uae30\ub97c \ud55c \ubc88\uc5d0 \uc815\uad50\ud558\uac8c \ubcf4\uc815\ud569\ub2c8\ub2e4."},"shortcuts":{"ui_target":"#tutorial","ui_label":"Step 02~08 \u00b7 \ube0c\ub9bf\uc9c0\u00b7\ub2e8\ucd95\ud0a4 \uce74\ub4dc","reply":"\u2328\ufe0f **\ud575\uc2ec \ub2e8\ucd95\ud0a4 & Painter/Seam/Z=0 \uc694\uc57d**\n\n\ud83d\udccd **UI \uc704\uce58**: **Atlas \uc571** `Step 02 ~ Step 08` \uce74\ub4dc / **Blender** `N` \ud328\ub110 (`Atlas Z=0`, `Seam & Painter`, `Ucupaint`)\n\n\ud83e\udded **\ub2e8\ucd95\ud0a4**\n\u2022 **`Ctrl + Alt + Shift + Z`** : **Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c** (\uac1c\ubcc4 / \ud1b5\ud569 \uadf8\ub8f9)\n\u2022 **`Ctrl + Alt + Shift + E`** : \ube14\ub80c\ub354 \u2192 Substance Painter \ubcf4\ub0b4\uae30\n\u2022 **`Ctrl + Alt + Shift + I`** : Painter \u2192 \ube14\ub80c\ub354 \uac00\uc838\uc624\uae30 (\ub610\ub294 \ub4dc\ub86d)\n\u2022 **`Ctrl + Alt + Shift + U`** : Seam \uc218\uc815 \ud6c4 \uc790\ub3d9 \uc7ac\uc5b8\ub7a9 & \ub9ac\ubca0\uc774\ud0b9\n\u2022 **`Ctrl + Alt + Shift + T`** : Edit Mode Ctrl+T 4\ubcc0 \ucf00\uc774\uc9c0\n\u2022 **`4` \ud0a4** (Edit Mode) : \uc5f4\ub9b0 \uad6c\uba4d(Hole/Border) \uacbd\uacc4 \uc120\ud0dd\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\n\u2022 \ubaa8\ub4e0 \uc791\uc5c5\uc740 Blender Undo(`Ctrl+Z`)\ub85c \uc548\uc804\ud558\uac8c \ub418\ub3cc\ub9b4 \uc218 \uc788\uc2b5\ub2c8\ub2e4."},"plugins":{"ui_target":"#step01-plugin-manager","ui_label":"Step 01 \u00b7 \ud50c\ub7ec\uadf8\uc778 \uad00\ub9ac","reply":"\ud83e\udde9 **\ud50c\ub7ec\uadf8\uc778 \uc124\uce58 \u00b7 UCupaint \u00b7 \uceec\ub7ec \uc544\uc6c3\ub77c\uc778**\n\n\ud83d\udccd **UI \uc704\uce58**: **Atlas \uc571** `Step 01` \uccb4\ud06c\ub9ac\uc2a4\ud2b8, `Step 06`(\uc544\uc6c3\ub77c\uc778), `Step 07`(UCupaint)\n\n\ud83e\udded **\uc0ac\uc6a9 \ubc29\ubc95**: \uc6d0\ud558\ub294 \uc560\ub4dc\uc628 \uccb4\ud06c \ud6c4 **[\u2705 \uc120\ud0dd \uc124\uce58/\ud65c\uc131\ud654]** \ub610\ub294 **[\ud83d\udce6 \uc804\uccb4 \uc77c\uad04 \uc124\uce58]** \ud074\ub9ad.\n\n\u2728 **\uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**: Blender 4.x/5.x\uc5d0 \uc790\ub3d9 \uc124\uce58 \ubc0f \ud56b\ub9ac\ub85c\ub4dc \ud65c\uc131\ud654\ub429\ub2c8\ub2e4."},"welcome":{"ui_target":"#tutorial","ui_label":"Atlas \uae30\ub2a5 \uac00\uc774\ub4dc \uc804\uccb4","reply":"\ud83d\udc4b **UE Asset Atlas AI \uac00\uc774\ub4dc\uc785\ub2c8\ub2e4!**\n\uad81\uae08\ud55c \uae30\ub2a5\uc744 \ubb3c\uc5b4\ubcf4\uc2dc\uba74 **\ud83d\udccd UI \uc704\uce58 \u00b7 \ud83e\udded \uc0ac\uc6a9 \ubc29\ubc95 \u00b7 \u2728 \uc2e4\ud589 \uc2dc \ub3d9\uc791 \uacb0\uacfc**\ub97c \uc548\ub0b4\ud558\uace0 \ud574\ub2f9 UI \uce74\ub4dc\ub85c \ubc14\ub85c \uc774\ub3d9\ud574 \ub4dc\ub9bd\ub2c8\ub2e4.\n\n\u2022 `\"\ubc14\ub2e5 Z=0 \uc720\uc9c0\ud558\uba74\uc11c \uc9d1 \uc804\uccb4 \uc2a4\ucf00\uc77c \uc5b4\ub5bb\uac8c \ud574?\"` \u2192 Step 08 `Z=0 \ubc14\ub2e5 \uace0\uc815 \uc2a4\ucf00\uc77c`\n\u2022 `\"4\ud0a4 \uad6c\uba4d \uc120\ud0dd \uc5b4\ub5bb\uac8c \uc368?\"` \u2192 Edit Mode Border \uacbd\uacc4 \uc120\ud0dd\n\u2022 `\"UV\uc5d0\uc11c \uc120\ud0dd\ud55c \uc810 3D\uc5d0\uc11c \uc9c0\uc6b0\ub294 \ubc95\"` \u2192 UV Editor 3D \uc120\ud0dd & \uba74 \uc0c9\uc0c1 \uac15\uc870\n\u2022 `\"\ube14\ub80c\ub354 \ud50c\ub7ec\uadf8\uc778 \ub2e4\ub978 PC\ub85c \uc62e\uae30\ub294 \ubc95\"` \u2192 SYNC .zip Export & \uc801\uc6a9\n\u2022 `\"\ub2e8\ucd95\ud0a4 \uc804\ubd80 \uc54c\ub824\uc918\"` \u2192 Z=0 \u00b7 Painter \u00b7 Seam \u00b7 Ctrl+T \uc694\uc57d"}}}
'@
$Guide = $GuideJson | ConvertFrom-Json

if (-not (Test-Path $RequestFile)) {
    Write-Output (@{ ok = $false; router = 'error'; reply = $Guide.err_no_req } | ConvertTo-Json -Depth 6 -Compress)
    exit 1
}

$req = Get-Content -Path $RequestFile -Raw -Encoding UTF8 | ConvertFrom-Json
$userMsg = ([string]$req.message).Trim()
$mode = if ($req.mode) { ([string]$req.mode).ToLower() } else { 'auto' }
$apiKey = if ($req.api_key) { ([string]$req.api_key).Trim() } else { '' }

function Get-PcRouterSummary {
    $info = [ordered]@{
        pc_router_up = $false; ready_count = 0; total_count = 0
        ready_models = @(); ollama_up = $false; ollama_model = ''; status_text = $Guide.status_builtin
    }
    try {
        $st = Invoke-RestMethod -Uri 'http://127.0.0.1:18880/api/v1/providers/status' -TimeoutSec 2 -ErrorAction Stop
        $accs = @($st.accounts)
        $ready = @($accs | Where-Object { $_.enabled -eq $true -and $_.availability -eq 'ready' })
        $info.pc_router_up = $true
        $info.ready_count = $ready.Count
        $info.total_count = $accs.Count
        $info.ready_models = @($ready | ForEach-Object { [string]$_.model } | Where-Object { $_ -and $_ -ne 'auto' } | Select-Object -Unique)
    } catch { }
    try {
        $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 1 -ErrorAction Stop
        $om = $tags.models | Select-Object -First 1 -ExpandProperty name
        if ($om) { $info.ollama_up = $true; $info.ollama_model = [string]$om }
    } catch { }
    $parts = @()
    if ($info.pc_router_up) { $parts += "PC AI Router ($($info.ready_count)/$($info.total_count) ready)" }
    if ($info.ollama_up) { $parts += "Ollama ($($info.ollama_model))" }
    $parts += $Guide.status_builtin
    $info.status_text = ($parts -join $Guide.sep)
    return $info
}

$routerSummary = Get-PcRouterSummary

if ($userMsg -eq '__status__' -or $mode -eq 'status') {
    Write-Output (@{
        ok = $true; router = 'status'; router_status = $routerSummary.status_text
        pc_router_up = $routerSummary.pc_router_up; ready_count = $routerSummary.ready_count
        total_count = $routerSummary.total_count; ollama_up = $routerSummary.ollama_up; reply = ''
    } | ConvertTo-Json -Depth 6 -Compress)
    exit 0
}

if (-not $userMsg) {
    Write-Output (@{ ok = $false; router = 'error'; router_status = $routerSummary.status_text; reply = $Guide.err_no_msg } | ConvertTo-Json -Depth 6 -Compress)
    exit 0
}

function Resolve-UiTarget([string]$q, [string]$reply = '') {
    $combined = "$q $reply".ToLower()
    foreach ($key in @('sidepanel','ghost','offset','z0','sync','ucupaint','outline','cage','seam','drop','painter','ocean','step01')) {
        $t = $Guide.targets.$key
        if ($t -and $t.re -and ($combined -match $t.re)) {
            return @{ ui_target = [string]$t.ui_target; ui_label = [string]$t.ui_label }
        }
    }
    return @{ ui_target = [string]$Guide.targets.default.ui_target; ui_label = [string]$Guide.targets.default.ui_label }
}

function Get-OfflineReply([string]$q) {
    $ql = $q.ToLower()
    $map = @(
        @{ k = 'sidepanel'; pat = $Guide.targets.sidepanel.re },
        @{ k = 'ghost'; pat = $Guide.targets.ghost.re },
        @{ k = 'offset'; pat = $Guide.targets.offset.re },
        @{ k = 'z0'; pat = $Guide.targets.z0.re },
        @{ k = 'hole'; pat = $Guide.patterns.hole },
        @{ k = 'uv'; pat = $Guide.patterns.uv },
        @{ k = 'sync'; pat = $Guide.targets.sync.re },
        @{ k = 'ocean'; pat = $Guide.targets.ocean.re },
        @{ k = 'cage'; pat = $Guide.targets.cage.re },
        @{ k = 'shortcuts'; pat = $Guide.patterns.shortcuts },
        @{ k = 'plugins'; pat = $Guide.patterns.plugins }
    )
    foreach ($entry in $map) {
        if ($ql -match [string]$entry.pat) {
            $r = $Guide.replies.($entry.k)
            return @{ reply = [string]$r.reply; ui_target = [string]$r.ui_target; ui_label = [string]$r.ui_label }
        }
    }
    $w = $Guide.replies.welcome
    return @{ reply = [string]$w.reply; ui_target = [string]$w.ui_target; ui_label = [string]$w.ui_label }
}

function Invoke-PcAutoRouter([string]$q, $summary) {
    if (-not $summary.pc_router_up -or $summary.ready_count -le 0) { throw 'PC AI Router offline' }
    $candidates = @('auto')
    foreach ($m in $summary.ready_models) {
        if ($candidates.Count -ge 2) { break }
        if ($candidates -notcontains $m) { $candidates += $m }
    }
    foreach ($candModel in $candidates) {
        try {
            $payload = @{
                model = $candModel
                messages = @(@{ role = 'system'; content = [string]$Guide.manual_context }, @{ role = 'user'; content = $q })
                max_tokens = 700
            } | ConvertTo-Json -Depth 6 -Compress
            $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:18880/v1/chat/completions' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) -TimeoutSec 10 -ErrorAction Stop
            $text = $resp.choices[0].message.content
            if ($text) {
                $used = if ($resp.model) { "pc-router ($($resp.model))" } else { "pc-router ($candModel)" }
                $ui = Resolve-UiTarget -q $q -reply $text
                return @{ ok = $true; router = $used; router_status = $summary.status_text; reply = $text.Trim(); ui_target = $ui.ui_target; ui_label = $ui.ui_label }
            }
        } catch { }
    }
    throw 'PC AI Router completion unavailable'
}

function Invoke-OpenRouterAuto([string]$key, [string]$q, $summary) {
    $payload = @{
        model = 'openrouter/auto'
        messages = @(@{ role = 'system'; content = [string]$Guide.manual_context }, @{ role = 'user'; content = $q })
        max_tokens = 700
    } | ConvertTo-Json -Depth 6 -Compress
    $headers = @{ 'Authorization' = "Bearer $key"; 'Content-Type' = 'application/json; charset=utf-8'; 'HTTP-Referer' = 'https://delight0517.github.io/ue-asset-atlas/'; 'X-Title' = 'UE Asset Atlas' }
    $resp = Invoke-RestMethod -Uri 'https://openrouter.ai/api/v1/chat/completions' -Method Post -Headers $headers -Body ([System.Text.Encoding]::UTF8.GetBytes($payload)) -TimeoutSec 25 -ErrorAction Stop
    $text = $resp.choices[0].message.content
    $usedModel = if ($resp.model) { "openrouter/auto ($($resp.model))" } else { 'openrouter/auto' }
    $ui = Resolve-UiTarget -q $q -reply $text
    return @{ ok = $true; router = $usedModel; router_status = $summary.status_text; reply = $text.Trim(); ui_target = $ui.ui_target; ui_label = $ui.ui_label }
}

function Invoke-OllamaLocal([string]$q, $summary) {
    $tags = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 -ErrorAction Stop
    $modelName = $tags.models | Select-Object -First 1 -ExpandProperty name
    if (-not $modelName) { throw 'No Ollama models installed' }
    $body = @{ model = $modelName; prompt = "$($Guide.manual_context)`n`nUser Question: $q`nAssistant:"; stream = $false } | ConvertTo-Json -Compress
    $resp = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/generate' -Method Post -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 30 -ErrorAction Stop
    $text = $resp.response.Trim()
    $ui = Resolve-UiTarget -q $q -reply $text
    return @{ ok = $true; router = "ollama:$modelName"; router_status = $summary.status_text; reply = $text; ui_target = $ui.ui_target; ui_label = $ui.ui_label }
}

$envOrKey = [Environment]::GetEnvironmentVariable('OPENROUTER_API_KEY', 'User')
$orKey = if ($apiKey) { $apiKey } elseif ($env:OPENROUTER_API_KEY) { $env:OPENROUTER_API_KEY } elseif ($envOrKey) { $envOrKey } else { '' }

try {
    if ($mode -eq 'offline') {
        $off = Get-OfflineReply $userMsg
        Write-Output (@{ ok = $true; router = 'offline-guide'; router_status = $routerSummary.status_text; reply = $off.reply; ui_target = $off.ui_target; ui_label = $off.ui_label } | ConvertTo-Json -Depth 6 -Compress)
        exit 0
    }
    if ($mode -eq 'openrouter') {
        if (-not $orKey) {
            Write-Output (@{ ok = $false; router = 'openrouter/auto'; router_status = $routerSummary.status_text; reply = $Guide.err_no_orkey } | ConvertTo-Json -Depth 6 -Compress)
            exit 0
        }
        $res = Invoke-OpenRouterAuto -key $orKey -q $userMsg -summary $routerSummary
        Write-Output ($res | ConvertTo-Json -Depth 6 -Compress)
        exit 0
    }
    if ($mode -eq 'ollama') {
        $res = Invoke-OllamaLocal -q $userMsg -summary $routerSummary
        Write-Output ($res | ConvertTo-Json -Depth 6 -Compress)
        exit 0
    }

    try {
        $res = Invoke-PcAutoRouter -q $userMsg -summary $routerSummary
        Write-Output ($res | ConvertTo-Json -Depth 6 -Compress)
        exit 0
    } catch { }

    if ($orKey) {
        try {
            $res = Invoke-OpenRouterAuto -key $orKey -q $userMsg -summary $routerSummary
            Write-Output ($res | ConvertTo-Json -Depth 6 -Compress)
            exit 0
        } catch { }
    }

    try {
        $res = Invoke-OllamaLocal -q $userMsg -summary $routerSummary
        Write-Output ($res | ConvertTo-Json -Depth 6 -Compress)
        exit 0
    } catch { }

    $off = Get-OfflineReply $userMsg
    $prefix = if ($routerSummary.pc_router_up) { [string]::Format([string]$Guide.pc_prefix_fmt, $routerSummary.ready_count, $routerSummary.total_count) } else { "" }
    Write-Output (@{
        ok = $true
        router = if ($routerSummary.pc_router_up) { 'pc-router:atlas-agent' } else { 'auto-router:atlas-guide' }
        router_status = $routerSummary.status_text
        reply = ($prefix + $off.reply)
        ui_target = $off.ui_target
        ui_label = $off.ui_label
    } | ConvertTo-Json -Depth 6 -Compress)
} catch {
    $off = Get-OfflineReply $userMsg
    Write-Output (@{
        ok = $true
        router = 'auto-router:atlas-guide'
        router_status = $routerSummary.status_text
        reply = $off.reply
        ui_target = $off.ui_target
        ui_label = $off.ui_label
    } | ConvertTo-Json -Depth 6 -Compress)
}