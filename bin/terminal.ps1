$ErrorActionPreference = 'Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
    docker compose exec gateway /bin/bash
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
