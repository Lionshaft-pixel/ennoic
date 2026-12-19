param(
    [switch]$OwnerPilot,
    [switch]$ReleaseCandidate,
    [string]$JavaHome = "$env:LOCALAPPDATA/EnnoicAndroidToolchain/jdk-17.0.21.1+2",
    [string]$AndroidHome = "$env:LOCALAPPDATA/Android/Sdk",
    [string]$ReferenceApk = "$PSScriptRoot/../../.codex/worktrees/v031/static/downloads/ennoic-0.3.1.apk"
)
$ErrorActionPreference = 'Stop'
$expectedCertificate = '44e22134ecb5b9b656dcb90cd8ae8f6197469cee8a38d9c61684847244dab753'
$expectedReference = '1c9563f695b17c6d812953056b88bce1d5083c77340f7b92514573c411dec35f'
if (-not (Test-Path -LiteralPath $ReferenceApk)) {
    $worktreeReference = Join-Path $PSScriptRoot '../../../v031/static/downloads/ennoic-0.3.1.apk'
    if (Test-Path -LiteralPath $worktreeReference) { $ReferenceApk = $worktreeReference }
}
$signingDirectory = "$env:LOCALAPPDATA/Ennoic/signing"
$keyPath = Join-Path $signingDirectory 'ennoic-release.jks'
$passwordPath = Join-Path $signingDirectory 'release-password.dpapi'
$tools = "$AndroidHome/build-tools/35.0.0"
foreach ($required in @($keyPath,$passwordPath,$ReferenceApk,"$tools/apksigner.bat","$tools/zipalign.exe","$JavaHome/bin/keytool.exe")) {
    if (-not (Test-Path -LiteralPath $required)) { throw 'Required existing signing/reference/tool file missing; no replacement key will be generated.' }
}
if ((Get-FileHash -LiteralPath $ReferenceApk -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expectedReference) { throw 'Published v0.3.1 reference bytes do not match.' }
$oldJava = $env:JAVA_HOME; $oldAndroid = $env:ANDROID_HOME; $oldPath = $env:PATH
try {
    $env:JAVA_HOME=$JavaHome; $env:ANDROID_HOME=$AndroidHome; $env:PATH="$JavaHome/bin;$oldPath"
    $referenceOutput = & "$tools/apksigner.bat" verify --print-certs $ReferenceApk
    if ($LASTEXITCODE -ne 0 -or (($referenceOutput -join "`n") -notmatch "certificate SHA-256 digest: $expectedCertificate")) { throw 'Published reference signer mismatch.' }
    $secure = ConvertTo-SecureString (Get-Content -LiteralPath $passwordPath -Raw)
    $pointer = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $env:ENNOIC_SIGNING_PASSWORD=[System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    # Windows PowerShell otherwise treats harmless keytool stderr notices as
    # terminating errors. Capture them privately and check the actual exit code.
    $ErrorActionPreference = 'Continue'
    try {
        $keyOutput = & "$JavaHome/bin/keytool.exe" '-J-Duser.language=en' -list -keystore $keyPath -alias ennoic-release -storepass:env ENNOIC_SIGNING_PASSWORD 2>&1
        $keyExit = $LASTEXITCODE
    } finally { $ErrorActionPreference = 'Stop' }
    if ($keyExit -ne 0) { throw 'DPAPI-protected release identity is inaccessible.' }
    $fingerprint = [regex]::Match(($keyOutput -join "`n"), '(?:[0-9A-F]{2}:){31}[0-9A-F]{2}').Value.Replace(':','').ToLowerInvariant()
    if ($fingerprint -ne $expectedCertificate) { throw 'Existing release key does not match v0.3.1.' }
    # Keep signing password out of Gradle entirely; only apksigner needs it later.
    $signingPassword = $env:ENNOIC_SIGNING_PASSWORD
    Remove-Item Env:ENNOIC_SIGNING_PASSWORD
    if ($ReleaseCandidate) { & node "$PSScriptRoot/prepare.cjs" --release-candidate }
    elseif ($OwnerPilot) { & node "$PSScriptRoot/prepare.cjs" --owner-pilot }
    else { & node "$PSScriptRoot/prepare.cjs" }
    if ($LASTEXITCODE -ne 0) { throw 'Private integration preparation failed.' }
    $variant = if ($ReleaseCandidate) { 'reminders-public-candidate' } elseif ($OwnerPilot) { 'reminders-owner-pilot' } else { 'reminders' }
    $version = if ($ReleaseCandidate) { '0.5.0-reminders-candidate' } elseif ($OwnerPilot) { '0.4.5-reminders-owner-pilot' } else { '0.4.0-reminders-disabled' }
    $project = [System.IO.Path]::GetFullPath("$PSScriptRoot/../work/$variant")
    $stamp = Get-Date -Format 'yyyyMMddHHmmss'
    $output = [System.IO.Path]::GetFullPath("$PSScriptRoot/../build/ennoic-$version-PRIVATE-$stamp.apk")
    if (Test-Path -LiteralPath $output) { throw 'Private output already exists. Preserve it before rebuilding.' }
    Push-Location $project
    try {
        $ErrorActionPreference = 'Continue'
        try {
            & ./gradlew.bat --no-daemon --max-workers=1 --no-parallel --console=plain assembleRelease testReleaseUnitTest lintRelease 2>&1 | ForEach-Object { $_.ToString() }
            $gradleExit = $LASTEXITCODE
        } finally { $ErrorActionPreference = 'Stop' }
        if ($gradleExit -ne 0) { throw 'Private Android build/tests/lint failed.' }
    } finally { Pop-Location }
    [void][System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($output))
    & "$tools/zipalign.exe" -f -P 16 4 "$project/app/build/outputs/apk/release/app-release-unsigned.apk" "$project/aligned-private.apk"
    if ($LASTEXITCODE -ne 0) { throw 'Alignment failed.' }
    # Refuse signing if sources were edited while Gradle was running.
    foreach ($source in Get-ChildItem -LiteralPath "$PSScriptRoot/java" -Recurse -File) {
        $relative=$source.FullName.Substring(([System.IO.Path]::GetFullPath("$PSScriptRoot/java")).Length).TrimStart('\','/')
        $copied=Join-Path "$project/app/src/main/java" $relative
        if (-not (Test-Path -LiteralPath $copied) -or (Get-FileHash -LiteralPath $source.FullName).Hash -ne (Get-FileHash -LiteralPath $copied).Hash) { throw 'Native source changed during build. Refusing to sign stale output.' }
    }
    $env:ENNOIC_SIGNING_PASSWORD = $signingPassword
    & "$tools/apksigner.bat" sign --ks $keyPath --ks-key-alias ennoic-release --ks-pass env:ENNOIC_SIGNING_PASSWORD --key-pass env:ENNOIC_SIGNING_PASSWORD --out $output "$project/aligned-private.apk"
    if ($LASTEXITCODE -ne 0) { throw 'Release signing failed.' }
    $verifyOutput = & "$tools/apksigner.bat" verify --verbose --print-certs $output
    if ($LASTEXITCODE -ne 0 -or (($verifyOutput -join "`n") -notmatch "certificate SHA-256 digest: $expectedCertificate")) { throw 'Private APK signer verification failed.' }
    & "$tools/zipalign.exe" -c -P 16 4 $output
    if ($LASTEXITCODE -ne 0) { throw 'Signed alignment failed.' }
    Write-Output "PRIVATE, device acceptance pending: $output"
    Write-Output "SHA256: $((Get-FileHash -LiteralPath $output -Algorithm SHA256).Hash)"
    Write-Output "Release certificate matches published v0.3.1: $expectedCertificate"
} finally {
    Remove-Item Env:ENNOIC_SIGNING_PASSWORD -ErrorAction SilentlyContinue
    $signingPassword=$null; $secure=$null
    $env:JAVA_HOME=$oldJava; $env:ANDROID_HOME=$oldAndroid; $env:PATH=$oldPath
}
