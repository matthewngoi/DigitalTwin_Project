"""The Tank Twin window."""
import omni.ui as ui

GREEN, RED, AMBER = 0xFF78C850, 0xFF3C3CFF, 0xFF00A5FF
GREY, WHITE = 0xFF999999, 0xFFFFFFFF
PLOT_POINTS = 60


def _set(label, text, color=WHITE, size=20):
    label.text = text
    label.style = {"font_size": size, "color": color}


class TankPanel:
    def __init__(self, on_fake, on_mqtt, on_pause, on_open_scene):
        self._window = ui.Window("Tank Twin", width=460, height=900)
        with self._window.frame:
            with ui.VStack(spacing=8):
                self._status = ui.Label("DISCONNECTED", height=40)
                self._source = ui.Label("Source: -", height=24)
                ui.Spacer(height=4)
                self._level = ui.Label("Level: --", height=28)
                self._aq = ui.Label("Aquarium: --", height=28)
                self._turb = ui.Label("Turbidity: --", height=28)
                self._inflow = ui.Label("Inflow: --", height=28)
                self._outflow = ui.Label("Outflow: --", height=28)
                self._pump = ui.Label("Pump: --", height=28)
                self._pred = ui.Label("Predicted: --", height=28)
                self._warn = ui.Label("Warning: --", height=34)
                ui.Label("Level trend (last 60 samples, 0-100 %)", height=22)
                self._plot = ui.Plot(
                    ui.Type.LINE, 0.0, 100.0, *([0.0] * PLOT_POINTS),
                    height=130, style={"color": 0xFFFFC832},
                )
                self._delay = ui.Label("Delay: --", height=24)
                self._rejected = ui.Label("Rejected messages: 0", height=24)
                self._scene = ui.Label("Scene: --", height=24)
                ui.Spacer(height=6)
                with ui.HStack(height=34, spacing=6):
                    ui.Button("Use fake data", clicked_fn=on_fake)
                    ui.Button("Pause/resume fake", clicked_fn=on_pause)
                with ui.HStack(height=34, spacing=6):
                    self._host = ui.StringField()
                    self._host.model.set_value("127.0.0.1")
                    ui.Button(
                        "Use MQTT",
                        clicked_fn=lambda: on_mqtt(self._host.model.get_value_as_string().strip()),
                    )
                ui.Button("Open tank scene", height=34, clicked_fn=on_open_scene)

    def show_error(self, text):
        _set(self._source, text, AMBER, 16)

    def update(self, v):
        state, live = v["state"], v["live"]
        _set(self._source, "Source: " + v["source_name"], GREY, 16)

        if state is None:
            _set(self._status, "DISCONNECTED", GREY, 30)
        elif live:
            _set(self._status, "LIVE", GREEN, 30)
        else:
            _set(self._status, "STALE - no new data", RED, 30)

        base = WHITE if live else GREY
        if state is not None:
            on = state["pump_on"]
            _set(self._level, "Filter level: {:.1f} %".format(state["level_pct"]), base)
            _set(self._aq, "Aquarium level: {:.1f} %".format(state["aquarium_level_pct"]), base)
            _set(self._turb, "Turbidity: {:.1f} %".format(state["turbidity_pct"]), base)
            _set(self._inflow, "Inflow: {:.1f} L/min".format(state["inflow_lpm"]), base)
            _set(self._outflow, "Outflow: {:.1f} L/min".format(state["outflow_lpm"]), base)
            _set(self._pump, "Pump: ON" if on else "Pump: OFF",
                 (GREEN if on else RED) if live else GREY)
        else:
            for lab, name in ((self._level, "Filter level"), (self._aq, "Aquarium"),
                (self._turb, "Turbidity"), (self._inflow, "Inflow"),
                (self._outflow, "Outflow"), (self._pump, "Pump")):
                _set(lab, name + ": --", GREY)

        ai = v["ai"]
        if ai is not None and v["ai_fresh"] and live:
            _set(self._pred, "Predicted (+{} s): {:.1f} %".format(
                ai["horizon_s"], ai["predicted_level_pct"]))
            w = ai["warning"]
            if w == "overflow_risk":
                _set(self._warn, "OVERFLOW RISK", RED, 24)
            elif w == "low_level_risk":
                _set(self._warn, "UNDERFLOW RISK", AMBER, 24)
            else:
                _set(self._warn, "Warning: none", GREEN, 22)
        else:
            _set(self._pred, "Predicted: --", GREY)
            _set(self._warn, "Warning: n/a (no fresh AI output)", GREY, 20)

        levels = list(v["levels"])
        if levels:
            padded = [levels[0]] * (PLOT_POINTS - len(levels)) + levels
            self._plot.set_data(*padded)

        if v["delay_last"] is not None:
            _set(self._delay, "Delay: last {:.2f} s, mean {:.2f} s, max {:.2f} s".format(
                v["delay_last"], v["delay_mean"], v["delay_max"]), WHITE, 16)
        else:
            _set(self._delay, "Delay: --", GREY, 16)
        _set(self._rejected, "Rejected messages: {}".format(v["rejected"]), WHITE, 16)
        if v["scene_ok"]:
            _set(self._scene, "Scene: tank found", GREEN, 16)
        else:
            _set(self._scene, "Scene not loaded: click 'Open tank scene'", AMBER, 16)

    def destroy(self):
        if self._window is not None:
            self._window.destroy()
            self._window = None