const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs/promises'),path=require('node:path'),os=require('node:os');
const {configuration}=require('./build-config.cjs');
const client=()=>({project_info:{project_id:'ennoic-test',project_number:'123456789'},client:[{client_info:{android_client_info:{package_name:'com.ennoic.app'},mobilesdk_app_id:'1:123456789:android:abcdef'},api_key:[{current_key:'AIza'+'x'.repeat(35)}]}]});
test('default build stays disabled without reading Firebase',async()=>{
  const config=await configuration({firebasePath:'missing-file'});
  assert.equal(config.enabled,false);assert.equal(config.code,11);assert.deepEqual(config.values,{});
});
test('private build accepts public matching external registration only',async t=>{
  const temp=await fs.mkdtemp(path.join(os.tmpdir(),'ennoic-build-'));t.after(()=>fs.rm(temp,{recursive:true,force:true}));
  const repository=path.join(temp,'repo');await fs.mkdir(repository);
  const external=path.join(temp,'client.json'),inside=path.join(repository,'client.json');
  const options={ownerPilot:true,repository,firebasePath:external};
  await fs.writeFile(external,JSON.stringify(client()));
  const config=await configuration(options);assert.equal(config.enabled,true);assert.equal(config.code,16);assert.equal(config.version,'0.4.5-reminders-owner-pilot');assert.equal(config.values.project_id,'ennoic-test');
  await fs.writeFile(inside,JSON.stringify(client()));await assert.rejects(configuration({...options,firebasePath:inside}),/outside/);
  await assert.rejects(configuration({...options,firebasePath:'relative.json'}),/external/);
  for(const change of [v=>v.private_key='fixture-server-secret',v=>v.type='service_account',v=>v.project_info.project_id='other-project',v=>v.client[0].client_info.android_client_info.package_name='another.package',v=>v.client[0].api_key[0].current_key='bad',v=>v.project_info.project_number='1<xml>']){
    const value=client();change(value);await fs.writeFile(external,JSON.stringify(value));await assert.rejects(configuration(options));
  }
});
test('release candidate requires the dedicated production Firebase registration',async t=>{
  const temp=await fs.mkdtemp(path.join(os.tmpdir(),'ennoic-build-'));t.after(()=>fs.rm(temp,{recursive:true,force:true}));
  const repository=path.join(temp,'repo');await fs.mkdir(repository);
  const external=path.join(temp,'client.json'),value=client();
  value.project_info.project_id='ennoic-production';
  await fs.writeFile(external,JSON.stringify(value));
  const options={releaseCandidate:true,repository,firebasePath:external};
  const config=await configuration(options);
  assert.equal(config.enabled,true);assert.equal(config.code,17);assert.equal(config.version,'0.5.0-reminders-candidate');assert.equal(config.values.project_id,'ennoic-production');
  value.project_info.project_id='ennoic-test';
  await fs.writeFile(external,JSON.stringify(value));
  await assert.rejects(configuration(options),/ennoic-production/);
});
