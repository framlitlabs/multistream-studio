from collections import deque
import logging
import re
import subprocess
import sys
import threading
import time
from typing import Any, Callable

from .utils import get_ffmpeg_path, parse_fps_value, parse_resolution_dimensions

logger = logging.getLogger(__name__)

STATUS_OFFLINE = "OFFLINE"
STATUS_LIVE = "LIVE"
STATUS_RECONNECTING = "RECONNECTING"

DEFAULT_RESTART_DELAY = 3.0
DEFAULT_STREAMING_MODE = "Direct Stream Copy (Zero CPU - Recommended)"


def parse_resolution(resolution_label: str) -> tuple[int, int]:
    """Extract ``(width, height)`` from labels like ``1920x1080 (1080p Full HD)``."""
    match = re.search(r"(\d{3,4})\s*[xX]\s*(\d{3,4})", resolution_label or "")
    if match:
        return int(match.group(1)), int(match.group(2))
    return 1920, 1080


def _compute_bufsize(video_bitrate: str) -> str:
    """Return a 2x VBV buffer size string for a given bitrate like ``6000k``."""
    cleaned = (video_bitrate or "6000k").strip().lower()
    match = re.match(r"^(\d+)(k|m)?$", cleaned)
    if not match:
        return "12000k"
    value = int(match.group(1)) * 2
    unit = match.group(2) or "k"
    return f"{value}{unit}"


def sanitize_video_bitrate(raw_bitrate: Any, default: str = "6000k") -> str:
    """Normalize a video bitrate string, enforcing minimum 2500k with no upper cap."""
    cleaned = str(raw_bitrate or default).strip().lower()
    match = re.match(r"^(\d+)k?$", cleaned)
    if not match:
        return default
    return f"{max(2500, int(match.group(1)))}k"


