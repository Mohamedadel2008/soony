from __future__ import annotations

import logging
import sys
import threading
import types
from dataclasses import dataclass
from typing import Any, Callable

_log = logging.getLogger("soony.audio.devices")

try:
    import sounddevice as sd  # type: ignore[import-untyped]

    _SD_AVAILABLE = True
except (ImportError, OSError) as _sd_exc:
    _SD_AVAILABLE = False
    _log.warning("sounddevice unavailable on this platform (%s); audio device hot-swap disabled", _sd_exc)

    def _sd_unavailable(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"sounddevice unavailable: {_sd_exc}")

    sd = types.SimpleNamespace(  # type: ignore[assignment]
        OutputStream=_sd_unavailable,
        InputStream=_sd_unavailable,
        stop=lambda *_a, **_kw: None,
        _terminate=lambda: None,
        _initialize=lambda: None,
    )


@dataclass
class AudioDevicesState:
    input_name: str = "System Default"
    output_name: str = "System Default"
    input_id: str = ""
    output_id: str = ""


def _get_windows_default_endpoint_ids() -> tuple[str, str]:
    """Reads only default capture and render endpoint IDs cheaply via CoreAudio COM."""
    if sys.platform != "win32":
        return "", ""
    try:
        import comtypes
        from pycaw.pycaw import AudioUtilities, EDataFlow, ERole

        comtypes.CoInitialize()
        try:
            enumerator = AudioUtilities.GetDeviceEnumerator()
            mic_dev = enumerator.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, ERole.eMultimedia.value)
            spk_dev = enumerator.GetDefaultAudioEndpoint(EDataFlow.eRender.value, ERole.eMultimedia.value)
            return (
                mic_dev.GetId() if mic_dev else "",
                spk_dev.GetId() if spk_dev else "",
            )
        finally:
            comtypes.CoUninitialize()
    except Exception as exc:
        _log.debug("Failed reading Windows default audio endpoint IDs: %s", exc)
        return "", ""


def _resolve_friendly_names(mic_id: str, spk_id: str) -> tuple[str, str]:
    """Resolves human-readable Windows endpoint names only when IDs change."""
    if sys.platform != "win32":
        return "Default Mic", "Default Speaker"
    try:
        import warnings
        import comtypes
        from pycaw.pycaw import AudioUtilities

        comtypes.CoInitialize()
        try:
            mic_name = "System Default Mic"
            spk_name = "System Default Speaker"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                for d in AudioUtilities.GetAllDevices():
                    did = getattr(d, "id", None)
                    fname = getattr(d, "FriendlyName", None)
                    if not did or not fname:
                        continue
                    if did == mic_id:
                        mic_name = str(fname)
                    if did == spk_id:
                        spk_name = str(fname)
            return mic_name, spk_name
        finally:
            comtypes.CoUninitialize()
    except Exception as exc:
        _log.debug("Failed resolving Windows audio device names: %s", exc)
        return "System Default Mic", "System Default Speaker"


def _get_windows_default_endpoints() -> tuple[str, str, str, str]:
    """Reads Windows CoreAudio default render (speaker) and capture (mic) endpoints via pycaw."""
    mic_id, spk_id = _get_windows_default_endpoint_ids()
    mic_name, spk_name = _resolve_friendly_names(mic_id, spk_id)
    return mic_id, mic_name, spk_id, spk_name


class DefaultAudioTracker:
    """Watches Windows default input/output devices and re-initializes PortAudio on hot-swap."""

    def __init__(self, on_change: Callable[[AudioDevicesState], None] | None = None) -> None:
        self._on_change = on_change
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = AudioDevicesState()

    def refresh_now(self, force_reinit: bool = False, *, initial: bool = False) -> AudioDevicesState:
        mic_id, mic_name, spk_id, spk_name = _get_windows_default_endpoints()
        changed = (
            force_reinit
            or (mic_id and mic_id != self.state.input_id)
            or (spk_id and spk_id != self.state.output_id)
        )
        self.state = AudioDevicesState(
            input_id=mic_id,
            input_name=mic_name,
            output_id=spk_id,
            output_name=spk_name,
        )
        if changed and not initial:
            self._reinit_portaudio()
            if self._on_change:
                self._on_change(self.state)
        return self.state

    @staticmethod
    def _reinit_portaudio() -> None:
        if not _SD_AVAILABLE:
            return
        try:
            sd._terminate()
            sd._initialize()
        except Exception as exc:
            _log.warning("PortAudio reinit failed: %s", exc)

    def start(self, interval_sec: float = 2.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self.refresh_now(force_reinit=False, initial=True)
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._watch_loop, args=(interval_sec,), daemon=True, name="AudioDeviceWatcher"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def _watch_loop(self, interval_sec: float) -> None:
        step = max(4.0, float(interval_sec))
        while not self._stop.wait(step):
            mic_id, spk_id = _get_windows_default_endpoint_ids()
            if (mic_id and mic_id != self.state.input_id) or (
                spk_id and spk_id != self.state.output_id
            ):
                mic_name, spk_name = _resolve_friendly_names(mic_id, spk_id)
                self.state = AudioDevicesState(
                    input_id=mic_id,
                    input_name=mic_name,
                    output_id=spk_id,
                    output_name=spk_name,
                )
                self._reinit_portaudio()
                if self._on_change:
                    self._on_change(self.state)
