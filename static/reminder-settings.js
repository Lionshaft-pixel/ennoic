"use strict";
(() => {
  const $ = id => document.getElementById(id);
  if (!$('reminder-preferences')) return;
  let snapshot;
  const feedback = message => { $('reminder-feedback').textContent = message; };
  const timeText = minute => `${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
  const minutes = value => { const [h,m] = value.split(':').map(Number); return h*60+m; };
  function node(tag, text) { const value = document.createElement(tag); if (text) value.textContent = text; return value; }
  function button(text, action) { const value=node('button',text); value.type='button'; value.className='settings-button quiet-button'; value.addEventListener('click',async()=>{ value.disabled=true; try { await action(); } catch(error) { feedback(error.message); } finally { value.disabled=false; } }); return value; }
  async function api(path, body) {
    const response = await fetch('/api/reminders'+path, {method:body === undefined?'GET':'POST', credentials:'same-origin', cache:'no-store', headers:{'Content-Type':'application/json','X-CSRFToken':document.querySelector('meta[name="csrf-token"]').content}, ...(body === undefined?{}:{body:JSON.stringify(body)})});
    const result = await response.json().catch(()=>({error:'Reminder service unavailable.'}));
    if (!response.ok) throw new Error(result.error || 'Request failed. Refresh your sign-in and retry.');
    return result;
  }
  function addBlock(item={days:[0,1,2,3,4,5,6],start:1320,end:480}) {
    const row=node('fieldset'), legend=node('legend','Quiet/busy interval'); row.className='reminder-interval'; row.append(legend);
    for(const [day,name] of ['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].entries()) { const label=node('label',name), input=node('input'); input.type='checkbox'; input.value=String(day); input.checked=item.days.includes(day); label.prepend(input); row.append(label); }
    for(const [name,value] of [['start',item.start],['end',item.end]]) { const label=node('label',name==='start'?' Start ':' End '), input=node('input'); input.type='time'; input.required=true; input.dataset.part=name; input.value=timeText(value); label.append(input); row.append(label); }
    row.append(button('Remove interval',()=>row.remove())); $('reminder-blocks').append(row);
  }
  async function refresh() {
    const data=await api('/settings'); snapshot=data;
    const pref=data.preferences;
    $('reminder-enabled').checked=Boolean(pref.enabled); $('reminder-calls').checked=Boolean(pref.calls_enabled);
    $('reminder-consent').checked=Boolean(pref.calls_enabled && pref.consent_version===data.consent);
    $('reminder-zone').value=pref.zone; $('reminder-time').value=timeText(pref.minute); $('reminder-delay').value=pref.delay_seconds/60;
    $('reminder-busy').value=Math.max(0,Math.ceil((pref.busy_until-Date.now()/1000)/60));
    $('reminder-mode').textContent=`Server mode: ${data.mode}. External delivery: ${data.delivery_approved?'approved':'disabled'}. Server calling: ${data.calls_server_enabled?'enabled':'disabled'}. Calls also require your consent and a capable connected device. Safety policy: ${data.limits.daily} attempts per user per rolling 24 hours; ${data.limits.cooldown/60} minutes between calls.`;
    $('reminder-blocks').replaceChildren(); pref.blocked.forEach(addBlock);
    $('reminder-devices').replaceChildren();
    for(const device of data.devices) { const caps=JSON.parse(device.capabilities), row=node('p',device.revoked?'Revoked device':`Connected device — notifications ${caps.notifications?'allowed':'blocked'}, calling ${caps.calls&&caps.telecom?'ready':'unavailable'}, full screen ${caps.full_screen?'allowed':'notification fallback'}. `); if(!device.revoked) row.append(button('Disconnect / disable calls',async()=>{await api(`/devices/${encodeURIComponent(device.id)}/revoke`,{}); await refresh(); feedback('Device revoked. Calls are disabled.');})); $('reminder-devices').append(row); }
    if(!data.devices.length) $('reminder-devices').append(node('p','No connected reminder device.'));
    $('reminder-tasks').replaceChildren();
    for(const task of data.tasks.filter(task=>task.status==='open'&&task.due_date)) { const row=node('p',`${task.title} — due ${task.due_date} `); row.append(button(task.armed?'Disable reminder':'Arm reminder',async()=>{await api(`/tasks/${encodeURIComponent(task.id)}`,{armed:!task.armed}); await refresh(); feedback('Task reminder updated.');}),button('Schedule a fresh reminder',async()=>{await api(`/tasks/${encodeURIComponent(task.id)}`,{armed:true,snooze_seconds:900});await refresh();feedback('Fresh reminder scheduled at least 15 minutes from now, subject to its date and quiet/busy hours.');})); $('reminder-tasks').append(row); }
    $('reminder-cycles').replaceChildren();
    for(const cycle of data.reminders) { const task=data.tasks.find(t=>t.id===cycle.task_ref), scheduled=new Intl.DateTimeFormat(undefined,{dateStyle:'medium',timeStyle:'short',timeZone:pref.zone}).format(new Date(cycle.remind_at*1000)), row=node('p',`${task?.title||'Unavailable task'} — ${cycle.state}; scheduled ${scheduled} (${pref.zone}). `); if(['planned','notified'].includes(cycle.state)) { row.append(button('Got it',async()=>{await api(`/cycles/${encodeURIComponent(cycle.id)}/ack`,{});await refresh();}),button('Remind later (15 min minimum)',async()=>{await api(`/cycles/${encodeURIComponent(cycle.id)}/snooze`,{seconds:900});await refresh();})); } $('reminder-cycles').append(row); }
  }
  $('reminder-preferences').addEventListener('submit',async event=>{
    event.preventDefault(); const submit=event.submitter; if(submit) submit.disabled=true;
    try {
      if($('reminder-calls').checked&&!$('reminder-consent').checked) throw new Error('Explicit call consent is required.');
      const blocked=[...$('reminder-blocks').children].map(row=>({days:[...row.querySelectorAll('input[type="checkbox"]:checked')].map(input=>Number(input.value)),start:minutes(row.querySelector('[data-part="start"]').value),end:minutes(row.querySelector('[data-part="end"]').value)}));
      const pause=Number($('reminder-busy').value);
      const result=await api('/settings',{enabled:$('reminder-enabled').checked,calls_enabled:$('reminder-calls').checked,consent:$('reminder-consent').checked?snapshot.consent:null,zone:$('reminder-zone').value,minute:minutes($('reminder-time').value),delay_seconds:Math.round(Number($('reminder-delay').value)*60),blocked,busy_until:pause?Math.floor(Date.now()/1000)+pause*60:0});
      await refresh(); feedback(result.message);
    } catch(error) { feedback(error.message); } finally { if(submit) submit.disabled=false; }
  });
  $('reminder-add-block').addEventListener('click',()=>addBlock());
  $('reminder-detect-zone').addEventListener('click',()=>{ $('reminder-zone').value=Intl.DateTimeFormat().resolvedOptions().timeZone; feedback('Time zone filled in. Review and save to apply.'); });
  $('reminder-refresh').addEventListener('click',()=>refresh().catch(error=>feedback(error.message)));
  $('reminder-stop-calls').addEventListener('click',async()=>{try{await api('/calls/off',{});await refresh();feedback('Calls stopped and consent revoked. Normal reminders remain enabled.');}catch(error){feedback('Could not confirm server stop. Disable locally in Ennoic Reminders on Android.');}});
  $('reminder-consent').addEventListener('change',()=>{if(!$('reminder-consent').checked)$('reminder-calls').checked=false;});
  $('reminder-prune').addEventListener('click',async()=>{try{const result=await api('/history/prune',{});await refresh();feedback(`Removed ${result.removed} old reminders. Task call budgets are preserved.`);}catch(error){feedback(error.message);}});
  refresh().catch(error=>feedback(error.message));
})();
