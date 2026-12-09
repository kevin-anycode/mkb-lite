# Publish the lite repository to GitHub and/or Gitee.
#
# Usage (from the repository root):
#   powershell -ExecutionPolicy Bypass -File scripts\publish.ps1 `
#       -GitHubUrl https://github.com/<you>/mkb-lite.git `
#       -GiteeUrl  https://gitee.com/<you>/mkb-lite.git
#
# What it does:
#   1. Refuses to run with uncommitted changes or on a detached HEAD.
#   2. Verifies the release-critical files exist (LICENSE, README, NOTICE).
#   3. Adds/updates the `github` / `gitee` remotes and pushes `main` plus tags.
#
# It never force-pushes. Pass -Force to allow `--force-with-lease` on remotes
# that already have history (only use this on a repository you just created).

[CmdletBinding()]
param(
  [string]$GitHubUrl = "",
  [string]$GiteeUrl = "",
  [switch]$Force,
  [switch]$DryRun
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Message) {
  Write-Host "[publish] $Message" -ForegroundColor Cyan
}

function Fail([string]$Message) {
  Write-Host "[publish] ERROR: $Message" -ForegroundColor Red
  exit 1
}

$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
  if (-not (Test-Path ".git")) {
    Fail "run this script from a git checkout of the lite repository"
  }

  $branch = (& git rev-parse --abbrev-ref HEAD).Trim()
  if ($branch -ne "main") {
    Fail "current branch is '$branch', expected 'main'"
  }

  $dirty = & git status --porcelain
  if ($dirty) {
    Fail "working tree is not clean; commit or stash your changes first"
  }

  foreach ($required in @("LICENSE", "README.md", "NOTICE")) {
    if (-not (Test-Path $required)) {
      Fail "missing release file: $required"
    }
  }

  if (-not $DryRun) {
    Write-Step "checking for accidental secrets and large files"
    $tracked = & git -c core.quotepath=false ls-files
    $suspicious = $tracked | Where-Object {
      $_ -match "(?i)(\.env$|license\.key$|\.pem$|\.pfx$|id_rsa|credentials\.json$)"
    }
    if ($suspicious) {
      Fail ("suspicious tracked files: " + ($suspicious -join ", "))
    }
    $big = @()
    foreach ($file in $tracked) {
      if (Test-Path $file) {
        $size = (Get-Item $file).Length
        if ($size -gt 5MB) { $big += ("{0} ({1:N1} MB)" -f $file, ($size / 1MB)) }
      }
    }
    if ($big.Count -gt 0) {
      Write-Host "[publish] WARNING: tracked files above 5 MB:" -ForegroundColor Yellow
      $big | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
      Write-Host "[publish] Large files make clones slow; move models/binaries to Releases." -ForegroundColor Yellow
    }
  }

  function Publish-Remote([string]$Name, [string]$Url) {
    if (-not $Url) { return }
    Write-Step "publishing to $Name ($Url)"

    $existing = & git remote
    if ($existing -contains $Name) {
      & git remote set-url $Name $Url
    } else {
      & git remote add $Name $Url
    }
    if ($LASTEXITCODE -ne 0) { Fail "failed to configure remote '$Name'" }

    $refspec = "refs/heads/main:refs/heads/main"
    if ($Force) {
      & git push --force-with-lease $Name $refspec
    } else {
      & git push $Name $refspec
    }
    if ($LASTEXITCODE -ne 0) { Fail "push to $Name failed" }

    & git push $Name --tags
    if ($LASTEXITCODE -ne 0) { Fail "pushing tags to $Name failed" }
  }

  if ($DryRun) {
    Write-Step "dry run; would push:"
    if ($GitHubUrl) { Write-Host "  github -> $GitHubUrl" }
    if ($GiteeUrl)  { Write-Host "  gitee  -> $GiteeUrl" }
    if (-not $GitHubUrl -and -not $GiteeUrl) {
      Write-Host "  (no -GitHubUrl / -GiteeUrl given)"
    }
    return
  }

  if (-not $GitHubUrl -and -not $GiteeUrl) {
    Fail "pass -GitHubUrl and/or -GiteeUrl"
  }

  Publish-Remote "github" $GitHubUrl
  Publish-Remote "gitee" $GiteeUrl

  Write-Step "done. Remember to keep both repositories in sync:"
  Write-Host "  git push github main --tags"
  Write-Host "  git push gitee  main --tags"
}
finally {
  Pop-Location
}
