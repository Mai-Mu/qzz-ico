$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $buildPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $buildPython -PathType Leaf)) {
        py -3.12 -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python 3.12 environment.' }
    }

    & $buildPython -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Could not install build dependencies.' }

    $appSource = Join-Path $PSScriptRoot 'app.py'
    $appIcon = Join-Path $PSScriptRoot 'app_icon.ico'
    $specDirectory = Join-Path $PSScriptRoot 'build'
    $packagingOptions = @(
        '--noconfirm', '--onefile', '--windowed',
        '--name', 'QzzIco',
        '--specpath', $specDirectory,
        '--icon', $appIcon,
        '--add-data', "${appIcon}:.",
        $appSource
    )
    & $buildPython -m PyInstaller @packagingOptions
    if ($LASTEXITCODE -ne 0) { throw 'Could not build QzzIco.exe.' }
}
finally {
    Pop-Location
}
