# Remove historical secrets from every commit.
#
# The old plaintext Fernet key and a legacy failsafe state file were committed
# in the past. Deleting them in a new commit does not remove them from history.
# This script rewrites history with git-filter-repo (preferred) or
# git filter-branch (fallback).
#
# This is destructive. It requires a clean working tree, a fresh backup, and a
# coordinated force-push. Rotate the master key and any exposed credentials
# afterwards even if the rewrite succeeds.
#
# Usage:
#   powershell -File scripts\purge_secret_history.ps1 -ConfirmRewrite

param(
    [switch] $ConfirmRewrite,
    [string[]] $Paths = @(
        "security/credentials/.master_key",
        "data/failsafe_state.enc"
    )
)

$ErrorActionPreference = "Stop"

if (-not $ConfirmRewrite) {
    Write-Host "This script rewrites git history. Re-run with -ConfirmRewrite after backing up."
    exit 1
}

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Error "git is required"
    exit 1
}

$dirty = git status --porcelain
if ($dirty) {
    Write-Error "Working tree is not clean. Commit or stash changes before rewriting history."
    exit 1
}

Write-Host "Creating a safety bundle: .git/backup-before-purge.bundle"
git bundle create .git/backup-before-purge.bundle --all

$filterRepo = Get-Command git-filter-repo -ErrorAction SilentlyContinue
if ($filterRepo) {
    Write-Host "Using git-filter-repo"
    $filterArgs = @("filter-repo", "--invert-paths", "--force")
    foreach ($path in $Paths) { $filterArgs += @("--path", $path) }
    & git @filterArgs
    if ($LASTEXITCODE -ne 0) { Write-Error "git filter-repo failed"; exit $LASTEXITCODE }
} else {
    Write-Warning "git-filter-repo not found; falling back to git filter-branch."
    Write-Warning "Install git-filter-repo for a faster, safer rewrite: pip install git-filter-repo"
    $indexFilter = ($Paths | ForEach-Object { "git rm --cached --ignore-unmatch -- '$_'" }) -join "; "
    $env:FILTER_BRANCH_SQUELCH_WARNING = "1"
    git filter-branch --force --index-filter $indexFilter --prune-empty --tag-name-filter cat -- --all
    if ($LASTEXITCODE -ne 0) { Write-Error "git filter-branch failed"; exit $LASTEXITCODE }
    Remove-Item -Recurse -Force .git\refs\original -ErrorAction SilentlyContinue
}

Write-Host ""
Write-Host "History rewritten. Verify:"
foreach ($path in $Paths) {
    Write-Host "  git log --all --oneline -- $path   (should print nothing)"
}

Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. Regenerate the key: python main.py rotate-key"
Write-Host "  2. Re-enroll profiles if the old key was exposed."
Write-Host "  3. Force-push every branch and tag: git push --force --all; git push --force --tags"
Write-Host "  4. Ask collaborators to re-clone; old clones still contain the secret."
