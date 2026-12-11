$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (-not (Test-Path -LiteralPath '.env' -PathType Leaf)) {
        Copy-Item -LiteralPath '.env.example' -Destination '.env'
        throw 'Paste the new @itam_campus_bot token into BOT_TOKEN in .env, then run again.'
    }
    $campusPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $campusPython)) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the Campus Python environment.' }
    }
    & $campusPython -c 'import aiogram, aiohttp_socks, dotenv'
    if ($LASTEXITCODE -ne 0) {
        & $campusPython -m pip install -r requirements/base.txt
        if ($LASTEXITCODE -ne 0) { throw 'Could not install the Campus dependencies.' }
    }
    & $campusPython campus/launch.py
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
