feat: send the open Substance Painter character to Mixamo

One Painter button exports the mesh and base color, has Blender prepare a
Mixamo upload FBX, then opens mixamo.com with the file path copied. A Blender
add-on imports the rigged result.

Verified headless with Painter's earlier export of person.spp; the Painter UI
itself was not launched. Usage: docs/MIXAMO_BRIDGE.md

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
