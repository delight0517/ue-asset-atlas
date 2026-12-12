bl_info = {"name":"Atlas PSD Texture Bridge","author":"Atlas","version":(1,1,0),"blender":(5,0,0),"location":"View3D > Sidebar > Atlas PSD","description":"Photoshop-first flattened PSD round trip","category":"Material"}
import bpy, hashlib, os, struct, time
from bpy.props import BoolProperty, PointerProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
_state={"image":None,"path":"","baseline":"","sig":None,"pending":None,"conflict":False,"timer":False,"data_mode":False,"overwrite_blender_edits":True}
def _digest(image):
    vals=image.pixels[:]
    return hashlib.sha256(struct.pack(">II",*image.size[:])+struct.pack("<"+"f"*len(vals),*vals)).hexdigest()
def _srgb(v):
    v=max(0.0,min(1.0,v))
    return 12.92*v if v<=0.0031308 else 1.055*(v**(1/2.4))-0.055
def _write_psd(image,path,data_mode=False):
    w,h=image.size[:]
    if not w or not h or w>30000 or h>30000: raise ValueError("Invalid PSD dimensions")
    vals=image.pixels[:]; planes=[bytearray(w*h) for _ in range(4)]
    for y in range(h):
        sy=h-1-y
        for x in range(w):
            i=(sy*w+x)*4; j=y*w+x
            for c in range(3):
                v=max(0.0,min(1.0,vals[i+c])) if data_mode else _srgb(vals[i+c])
                planes[c][j]=round(v*255)
            planes[3][j]=round(max(0,min(1,vals[i+3]))*255)
    with open(path,"xb") as f:
        f.write(b"8BPS"+struct.pack(">H",1)+bytes(6)+struct.pack(">HIIHH",4,h,w,8,3))
        f.write(struct.pack(">I",0)+struct.pack(">I",0)+struct.pack(">I",0)+struct.pack(">H",0))
        for p in planes: f.write(p)
def _stat(path):
    try:
        s=os.stat(path); return (s.st_mtime_ns,s.st_size) if s.st_size>26 else None
    except OSError: return None
def _poll():
    if not _state["timer"]: return None
    image,path=_state["image"],_state["path"]
    if image is None or not path: _state["timer"]=False; return None
    sig=_stat(path)
    if sig and sig!=_state["sig"]:
        _state["sig"]=sig
        _state["pending"]=time.monotonic()+0.75
        return 0.5
    pending=_state["pending"]
    if pending is not None and time.monotonic()>=pending:
        stable_sig=_stat(path)
        if stable_sig is None:
            _state["pending"]=time.monotonic()+0.75
            return 0.5
        if stable_sig!=_state["sig"]:
            _state["sig"]=stable_sig
            _state["pending"]=time.monotonic()+0.75
            return 0.5
        _state["pending"]=None
        if not _state["overwrite_blender_edits"] and _digest(image)!=_state["baseline"]:
            _state["conflict"]=True
            return 1.0
        try:
            _reload_psd_into_image(image,path)
            _state["baseline"]=_digest(image)
            _state["conflict"]=False
        except Exception as e:
            _state["pending"]=time.monotonic()+1.0
            print("Atlas PSD reload:",e)
    return 1.0
def _set_colorspace(image):
    try: image.colorspace_settings.name="Non-Color" if _state["data_mode"] else "sRGB"
    except Exception: pass
def _reload_psd_into_image(image,path):
    loaded=bpy.data.images.load(path,check_existing=False)
    try:
        _set_colorspace(loaded)
        if image.source=="GENERATED":
            if tuple(image.size[:])!=tuple(loaded.size[:]): image.scale(int(loaded.size[0]),int(loaded.size[1]))
            _set_colorspace(image)
            image.pixels.foreach_set(loaded.pixels[:])
            image.update()
        else:
            _set_colorspace(image)
            image.filepath=path
            image.reload()
            _set_colorspace(image)
    finally:
        bpy.data.images.remove(loaded)
def _watch():
    if not _state["timer"]:
        _state["timer"]=True
        bpy.app.timers.register(_poll,first_interval=1.0,persistent=True)
def _update_overwrite_blender_edits(settings,context):
    _state["overwrite_blender_edits"]=bool(settings.overwrite_blender_edits)
    if settings.overwrite_blender_edits: _state["conflict"]=False
class AtlasPSDSettings(PropertyGroup):
    image: PointerProperty(name="Texture",type=bpy.types.Image)
    path: StringProperty(name="PSD path",subtype="FILE_PATH")
    data_map: BoolProperty(name="Data Map (Non-Color)",default=False,description="Preserve raw channel values for Normal, Height, Roughness and masks")
    overwrite_blender_edits: BoolProperty(name="Photoshop Wins",default=True,description="Apply Photoshop saves to Blender even if the Blender image changed",update=_update_overwrite_blender_edits)
