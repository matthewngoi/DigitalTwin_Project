import os
from pxr import Usd, UsdGeom, UsdLux, UsdShade, Sdf, Gf

OUT = "C:/dev/DigitalTwin_Project/kit_app/assets/tank_scene_v3.usda"
os.makedirs(os.path.dirname(OUT), exist_ok=True)

stage = Usd.Stage.CreateInMemory()
UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
UsdGeom.SetStageMetersPerUnit(stage, 1.0)
world = UsdGeom.Xform.Define(stage, "/World")
stage.SetDefaultPrim(world.GetPrim())


def place(prim, pos, scale=None):
    api = UsdGeom.XformCommonAPI(prim)
    api.SetTranslate(Gf.Vec3d(*pos))
    if scale:
        api.SetScale(Gf.Vec3f(*scale))


def paint(gprim, c):
    gprim.GetDisplayColorAttr().Set([Gf.Vec3f(*c)])


def cube(path, size, pos, c):
    g = UsdGeom.Cube.Define(stage, path)
    g.GetSizeAttr().Set(1.0)
    place(g.GetPrim(), pos, size)
    paint(g, c)
    return g


def cyl(path, r, h, pos, axis, c):
    g = UsdGeom.Cylinder.Define(stage, path)
    g.GetRadiusAttr().Set(r)
    g.GetHeightAttr().Set(h)
    g.GetAxisAttr().Set(axis)
    place(g.GetPrim(), pos)
    paint(g, c)
    return g


PIPE = (0.45, 0.45, 0.5)

# ---- Glass material ----
UsdGeom.Scope.Define(stage, "/World/Looks")
mat = UsdShade.Material.Define(stage, "/World/Looks/Glass")
sh = UsdShade.Shader.Define(stage, "/World/Looks/Glass/Shader")
sh.CreateIdAttr("UsdPreviewSurface")
sh.CreateInput("diffuseColor", Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(0.8, 0.9, 0.95))
sh.CreateInput("opacity", Sdf.ValueTypeNames.Float).Set(0.2)
sh.CreateInput("roughness", Sdf.ValueTypeNames.Float).Set(0.05)
mat.CreateSurfaceOutput().ConnectToSource(sh.ConnectableAPI(), "surface")

# ---- Stand and aquarium (aquarium glass spans z 0.70 to 1.20) ----
cube("/World/Stand", (1.3, 0.55, 0.7), (0, 0, 0.35), (0.35, 0.22, 0.12))
UsdGeom.Xform.Define(stage, "/World/Aquarium")
shell = cube("/World/Aquarium/Shell", (1.2, 0.45, 0.5), (0, 0, 0.95), (0.8, 0.9, 0.95))
UsdShade.MaterialBindingAPI.Apply(shell.GetPrim()).Bind(mat)
cube("/World/Aquarium/Water", (1.16, 0.41, 0.3), (0, 0, 0.87), (0.1, 0.4, 0.9))

# ---- Filter chamber (small canister on the floor, x = 1.0) ----
tank = UsdGeom.Xform.Define(stage, "/World/Tank")
place(tank.GetPrim(), (1.0, 0, 0))
fshell = cyl("/World/Tank/Shell", 0.14, 0.45, (0, 0, 0.225), "Z", (0.8, 0.9, 0.95))
UsdShade.MaterialBindingAPI.Apply(fshell.GetPrim()).Bind(mat)
cyl("/World/Tank/Water", 0.13, 0.2, (0, 0, 0.1), "Z", (0.1, 0.4, 0.9))

# ---- Pump (small, next to the filter) ----
cyl("/World/Pump", 0.04, 0.15, (1.35, 0, 0.06), "X", (0.8, 0.1, 0.1))

# ---- Pipes ----
# Drain: aquarium side wall -> across -> down into the filter top
UsdGeom.Xform.Define(stage, "/World/InletPipe")
cyl("/World/InletPipe/Run", 0.015, 0.4, (0.8, 0, 0.85), "X", PIPE)
cyl("/World/InletPipe/Drop", 0.015, 0.4, (1.0, 0, 0.65), "Z", PIPE)
# Filter -> pump
cyl("/World/OutletPipe", 0.015, 0.135, (1.2075, 0, 0.06), "X", PIPE)
# Return: pump -> up -> over the aquarium -> down into the water
UsdGeom.Xform.Define(stage, "/World/ReturnPipe")
cyl("/World/ReturnPipe/Riser", 0.015, 1.24, (1.42, 0, 0.68), "Z", PIPE)
cyl("/World/ReturnPipe/Run", 0.015, 1.12, (0.86, 0, 1.30), "X", PIPE)
cyl("/World/ReturnPipe/Spout", 0.015, 0.15, (0.3, 0, 1.225), "Z", PIPE)

# ---- Environment ----
UsdGeom.Xform.Define(stage, "/World/Environment")
cube("/World/Environment/Ground", (5.0, 3.0, 0.02), (0.7, 0, -0.01), (0.35, 0.37, 0.4))
sun = UsdLux.DistantLight.Define(stage, "/World/Environment/Sun")
sun.CreateIntensityAttr(1500)
sun.CreateAngleAttr(1.0)
UsdGeom.XformCommonAPI(sun).SetRotate((-50.0, 0.0, 30.0))
sun.GetPrim().CreateAttribute("inputs:shadow:enable", Sdf.ValueTypeNames.Bool).Set(False)
sky = UsdLux.DomeLight.Define(stage, "/World/Environment/Sky")
sky.CreateIntensityAttr(1000)

stage.GetRootLayer().Export(OUT)
print("Saved:", OUT)