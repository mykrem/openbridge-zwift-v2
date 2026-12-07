# OpenBridge – Zwift Click v2

Turns a Zwift Click v2 (BLE) controller into a keyboard macro pad. Button presses
become real key down / key up events, so holding a button holds the key.

![OpenBridge button mapping screen](docs/button-mapping.png)

## Run

```
pip install -r requirements.txt
python gui.py
```

Click **Connect Device**, wake the controller (blue blinking LED) and make sure it
is not connected to Zwift / Companion / your phone. Click a key next to a button to
remap it; bindings are saved to `config.json`.

## Layout

- `gui.py` – customtkinter app (connect screen, mapping + live signal view)
- `bikebridge/` – library: BLE scanner, device drivers, key mapper, controller
- `bikebridge/devices/zwift_click_v2.py` – Zwift Click v2 protocol driver

Protocol reverse-engineering credits: andriuz29/Zwift-Click-V2-Universal-PC-Controller
and nrbz467bct-dot/zwift-click-keyboard-mapper.
