// Private client configuration only. Never accepts an Admin SDK credential.
const fs = require('node:fs/promises');
const path = require('node:path');

async function configuration({ownerPilot = false, releaseCandidate = false, firebasePath, repository}) {
  if (!ownerPilot && !releaseCandidate) return {enabled:false, directory:'reminders', code:11, version:'0.4.0-reminders-disabled', values:{}};
  if (!firebasePath || !path.isAbsolute(firebasePath)) throw new Error('An external Firebase client configuration is required.');
  const realFile = await fs.realpath(firebasePath), realRepository = await fs.realpath(repository);
  const relative = path.relative(realRepository, realFile);
  if (relative === '' || (!relative.startsWith('..' + path.sep) && !path.isAbsolute(relative))) throw new Error('Firebase client configuration must remain outside the repository.');
  const stat = await fs.stat(realFile);
  if (!stat.isFile() || stat.size > 65536) throw new Error('Invalid Firebase client configuration.');
  const firebase = JSON.parse(await fs.readFile(realFile, 'utf8'));
  if (firebase.private_key || firebase.type === 'service_account') throw new Error('Server credentials are forbidden in Android builds.');
  const client = firebase.client?.find(item => item.client_info?.android_client_info?.package_name === 'com.ennoic.app');
  const info = firebase.project_info;
  const expectedProject = releaseCandidate ? 'ennoic-production' : 'ennoic-test';
  if (info?.project_id !== expectedProject || !/^[a-z][a-z0-9-]{4,62}$/.test(info.project_id || '') || !/^\d+$/.test(info.project_number || '') || !client) {
    throw new Error(`Expected ${expectedProject} / com.ennoic.app registration.`);
  }
  const appId = client.client_info.mobilesdk_app_id, apiKey = client.api_key?.[0]?.current_key;
  if (!new RegExp('^1:' + info.project_number + ':android:[a-f0-9]+$').test(appId || '') || !/^AIza[\w-]{35}$/.test(apiKey || '')) throw new Error('Malformed Firebase Android registration.');
  return {enabled:true, directory:releaseCandidate?'reminders-public-candidate':'reminders-owner-pilot', code:releaseCandidate?17:16, version:releaseCandidate?'0.5.0-reminders-candidate':'0.4.5-reminders-owner-pilot',
    values:{google_app_id:appId, google_api_key:apiKey, gcm_defaultSenderId:info.project_number, project_id:info.project_id}};
}

module.exports = {configuration};
