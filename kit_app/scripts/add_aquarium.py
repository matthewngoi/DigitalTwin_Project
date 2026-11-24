from pxr import Usd, UsdGeom, UsdShade, Gf

SCENE = "C:/dev/DigitalTwin_Project/kit_app/assets/tank_scene_v2.usda"
stage = Usd.Stage.Open(SCENE)

def set_xf(prim, pos, scale=None):
    api = UsdGeom.XformCommonAPI(prim)
    api.SetTranslate(Gf.Vec3d(*pos))
    if scale:
        api.SetScale(Gf.Vec3f(*scale))

def cube(path, size, pos, color):
    c = UsdGeom.Cube.Define(stage, path)
    c.GetSizeAttr().Set(1.0)
    set_xf(c.GetPrim(), pos, size)
    c.GetDisplayColorAttr().Set([Gf.Vec3f(*color)])
    return c

def cyl(path, r, h, pos, axis, color=(0.4, 0.4, 0.4)):
    c = UsdGeom.Cylinder.Define(stage, path)
    c.GetRadiusAttr().Set(r)
    c.GetHeightAttr().Set(h)
    c.GetAxisAttr().Set(axis)
    set_xf(c.GetPrim(), pos)
    c.GetDisplayColorAttr().Set([Gf.Vec3f(*color)])
    return c

# Aquarium (box centred at x = -2.0, 1.6 x 1.0 x 1.0 m)
UsdGeom.Xform.Define(stage, "/World/Aquarium")
shell = cube("/World/Aquarium/Shell", (1.6, 1.0, 1.0), (-2.0, 0, 0.5), (0.75, 0.78, 0.8))
glass = UsdShade.Material.Get(stage, "/World/Tank/ShellGlass")
if glass:
    UsdShade.MaterialBindingAPI.Apply(shell.GetPrim()).Bind(glass)
else:
    shell.GetDisplayOpacityAttr().Set([0.2])
cube("/World/Aquarium/Water", (1.5, 0.9, 0.6), (-2.0, 0, 0.33), (0.1, 0.4, 0.9))

# Drain pipe: reuse InletPipe, move it between aquarium and filter
inlet = stage.GetPrimAtPath("/World/InletPipe")
UsdGeom.Cylinder(inlet).GetHeightAttr().Set(0.7)
set_xf(inlet, (-0.85, 0, 0.9))

# Return pipe: pump -> up -> over the filter -> down into the aquarium
UsdGeom.Xform.Define(stage, "/World/ReturnPipe")
cyl("/World/ReturnPipe/Riser", 0.04, 1.03, (1.4, 0, 0.785), "Z")
cyl("/World/ReturnPipe/Run", 0.04, 3.4, (-0.3, 0, 1.3), "X")
cyl("/World/ReturnPipe/Spout", 0.04, 0.35, (-2.0, 0, 1.125), "Z")

stage.GetRootLayer().Save()
print("Aquarium added to", SCENE)