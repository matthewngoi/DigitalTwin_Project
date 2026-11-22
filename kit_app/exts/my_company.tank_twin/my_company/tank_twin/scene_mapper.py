"""Maps the latest state onto USD prims. Called from the Kit update loop."""
import omni.usd
from pxr import Gf, Usd, UsdGeom

WATER_PATH = "/World/Tank/Water"
PUMP_PATH = "/World/Pump"
WATER_MAX_H = 1.18   # metres at 100 % (shell is 1.2 m tall)
WATER_MIN_H = 0.005  # never zero height

PUMP_ON = Gf.Vec3f(0.1, 0.8, 0.2)
PUMP_OFF = Gf.Vec3f(0.8, 0.1, 0.1)
GREY = Gf.Vec3f(0.5, 0.5, 0.5)
WATER_LIVE = Gf.Vec3f(0.1, 0.4, 0.9)
WATER_STALE = Gf.Vec3f(0.4, 0.45, 0.55)


class SceneMapper:
    def __init__(self):
        self._stage_id = None
        self._cache = {}

    def apply(self, state, live):
        """Returns True if the tank scene is loaded, False otherwise."""
        stage = omni.usd.get_context().get_stage()
        if stage is None:
            return False
        water = stage.GetPrimAtPath(WATER_PATH)
        pump = stage.GetPrimAtPath(PUMP_PATH)
        if not (water.IsValid() and pump.IsValid()):
            return False

        sid = stage.GetRootLayer().identifier
        if sid != self._stage_id:  # a different stage was opened
            self._stage_id = sid
            self._cache = {}

        if state is None:
            return True

        # Edits go to the session layer so the .usda file is never modified.
        with Usd.EditContext(stage, stage.GetSessionLayer()):
            h = max(WATER_MIN_H, state["level_pct"] / 100.0 * WATER_MAX_H)
            h = round(h, 4)
            if self._cache.get("h") != h:
                UsdGeom.Cylinder(water).GetHeightAttr().Set(h)
                UsdGeom.XformCommonAPI(water).SetTranslate(Gf.Vec3d(0, 0, h / 2.0))
                self._cache["h"] = h

            wcol = WATER_LIVE if live else WATER_STALE
            if self._cache.get("wcol") != wcol:
                UsdGeom.Gprim(water).GetDisplayColorAttr().Set([wcol])
                self._cache["wcol"] = wcol

            pcol = (PUMP_ON if state["pump_on"] else PUMP_OFF) if live else GREY
            if self._cache.get("pcol") != pcol:
                UsdGeom.Gprim(pump).GetDisplayColorAttr().Set([pcol])
                self._cache["pcol"] = pcol
        return True