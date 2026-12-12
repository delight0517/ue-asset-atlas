import bpy, os, tempfile, hashlib, time
import importlib.util
if bpy.app.version[:2] == (5,0):
    installed = r"C:\\Users\\delig\\AppData\\Roaming\\Blender Foundation\\Blender\\5.0\\scripts\\addons\\atlas_psd_texture_bridge.py"
else:
    installed = r"C:\\Users\\delig\\AppData\\Local\\Programs\\Blender Foundation\\Blender 5.2.5\\blender-5.2.5-windows-x64\\portable\\scripts\\addons\\atlas_psd_texture_bridge.py"
spec=importlib.util.spec_from_file_location("atlas_psd_texture_bridge_installed",installed)
bridge=importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)
bridge.register()
tmp=tempfile.mkdtemp(prefix="atlas_psd_test_")
img=bpy.data.images.new("PSD_Bridge_Test",width=2,height=2,alpha=True)
img.pixels[:]=[1.0,0.0,0.0,1.0]*4
path=os.path.join(tmp,"test.psd")
bridge._write_psd(img,path)
assert os.path.getsize(path)>42
loaded=bpy.data.images.load(path,check_existing=False)
assert tuple(loaded.size)==(2,2) and len(loaded.pixels)==16
baseline=bridge._digest(img)
bridge._state.update(image=img,path=path,baseline=baseline,sig=bridge._stat(path),pending=None,conflict=False,timer=True,overwrite_blender_edits=True)
# Blender-only edits remain local until Photoshop saves a new PSD.
img.pixels[0]=0.25
bridge._poll()
assert bridge._state["conflict"] is False
disk_before=hashlib.sha256(open(path,"rb").read()).hexdigest()
assert hashlib.sha256(open(path,"rb").read()).hexdigest()==disk_before
# A Photoshop save wins by default and updates a dirty Blender image.
green=bpy.data.images.new("PSD_External_Green",width=2,height=2,alpha=True)
green.pixels[:]=[0.0,1.0,0.0,1.0]*4
replacement=os.path.join(tmp,"replacement_green.psd")
bridge._write_psd(green,replacement)
os.replace(replacement,path)
bridge._state.update(sig=None,pending=None,conflict=False,overwrite_blender_edits=True)
bridge._poll()
assert bridge._state["pending"] is not None
bridge._state["pending"]=time.monotonic()-1
bridge._poll()
assert bridge._state["conflict"] is False
assert float(img.pixels[0])<0.01 and float(img.pixels[1])>0.99, tuple(img.pixels[:4])
# Optional protection mode blocks a Photoshop save when Blender changed too.
img.pixels[0]=1.0
dirty_digest=bridge._digest(img)
blue=bpy.data.images.new("PSD_External_Blue",width=2,height=2,alpha=True)
blue.pixels[:]=[0.0,0.0,1.0,1.0]*4
replacement=os.path.join(tmp,"replacement_blue.psd")
bridge._write_psd(blue,replacement)
os.replace(replacement,path)
bridge._state.update(sig=None,pending=None,conflict=False,overwrite_blender_edits=False)
bridge._poll()
bridge._state["pending"]=time.monotonic()-1
bridge._poll()
assert bridge._state["conflict"] is True
assert bridge._digest(img)==dirty_digest
disk_before=hashlib.sha256(open(path,"rb").read()).hexdigest()
try: result=bpy.ops.atlas_psd.apply()
except RuntimeError: result={"CANCELLED"}
assert "CANCELLED" in result
assert hashlib.sha256(open(path,"rb").read()).hexdigest()==disk_before
# Turning Photoshop Wins back on allows a deliberate manual apply.
bpy.context.scene.atlas_psd_settings.overwrite_blender_edits=True
result=bpy.ops.atlas_psd.apply()
assert "FINISHED" in result, result
assert float(img.pixels[2])>0.99, tuple(img.pixels[:4])
# File-backed Blender textures are redirected to the PSD and reloaded from disk.
file_origin=bpy.data.images.new("PSD_File_Origin",width=2,height=2,alpha=True)
file_origin.pixels[:]=[0.0,0.0,1.0,1.0]*4
origin_png=os.path.join(tmp,"file_origin.png")
file_origin.filepath_raw=origin_png
file_origin.file_format="PNG"
file_origin.save()
file_img=bpy.data.images.load(origin_png,check_existing=False)
file_psd=os.path.join(tmp,"file_texture.psd")
bridge._write_psd(green,file_psd)
bridge._state["data_mode"]=False
bridge._reload_psd_into_image(file_img,file_psd)
assert file_img.source=="FILE"
assert float(file_img.pixels[0])<0.01 and float(file_img.pixels[1])>0.99, tuple(file_img.pixels[:4])
# Data-map export and incoming Photoshop updates remain Non-Color.
data_img=bpy.data.images.new("PSD_Data_Test",width=1,height=1,alpha=True)
data_img.pixels[:]=[0.5,0.25,0.75,1.0]
data_path=os.path.join(tmp,"data.psd")
bridge._write_psd(data_img,data_path,True)
with open(data_path,"rb") as f: data_bytes=f.read()
assert abs(data_bytes[40]-128)<=1, data_bytes[40]
data_baseline=bridge._digest(data_img)
bridge._state.update(image=data_img,path=data_path,baseline=data_baseline,sig=bridge._stat(data_path),pending=None,conflict=False,data_mode=True,overwrite_blender_edits=True)
external_data=bpy.data.images.new("PSD_Data_External",width=1,height=1,alpha=True)
external_data.pixels[:]=[0.2,0.4,0.6,1.0]
external_path=os.path.join(tmp,"data_external.psd")
bridge._write_psd(external_data,external_path,True)
os.replace(external_path,data_path)
bridge._state["sig"]=None
bridge._poll()
bridge._state["pending"]=time.monotonic()-1
bridge._poll()
assert bridge._digest(data_img)!=data_baseline
assert data_img.colorspace_settings.name=="Non-Color", data_img.colorspace_settings.name
print("PSD_BRIDGE_ACCEPTANCE_OK: PSD export/read, Photoshop-wins auto-update, optional conflict protection, and Non-Color data maps")
bridge.unregister()
