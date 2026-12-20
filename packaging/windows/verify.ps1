# Run only in an isolated, disposable Windows CI job.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true') { throw 'Use a disposable Windows runner for installation tests' }

function Test-DesktopLaunch([string]$Binary, [string]$Profile) {
    if (Test-Path -LiteralPath $Profile) { throw 'Expected a clean test profile' }
    $proc = Start-Process -FilePath $Binary -PassThru -WindowStyle Hidden
    try {
        for ($tick = 0; $tick -lt 90; $tick++) {
            if ($proc.HasExited) {throw "Application exited on startup, code $($proc.ExitCode)"}
            if (Test-Path -LiteralPath $Profile) {
                $data = Get-Content -Raw -LiteralPath $Profile | ConvertFrom-Json
                if ($data.streams.Count -ne 2 -or ($data.streams | Where-Object stream_key)) {
                    throw 'Unexpected first-run state'
                }
                Start-Sleep -Seconds 3
                if ($proc.HasExited) {throw 'Application failed after profile creation'}
                Write-Output "Startup passed for $Binary"
                return
            }
            Start-Sleep -Seconds 1
        }
        throw "No first-run profile from $Binary"
    } finally {
        if (!$proc.HasExited) {
            [void]$proc.CloseMainWindow()
            if (!$proc.WaitForExit(5000)) { $proc.Kill($true) }
        }
    }
}

$destination = Join-Path $env:RUNNER_TEMP 'Test installation'
$setup = Start-Process -FilePath '.\release\MultiStreamStudioPro-Setup-3.0.0.exe' -Wait -PassThru -WindowStyle Hidden -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /DIR=""$destination"""
if ($setup.ExitCode -ne 0) { throw "Installer failed with $($setup.ExitCode)" }
$internal = Join-Path $destination '_internal'
$expected = (Get-FileHash -LiteralPath 'media/ffmpeg.exe').Hash
if ((Get-FileHash -LiteralPath "$internal/bin/ffmpeg.exe").Hash -ne $expected) {throw 'Wrong FFmpeg'}
if (!(Test-Path -LiteralPath "$internal/licenses/FFmpeg/COPYING.GPLv3")) {throw 'License missing'}
$extra = Get-ChildItem -LiteralPath $internal -Recurse -File | Where-Object Name -Match 'opencv_videoio_ffmpeg|portaudio.*asio'
if ($extra) {throw 'Extra codecs in package'}

$env:Path = "$env:WINDIR\System32;$env:WINDIR"
$env:PYTHONHOME = $null
$env:PYTHONPATH = $null
Test-DesktopLaunch "$destination\MultiStreamStudioPro.exe" "$env:APPDATA\MultiStream Studio Pro\streams_config.json"
Test-DesktopLaunch '.\release\MultiStreamStudioPro-Portable-3.0.0.exe' '.\release\streams_config.json'
