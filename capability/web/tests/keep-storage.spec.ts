import {test,expect,type Page} from '@playwright/test';

const name='AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF';
const model={card_id:'c'.repeat(64),name,format:'gguf',size_bytes:Math.floor(36.9*1024**3),workloads:['text'],download_support:'ready',complete_file_map:true};
const folder={location_id:'folder_nas',label:'My NAS',purpose:'private',reachable:true};
const empty={copies:[],jobs:[],next_offset:null,openface_swarm:false};
async function review(page:Page,locationId?:string,free=40999964672,managed=true){
  await page.addInitScript(()=>Object.defineProperty(crypto,'randomUUID',{value:undefined,configurable:true}));
  const starts:unknown[]=[];
  await page.route('**/api/**',r=>{
    const action=new URL(r.request().url()).pathname.split('/api/')[1];
    let json:unknown={results:[],sources:[],jobs:[],total:0,next_offset:null};
    if(action==='library')json=managed?
      {...empty,sovereign_find:'sovereign.find.v1',locations:[folder],default_location_id:folder.location_id,models:[]}:
      {...empty,host_kind:'sovereign',library:{available:true,path:'/Volumes/NAS/My Library',previous:[]}};
    if(action==='desktop-find-page')json={...empty,library:{available:true}};
    if(action==='desktop-search')json={catalog_id:'b'.repeat(64),results:[model],total:1,next_offset:null};
    if(action==='desktop-plan')json={kind:'receive',plan_id:'a'.repeat(64),name,size_bytes:model.size_bytes,location_id:locationId,free_bytes:free,required_free_bytes:41629981320,expires_at:9999999999};
    if(action==='desktop-start')starts.push(r.request().postDataJSON());
    return r.fulfill({json});
  });
  await page.goto('/');
  if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
  await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog).not.toContainText('Check Activity');
  await expect(dialog).not.toContainText('Free space on this computer');
  return {dialog,starts,start:dialog.getByRole('button',{name:'Start download'})};
}

test('Keep a copy on an older host never silently uses internal storage',async({page})=>{
  const {dialog,starts,start}=await review(page);
  await expect(dialog).toContainText('Update Skulk on your Library computer');
  await expect(dialog).not.toContainText('41.0 GB');
  await expect(start).toBeDisabled();
  expect(starts).toEqual([]);
});
test('Keep a copy on a remote dashboard shows the selected storage and submits only after confirmation',async({page})=>{
  const {dialog,starts,start}=await review(page,folder.location_id,Math.floor(2.2*1024**4));
  await expect(dialog).toContainText('My NAS');
  await expect(dialog).toContainText('2.4 TB');
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  expect(starts).toEqual([]);
  await start.click();
  await expect.poll(()=>starts.length).toBe(1);
  await expect(page.getByText('Saving to your Library folder “My NAS”. You can close this page.')).toBeVisible();
  await expect(page.getByText(/saving your copy on the model store host/i)).toHaveCount(0);
  expect(starts[0]).toMatchObject({operation_id:expect.stringMatching(/^[0-9a-f-]{36}$/),confirmed:true});
});
test('Keep a copy blocks a different destination even if space is plentiful',async({page})=>{
  const {dialog,start}=await review(page,'device',2*1024**4);
  await expect(dialog).toContainText('Library location changed');
  await expect(start).toBeDisabled();
});
for(const managed of [true,false]){
  test((managed?'managed':'standalone')+' low space gives a single explanation without sending users to Activity',async({page})=>{
    const {dialog,starts,start}=await review(page,managed?folder.location_id:undefined,40999964672,managed);
    await expect(dialog).toContainText(managed?'My NAS':'/Volumes/NAS/My Library');
    await expect(dialog).toContainText('41.6 GB');
    await expect(dialog).toContainText('41.0 GB');
    await expect(dialog).toContainText('No download has started.');
    await expect(dialog).not.toContainText('could not be completed');
    await expect(start).toBeDisabled();
    expect(starts).toEqual([]);
  });
}

for(const managed of [true,false]){
  test((managed?'managed':'standalone')+' Keep a copy shows progress and a visible failure for a signed listing',async({page})=>{
    const actions:string[]=[];
    let finish!:()=>void;
    const waiting=new Promise<void>(done=>{finish=done;});
    await page.route('**/api/**',async r=>{
      const action=new URL(r.request().url()).pathname.split('/api/')[1];
      let json:unknown={results:[],sources:[],jobs:[],total:0,next_offset:null};
      if(action==='library')json=managed?
        {...empty,sovereign_find:'sovereign.find.v1',locations:[folder],default_location_id:folder.location_id,models:[]}:
        {...empty,host_kind:'sovereign',library:{available:true,path:'/Volumes/NAS/My Library',previous:[]}};
      if(action==='desktop-find-page')json={...empty,library:{available:true}};
      if(action==='desktop-search')json={catalog_id:'b'.repeat(64),results:[{...model,format:'mlx',name:'LFM3 VL 2B MLX 4bit',complete_file_map:false,file_list:'huggingface'}],total:1,next_offset:null};
      if(action==='desktop-start')actions.push('start');
      if(action==='desktop-plan'){
        actions.push('review');await waiting;
        return r.fulfill({status:409,json:{error:'hub_file_changed'}});
      }
      return r.fulfill({json});
    });
    await page.goto('/');
    if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
    const keep=page.getByRole('button',{name:'Keep a copy',exact:true});
    await keep.click();
    const dialog=page.getByRole('dialog');
    await expect(dialog).toContainText('Checking files and storage');
    await dialog.getByRole('button',{name:'Close',exact:true}).click();
    await expect(dialog).toHaveCount(0);
    await keep.click();
    await expect(dialog).toContainText('Checking files and storage');
    finish();
    await expect(dialog.getByRole('alert')).toContainText('files don’t match');
    await expect(dialog).toContainText('No download has started');
    await expect(dialog).not.toContainText('Check Activity');
    expect(actions).toEqual(['review','review']);
  });
}

for(const managed of [false,true])test((managed?'managed':'standalone')+' compares exact bytes on the Library drive at the reserve boundary',async({page})=>{
  const required=41629981320;
  const {start,dialog}=await review(page,managed?folder.location_id:undefined,required-1,managed);
  await expect(start).toBeDisabled();
  await expect(dialog).toContainText('Free up 1 B more');
  await page.unrouteAll({behavior:'wait'});
  const exact=await review(page,managed?folder.location_id:undefined,required,managed);
  await expect(exact.start).toBeEnabled();
});
