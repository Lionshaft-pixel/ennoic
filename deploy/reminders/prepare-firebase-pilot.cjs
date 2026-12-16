// Explicit, free IAM preparation only. Never enables billing/APIs or sends FCM.
// Uses the founder's existing Firebase CLI login; never accepts secrets in argv.
const fs=require('node:fs/promises'),path=require('node:path');
const PROJECT='ennoic-test',ACCOUNT='ennoic-owner-pilot';
const EMAIL=`${ACCOUNT}@${PROJECT}.iam.gserviceaccount.com`;
const ROLE=`projects/${PROJECT}/roles/ennoicOwnerPilotSender`;
const PERMISSION='cloudmessaging.messages.create';

function addSenderBinding(original){
  if(!original.etag)throw new Error('POLICY_ETAG_REQUIRED');
  const next=structuredClone(original),member='serviceAccount:'+EMAIL;
  next.bindings ||= [];
  for(const binding of next.bindings){
    if(binding.members?.includes(member) && (binding.role!==ROLE||binding.condition))throw new Error('UNEXPECTED_EXISTING_SENDER_GRANT');
  }
  let binding=next.bindings.find(b=>b.role===ROLE&&!b.condition);
  if(!binding){binding={role:ROLE,members:[]};next.bindings.push(binding);}
  if(!binding.members.includes(member))binding.members.push(member);
  return next;
}

