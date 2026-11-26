# getAir Local (Home Assistant, HACS)

Local, cloud-free control of getAir SmartControl ventilation. Uses the ImagineOn "Flake" protocol
over TLS on TCP port 9987 (reverse-engineered from the official app). No authentication required.

## Supported
- Sensors: temperature, humidity, pressure, run hours, run hours since last filter change
- Fan (per zone): speed 0-100% (4 steps)
- Fan with speed percentage and preset modes (Normal, Inverse, Heat Recovery, Night, Boost, Inverse Boost, Boost with Heat Recovery, Auto); off = manual mode at speed 0
- `getair_local.set_timed_mode` service: activate Night/Boost (and variants) for an explicit duration (minutes) instead of the app's built-in default (night 480 min, boost 30 min)
- Schedule selector per zone: pick one of the up to 10 weekly schedules saved on the unit (or turn scheduling off), same as the app's schedule picker
- `getair_local.set_schedule` service: define/replace one of those 10 saved weekly schedules from Home Assistant (list of day/time/action/speed/direction entries)
- Push updates (no polling), automatic reconnection

**Reading, and writing (speed, mode, timed-mode duration, schedule selection, and defining a new
schedule with `set_schedule`), have all been verified on a real device (SmartControl Hub 2, fw 1.1.1)
and cross-checked against the official app's decompiled source and its own UI.**

## Installation via HACS (Custom repository)
1. HACS → three dots (top right) → *Custom repositories*.
2. Enter the URL `https://github.com/janzmazek/GetAir`, category *Integration*.
3. Find "getAir Local" in HACS and click *Download*.
4. Restart Home Assistant.
5. Settings → Devices & services → Add integration → "getAir Local" → enter the IP (e.g. 192.168.1.50), port 9987.
6. Assign a static IP to the device on your router (DHCP reservation).

## Manual installation
Copy the `custom_components/getair_local` folder into `config/custom_components/` and continue from step 4 above.

The device only allows one to a few simultaneous connections; if the app can't connect, try again.

## License
[MIT](LICENSE). This project is not affiliated with or endorsed by getAir/ImagineOn. The brand
images in `custom_components/getair_local/brand/` are the manufacturer's trademarks, used here only
to identify the hardware this integration controls.
