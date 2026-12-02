import bpy, os, sys, tempfile, hashlib, time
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
bridge._state.update(image=img,path=path,baseline=baseline,sig=bridge._stat(path),pending=None,conflict=False,timer=False)
# Blender edits alone must not trigger a false conflict.
img.pixels[0]=0.25
bridge._state.update(timer=True)
bridge._poll()
assert bridge._state["conflict"] is False
disk_before=hashlib.sha256(open(path,"rb").read()).hexdigest()
try: bpy.ops.atlas_psd.apply()
except RuntimeError: pass
assert bridge._state["conflict"] is True
assert hashlib.sha256(open(path,"rb").read()).hexdigest()==disk_before
# Restore original Blender pixels, then simulate Photoshop saving a changed composite.
img.pixels[:]=[1.0,0.0,0.0,1.0]*4
bridge._state["baseline"]=bridge._digest(img)
other=bpy.data.images.new("PSD_External",width=2,height=2,alpha=True)
other.pixels[:]=[0.0,1.0,0.0,1.0]*4
replacement=os.path.join(tmp,"replacement.psd")
bridge._write_psd(other,replacement)
os.replace(replacement,path)
bridge._state.update(sig=None,conflict=False)
bridge._poll()
assert bridge._state["pending"] is not None
bridge._state["pending"]=time.monotonic()-1
bridge._poll()
assert bridge._digest(img)!=baseline
assert bridge._state["conflict"] is False
data_img=bpy.data.images.new("PSD_Data_Test",width=1,height=1,alpha=True)
data_img.pixels[:]=[0.5,0.25,0.75,1.0]
data_path=os.path.join(tmp,"data.psd")
bridge._write_psd(data_img,data_path,True)
with open(data_path,"rb") as f: data_bytes=f.read()
assert abs(data_bytes[40]-128)<=1, data_bytes[40]
data_baseline=bridge._digest(data_img)
bridge._state.update(image=data_img,path=data_path,baseline=data_baseline,sig=bridge._stat(data_path),pending=None,conflict=False,data_mode=True)
external_data=bpy.data.images.new("PSD_Data_External",width=1,height=1,alpha=True)
external_data.pixels[:]=[0.2,0.4,0.6,1.0]
external_path=os.path.join(tmp,"data_external.psd")
bridge._write_psd(external_data,external_path,True)
os.replace(external_path,data_path); bridge._state["sig"]=None; bridge._poll(); bridge._state["pending"]=time.monotonic()-1; bridge._poll()
assert bridge._digest(data_img)!=data_baseline
assert data_img.colorspace_settings.name=="Non-Color", data_img.colorspace_settings.name
print("PSD_BRIDGE_ACCEPTANCE_OK: PSD export/read, Blender-only edits do not false-conflict, dirty Blender blocks incoming PSD, clean Blender auto-applies Photoshop composite")
bridge.unregister()



