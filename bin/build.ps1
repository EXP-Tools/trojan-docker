$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    docker compose build
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
