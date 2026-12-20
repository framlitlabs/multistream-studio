"""Check the isolated FFmpeg build with synthetic media and local files only."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tarfile

os.environ["OPENCV_VIDEOIO_PRIORITY_FFMPEG"] = "0"
sys.path.insert(0, str(Path.cwd()))
from multistream.stream_engine import StreamWorker
from multistream.utils import get_ffmpeg_path

binary = get_ffmpeg_path()
expected = Path("media/licenses/ffmpeg.sha256").read_text().split()[0]
assert hashlib.sha256(Path(binary).read_bytes()).hexdigest() == expected
with tarfile.open("media/FFmpeg-9.1-Windows-x64-Source.tar.gz") as bundle:
    assert bundle.extractfile("sources/ffmpeg.sha256").read().decode().split()[0] == expected
    for line in bundle.extractfile("sources/sources.txt").read().decode().splitlines():
        digest, component, _ = line.split()
        archive = bundle.extractfile(f"sources/{component}.tar.gz")
        assert hashlib.file_digest(archive, "sha256").hexdigest() == digest

def ffmpeg(*args):
    return subprocess.run([binary, "-hide_banner", "-loglevel", "error", *args],
                          stdout=subprocess.PIPE, check=True, timeout=45).stdout

encoders = ffmpeg("-encoders")
for encoder in [b"libx264", b"h264_nvenc", b"h264_qsv", b"aac"]:
    assert encoder in encoders, encoder
assert b"rtmps" in ffmpeg("-protocols")
assert b"GNU General Public License" in ffmpeg("-L")
ffmpeg("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30", "-f", "lavfi", "-i",
       "sine=frequency=440:sample_rate=44100", "-t", "2", "-c:v", "libx264",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "demo.mp4")
for mode, options in [("copy", {}), ("gain", {"audio_gain_db": -3}),
                      ("encode", {"stream_output_fps": "24 fps",
                                  "stream_output_resolution": "480p (854x480)"})]:
    worker = StreamWorker("sample", "demo.mp4", "rtmp://example.invalid", "test", loop=False, **options)
    args = worker.build_command(binary)[1:-1]
    result = mode + ".flv"
    ffmpeg(*args, result)
    assert Path(result).stat().st_size > 1000
    assert len(ffmpeg("-i", result, "-vn", "-ac", "2", "-ar", "44100", "-f", "s16le", "pipe:1")) > 100000
print("FFmpeg copy, gain, transcode and metering checks passed")
