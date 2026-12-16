[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$StageRoot,
  [Parameter(Mandatory=$true)][string]$ExpectedSourceSha
)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
function Read-Json([string]$Path) {
  Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json -AsHashtable
}
function Save-Json([string]$Path,[object]$Object) {
  [IO.File]::WriteAllText($Path,(ConvertTo-Json -InputObject $Object -Depth 75) + "`n",[Text.UTF8Encoding]::new($false))
}
function Digest([string]$Path) {
  (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
}
$stage=(Resolve-Path -LiteralPath $StageRoot -ErrorAction Stop).Path
$runner=(Resolve-Path -LiteralPath $env:RUNNER_TEMP -ErrorAction Stop).Path
if((Split-Path -Parent $stage) -ine $runner -or
   (Split-Path -Leaf $stage) -cne 'fnh-r57-selective-stage') {
  throw 'R57_SHELL_STAGE_NOT_RUNNER_OWNED'
}
if($ExpectedSourceSha -cnotmatch '^[a-f0-9]{40}$'){throw 'R57_SHELL_SOURCE_SHA_BAD'}
$receiptPath=Join-Path $stage 'R57_ISOLATED_BUILD_SOURCE.json'
$receipt=Read-Json $receiptPath
if($receipt.sourceSHA -cne $ExpectedSourceSha -or
   $receipt.status -cne 'ISOLATED_SOURCE_CANDIDATE' -or
   $receipt.shellBinaryStatus -cne 'FROZEN_R40_SOURCE_FIX_NOT_IN_EXE_NO_PROMOTE' -or
   $receipt.installerBoundCodeHashes -cne 'PASS') {
  throw 'R57_SHELL_STAGING_RECEIPT_MISMATCH'
}
$ledger=Read-Json (Join-Path $stage 'SECURITY_SOURCE_DELTA.json')
if($ledger.status -cne 'UNRELEASED_SECURITY_SOURCE_ONLY'){throw 'R57_SHELL_SOURCE_LEDGER_INVALID'}
$entries=@($ledger.files | Where-Object { $_.file -ceq 'windows/standalone/FreeNetHubShell.cs' })
if($entries.Count -ne 1){throw 'R57_SHELL_SOURCE_NOT_PINNED'}
$src=Join-Path $stage 'windows\standalone\FreeNetHubShell.cs'
$srcInfo=Get-Item -LiteralPath $src -ErrorAction Stop
$sourceHash=Digest $src
if($sourceHash -cne [string]$entries[0].sha256 -or
   $srcInfo.Length -ne [int64]$entries[0].bytes) {
  throw 'R57_SHELL_SOURCE_SHA256_MISMATCH'
}
$dir=Join-Path $stage 'windows\standalone'
$exe=Join-Path $dir 'FreeNetHub.exe'
$manifestPath=Join-Path $dir 'MANIFEST.json'
$manifest=Read-Json $manifestPath
$old=@($manifest.files | Where-Object { $_.name -ceq 'FreeNetHub.exe' })
$shellSource=@($manifest.files | Where-Object { $_.name -ceq 'FreeNetHubShell.cs' })
if($old.Count -ne 1 -or $shellSource.Count -ne 1) {
  throw 'R57_SHELL_HISTORICAL_MANIFEST_MALFORMED'
}
$historicHash=Digest $exe
if($historicHash -cne [string]$old[0].sha256 -or
   (Get-Item -LiteralPath $exe).Length -ne [int64]$old[0].bytes) {
  throw 'R57_SHELL_HISTORICAL_EXE_DIGEST_MISMATCH'
}
$csc=@("$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
       "$env:WINDIR\Microsoft.NET\Framework\v4.0.30319\csc.exe") |
  Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
  Select-Object -First 1
if(-not $csc){throw 'R57_NATIVE_NET_FRAMEWORK_CSC_MISSING'}
$icon=Join-Path $dir 'FreeNetHub.ico'
$win32manifest=Join-Path $dir 'FreeNetHubShell.manifest'
if(!(Test-Path -LiteralPath $icon) -or !(Test-Path -LiteralPath $win32manifest)){
  throw 'R57_SHELL_NATIVE_RESOURCES_MISSING'
}
$tempExe=Join-Path $dir 'FreeNetHub_R57_hardened_unreleased.exe'
if(Test-Path -LiteralPath $tempExe){throw 'R57_SHELL_TEMP_BINARY_PREEXISTS'}
try {
  $args=@('/nologo','/target:winexe','/optimize+','/platform:anycpu',
          '/r:System.dll','/r:System.Drawing.dll','/r:System.Windows.Forms.dll',
          ("/win32icon:"+$icon),("/win32manifest:"+$win32manifest),
          ("/out:"+$tempExe),$src)
  & $csc @args
  if($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $tempExe -PathType Leaf)) {
    throw 'R57_SHELL_NATIVE_CSC_BUILD_FAILED'
  }
  $builtHash=Digest $tempExe
  $builtBytes=(Get-Item -LiteralPath $tempExe).Length
  if($builtHash -ceq $historicHash -or $builtBytes -lt 20000) {
    throw 'R57_SHELL_COMPILATION_DID_NOT_REPLACE_OLD_BINARY'
  }
  # Only the disposable R57 staging tree is writable; the immutable R53
  # repository/package identity is never modified or republished.
  Move-Item -LiteralPath $tempExe -Destination $exe -Force -ErrorAction Stop
  if((Digest $exe) -cne $builtHash){throw 'R57_SHELL_STAGED_BINARY_SHA_CHANGED'}
  $old[0].bytes=$builtBytes
  $old[0].sha256=$builtHash
  $old[0].sourceSha256=$builtHash
  $shellSource[0].bytes=[int64]$srcInfo.Length
  $shellSource[0].sha256=$sourceHash
  $shellSource[0].sourceSha256=$sourceHash
  $manifest.version='4.3.13'
  $manifest.state='R57_CI_NATIVE_CSC_HARDENED_SHELL_UNRELEASED'
  $manifest.scope='R57_CI_SOURCE_AND_COMPILED_SHELL_ONLY'
  Save-Json $manifestPath $manifest

  $releasePath=Join-Path $stage 'RELEASE.json'
  $release=Read-Json $releasePath
  if($release.releaseRevision -cne '4.3.13-r57-tailnet-cfon-selective-routing'){
    throw 'R57_SHELL_RELEASE_STAGING_VERSION_WRONG'
  }
  $release.desktopShellSha256=$builtHash
  $release.shellSourceSha256=$sourceHash
  $release.shellPackageManifestSha256=Digest $manifestPath
  $release.shellBinaryStatus='CI_NATIVE_CSC_HARDENED_SHELL_NOT_PUBLIC'
  Save-Json $releasePath $release

  $receipt.shellBinaryStatus='CI_NATIVE_CSC_HARDENED_SHELL_NOT_PUBLIC'
  $receipt.shellSourceSha256=$sourceHash
  $receipt.shellBinarySha256=$builtHash
  $receipt.shellBinaryBytes=$builtBytes
  $receipt.historicalShellSha256=$historicHash
  $receipt.shellPackageManifestSha256=Digest $manifestPath
  $receipt.releaseSha256=Digest $releasePath
  Save-Json $receiptPath $receipt
  Write-Host ('R57_NATIVE_SHELL_COMPILED_PINNED_SOURCE_PASS SHA256='+$builtHash)
} finally {
  if(Test-Path -LiteralPath $tempExe){
    Remove-Item -LiteralPath $tempExe -Force -ErrorAction SilentlyContinue
  }
}