def format_uptime(seconds: float) -> str:
    """Format elapsed seconds as ``HH:MM:SS``."""
    total_seconds = max(0, int(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class StreamWorker:
    """Manages a single FFmpeg RTMP stream and its auto-restart watchdog."""

    def __init__(
        self,
        stream_id: str,
        video_path: str,
        rtmp_url: str,
        stream_key: str,
        loop: bool = True,
        name: str = "",
        audio_gain_db: float = 0.0,
        restart_delay: float = DEFAULT_RESTART_DELAY,
        watchdog_enabled: bool = True,
        streaming_mode: str = DEFAULT_STREAMING_MODE,
        output_resolution: str = "1920x1080 (1080p Full HD)",
        stream_output_resolution: str = "Source (Original)",
        stream_output_fps: str = "Source",
        video_bitrate: str = "6000k",
        bitrate_customized: bool = False,
        video_encoder: str = "libx264",
        keyframe_interval: int = 2,
        audio_bitrate: str = "128k",
        audio_sample_rate: int = 44100,
        hardware_accel: str = "Auto",
        on_status_change: Callable[[str, str], None] | None = None,
    ) -> None:
        self.stream_id = stream_id
        self.name = name or stream_id
        self.video_path = video_path
        self.rtmp_url = rtmp_url
        self.stream_key = stream_key
        self.loop = loop
        self.audio_gain_db = float(audio_gain_db)
        self.restart_delay = float(restart_delay)
        self.watchdog_enabled = bool(watchdog_enabled)
        self.streaming_mode = streaming_mode
        self.output_resolution = output_resolution
        self.stream_output_resolution = stream_output_resolution or "Original"
        self.stream_output_fps = str(stream_output_fps or "Original")
        self.video_bitrate = sanitize_video_bitrate(video_bitrate)
        self.bitrate_customized = bool(bitrate_customized)
        self.video_encoder = video_encoder or "libx264"
        self.keyframe_interval = max(1, int(keyframe_interval))
        self.audio_bitrate = audio_bitrate or "128k"
        self.audio_sample_rate = int(audio_sample_rate)
        self.hardware_accel = hardware_accel or "Auto"
        self._on_status_change = on_status_change

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._process: subprocess.Popen[str] | None = None

        self._status: str = STATUS_OFFLINE
        self._live_since: float | None = None
        self._restart_count: int = 0
        self._last_error: str | None = None
        self._stderr_tail: deque[str] = deque(maxlen=20)

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    @property
    def uptime_seconds(self) -> float:
        with self._lock:
            if self._status != STATUS_LIVE or self._live_since is None:
                return 0.0
            return max(0.0, time.monotonic() - self._live_since)

    @property
    def uptime_str(self) -> str:
        return format_uptime(self.uptime_seconds)

    @property
    def restart_count(self) -> int:
        with self._lock:
            return self._restart_count

    @property
    def last_error(self) -> str | None:
        with self._lock:
            return self._last_error

    @property
    def pid(self) -> int | None:
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                return self._process.pid
            return None

    def get_uptime(self) -> str:
        """Return the live elapsed uptime formatted as ``HH:MM:SS``."""
        return self.uptime_str

    def get_status_snapshot(self) -> dict[str, Any]:
        """Return a thread-safe snapshot of the stream's current state."""
        with self._lock:
            status = self._status
            live_since = self._live_since
            pid = (
                self._process.pid
                if self._process is not None and self._process.poll() is None
                else None
            )
            restart_count = self._restart_count
            last_error = self._last_error

        elapsed = (
            max(0.0, time.monotonic() - live_since)
            if status == STATUS_LIVE and live_since is not None
            else 0.0
        )
        return {
            "stream_id": self.stream_id,
            "name": self.name,
            "status": status,
            "uptime": format_uptime(elapsed),
            "uptime_seconds": elapsed,
            "pid": pid,
            "restart_count": restart_count,
            "last_error": last_error,
            "loop": self.loop,
            "audio_gain_db": self.audio_gain_db,
            "output_resolution": self.stream_output_resolution,
            "output_fps": self.stream_output_fps,
            "video_bitrate": self.video_bitrate,
        }

    def build_command(self, ffmpeg_path: str) -> list[str]:
        """Build the exact FFmpeg command arguments for this stream.

        - Preserves zero-CPU ``-c copy`` when ``stream_output_resolution`` is
          ``Source (Original)``, ``stream_output_fps`` is ``Source``, global mode is
          Direct Stream Copy, and audio gain is 0 dB.
        - Applies per-stream ``-vf scale=W:H`` and/or ``-r <fps>`` with the
          configured encoder whenever custom resolution/FPS or Custom Re-Encode is set.
        """
        target_url = f"{self.rtmp_url.rstrip('/')}/{self.stream_key.lstrip('/')}"
        cmd = [ffmpeg_path, "-re"]
        if self.loop:
            cmd.extend(["-stream_loop", "-1"])
        cmd.extend(["-i", self.video_path])

        rounded_gain = round(self.audio_gain_db, 1)
        per_stream_dims = parse_resolution_dimensions(self.stream_output_resolution)
        target_fps = parse_fps_value(self.stream_output_fps)
        has_custom_fps = target_fps is not None
        global_reencode = "re-encode" in (self.streaming_mode or "").lower()
        needs_video_reencode = (
            per_stream_dims is not None
            or has_custom_fps
            or global_reencode
            or self.bitrate_customized
        )

        if needs_video_reencode:
            vf_filters: list[str] = []
            if target_fps is not None:
                vf_filters.append(f"fps={target_fps}")
            if per_stream_dims is not None:
                vf_filters.append(f"scale={per_stream_dims[0]}:{per_stream_dims[1]},setsar=1")
            elif global_reencode:
                width, height = parse_resolution(self.output_resolution)
                vf_filters.append(f"scale={width}:{height},setsar=1")

            if vf_filters:
                cmd.extend(["-vf", ",".join(vf_filters)])

            if target_fps is not None:
                cmd.extend(["-r", str(target_fps)])

            hw = (self.hardware_accel or "Auto").strip().lower()
            if hw == "cpu only":
                encoder = "libx264"
            elif "nvenc" in hw:
                encoder = "h264_nvenc"
            elif "qsv" in hw:
                encoder = "h264_qsv"
            else:
                encoder = self.video_encoder
            cmd.extend(["-c:v", encoder])
            if encoder == "libx264":
                cmd.extend(["-preset", "veryfast"])
            cmd.extend(
                [
                    "-b:v",
                    self.video_bitrate,
                    "-maxrate",
                    self.video_bitrate,
                    "-bufsize",
                    _compute_bufsize(self.video_bitrate),
                    "-pix_fmt",
                    "yuv420p",
                    "-force_key_frames",
                    f"expr:gte(t,n_forced*{self.keyframe_interval})",
                    "-c:a",
                    "aac",
                    "-b:a",
                    self.audio_bitrate,
                    "-ar",
                    str(self.audio_sample_rate),
                ]
            )
            if rounded_gain != 0.0:
                cmd.extend(["-af", f"volume={rounded_gain:g}dB"])
        elif rounded_gain != 0.0:
            gain_str = f"{rounded_gain:g}dB"
            cmd.extend(
                [
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    self.audio_bitrate,
                ]
            )
            if self.audio_sample_rate != 44100:
                cmd.extend(["-ar", str(self.audio_sample_rate)])
            cmd.extend(["-af", f"volume={gain_str}"])
        else:
            cmd.extend(["-c", "copy"])

        cmd.extend(["-f", "flv", target_url])
        return cmd

    def _notify_status(self, new_status: str) -> None:
        if self._on_status_change is not None:
            try:
                self._on_status_change(self.stream_id, new_status)
            except Exception:
                logger.exception(
                    "Status callback failed for stream '%s'", self.stream_id
                )

    def _set_status(self, new_status: str) -> None:
        changed = False
        with self._lock:
            if self._status != new_status:
                self._status = new_status
                changed = True
        if changed:
            self._notify_status(new_status)

    def _redact_diagnostics(self, line: str) -> str:
        """Keep FFmpeg destination URLs and stream keys out of shared diagnostics."""
        line = re.sub(r"rtmps?://\S+", "[redacted destination]", line, flags=re.I)
        key = self.stream_key.lstrip("/")
        return line.replace(key, "[redacted key]") if key else line

    def _drain_stderr(self, proc: subprocess.Popen[str]) -> None:
        """Continuously drain FFmpeg stderr so the pipe buffer never blocks."""
        if proc.stderr is None:
            return
        try:
            for line in proc.stderr:
                stripped = line.strip()
                if stripped:
                    with self._lock:
                        self._stderr_tail.append(self._redact_diagnostics(stripped))
        except (OSError, ValueError):
            pass
        finally:
            try:
                proc.stderr.close()
            except OSError:
                pass

    def start(self) -> None:
        """Start the stream and its background auto-restart watchdog thread."""
        ffmpeg_path = get_ffmpeg_path()
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._last_error = None
            self._restart_count = 0
            self._stderr_tail.clear()
            self._thread = threading.Thread(
                target=self._watchdog_loop,
                args=(ffmpeg_path,),
                name=f"StreamWatchdog-{self.stream_id}",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Stop the watchdog and forcefully terminate any running FFmpeg process."""
        self._stop_event.set()
        with self._lock:
            proc = self._process
            self._process = None
            self._live_since = None
            thread = self._thread

        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError as exc:
                logger.warning(
                    "Error killing FFmpeg process for stream '%s': %s",
                    self.stream_id,
                    exc,
                )
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                logger.warning(
                    "Timed out waiting for FFmpeg process exit on stream '%s'",
                    self.stream_id,
                )

        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5.0)

        self._set_status(STATUS_OFFLINE)

    def _spawn_process(self, cmd: list[str]) -> subprocess.Popen[str] | None:
        """Spawn FFmpeg with zero-window creation flags on Windows."""
        creationflags = (
            subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )
        with self._lock:
            if self._stop_event.is_set():
                return None
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            self._process = proc
            self._live_since = time.monotonic()
            status_changed = self._status != STATUS_LIVE
            self._status = STATUS_LIVE
            self._stderr_tail.clear()

        if status_changed:
            self._notify_status(STATUS_LIVE)

        stderr_thread = threading.Thread(
            target=self._drain_stderr,
            args=(proc,),
            name=f"StreamStderr-{self.stream_id}",
            daemon=True,
        )
        stderr_thread.start()
        return proc

    def _watchdog_loop(self, initial_ffmpeg_path: str) -> None:
        ffmpeg_path = initial_ffmpeg_path

        while not self._stop_event.is_set():
            try:
                ffmpeg_path = get_ffmpeg_path()
                cmd = self.build_command(ffmpeg_path)
                proc = self._spawn_process(cmd)
            except (OSError, FileNotFoundError) as exc:
                with self._lock:
                    self._last_error = str(exc)
                    self._live_since = None
                logger.error(
                    "Failed to start stream '%s': %s", self.stream_id, exc
                )
                if self._stop_event.is_set():
                    break
                self._set_status(STATUS_RECONNECTING)
                if self._stop_event.wait(timeout=self.restart_delay):
                    break
                with self._lock:
                    self._restart_count += 1
                continue

            if proc is None:
                break

            logger.info(
                "Stream '%s' is LIVE (PID %s, loop=%s).",
                self.stream_id,
                proc.pid,
                self.loop,
            )

            returncode = proc.wait()

            with self._lock:
                if self._process is proc:
                    self._process = None
                self._live_since = None
                tail = list(self._stderr_tail)

            if self._stop_event.is_set():
                logger.info("Stream '%s' stopped by user.", self.stream_id)
                break

            if not self.loop and returncode == 0:
                logger.info(
                    "Stream '%s' finished playing (loop disabled).",
                    self.stream_id,
                )
                break

            error_detail = tail[-1] if tail else f"exit code {returncode}"
            with self._lock:
                self._last_error = f"FFmpeg exited ({error_detail})"

            if not self.watchdog_enabled:
                logger.warning(
                    "Stream '%s' exited (%s). Auto-reconnect watchdog is disabled.",
                    self.stream_id,
                    error_detail,
                )
                break

            with self._lock:
                self._restart_count += 1

            logger.warning(
                "Stream '%s' exited unexpectedly (%s). Restarting in %.1fs...",
                self.stream_id,
                error_detail,
                self.restart_delay,
            )
            self._set_status(STATUS_RECONNECTING)

            if self._stop_event.wait(timeout=self.restart_delay):
                break

        with self._lock:
            self._live_since = None
        self._set_status(STATUS_OFFLINE)


class StreamManager:
    """Coordinates multiple simultaneous ``StreamWorker`` instances."""

    def __init__(
        self,
        on_status_change: Callable[[str, str], None] | None = None,
        global_settings: dict[str, Any] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._workers: dict[str, StreamWorker] = {}
        self._on_status_change = on_status_change
        self._global_settings: dict[str, Any] = dict(global_settings or {})

    def update_global_settings(self, settings: dict[str, Any]) -> None:
        """Store updated global settings and propagate live watchdog options."""
        with self._lock:
            self._global_settings = dict(settings)
            for worker in self._workers.values():
                worker.watchdog_enabled = bool(
                    settings.get("watchdog_enabled", worker.watchdog_enabled)
                )
                worker.restart_delay = float(
                    settings.get("restart_delay", worker.restart_delay)
                )

    def add_stream(
        self,
        stream_id: str,
        video_path: str,
        rtmp_url: str,
        stream_key: str,
        loop: bool = True,
        name: str = "",
        audio_gain_db: float = 0.0,
        restart_delay: float | None = None,
        watchdog_enabled: bool | None = None,
        streaming_mode: str | None = None,
        output_resolution: str | None = None,
        stream_output_resolution: str = "Source (Original)",
        stream_output_fps: str = "Source",
        video_bitrate: str | None = None,
        bitrate_customized: bool = False,
        video_encoder: str | None = None,
        keyframe_interval: int | None = None,
        audio_bitrate: str | None = None,
        audio_sample_rate: int | None = None,
        hardware_accel: str | None = None,
    ) -> StreamWorker:
        """Register a new stream worker (stops any existing worker with the same ID)."""
        with self._lock:
            existing = self._workers.get(stream_id)
            if existing is not None:
                existing.stop()
            gs = self._global_settings
            worker = StreamWorker(
                stream_id=stream_id,
                video_path=video_path,
                rtmp_url=rtmp_url,
                stream_key=stream_key,
                loop=loop,
                name=name,
                audio_gain_db=audio_gain_db,
                restart_delay=(
                    restart_delay
                    if restart_delay is not None
                    else float(gs.get("restart_delay", DEFAULT_RESTART_DELAY))
                ),
                watchdog_enabled=(
                    watchdog_enabled
                    if watchdog_enabled is not None
                    else bool(gs.get("watchdog_enabled", True))
                ),
                streaming_mode=streaming_mode
                or gs.get("streaming_mode", DEFAULT_STREAMING_MODE),
                output_resolution=output_resolution
                or gs.get("output_resolution", "1920x1080 (1080p Full HD)"),
                stream_output_resolution=stream_output_resolution or "Source (Original)",
                stream_output_fps=str(stream_output_fps or "Source"),
                video_bitrate=video_bitrate or gs.get("video_bitrate", "6000k"),
                bitrate_customized=bool(bitrate_customized),
                video_encoder=video_encoder or gs.get("video_encoder", "libx264"),
                keyframe_interval=(
                    keyframe_interval
                    if keyframe_interval is not None
                    else int(gs.get("keyframe_interval", 2))
                ),
                audio_bitrate=audio_bitrate or gs.get("audio_bitrate", "128k"),
                audio_sample_rate=(
                    audio_sample_rate
                    if audio_sample_rate is not None
                    else int(gs.get("audio_sample_rate", 44100))
                ),
                hardware_accel=hardware_accel or gs.get("hardware_accel", "Auto"),
                on_status_change=self._on_status_change,
            )
            self._workers[stream_id] = worker
            return worker

    def remove_stream(self, stream_id: str) -> None:
        """Stop (if running) and remove a stream by ID."""
        with self._lock:
            worker = self._workers.pop(stream_id, None)
        if worker is not None:
            worker.stop()

    def get_stream(self, stream_id: str) -> StreamWorker | None:
        with self._lock:
            return self._workers.get(stream_id)

    def start_stream(self, stream_id: str) -> None:
        """Start a registered stream by ID."""
        with self._lock:
            worker = self._workers.get(stream_id)
        if worker is None:
            raise KeyError(f"Unknown stream ID: '{stream_id}'")
        worker.start()

    def stop_stream(self, stream_id: str) -> None:
        """Stop a registered stream by ID."""
        with self._lock:
            worker = self._workers.get(stream_id)
        if worker is not None:
            worker.stop()

    def start_all_streams(self) -> None:
        """Start all registered streams."""
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            worker.start()

    def stop_all_streams(self) -> None:
        """Forcefully terminate all running FFmpeg processes on shutdown."""
        with self._lock:
            workers = list(self._workers.values())

        # Signal all workers to stop first so none enter a reconnect cycle.
        for worker in workers:
            worker._stop_event.set()

        for worker in workers:
            worker.stop()

    def get_stream_status(self, stream_id: str) -> dict[str, Any] | None:
        with self._lock:
            worker = self._workers.get(stream_id)
        return worker.get_status_snapshot() if worker is not None else None

    def get_all_statuses(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            workers = list(self._workers.items())
        return {sid: worker.get_status_snapshot() for sid, worker in workers}

    def active_count(self) -> int:
        """Return the count of streams currently LIVE or RECONNECTING."""
        with self._lock:
            workers = list(self._workers.values())
        return sum(
            1
            for worker in workers
            if worker.status in (STATUS_LIVE, STATUS_RECONNECTING)
        )
