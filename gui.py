import asyncio
import sys
import threading
import tkinter as tk
from pathlib import Path
from collections import defaultdict

import customtkinter as ctk

from bikebridge import Scanner, KeyMapper, Controller
from bikebridge.devices import DeviceRegistry, ButtonEvent, BaseDevice
from bikebridge.scanner import DiscoveredDevice
ACTIVE_COLOR = "#2fa572"
ROW_IDLE = "gray20"
FLASH_MS = 150

# Tk keysym -> key name understood by pydirectinput / pynput.
# Plain letters and digits fall through to keysym.lower().
KEYSYM_TO_KEYNAME = {
    "Return": "enter", "Escape": "escape", "space": "space",
    "Left": "left", "Right": "right", "Up": "up", "Down": "down",
    "BackSpace": "backspace", "Tab": "tab", "Delete": "delete",
    "Home": "home", "End": "end", "Insert": "insert",
    "Prior": "pageup", "Next": "pagedown",
    "comma": ",", "period": ".", "slash": "/", "semicolon": ";",
    "apostrophe": "'", "bracketleft": "[", "bracketright": "]",
    "backslash": "\\", "minus": "-", "equal": "=", "plus": "+", "grave": "`",
}

# Modifier keys on their own are not accepted as a binding.
IGNORE_KEYSYMS = {
    "Shift_L", "Shift_R", "Control_L", "Control_R",
    "Alt_L", "Alt_R", "Caps_Lock", "Num_Lock",
}

# DEVICE_LABEL -> [(group title, [button ids])] for the mapping panel.
BUTTON_GROUPS = {
    "Zwift Click v2": [
        ("D-Pad", ["up", "down", "left", "right"]),
        ("Shift", ["plus", "minus"]),
        ("Face", ["a", "b", "y", "z"]),
    ],
}


def normalize_key(keysym: str) -> str:
    if keysym in KEYSYM_TO_KEYNAME:
        return KEYSYM_TO_KEYNAME[keysym]
    if keysym.startswith("KP_"):
        rest = keysym[3:]
        if rest.isdigit():
            return rest
        return {"Enter": "enter", "Add": "+", "Subtract": "-", "Multiply": "*",
                "Divide": "/", "Decimal": "."}.get(rest, rest.lower())
    if keysym == "ISO_Left_Tab":
        return "tab"
    return keysym.lower()


def resource_path(name: str) -> Path:
    # PyInstaller unpacks bundled data files into sys._MEIPASS.
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / name


def apply_icon(window):
    path = resource_path("icon.ico")
    if not path.exists():
        return

    def apply():
        try:
            window.iconbitmap(str(path))
        except Exception:
            pass

    apply()
    # CTk resets the icon shortly after creating a window, so set it again.
    try:
        window.after(300, apply)
    except Exception:
        pass


def safe_after(widget, fn):
    # Hand fn over to the Tk thread; ignore widgets that are already destroyed.
    try:
        widget.after(0, fn)
    except Exception:
        pass


class BLEThread:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)


class KeyCaptureDialog(ctk.CTkToplevel):
    """Waits for a real keyboard key press and reports it."""

    def __init__(self, parent, button_id: str, button_label: str, on_key, on_clear):
        super().__init__(parent)
        self.title("Remap Button")
        apply_icon(self)
        self.geometry("340x200")
        self.resizable(False, False)
        self.transient(parent)
        self.after(100, self._grab)

        self._button_id = button_id
        self._on_key = on_key
        self._on_clear = on_clear
        self._done = False

        ctk.CTkLabel(
            self, text="Remapping:", font=ctk.CTkFont(size=13), text_color="gray60"
        ).pack(pady=(18, 0))
        ctk.CTkLabel(
            self, text=button_label, font=ctk.CTkFont(size=16, weight="bold")
        ).pack(pady=(0, 10))
        ctk.CTkLabel(
            self, text="Waiting for a key press...", font=ctk.CTkFont(size=15),
            text_color="#e0a030",
        ).pack(pady=(0, 14))

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack()
        ctk.CTkButton(
            btn_frame, text="Clear", width=90, fg_color="gray30", hover_color="gray40",
            command=self._clear,
        ).pack(side="left", padx=5)
        ctk.CTkButton(
            btn_frame, text="Cancel", width=90, fg_color="gray30", hover_color="gray40",
            command=self.destroy,
        ).pack(side="left", padx=5)

        # bind_all so the key is caught whichever widget has focus.
        self.bind_all("<KeyPress>", self._on_keypress)
        self.after(150, self._focus)

    def _grab(self):
        try:
            self.grab_set()
        except Exception:
            pass

    def _focus(self):
        try:
            self.focus_force()
        except Exception:
            pass

    def _on_keypress(self, event):
        if self._done or event.keysym in IGNORE_KEYSYMS:
            return
        self._done = True
        key = normalize_key(event.keysym)
        self._on_key(self._button_id, key)
        self.destroy()

    def _clear(self):
        if self._done:
            return
        self._done = True
        self._on_clear(self._button_id)
        self.destroy()

    def destroy(self):
        try:
            self.unbind_all("<KeyPress>")
        except Exception:
            pass
        super().destroy()


