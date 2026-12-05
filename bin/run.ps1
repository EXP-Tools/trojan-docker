$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    docker compose up -d --build --wait
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
