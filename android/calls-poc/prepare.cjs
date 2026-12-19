// Generate an isolated project; never overwrite normal Android builds or launchers.
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const crypto = require('node:crypto');
async function main() {
  const android = path.resolve(__dirname, '..');
  const base = path.join(android, 'generated');
  const destination = path.join(android, 'work/calls-poc');
  const firebasePath = process.env.ENNOIC_CALLS_POC_GOOGLE_SERVICES || path.join(os.homedir(), 'AppData/Local/Ennoic/firebase/google-services.json');
  if (!path.isAbsolute(firebasePath) || !path.relative(path.resolve(android, '..'), firebasePath).startsWith('..' + path.sep)) throw new Error('Firebase configuration must be external to the repository.');
  const compileOnly = process.argv.includes('--compile-only');
  const firebase = compileOnly ? null : JSON.parse(await fs.readFile(firebasePath, 'utf8'));
  const client = firebase?.client.find(item => item.client_info.android_client_info.package_name === 'com.ennoic.app');
  if (!compileOnly && (firebase.project_info.project_id !== 'ennoic-test' || !client)) throw new Error('Expected the ennoic-test Firebase project and com.ennoic.app.');
  await fs.mkdir(destination, {recursive: true});
  for (const file of ['build.gradle', 'settings.gradle', 'gradlew', 'gradlew.bat']) await fs.copyFile(path.join(base, file), path.join(destination, file));
  await fs.cp(path.join(base, 'gradle'), path.join(destination, 'gradle'), {recursive: true});
  await fs.mkdir(path.join(destination, 'app'), {recursive: true});
  await fs.copyFile(path.join(base, 'app/build.gradle'), path.join(destination, 'app/build.gradle'));
  await fs.cp(path.join(base, 'app/src/main'), path.join(destination, 'app/src/main'), {recursive: true});
  await fs.cp(path.join(__dirname, 'baseline-java'), path.join(destination, 'app/src/main/java'), {recursive: true});
  await fs.cp(path.join(__dirname, 'baseline-resources'), path.join(destination, 'app/src/main/res'), {recursive: true});
  await fs.cp(path.join(__dirname, 'java'), path.join(destination, 'app/src/main/java'), {recursive: true});
  await fs.cp(path.join(__dirname, 'resources'), path.join(destination, 'app/src/main/res'), {recursive: true});
  await fs.cp(path.join(__dirname, 'tests'), path.join(destination, 'app/src/test/java'), {recursive: true});
  await fs.writeFile(path.join(destination, 'gradle.properties'), 'android.useAndroidX=true\norg.gradle.jvmargs=-Xmx512m -XX:MaxMetaspaceSize=384m -XX:+UseSerialGC\n');
  const xml = value => String(value).replace(/[<>&"']/g, c => ({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&apos;'}[c]));
  const values = compileOnly ? {} : {google_app_id:client.client_info.mobilesdk_app_id, google_api_key:client.api_key[0].current_key,
    gcm_defaultSenderId:firebase.project_info.project_number, project_id:firebase.project_info.project_id};
  await fs.writeFile(path.join(destination, 'app/src/main/res/values/call_firebase.xml'), '<resources>' + Object.entries(values).map(([k,v]) => `<string name="${k}" translatable="false">${xml(v)}</string>`).join('') + '</resources>');
  let gradle = await fs.readFile(path.join(destination, 'app/build.gradle'), 'utf8');
  gradle = gradle.replace(/versionCode \d+/, 'versionCode 10').replace(/versionName "[^"]+"/, 'versionName "0.3.6-call-poc"')
    .replace("dependencies {", "dependencies {\n    implementation 'com.google.firebase:firebase-messaging:26.0.3'\n    testImplementation 'junit:junit:4.13.2'");
  // Java 11 is required by the current stable Firebase client.
  gradle = gradle.replaceAll('JavaVersion.VERSION_1_8', 'JavaVersion.VERSION_11');
  // These pure JVM tests need no Android emulator or large test heap. Bound
  // the fork separately from Gradle on the founder's memory-limited machine.
  gradle += `\ntasks.withType(Test).configureEach {\n    minHeapSize = '32m'\n    maxHeapSize = '128m'\n    maxParallelForks = 1\n    jvmArgs '-XX:MaxMetaspaceSize=128m', '-XX:ReservedCodeCacheSize=48m', '-XX:+UseSerialGC'\n}\n`;
  await fs.writeFile(path.join(destination, 'app/build.gradle'), gradle);
  let manifest = await fs.readFile(path.join(destination, 'app/src/main/AndroidManifest.xml'), 'utf8');
  const permissions = ['INTERNET','POST_NOTIFICATIONS','MANAGE_OWN_CALLS','FOREGROUND_SERVICE','FOREGROUND_SERVICE_PHONE_CALL','USE_FULL_SCREEN_INTENT'];
  manifest = manifest.replace('<application', permissions.map(p => `<uses-permission android:name="android.permission.${p}" />`).join('\n') + '\n<application')
    .replace('android:allowBackup="true"', 'android:allowBackup="false" android:fullBackupContent="@xml/call_poc_backup" android:dataExtractionRules="@xml/call_poc_extraction"')
    .replace('</application>', `
      <meta-data android:name="firebase_messaging_auto_init_enabled" android:value="false" />
      <meta-data android:name="firebase_analytics_collection_enabled" android:value="false" />
      <activity android:name="com.ennoic.app.calls.CallSettingsActivity" android:label="Ennoic Call Test" android:exported="true" android:theme="@android:style/Theme.Material.Light.NoActionBar">
        <intent-filter><action android:name="android.intent.action.MAIN" /><category android:name="android.intent.category.LAUNCHER" /></intent-filter>
      </activity>
      <activity android:name="com.ennoic.app.calls.CallActivity" android:exported="false" android:excludeFromRecents="true" android:theme="@android:style/Theme.Material.Light.NoActionBar" />
      <service android:name="com.ennoic.app.calls.CallPushService" android:exported="false"><intent-filter><action android:name="com.google.firebase.MESSAGING_EVENT" /></intent-filter></service>
      <service android:name="com.ennoic.app.calls.CallConnectionService" android:exported="true" android:permission="android.permission.BIND_TELECOM_CONNECTION_SERVICE"><intent-filter><action android:name="android.telecom.ConnectionService" /></intent-filter></service>
      <service android:name="com.ennoic.app.calls.CallSessionService" android:exported="false" android:foregroundServiceType="phoneCall" />
    </application>`);
  await fs.writeFile(path.join(destination, 'app/src/main/AndroidManifest.xml'), manifest);
  // Public provenance only. No Firebase API key, signing secret or server token.
  const hashes = {};
  for (const file of ['LauncherActivity.java','RootBackState.java','ChannelRecoveryState.java']) hashes[file] = crypto.createHash('sha256').update(await fs.readFile(path.join(__dirname, 'baseline-java/com/ennoic/app', file))).digest('hex');
  await fs.writeFile(path.join(destination, 'baseline-provenance.json'), JSON.stringify({source:'published v0.3.1 native sources; known Back/OAuth issue retained', hashes}, null, 2));
  console.log((compileOnly ? 'COMPILE ONLY, Firebase unconfigured; not a delivery APK. ' : 'Prepared private call-test project. ') + destination);
}
main().catch(() => { console.error('Preparation failed. Check external Firebase configuration and the cached Android base project. No credentials are printed.'); process.exitCode=1; });
