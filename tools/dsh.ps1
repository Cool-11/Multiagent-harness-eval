# Run the npm DSH CLI with a compatible Node, only for this child process.
$ErrorActionPreference = 'Stop'
$launcher = (Get-Command dsh.cmd -CommandType Application -ErrorAction Stop).Source
$entry = Join-Path (Split-Path $launcher) 'node_modules/@deepseek-ai/dsh/lib/bin.js'
if (-not (Test-Path -LiteralPath $entry -PathType Leaf)) {
    throw 'Cannot locate npm DSH next to dsh.cmd.'
}
$runtime = $null
foreach ($node in (Get-Command node.exe -All -CommandType Application)) {
    $version = [version]((& $node.Source --version).TrimStart('v'))
    if (($version.Major -eq 24 -and $version -ge [version]'24.22.3') -or
        $version -ge [version]'26.13.1') {
        $runtime = $node.Source
        break
    }
}
if (-not $runtime) { throw 'DSH 0.3.0-rc.2 requires Node ^24.22.3 or >=26.13.1 on PATH.' }
$oldPath = $env:PATH
try {
    $env:PATH = (Split-Path $runtime) + [IO.Path]::PathSeparator + $oldPath
    if ($MyInvocation.ExpectingInput) { $input | & $runtime $entry @args }
    else { & $runtime $entry @args }
    $exitCode = $LASTEXITCODE
} finally { $env:PATH = $oldPath }
exit $exitCode