async function main(){
  const args=process.argv.slice(2);
  if(args.some(arg=>arg!=='--apply'))throw new Error('UNKNOWN_OPTION');
  const apply=args.includes('--apply');
  const privateFolder=path.join(process.env.LOCALAPPDATA,'Ennoic/deployments/reminders-20261216/owner-pilot');
  const output=path.join(privateFolder,'fcm-owner-pilot.json');
  // Folder must already have been created and restricted by local preparation.
  if(!(await fs.stat(privateFolder)).isDirectory())throw new Error('PRIVATE_DIRECTORY_REQUIRED');
  const auth=require(path.join(process.env.APPDATA,'npm/node_modules/firebase-tools/lib/auth.js'));
  const account=auth.getGlobalDefaultAccount();
  if(!account)throw new Error('FIREBASE_REAUTH_REQUIRED');
  const token=await auth.getAccessToken(account.tokens.refresh_token,['https://www.googleapis.com/auth/cloud-platform']);
  if(!token.access_token||token.access_token===account.tokens.refresh_token)throw new Error('FIREBASE_REAUTH_REQUIRED');
  async function request(host,resource,method='GET',body){
    if(!['iam.googleapis.com','cloudresourcemanager.googleapis.com','cloudbilling.googleapis.com'].includes(host))throw new Error('UNREVIEWED_GOOGLE_HOST');
    const response=await fetch(`https://${host}/v1/${resource}`,{method,headers:{Authorization:'Bearer '+token.access_token,'Content-Type':'application/json'},
      body:body?JSON.stringify(body):undefined,redirect:'error',signal:AbortSignal.timeout(30000)});
    const value=await response.json();
    if(response.status===401)throw new Error('FIREBASE_REAUTH_REQUIRED');
    return {status:response.status,value};
  }
  const billing=await request('cloudbilling.googleapis.com',`projects/${PROJECT}/billingInfo`);
  if(billing.status!==200||billing.value.billingEnabled)throw new Error('UNLINKED_BILLING_MUST_BE_VERIFIED');
  const permissions=['iam.serviceAccounts.create','iam.serviceAccountKeys.create','iam.roles.create','iam.roles.get','resourcemanager.projects.getIamPolicy','resourcemanager.projects.setIamPolicy'];
  const permission=await request('cloudresourcemanager.googleapis.com',`projects/${PROJECT}:testIamPermissions`,'POST',{permissions});
  if(permission.status!==200||permissions.some(p=>!permission.value.permissions?.includes(p)))throw new Error('IAM_OWNER_ACCESS_REQUIRED');
  let role=await request('iam.googleapis.com',ROLE);
  let sender=await request('iam.googleapis.com',`projects/${PROJECT}/serviceAccounts/${EMAIL}`);
  if(![200,404].includes(role.status)||![200,404].includes(sender.status))throw new Error('IAM_READ_FAILED');
  if(role.status===200&&(role.value.deleted||JSON.stringify([...role.value.includedPermissions].sort())!==JSON.stringify([PERMISSION])))throw new Error('EXISTING_ROLE_SCOPE_MISMATCH');
  if(sender.status===200&&sender.value.disabled)throw new Error('EXISTING_SENDER_DISABLED');
  const policy=await request('cloudresourcemanager.googleapis.com',`projects/${PROJECT}:getIamPolicy`,'POST',{options:{requestedPolicyVersion:3}});
  if(policy.status!==200)throw new Error('POLICY_READ_FAILED');
  addSenderBinding(policy.value); // Validate before any mutation.
  if(!apply){console.log(JSON.stringify({ready:true,operation:'read-only',billing_enabled:false,would_prepare_dedicated_sender:true,permission:PERMISSION,delivery_enabled:false}));return;}
  if(role.status===404){
    role=await request('iam.googleapis.com',`projects/${PROJECT}/roles`,'POST',{roleId:'ennoicOwnerPilotSender',role:{title:'Ennoic owner pilot sender',description:'Device-targeted reminder pilot; no accounts, tasks or billing access.',includedPermissions:[PERMISSION],stage:'GA'}});
    if(role.status!==200)throw new Error('ROLE_CREATE_FAILED_NO_RETRY');
  }
  if(sender.status===404){
    sender=await request('iam.googleapis.com',`projects/${PROJECT}/serviceAccounts`,'POST',{accountId:ACCOUNT,serviceAccount:{displayName:'Ennoic private owner pilot sender'}});
    if(sender.status!==200||sender.value.email!==EMAIL)throw new Error('SENDER_CREATE_FAILED_NO_RETRY');
  }
  // Refresh the policy and preserve concurrent changes using Google's etag.
  const fresh=await request('cloudresourcemanager.googleapis.com',`projects/${PROJECT}:getIamPolicy`,'POST',{options:{requestedPolicyVersion:3}});
  if(fresh.status!==200)throw new Error('POLICY_REFRESH_FAILED');
  const before=addSenderBinding(fresh.value);
  if(JSON.stringify(before)!==JSON.stringify(fresh.value)){
    await fs.writeFile(path.join(privateFolder,'firebase-iam-before.json'),JSON.stringify(fresh.value,null,2),{flag:'wx'});
    const updated=await request('cloudresourcemanager.googleapis.com',`projects/${PROJECT}:setIamPolicy`,'POST',{policy:before,updateMask:'bindings,etag'});
    if(updated.status!==200)throw new Error('POLICY_UPDATE_FAILED_NO_RETRY');
  }
  try{
    const saved=JSON.parse(await fs.readFile(output,'utf8'));
    if(saved.type!=='service_account'||saved.project_id!==PROJECT||saved.client_email!==EMAIL)throw new Error('EXISTING_KEY_MISMATCH');
  }catch(error){
    if(error.code!=='ENOENT')throw error;
    const key=await request('iam.googleapis.com',`projects/${PROJECT}/serviceAccounts/${EMAIL}/keys`,'POST',{privateKeyType:'TYPE_GOOGLE_CREDENTIALS_FILE',keyAlgorithm:'KEY_ALG_RSA_2048'});
    if(key.status!==200)throw new Error('KEY_CREATE_FAILED_NO_RETRY');
    const bytes=Buffer.from(key.value.privateKeyData,'base64'),saved=JSON.parse(bytes.toString('utf8'));
    if(saved.client_email!==EMAIL||saved.project_id!==PROJECT)throw new Error('CREATED_KEY_MISMATCH');
    await fs.writeFile(output,bytes,{flag:'wx',mode:0o600});
    bytes.fill(0);
  }
  console.log(JSON.stringify({prepared:true,dedicated_sender:true,permission:PERMISSION,billing_enabled:false,credential_saved_outside_repository:true,production_deployed:false,delivery_enabled:false}));
}
module.exports={addSenderBinding};
if(require.main===module)main().catch(error=>{
  // Only known fixed error markers may be printed, never API/credential bodies.
  const marker=/^[A-Z_]+$/.test(error.message)?error.message:'SAFE_PREPARATION_STOPPED';
  console.error(marker);process.exitCode=1;
});