class ATLASPSD_OT_send(Operator):
    bl_idname="atlas_psd.send"; bl_label="Create PSD and Open Photoshop"
    def execute(self,context):
        s=context.scene.atlas_psd_settings; image=s.image
        if image is None: self.report({"ERROR"},"Choose a Blender texture"); return {"CANCELLED"}
        path=bpy.path.abspath(s.path)
        if not path.lower().endswith(".psd"): path+=".psd"
        if os.path.exists(path): self.report({"ERROR"},"File exists; choose a new name to protect existing work"); return {"CANCELLED"}
        os.makedirs(os.path.dirname(path) or ".",exist_ok=True)
        try:
            _write_psd(image,path,s.data_map); _state.update(image=image,path=path,baseline=_digest(image),sig=_stat(path),pending=None,conflict=False,data_mode=s.data_map,overwrite_blender_edits=s.overwrite_blender_edits)
            s.path=path; _watch()
            try: os.startfile(path)
            except Exception: pass
        except Exception as e: self.report({"ERROR"},str(e)); return {"CANCELLED"}
        return {"FINISHED"}
class ATLASPSD_OT_apply(Operator):
    bl_idname="atlas_psd.apply"; bl_label="Apply Photoshop Save"
    def execute(self,context):
        im,path=_state["image"],_state["path"]
        if im is None or not path or not os.path.isfile(path): return {"CANCELLED"}
        if not _state["overwrite_blender_edits"] and _digest(im)!=_state["baseline"]:
            _state["conflict"]=True; self.report({"ERROR"},"Blender changed; enable Photoshop Wins or save Blender separately"); return {"CANCELLED"}
        try:
            _reload_psd_into_image(im,path); _state["baseline"]=_digest(im); _state["sig"]=_stat(path); _state["pending"]=None; _state["conflict"]=False
            return {"FINISHED"}
        except Exception as e: self.report({"ERROR"},"PSD reload failed: "+str(e)); return {"CANCELLED"}
class ATLASPSD_OT_keep_blender(Operator):
    bl_idname="atlas_psd.keep_blender"; bl_label="Save Blender as New PSD"
    def execute(self,context):
        im,path=_state["image"],_state["path"]
        if im is None or not path: return {"CANCELLED"}
        stem=os.path.splitext(path)[0]+"_BlenderConflict"
        out=stem+".psd"
        suffix=1
        while os.path.exists(out):
            out=f"{stem}_{suffix:03d}.psd"; suffix+=1
        try:
            _write_psd(im,out,_state["data_mode"]); _state["baseline"]=_digest(im); _state["conflict"]=False
            self.report({"INFO"},"Saved separately: "+out); return {"FINISHED"}
        except Exception as e: self.report({"ERROR"},str(e)); return {"CANCELLED"}
class ATLASPSD_OT_stop(Operator):
    bl_idname="atlas_psd.stop"; bl_label="Stop PSD Watch"
    def execute(self,context):
        _state.update(image=None,path="",baseline="",sig=None,pending=None,conflict=False,timer=False,data_mode=False,overwrite_blender_edits=True); return {"FINISHED"}
class VIEW3D_PT_atlas_psd(Panel):
    bl_label="PSD Texture Bridge"; bl_idname="VIEW3D_PT_atlas_psd"
    bl_space_type="VIEW_3D"; bl_region_type="UI"; bl_category="Atlas PSD"
    def draw(self,context):
        l=self.layout; s=context.scene.atlas_psd_settings
        l.prop(s,"image"); l.prop(s,"path"); l.prop(s,"data_map")
        l.prop(s,"overwrite_blender_edits",text="Photoshop Wins")
        l.operator("atlas_psd.send")
        if _state["timer"]:
            l.label(text="Watching Photoshop saves")
            if _state["conflict"]:
                l.label(text="Blender edits kept; PSD not applied",icon="ERROR")
                l.operator("atlas_psd.apply",text="Apply Latest PSD")
                l.operator("atlas_psd.keep_blender")
            else:
                l.operator("atlas_psd.apply",text="Apply Latest PSD")
            l.operator("atlas_psd.stop")
_CLASSES=(AtlasPSDSettings,ATLASPSD_OT_send,ATLASPSD_OT_apply,ATLASPSD_OT_keep_blender,ATLASPSD_OT_stop,VIEW3D_PT_atlas_psd)
def register():
    for c in _CLASSES: bpy.utils.register_class(c)
    bpy.types.Scene.atlas_psd_settings=PointerProperty(type=AtlasPSDSettings)
def unregister():
    _state.update(image=None,path="",baseline="",sig=None,pending=None,conflict=False,timer=False,data_mode=False,overwrite_blender_edits=True)
    if hasattr(bpy.types.Scene,"atlas_psd_settings"): del bpy.types.Scene.atlas_psd_settings
    for c in reversed(_CLASSES):
        try: bpy.utils.unregister_class(c)
        except RuntimeError: pass
if __name__=="__main__": register()


