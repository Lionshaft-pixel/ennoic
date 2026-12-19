// Separate integration variant. Never rewrites the private POC or its APK.
const fs=require('node:fs/promises'),path=require('node:path');
const {configuration}=require('./build-config.cjs');
async function main(){
  const args=process.argv.slice(2);
  if(args.some(arg=>arg!=='--owner-pilot'&&arg!=='--release-candidate'))throw new Error('Unknown build option.');
  const android=path.resolve(__dirname,'..'),base=path.join(android,'generated');
  const config=await configuration({ownerPilot:args.includes('--owner-pilot'),releaseCandidate:args.includes('--release-candidate'),repository:path.join(android,'..'),
    firebasePath:process.env.ENNOIC_REMINDER_GOOGLE_SERVICES||path.join(process.env.LOCALAPPDATA||'','Ennoic/firebase/google-services.json')});
  const destination=path.join(android,'work',config.directory);
  // The default remains compile-disabled. The explicit private build reuses only
  // Firebase's public Android registration, never the staging server credential.
  await fs.mkdir(path.join(destination,'app'),{recursive:true});
  for(const file of ['build.gradle','settings.gradle','gradlew','gradlew.bat'])await fs.copyFile(path.join(base,file),path.join(destination,file));
  await fs.cp(path.join(base,'gradle'),path.join(destination,'gradle'),{recursive:true});
  await fs.cp(path.join(base,'app/src/main'),path.join(destination,'app/src/main'),{recursive:true});
  await fs.cp(path.join(android,'calls-poc/baseline-java'),path.join(destination,'app/src/main/java'),{recursive:true});
  await fs.cp(path.join(android,'calls-poc/baseline-resources'),path.join(destination,'app/src/main/res'),{recursive:true});
  await fs.cp(path.join(__dirname,'java'),path.join(destination,'app/src/main/java'),{recursive:true});
  await fs.cp(path.join(android,'calls-poc/resources'),path.join(destination,'app/src/main/res'),{recursive:true});
  for(const name of ['call_poc_backup.xml','call_poc_extraction.xml']){
    const file=path.join(destination,'app/src/main/res/xml',name);
    await fs.writeFile(file,(await fs.readFile(file,'utf8')).replaceAll('path="call_poc_v1.xml"','path="."'));
  }
  await fs.cp(path.join(__dirname,'tests'),path.join(destination,'app/src/test/java'),{recursive:true});
  const xml=value=>String(value).replace(/[<>&"']/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&apos;'}[c]));
  await fs.writeFile(path.join(destination,'app/src/main/res/values/reminder_firebase.xml'),'<resources>'+Object.entries(config.values).map(([key,value])=>`<string name="${key}" translatable="false">${xml(value)}</string>`).join('')+'</resources>');
  let gradle=await fs.readFile(path.join(base,'app/build.gradle'),'utf8');
  gradle=gradle.replace(/versionCode \d+/,`versionCode ${config.code}`).replace(/versionName "[^"]+"/,`versionName "${config.version}"`)
    .replace('defaultConfig {',`buildFeatures { buildConfig true }\n    defaultConfig {\n        buildConfigField "boolean", "REMINDER_INTEGRATION_ENABLED", "${config.enabled}"\n        buildConfigField "String", "REMINDER_ORIGIN", '"https://ennoic.onrender.com"'`)
    .replaceAll('JavaVersion.VERSION_1_8','JavaVersion.VERSION_11')
    .replace('dependencies {',"dependencies {\n    implementation 'com.google.firebase:firebase-messaging:26.0.3'\n    implementation 'androidx.work:work-runtime:2.11.2'\n    testImplementation 'junit:junit:4.13.2'");
  gradle+='\ntasks.withType(Test).configureEach { minHeapSize="32m"; maxHeapSize="96m"; maxParallelForks=1; jvmArgs "-XX:MaxMetaspaceSize=96m", "-XX:ReservedCodeCacheSize=32m", "-Xss512k", "-XX:ActiveProcessorCount=1", "-XX:CICompilerCount=1", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC" }\n';
  await fs.writeFile(path.join(destination,'app/build.gradle'),gradle);
  await fs.writeFile(path.join(destination,'gradle.properties'),'android.useAndroidX=true\norg.gradle.jvmargs=-Xmx384m -XX:MaxMetaspaceSize=256m -XX:ReservedCodeCacheSize=48m -Xss512k -XX:ActiveProcessorCount=1 -XX:CICompilerCount=1 -XX:TieredStopAtLevel=1 -XX:+UseSerialGC\n');
  let manifest=await fs.readFile(path.join(destination,'app/src/main/AndroidManifest.xml'),'utf8');
  const permissions=['INTERNET','POST_NOTIFICATIONS','MANAGE_OWN_CALLS','FOREGROUND_SERVICE','FOREGROUND_SERVICE_PHONE_CALL','USE_FULL_SCREEN_INTENT'];
  manifest=manifest.replace('<application',permissions.map(p=>`<uses-permission android:name="android.permission.${p}" />`).join('\n')+'\n<application')
    .replace('android:allowBackup="true"','android:allowBackup="false" android:fullBackupContent="@xml/call_poc_backup" android:dataExtractionRules="@xml/call_poc_extraction"')
    .replace('</application>',`
      <meta-data android:name="firebase_messaging_auto_init_enabled" android:value="false" />
      <meta-data android:name="firebase_analytics_collection_enabled" android:value="false" />
      <activity android:name="com.ennoic.app.reminders.CallSettingsActivity" android:label="Ennoic" android:launchMode="singleTask" android:exported="true" android:theme="@android:style/Theme.Material.NoActionBar"><intent-filter><action android:name="android.intent.action.VIEW"/><category android:name="android.intent.category.DEFAULT"/><category android:name="android.intent.category.BROWSABLE"/><data android:scheme="ennoic"/><data android:host="reminders"/><data android:path="/connect"/><data android:path="/finish"/></intent-filter></activity>
      <activity android:name="com.ennoic.app.reminders.CallActivity" android:exported="false" android:excludeFromRecents="true" android:theme="@android:style/Theme.Material.NoActionBar" />
      <activity android:name="com.ennoic.app.reminders.ReminderActionActivity" android:exported="false" android:theme="@android:style/Theme.Material.NoActionBar" />
      <receiver android:name="com.ennoic.app.reminders.TimezoneChangedReceiver" android:exported="false"><intent-filter><action android:name="android.intent.action.TIMEZONE_CHANGED"/></intent-filter></receiver>
      <service android:name="com.ennoic.app.reminders.CallPushService" android:exported="false"><intent-filter><action android:name="com.google.firebase.MESSAGING_EVENT"/></intent-filter></service>
      <service android:name="com.ennoic.app.reminders.CallConnectionService" android:exported="true" android:permission="android.permission.BIND_TELECOM_CONNECTION_SERVICE"><intent-filter><action android:name="android.telecom.ConnectionService"/></intent-filter></service>
      <service android:name="com.ennoic.app.reminders.CallSessionService" android:exported="false" android:foregroundServiceType="phoneCall" />
    </application>`);
  await fs.writeFile(path.join(destination,'app/src/main/AndroidManifest.xml'),manifest);
  console.log(config.directory==='reminders-public-candidate'?'Prepared production Firebase release candidate. Backend delivery gates remain independent.':config.enabled?'Prepared private owner-pilot client. Production authorization and delivery remain independently disabled.':'Prepared disabled reminder integration variant. No Firebase config or credentials read.');
}
main().catch(()=>{console.error('Reminder preparation failed. Check build options and external client configuration. No credentials are printed.');process.exitCode=1;});
