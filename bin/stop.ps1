$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    docker compose down
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
