"""Maps the latest state onto USD prims. Called from the Kit update loop."""
import omni.usd
from pxr import Gf, Usd, UsdGeom

WATER_PATH = "/World/Tank/Water"      # filter chamber water
PUMP_PATH = "/World/Pump"
AQ_WATER_PATH = "/World/Aquarium/Water"
WATER_MAX_H = 0.43   # filter: metres at 100 % (canister is 0.45 m tall)
WATER_MIN_H = 0.005
AQ_X, AQ_W, AQ_D = 0.0, 1.16, 0.41
AQ_BASE, AQ_MAX_H = 0.72, 0.46

PUMP_ON = Gf.Vec3f(0.1, 0.8, 0.2)
PUMP_OFF = Gf.Vec3f(0.8, 0.1, 0.1)
GREY = Gf.Vec3f(0.5, 0.5, 0.5)
WATER_LIVE = Gf.Vec3f(0.1, 0.4, 0.9)
WATER_STALE = Gf.Vec3f(0.4, 0.45, 0.55)
AQ_CLEAR = Gf.Vec3f(0.25, 0.65, 1.0)   # clear aquarium water (brighter blue)
MURKY = Gf.Vec3f(0.40, 0.28, 0.02)     # fully dirty aquarium water (muddy brown)
TURB_FULL = 45.0                       # turbidity (%) at which the colour is fully murky // CHANGED FOR DEMO PURPOSE


def _mix(a, b, t):
    t = max(0.0, min(1.0, t))
    return Gf.Vec3f(a[0] + (b[0] - a[0]) * t,
                    a[1] + (b[1] - a[1]) * t,
                    a[2] + (b[2] - a[2]) * t)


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
        aq = stage.GetPrimAtPath(AQ_WATER_PATH)  # optional: old scene still works

        sid = stage.GetRootLayer().identifier
        if sid != self._stage_id:
            self._stage_id = sid
            self._cache = {}

        if state is None:
            return True

        with Usd.EditContext(stage, stage.GetSessionLayer()):
            # filter chamber
            h = round(max(WATER_MIN_H, state["level_pct"] / 100.0 * WATER_MAX_H), 4)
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

            # aquarium
            if aq.IsValid():
                ah = round(max(WATER_MIN_H, state["aquarium_level_pct"] / 100.0 * AQ_MAX_H), 4)
                if self._cache.get("ah") != ah:
                    api = UsdGeom.XformCommonAPI(aq)
                    api.SetScale(Gf.Vec3f(AQ_W, AQ_D, ah))
                    api.SetTranslate(Gf.Vec3d(AQ_X, 0, AQ_BASE + ah / 2.0))
                    self._cache["ah"] = ah

                acol = _mix(AQ_CLEAR, MURKY, state["turbidity_pct"] / TURB_FULL) if live else WATER_STALE
                key = (round(acol[0], 3), round(acol[1], 3), round(acol[2], 3))
                if self._cache.get("acol") != key:
                    UsdGeom.Gprim(aq).GetDisplayColorAttr().Set([acol])
                    self._cache["acol"] = key
        return True