class ConnectFrame(ctk.CTkFrame):
    def __init__(self, master, ble_thread: BLEThread, on_connect):
        super().__init__(master, fg_color="transparent")
        self._ble = ble_thread
        self._on_connect = on_connect
        self._groups = defaultdict(list)  # DEVICE_LABEL -> [(DiscoveredDevice, driver)]
        self._scanning = False
        self._device_widgets = {}

        self._title_frame = ctk.CTkFrame(self, fg_color="transparent")
        self._title_frame.pack(expand=True)
        self._build_title()

    def _build_title(self):
        ctk.CTkLabel(
            self._title_frame, text="OpenBridge",
            font=ctk.CTkFont(size=32, weight="bold"),
        ).pack(pady=(0, 5))
        ctk.CTkLabel(
            self._title_frame, text="BLE Controller Key Mapper",
            font=ctk.CTkFont(size=14), text_color="gray60",
        ).pack(pady=(0, 30))

        self._connect_btn = ctk.CTkButton(
            self._title_frame, text="Connect Device", width=220, height=45,
            font=ctk.CTkFont(size=16, weight="bold"),
            command=self._start_scan,
        )
        self._connect_btn.pack(pady=(0, 15))

        self._progress = ctk.CTkProgressBar(self._title_frame, width=250)
        self._progress.configure(mode="indeterminate")

        self._status_label = ctk.CTkLabel(
            self._title_frame, text="", font=ctk.CTkFont(size=13), text_color="gray60",
            wraplength=380,
        )
        self._device_list = ctk.CTkScrollableFrame(
            self._title_frame, width=400, height=150, fg_color="gray14"
        )
        self._cancel_btn = ctk.CTkButton(
            self._title_frame, text="Cancel", width=120,
            fg_color="gray30", hover_color="gray40",
            command=self._cancel_scan,
        )

    def _start_scan(self):
        self._scanning = True
        self._groups.clear()
        self._device_widgets.clear()
        self._connect_btn.pack_forget()

        self._status_label.configure(text="Scanning for controllers...  (press a button to wake it)")
        self._status_label.pack(pady=(0, 10))
        self._progress.pack(pady=(0, 15))
        self._progress.start()
        self._device_list.pack(pady=(0, 10))
        self._cancel_btn.pack(pady=(0, 10))

        for w in self._device_list.winfo_children():
            w.destroy()

        self._ble.run(self._scan())

    async def _scan(self):
        scanner = Scanner()

        def on_found(dev: DiscoveredDevice):
            if not self._scanning:
                return
            driver = DeviceRegistry.identify(dev)
            if driver:
                safe_after(self, lambda d=dev, dr=driver: self._add_device(d, dr))

        try:
            await scanner.scan_with_callback(on_found, timeout=12)
        except Exception as e:
            safe_after(self, lambda err=str(e): self._scan_failed(err))
            return
        if self._scanning:  # False if the scan was cancelled
            safe_after(self, self._scan_complete)

    def _add_device(self, dev: DiscoveredDevice, driver: type[BaseDevice]):
        if not self._scanning:
            return
        label = driver.DEVICE_LABEL
        self._groups[label].append((dev, driver))
        count = len(self._groups[label])

        # A Zwift Click shows up as several radios; group them into one row.
        if label in self._device_widgets:
            row = self._device_widgets[label]
            for w in row.winfo_children():
                if isinstance(w, ctk.CTkLabel):
                    radio_text = f"  ({count} radios)" if count > 1 else ""
                    w.configure(text=f"{label}{radio_text}")
                    return
            return

        row = ctk.CTkFrame(self._device_list, fg_color="gray20", corner_radius=8)
        row.pack(fill="x", pady=3, padx=5)
        ctk.CTkLabel(
            row, text=label, font=ctk.CTkFont(size=14)
        ).pack(side="left", padx=15, pady=10)
        ctk.CTkButton(
            row, text="Connect", width=90,
            command=lambda l=label: self._connect_device(l),
        ).pack(side="right", padx=15, pady=10)
        self._device_widgets[label] = row

    def _scan_complete(self):
        self._scanning = False
        self._progress.stop()
        self._progress.pack_forget()
        self._cancel_btn.pack_forget()

        if not self._groups:
            self._status_label.configure(
                text="No supported controllers found.\nWake it (blue blinking LED) and make sure Zwift / Companion / your phone is not connected to it."
            )
            ctk.CTkButton(
                self._title_frame, text="Retry", width=120,
                command=self._reset_and_scan,
            ).pack(pady=(0, 10))
            return
        if len(self._groups) == 1:
            # Only one kind of controller: connect straight away.
            label = list(self._groups.keys())[0]
            self._status_label.configure(text=f"Found {label}, connecting...")
            self.after(300, lambda: self._connect_device(label))
            return
        self._status_label.configure(text="Select a controller:")

    def _scan_failed(self, err: str):
        self._scanning = False
        self._progress.stop()
        self._progress.pack_forget()
        self._cancel_btn.pack_forget()
        self._status_label.configure(text=f"Scan failed: {err}\nIs Bluetooth turned on?")
        ctk.CTkButton(
            self._title_frame, text="Retry", width=120,
            command=self._reset_and_scan,
        ).pack(pady=(0, 10))

    def _reset_and_scan(self):
        for w in self._title_frame.winfo_children():
            w.destroy()
        self._build_title()
        self._start_scan()

    def _cancel_scan(self):
        self._scanning = False
        self._progress.stop()
        self._progress.pack_forget()
        self._status_label.pack_forget()
        self._device_list.pack_forget()
        self._cancel_btn.pack_forget()
        self._connect_btn.pack(pady=(0, 15))

    def _connect_device(self, label: str):
        self._scanning = False
        members = self._groups[label]
        driver_cls = members[0][1]
        # One driver instance per radio (address) of the controller.
        device_instances = [driver_cls(d.address) for d, _ in members]

        config_path = KeyMapper.default_config_path()
        mapper = KeyMapper.load(config_path)
        if not mapper.mapping:
            # First run: seed config.json with the driver's default bindings.
            for btn_id, (btn_label, key) in driver_cls.default_button_map().items():
                mapper.set(btn_id, key, btn_label)
            mapper.save(config_path)

        self._on_connect(driver_cls, device_instances, mapper)


