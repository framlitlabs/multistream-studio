#!/usr/bin/env bash
# Build from the pinned downloads or from the published offline source bundle.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
out=$(realpath -m "${1:-ffmpeg-build}")
prefix="$out/sdk"
src="$out/sources"
mkdir -p "$prefix" "$src" "$out/licenses" "$out/work"
cp "$here"/{build.sh,sources.txt,README.md} "$src/"
cd "$out/work"
while read -r digest name url; do
  archive="$src/$name.tar.gz"
  if [[ -f "$here/$name.tar.gz" ]]; then
    cp "$here/$name.tar.gz" "$archive"
  else
    curl -fsSL --retry 3 "$url" -o "$archive"
  fi
  echo "$digest  $archive" | sha256sum -c -
  mkdir "$name"
  tar -xzf "$archive" --strip-components=1 -C "$name"
done < "$here/sources.txt"

target=x86_64-w64-mingw32
jobs=$(nproc)
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig"
unset PKG_CONFIG_PATH
dpkg-query -W 'gcc-mingw*' 'g++-mingw*' 'mingw-w64*' 'binutils-mingw*' nasm make cmake pkg-config > "$src/toolchain.txt"
(
  cd x264
  ./configure --prefix="$prefix" --host="$target" --cross-prefix="$target-" \
    --enable-static --disable-cli --disable-opencl --disable-avs --disable-lavf --disable-swscale
  make -j"$jobs"
  make install
)
make -C nv-codec-headers PREFIX="$prefix" install
cmake -S libvpl -B vpl-build -DCMAKE_SYSTEM_NAME=Windows \
  -DCMAKE_C_COMPILER="$target-gcc" -DCMAKE_CXX_COMPILER="$target-g++" \
  -DCMAKE_RC_COMPILER="$target-windres" -DCMAKE_SYSTEM_PROCESSOR=x86_64 \
  -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
  -DBUILD_SHARED_LIBS=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build vpl-build -j"$jobs"
# Provide explicit cross paths for the static VPL dispatcher.
cp -r libvpl/api/vpl "$prefix/include/"
cp "$(find vpl-build -name 'libvpl.a' -print -quit)" "$prefix/lib/"
cat > "$PKG_CONFIG_LIBDIR/vpl.pc" <<EOF
Name: vpl
Description: Intel VPL Dispatcher
Version: 2.17
Cflags: -I$prefix/include -I$prefix/include/vpl
Libs: -L$prefix/lib -lvpl -lole32 -lgdi32 -luuid -lsetupapi -ladvapi32 -lstdc++ -lpthread
EOF
cp FFmpeg/COPYING.* FFmpeg/LICENSE.md "$out/licenses/"
cp libvpl/LICENSE "$out/licenses/Intel-VPL.txt"
cp x264/COPYING "$out/licenses/x264-COPYING.txt"
for header in nv-codec-headers/include/ffnvcodec/*.h; do
  sed -n '1,/\*\//p' "$header"
done > "$out/licenses/NVIDIA-headers.txt"
cp "$here/README.md" "$out/licenses/FFmpeg.txt"
cd FFmpeg
./configure --arch=x86_64 --target-os=mingw32 --cross-prefix="$target-" \
  --pkg-config=pkg-config --pkg-config-flags=--static --extra-ldflags=-static \
  --enable-static --disable-shared --disable-debug --disable-doc --disable-ffplay \
  --disable-ffprobe --disable-autodetect --disable-everything --enable-ffmpeg \
  --enable-gpl --enable-version3 --enable-libx264 --enable-libvpl --enable-ffnvcodec \
  --enable-nvenc --enable-schannel --enable-w32threads --enable-network \
  --enable-protocol=file,pipe,tcp,rtmp,rtmps,tls,http,https \
  --enable-indev=lavfi --enable-demuxer=mov,flv,matroska,aac,mp3,wav,h264,hevc,mpegts \
  --enable-muxer=flv,mp4,mov,pcm_s16le,null,rawvideo \
  --enable-decoder=h264,hevc,mpeg4,mjpeg,prores,vp8,vp9,rawvideo,wrapped_avframe,aac,mp3,mp3float,alac,ac3,eac3,opus,flac,vorbis,pcm_s16le,pcm_s24le,pcm_f32le \
  --enable-encoder=libx264,h264_nvenc,h264_qsv,aac,pcm_s16le,rawvideo,wrapped_avframe \
  --enable-parser=h264,hevc,mpeg4video,aac,mpegaudio,ac3,opus,vp9,flac \
  --enable-bsf=aac_adtstoasc,h264_mp4toannexb,hevc_mp4toannexb,extract_extradata \
  --enable-filter=scale,format,fps,setsar,volume,aresample,aformat,anull,null,trim,atrim,transpose,hflip,vflip,rotate,color,testsrc2,sine,anullsrc,split,asplit,setpts,asetpts,crop,pad
for feature in LIBX264_ENCODER H264_NVENC_ENCODER H264_QSV_ENCODER RTMPS_PROTOCOL RTMP_PROTOCOL PCM_S16LE_MUXER; do
  grep -F "#define CONFIG_$feature 1" config_components.h
done
make -j"$jobs" ffmpeg.exe
cp ffmpeg.exe "$out/"
cp config.h config_components.h ffbuild/config.mak "$src/"
"$target-objdump" -p ffmpeg.exe | grep 'DLL Name' | tee "$src/imports.txt"
if grep -Ei 'libwinpthread|libstdc\+\+|libgcc|vpl\.dll' "$src/imports.txt"; then exit 1; fi
sha256sum ffmpeg.exe > "$src/ffmpeg.sha256"
cp "$src/ffmpeg.sha256" "$out/licenses/"
cp -r "$out/licenses" "$src/"
tar -czf "$out/FFmpeg-9.1-Windows-x64-Source.tar.gz" -C "$out" sources
