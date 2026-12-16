const {test}=require('node:test'),assert=require('node:assert/strict');
const {addSenderBinding}=require('../deploy/reminders/prepare-firebase-pilot.cjs');
const role='projects/ennoic-test/roles/ennoicOwnerPilotSender',member='serviceAccount:ennoic-owner-pilot@ennoic-test.iam.gserviceaccount.com';
test('dedicated sender grant preserves all existing IAM fields, conditions and etag',()=>{
  const original={etag:'concurrency-fixture',version:3,auditConfigs:[{service:'allServices'}],bindings:[{role:'roles/owner',members:['user:owner@example.invalid']},{role:'roles/viewer',members:['serviceAccount:staging@example.invalid'],condition:{title:'existing-condition',expression:'true'}}]};
  const snapshot=structuredClone(original),next=addSenderBinding(original);
  assert.deepEqual(original,snapshot);assert.equal(next.etag,original.etag);assert.deepEqual(next.auditConfigs,original.auditConfigs);assert.deepEqual(next.bindings.slice(0,2),original.bindings);
  assert.deepEqual(next.bindings[2],{role,members:[member]});assert.deepEqual(addSenderBinding(next),next);
});
test('no stale/unversioned IAM overwrite or unexpected broad sender grants',()=>{
  assert.throws(()=>addSenderBinding({bindings:[]}),/ETAG/);
  assert.throws(()=>addSenderBinding({etag:'x',bindings:[{role:'roles/editor',members:[member]}]}),/UNEXPECTED/);
  assert.throws(()=>addSenderBinding({etag:'x',bindings:[{role,members:[member],condition:{expression:'true'}}]}),/UNEXPECTED/);
});
