# 발표 PPT를 설치된 PowerPoint로 슬라이드별 PNG로 내보낸다(겹침·넘침 눈 확인용).
# 실행: powershell -File tools/verification/render_deck.ps1  (결과: tools/ai_workspace/render, Git 제외)
$root = Split-Path (Split-Path $PSScriptRoot)
$out = Join-Path $root "tools\ai_workspace\render"
New-Item -ItemType Directory -Force $out | Out-Null
$src = (Get-ChildItem (Join-Path $root "docs\06_presentation_1215\*.pptx") | Where-Object Name -notlike '~$*').FullName
$app = New-Object -ComObject PowerPoint.Application
$deck = $app.Presentations.Open($src, $true, $false, $false)
$deck.Export($out, "PNG", 1280, 720)
$deck.Close()
if ($app.Presentations.Count -eq 0) { $app.Quit() }
Get-ChildItem $out | ForEach-Object { $_.Name }
