$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot\.."
function Assert-HueTasteSuccess {
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE). Deployment activation stopped." }
}
if (!(Test-Path .ci-bootstrap/api.pub) -or !(Test-Path .ci-bootstrap/web.pub)) {
    & .\.venv\Scripts\python.exe deploy/keys.py
    Assert-HueTasteSuccess
}
scp .ci-bootstrap/api.pub .ci-bootstrap/web.pub huetaste:/srv/huetaste/shared/
Assert-HueTasteSuccess
ssh -t huetaste 'cd /srv/huetaste/app/be && git pull --ff-only origin master && sudo bash deploy/install.sh'
Assert-HueTasteSuccess
foreach ($repo in 'HueTaste_be','HueTaste_fe') {
    gh variable set VPS_READY --body true -R "dothanhbao1805/$repo"
    Assert-HueTasteSuccess
    gh workflow run ci-cd.yml --ref master -f operation=deploy -R "dothanhbao1805/$repo"
    Assert-HueTasteSuccess
    Write-Host "https://github.com/dothanhbao1805/$repo/actions"
}
