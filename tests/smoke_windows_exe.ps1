# dist의 EXE가 임시 설정으로 실행되어 창을 띄우는지 확인하고, 이 스크립트가 띄운 프로세스만 종료한다.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$version = (Select-String -LiteralPath (Join-Path $root 'src\app.py') -Pattern '^APP_VERSION = "([\d.]+)"').Matches[0].Groups[1].Value
$exe = Join-Path $root "dist\공지모아-Windows-$version.exe"
$appData = $env:APPDATA
$env:APPDATA = Join-Path $root 'build\windows-smoke-profile'
New-Item -ItemType Directory -Path $env:APPDATA -Force | Out-Null
try { $process = Start-Process -FilePath $exe -PassThru } finally { $env:APPDATA = $appData }
try {
    $found = $false
    for ($attempt = 0; $attempt -lt 20 -and -not $found; $attempt++) {
        Start-Sleep -Seconds 1
        if ($process.HasExited) { throw "EXE exited unexpectedly: $($process.ExitCode)" }
        $ids = @($process.Id) + @((Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id)").ProcessId)
        foreach ($candidate in Get-Process -Id $ids -ErrorAction SilentlyContinue) {
            if ((@($candidate.Modules.ModuleName) -like '_core.cp*-win_amd64.pyd') -and $candidate.MainWindowHandle -ne 0) { $found = $true }
        }
    }
    if (-not $found) { throw 'The EXE did not show its window within 20 seconds.' }
    Write-Output 'PASS: the EXE loaded wxPython and showed its window'
} finally {
    if (-not $process.HasExited) { taskkill /T /F /PID $process.Id | Out-Null }
}
