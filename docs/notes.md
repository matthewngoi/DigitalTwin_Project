\# Project notes



\## Environment

\- OS: Windows \_\_\_

\- Python: 3.14.5

\- GPU: RTX 3050 Ti (4 GB VRAM), RAM 32 GB

\- Docker: \_\_\_ (docker --version)

\- Kit App Template: \_\_\_ (version/commit)



\## Decisions

\- chose Option 3 (water tank and pump), simplest model and AI task.

\- searched for real datasets; the Two-Tank dataset (Zenodo 10.5281/zenodo.17688566) has no inflow, outflow or pump on/off, is PID-controlled so forecasting is trivial, so we use a simulator.

\- MQTT (Mosquitto) on port 1883, no password (limitation).



\## Problems and fixes

\- (add as they happen)



\## Tests

\- (input, expected, actual, fix)

