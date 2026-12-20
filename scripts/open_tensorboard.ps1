param(
    [Parameter(Mandatory=$true)][string]$EventFile,
    [string]$RuntimeDir = 'D:\model-training-demo\training-qa',
    [ValidateRange(1024,65535)][int]$Port = 6006
)
$ErrorActionPreference = 'Stop'
$pythonPath = Join-Path $RuntimeDir '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) { throw "TensorBoard Python missing: $pythonPath" }
$source = Get-Item -LiteralPath $EventFile
if ($source.PSIsContainer -or $source.Name -notlike 'events.out.tfevents.*') { throw 'Please select an exported TensorBoard event file.' }
$folder = Join-Path $RuntimeDir ('tb-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $folder | Out-Null
Copy-Item -LiteralPath $source.FullName -Destination (Join-Path $folder 'events.out.tfevents.training')
Write-Output "Snapshot: $folder"
Write-Output "http://127.0.0.1:$Port/ (Ctrl+C to stop)"
& $pythonPath -B -m tensorboard.main --host 127.0.0.1 --port $Port --logdir $folder --load_fast=false
if ($LASTEXITCODE) { throw "TensorBoard failed: $LASTEXITCODE" }