class ControllerFrame(ctk.CTkFrame):
    def __init__(self, master, ble_thread: BLEThread, driver_cls: type[BaseDevice],
                 devices: list[BaseDevice], mapper: KeyMapper, on_disconnect):
        super().__init__(master, fg_color="transparent")
        self._ble = ble_thread
        self._driver_cls = driver_cls
        self._devices = devices
        self._mapper = mapper
        self._on_disconnect = on_disconnect
        self._controller = None
        self._config_path = KeyMapper.default_config_path()

        # button_id -> row frame / pending "un-flash" timer
        self._rows = {}
        self._row_timers = {}
        # button_id -> the key button showing its current binding
        self._key_buttons = {}

        self._build_top_bar()
        self._build_body()
        self._start_controller()

    def _build_top_bar(self):
        bar = ctk.CTkFrame(self, height=50, fg_color="gray17", corner_radius=0)
        bar.pack(fill="x")
        bar.pack_propagate(False)

        ctk.CTkButton(
            bar, text="< Disconnect", width=120,
            fg_color="gray30", hover_color="gray40",
            command=self._disconnect,
        ).pack(side="left", padx=15, pady=10)

        ctk.CTkLabel(
            bar, text=self._driver_cls.DEVICE_LABEL,
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(side="left", padx=(20, 10), pady=10)

        self._status_label = ctk.CTkLabel(
            bar, text="Connecting...", font=ctk.CTkFont(size=13), text_color="#e0a030"
        )
        self._status_label.pack(side="left", padx=10, pady=10)

        if self._driver_cls.HAS_BATTERY:
            self._battery_frame = ctk.CTkFrame(bar, fg_color="transparent")
            self._battery_frame.pack(side="right", padx=15, pady=10)
            self._battery_label = ctk.CTkLabel(
                self._battery_frame, text="Battery: --",
                font=ctk.CTkFont(size=13), text_color="gray60",
            )
            self._battery_label.pack(side="left", padx=(0, 8))
            self._battery_bar = ctk.CTkProgressBar(self._battery_frame, width=80, height=12)
            self._battery_bar.set(0)
            self._battery_bar.pack(side="left")

    def _build_body(self):
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=10, pady=10)
        body.columnconfigure(0, weight=50)
        body.columnconfigure(1, weight=50)
        body.rowconfigure(0, weight=1)

        self._build_mapper(body)
        self._build_tester(body)

    def _groups(self):
        groups = BUTTON_GROUPS.get(self._driver_cls.DEVICE_LABEL)
        if not groups:
            groups = [("Buttons", list(self._driver_cls.default_button_map().keys()))]
        return groups

    def _build_mapper(self, parent):
        frame = ctk.CTkFrame(parent, fg_color="gray14", corner_radius=10)
        frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5))

        ctk.CTkLabel(
            frame, text="Button Mapping",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(pady=(12, 5))

        scroll = ctk.CTkFrame(frame, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        default_map = self._driver_cls.default_button_map()

        for group_name, button_ids in self._groups():
            ctk.CTkLabel(
                scroll, text=group_name,
                font=ctk.CTkFont(size=13, weight="bold"), text_color="gray50",
            ).pack(anchor="w", padx=10, pady=(10, 3))

            for btn_id in button_ids:
                label, _default_key = default_map.get(btn_id, (btn_id, ""))
                current_key = self._mapper.get_key(btn_id) or ""

                row = ctk.CTkFrame(scroll, fg_color=ROW_IDLE, corner_radius=6, height=36)
                row.pack(fill="x", padx=5, pady=2)
                row.pack_propagate(False)
                self._rows[btn_id] = row

                ctk.CTkLabel(
                    row, text=label, font=ctk.CTkFont(size=13)
                ).pack(side="left", padx=12, pady=4)

                key_btn = ctk.CTkButton(
                    row, text=current_key or "(none)", width=80,
                    font=ctk.CTkFont(size=12),
                    fg_color="gray30", hover_color="gray40",
                    command=lambda bid=btn_id, lbl=label: self._open_remap(bid, lbl),
                )
                key_btn.pack(side="right", padx=12, pady=4)
                self._key_buttons[btn_id] = key_btn

    def _build_tester(self, parent):
        frame = ctk.CTkFrame(parent, fg_color="gray14", corner_radius=10)
        frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0))

        ctk.CTkLabel(
            frame, text="Incoming Signals",
            font=ctk.CTkFont(size=15, weight="bold"),
        ).pack(pady=(12, 8))

        # Last button pressed and the key it produced.
        self._last_label = ctk.CTkLabel(
            frame, text="Press a button on your controller...",
            font=ctk.CTkFont(size=13), text_color="gray50",
        )
        self._last_label.pack(pady=(4, 8))

        ctk.CTkLabel(
            frame, text="Event Log",
            font=ctk.CTkFont(size=12, weight="bold"), text_color="gray50",
        ).pack(anchor="w", padx=15, pady=(4, 2))

        self._event_log = ctk.CTkTextbox(
            frame, fg_color="gray10",
            font=ctk.CTkFont(size=12, family="Consolas"),
            state="disabled",
        )
        self._event_log.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def _start_controller(self):
        for dev in self._devices:
            if self._driver_cls.HAS_BATTERY:
                dev.on_battery(lambda lvl: safe_after(self, lambda l=lvl: self._update_battery(l)))

        self._controller = Controller(self._devices, self._mapper)
        self._controller.on_event(
            lambda evt, key: safe_after(self, lambda e=evt, k=key: self._on_button_event(e, k))
        )
        self._controller.on_status(
            lambda msg: safe_after(self, lambda m=msg: self._set_status(m))
        )

        future = self._ble.run(self._controller.start())
        future.add_done_callback(lambda f: self._check_connect_error(f))

    def _check_connect_error(self, future):
        try:
            future.result(timeout=0)
        except Exception as e:
            safe_after(self, lambda err=e: self._show_error(str(err)))

    def _show_error(self, msg):
        dialog = ctk.CTkToplevel(self)
        dialog.title("Connection Error")
        apply_icon(dialog)
        dialog.geometry("400x170")
        dialog.transient(self)
        dialog.after(100, lambda: dialog.grab_set())

        ctk.CTkLabel(dialog, text=msg, wraplength=360).pack(pady=(20, 10))
        ctk.CTkButton(
            dialog, text="OK", width=80,
            command=lambda: (dialog.destroy(), self._disconnect()),
        ).pack()

    def _set_status(self, msg: str):
        color = "#2fa572" if msg == "Connected" else "#e0a030"
        self._status_label.configure(text=msg, text_color=color)

    def _on_button_event(self, event: ButtonEvent, key: str | None):
        self._flash_row(event.button_id, event.pressed)

        if not event.pressed:
            return

        key_text = key.upper() if key else "(unmapped)"
        self._last_label.configure(
            text=f"{event.button_name} -> {key_text}",
            text_color="white",
        )

        # Newest line on top, keep the log at ~50 lines.
        log_line = f"> {event.button_name} -> {key}" if key else f"> {event.button_name} (unmapped)"
        self._event_log.configure(state="normal")
        self._event_log.insert("0.0", log_line + "\n")

        content = self._event_log.get("1.0", "end")
        lines = content.split("\n")
        if len(lines) > 52:
            self._event_log.delete("51.0", "end")
        self._event_log.configure(state="disabled")

    def _flash_row(self, button_id: str, pressed: bool):
        row = self._rows.get(button_id)
        if row is None:
            return
        timer = self._row_timers.pop(button_id, None)
        if timer:
            try:
                self.after_cancel(timer)
            except Exception:
                pass

        if pressed:
            row.configure(fg_color=ACTIVE_COLOR)
            return
        # Keep the highlight for a moment so short taps are still visible.
        self._row_timers[button_id] = self.after(
            FLASH_MS, lambda r=row: r.configure(fg_color=ROW_IDLE)
        )

    def _update_battery(self, level: int):
        self._battery_label.configure(text=f"Battery: {level}%")
        self._battery_bar.set(level / 100)

    def _open_remap(self, button_id: str, button_label: str):
        # Don't fire keystrokes while the user is pressing keys for the binding.
        if self._controller:
            self._controller.send_keys = False

        def resume():
            if self._controller:
                self._controller.send_keys = True

        def on_key(bid, key):
            self._mapper.set(bid, key, button_label)
            self._mapper.save(self._config_path)
            btn = self._key_buttons.get(bid)
            if btn:
                btn.configure(text=key)
            resume()

        def on_clear(bid):
            self._mapper.remove(bid)
            self._mapper.save(self._config_path)
            btn = self._key_buttons.get(bid)
            if btn:
                btn.configure(text="(none)")
            resume()

        dialog = KeyCaptureDialog(self, button_id, button_label, on_key, on_clear)
        dialog.protocol("WM_DELETE_WINDOW", lambda: (resume(), dialog.destroy()))
        # <Destroy> also fires for child widgets; only react to the dialog itself.
        dialog.bind("<Destroy>", lambda e: resume() if e.widget is dialog else None)

    def shutdown(self):
        # Stop the controller (releases held keys, disconnects devices).
        controller, self._controller = self._controller, None
        if controller:
            try:
                self._ble.run(controller.stop()).result(timeout=5)
            except Exception:
                pass

    def _disconnect(self):
        self.shutdown()
        self._on_disconnect()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("OpenBridge Controller")
        self.geometry("900x740")
        self.minsize(800, 600)
        apply_icon(self)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self._ble = BLEThread()
        self._current_frame = None
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.show_connect()

    def show_connect(self):
        self._clear()
        self._current_frame = ConnectFrame(self, self._ble, self._on_connected)
        self._current_frame.pack(fill="both", expand=True)

    def show_controller(self, driver_cls, devices, mapper):
        self._clear()
        self._current_frame = ControllerFrame(
            self, self._ble, driver_cls, devices, mapper, self.show_connect
        )
        self._current_frame.pack(fill="both", expand=True)
        self._fit_to_content()

    def _fit_to_content(self):
        # Grow the window if the controller view needs more room than it has.
        try:
            self.update_idletasks()
            need_w = self._current_frame.winfo_reqwidth()
            need_h = self._current_frame.winfo_reqheight()
            w = min(max(self.winfo_width(), need_w), self.winfo_screenwidth() - 40)
            h = min(max(self.winfo_height(), need_h), self.winfo_screenheight() - 80)
            # Plain Tk calls: req sizes are physical pixels, CTk would scale them again.
            tk.Tk.geometry(self, f"{w}x{h}")
            tk.Tk.minsize(self, min(need_w, w), min(need_h, h))
        except Exception:
            pass

    def _on_connected(self, driver_cls, device_instances, mapper):
        self.show_controller(driver_cls, device_instances, mapper)

    def _clear(self):
        if self._current_frame:
            self._current_frame.destroy()
            self._current_frame = None

    def _on_close(self):
        if isinstance(self._current_frame, ControllerFrame):
            self._current_frame.shutdown()
        self.destroy()


if __name__ == "__main__":
    app = App()
    app.mainloop()
