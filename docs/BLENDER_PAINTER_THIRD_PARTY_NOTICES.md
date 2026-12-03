# Blender Painter third-party notices

## Open Painter

- Project: Open Painter 0.15.1 by Caspian Moon and contributors.
- Source: <https://github.com/caspianmoon/open_painter>
- License: GPL-3.0-or-later. The full license is in `Integrations/Blender/licenses/GPL-3.0-or-later.txt` and in the Open Painter overlay directory.
- Blender requirement: 5.2 or newer.
- Atlas carries a source overlay in `work/open-painter-fork/`; it is not a complete copy of the upstream extension. Install the upstream extension separately and preserve its remaining files.

## Ravage Lite ID-map palette method

- Project: Ravage Lite by Faux Rogue; source: <https://thefauxrogue.com/>.
- License: GNU GPL version 3. Atlas adapts the HSV color-spacing approach for material-slot ID maps. The adapted implementation remains GPL-3.0-or-later.

## LKS_Baker bent-normal method

- Project: LKS_Baker by Liam Smyth; source: <https://github.com/LiamSmyth/LKS_Baker>.
- Reviewed upstream revision: `4d55ac76053ed94a99201f36594f1157cfe5293f`.
- License: GPL-3.0-or-later. Atlas adapts the position/normal sampling approach for a UV-neighbor bent-normal approximation; this is not an exact reproduction of the upstream add-on or Adobe Painter.

The Atlas-authored PSD bridge and auto texture-preview add-on remain under the repository's root MIT license unless their source files state otherwise. The root MIT license does not relicense any third-party or GPL-derived portion.