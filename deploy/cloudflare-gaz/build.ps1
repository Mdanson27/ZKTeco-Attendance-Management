$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Path "public/workspace" -Force | Out-Null
foreach ($f in @("index.html","styles.css","app.js","auth.bundle.js","gaz-logo.webp")) {
    Copy-Item "../../backend/workspace/$f" "public/workspace/$f" -ErrorAction Stop
}
node test.mjs
if ($LASTEXITCODE -ne 0) { exit 1 }