$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Path "public/workspace" -Force | Out-Null
foreach ($f in @("index.html","styles.css","app.js","auth.bundle.js","gaz-logo.webp","compliance.js","onboarding.js","monthly-report.js","hod.html","hod.js")) {
    $source = "../../backend/workspace/$f"
    $target = "public/workspace/$f"
    Copy-Item $source $target -ErrorAction Stop
    if ((Get-FileHash $source -Algorithm SHA256).Hash -ne (Get-FileHash $target -Algorithm SHA256).Hash) { throw "Asset encoding or integrity mismatch: $f" }
}
node test.mjs
if ($LASTEXITCODE -ne 0) { exit 1 }