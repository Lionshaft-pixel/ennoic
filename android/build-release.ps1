param(
    [string]$JavaHome = $env:JAVA_HOME,
    [string]$AndroidHome = "$env:LOCALAPPDATA/Android/Sdk"
)
# Run as the Windows user who owns the signing identity. No credentials enter
# Gradle properties, command-line arguments, source control or console output.
$ErrorActionPreference = 'Stop'
$identity = Get-Content (Join-Path $PSScriptRoot 'release-signing.json') -Raw | ConvertFrom-Json
& node -e "require.resolve('@bubblewrap/core', {paths: [process.argv[1]]})" $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw 'Install the pinned Android npm dependencies before building.' }
if (-not $JavaHome) { $JavaHome = "$env:LOCALAPPDATA/EnnoicAndroidToolchain/jdk-17.0.21.1+2" }
$keytool = Join-Path $JavaHome 'bin/keytool.exe'
$tools = Join-Path $AndroidHome 'build-tools/35.0.0'
foreach ($required in @($keytool, "$tools/zipalign.exe", "$tools/apksigner.bat")) {
    if (-not (Test-Path -LiteralPath $required)) { throw 'Install JDK 17 and Android build-tools 35.0.0 first.' }
}
$signingDirectory = "$env:LOCALAPPDATA/Ennoic/signing"
$keyPath = Join-Path $signingDirectory 'ennoic-release.jks'
$passwordPath = Join-Path $signingDirectory 'release-password.dpapi'
if (-not (Test-Path -LiteralPath $signingDirectory)) {
    [void][System.IO.Directory]::CreateDirectory($signingDirectory)
    $acl = Get-Acl -LiteralPath $signingDirectory
    $acl.SetAccessRuleProtection($true, $false)
    $owner = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
    foreach ($sid in @($owner, [System.Security.Principal.SecurityIdentifier]::new('S-1-5-18'))) {
        $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $signingDirectory -AclObject $acl
}
$oldJava = $env:JAVA_HOME
$oldAndroid = $env:ANDROID_HOME
$oldPath = $env:PATH
try {
    $env:JAVA_HOME = $JavaHome
    $env:ANDROID_HOME = $AndroidHome
    $env:PATH = "$JavaHome/bin;$oldPath"
    $keyExists = Test-Path -LiteralPath $keyPath
    $passwordExists = Test-Path -LiteralPath $passwordPath
    if ($keyExists -ne $passwordExists) { throw 'Incomplete signing identity. Recover it; never generate a replacement over existing files.' }
    if (-not $keyExists) { throw 'Restore the pinned release identity and DPAPI credential from secure backup; never generate a replacement.' }
    $secure = ConvertTo-SecureString (Get-Content -LiteralPath $passwordPath -Raw)
    $pointer = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $env:ENNOIC_SIGNING_PASSWORD = [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer) }
    finally { [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
    $certificate = & $keytool '-J-Duser.language=en' -list -keystore $keyPath -alias ennoic-release -storepass:env ENNOIC_SIGNING_PASSWORD
    if ($LASTEXITCODE -ne 0) { throw 'Cannot unlock the existing release identity.' }
    $fingerprint = [regex]::Match(($certificate -join "`n"), '(?:[0-9A-F]{2}:){31}[0-9A-F]{2}').Value
    if (-not $fingerprint -or $fingerprint -cne $identity.certificateSha256 -or $identity.packageId -ne 'com.ennoic.app' -or $identity.alias -ne 'ennoic-release') {
        throw 'Signing identity does not match the pinned release certificate. Review continuity before building.'
    }
    Write-Output "Release certificate SHA256: $fingerprint"
    $env:ENNOIC_ANDROID_RELEASE_KEYSTORE = $keyPath
    Push-Location $PSScriptRoot
    try {
        & node generate-debug.cjs --release
        if ($LASTEXITCODE -ne 0) { throw 'Release project generation failed.' }
        Push-Location (Join-Path $PSScriptRoot 'work/release')
        try {
            & ./gradlew.bat --no-daemon --max-workers=1 '-Dorg.gradle.jvmargs=-Xmx512m -XX:MaxMetaspaceSize=256m -XX:+UseSerialGC' assembleRelease lintRelease testReleaseUnitTest
            if ($LASTEXITCODE -ne 0) { throw 'Android release checks failed.' }
        } finally { Pop-Location }
        $buildDirectory = Join-Path $PSScriptRoot 'build'
        [void][System.IO.Directory]::CreateDirectory($buildDirectory)
        $version = Get-Content release.config.json -Raw | ConvertFrom-Json
        $candidate = Join-Path $buildDirectory ("ennoic-{0}-{1}-{2}-UNVERIFIED.apk" -f $version.appVersion, $version.appVersionCode, (Get-Date -Format 'yyyyMMddHHmmss'))
        if (Test-Path -LiteralPath $candidate) { throw 'Candidate already exists; refusing to overwrite it.' }
        $aligned = Join-Path $PSScriptRoot 'work/release/aligned.apk'
        & "$tools/zipalign.exe" -f -p 4 'work/release/app/build/outputs/apk/release/app-release-unsigned.apk' $aligned
        if ($LASTEXITCODE -ne 0) { throw 'APK alignment failed.' }
        & "$tools/apksigner.bat" sign --ks $keyPath --ks-key-alias ennoic-release --ks-pass env:ENNOIC_SIGNING_PASSWORD --key-pass env:ENNOIC_SIGNING_PASSWORD --out $candidate $aligned
        if ($LASTEXITCODE -ne 0) { throw 'Release signing failed.' }
        & "$tools/apksigner.bat" verify --verbose --print-certs $candidate
        if ($LASTEXITCODE -ne 0) { throw 'APK signature verification failed; do not distribute.' }
        & "$tools/zipalign.exe" -c 4 $candidate
        if ($LASTEXITCODE -ne 0) { throw 'Signed APK alignment verification failed.' }
        $hash = (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash
        Write-Output "UNVERIFIED candidate: $candidate"
        Write-Output "APK SHA256: $hash"
        Write-Output 'Do not publish. Device installation, origin verification, OAuth and payment QA are still required. Back up the signing identity securely.'
    } finally { Pop-Location }
} finally {
    Remove-Item Env:ENNOIC_SIGNING_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:ENNOIC_ANDROID_RELEASE_KEYSTORE -ErrorAction SilentlyContinue
    $env:JAVA_HOME = $oldJava
    $env:ANDROID_HOME = $oldAndroid
    $env:PATH = $oldPath
}
