import {test,expect,type Page} from '@playwright/test';

const device={location_id:'device',label:'This device',purpose:'private',reachable:true,free_bytes:100000000,publisher_key_id:'capture-key'};
const nas={...device,location_id:'folder_nas',label:'Studio NAS',reachable:false};
const saved=Array.from({length:5},(_,i)=>({
  copy_id:String(i+1).repeat(64),manifest_id:'a'.repeat(64),name:'example/Saved-'+(i+1),size_bytes:100,member_count:1,
}));

async function managed(page:Page, count=5, configured=false){
  const writes:string[]=[],offsets:number[]=[];
  const state={available:true,fail:false,access:'local',configured};
  await page.route('**/api/**',route=>{
    const url=new URL(route.request().url()),action=url.pathname.split('/api/')[1];
    const offset=Number(url.searchParams.get('offset'));
    const copies=saved.slice(0,count);
    if(action==='library'){
      offsets.push(offset);
      const models=[{model_id:'example/Model-'+offset,generation_id:'a'.repeat(64),size_bytes:100,verification:'custom'}];
      return route.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:state.configured?[device,nas]:[],
        default_location_id:state.configured?nas.location_id:null,models,copies:[],jobs:[],next_offset:offset===0?4:null}});
    }
    if(action==='library-host')return route.fulfill({json:{state:'ready',name:'studio',storage_access:state.access,revision:3,candidates:[]}});
    if(action==='desktop-find-page')return route.fulfill(state.fail?{status:503,json:{error:'host_unavailable'}}:
      {json:{library:{available:state.available},copy_count:count,copies,jobs:[],next_offset:null}});
    if(action==='desktop-copy-search'){
      const {query}=route.request().postDataJSON();
      return route.fulfill({json:{results:query?[]:copies,total:query?0:count,stored_total:count,next_offset:null}});
    }
    if(['setup','folder-choose','folder-review','folder-setup','storage-default','start','plan'].includes(action))writes.push(action);
    return route.fulfill({json:{}});
  });
  return {writes,offsets,state};
}

test('built-in Library uses the host name and saved count without enrolling storage',async({page})=>{
  const {writes,offsets}=await managed(page);
  await page.goto('/');
  await expect(page.locator('.sk-saved')).toHaveCount(5);
  await expect(page.locator('.sk-guided,.sk-pager button')).toHaveCount(0);
  await page.locator('#library-search').fill('no matches');
  await expect(page.getByText('No saved models match')).toBeVisible();
  await expect(page.locator('.sk-guided')).toHaveCount(0);
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  const card=page.getByRole('article',{name:'Built-in storage'});
  await expect(card).toContainText('studio');
  await expect(card).toContainText('5 models');
  await expect(card).toContainText('Connected');
  await expect(page.getByText('No storage yet')).toHaveCount(0);
  await expect(page.locator('.sk-pager button')).toHaveCount(0);
  expect(offsets.every(value=>value===0)).toBe(true);
  expect(writes).toEqual([]);
});

test('empty managed Library offers Find only after the Find read completes',async({page})=>{
  const {writes}=await managed(page,0);
  let release!:()=>void;
  const delayed=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/api/desktop-find-page',async route=>{await delayed;return route.fallback();});
  await page.goto('/');
  await expect(page.getByRole('button',{name:'Storage',exact:true})).toBeVisible();
  await expect(page.locator('.sk-guided')).toHaveCount(0);
  release();
  await expect(page.getByText('Your Library is empty')).toBeVisible();
  await expect(page.locator('.sk-pager button')).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('unavailable or failed Library does not look empty or connected',async({page})=>{
  const {state}=await managed(page,0);
  state.available=false;
  await page.goto('/');
  await expect(page.getByText(/Sovereign can’t reach your Library/)).toBeVisible();
  await expect(page.locator('.sk-guided')).toHaveCount(0);
  state.fail=true;
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await expect(page.getByText('Status unknown')).toBeVisible();
  await expect(page.getByText('Connected',{exact:true})).toHaveCount(0);
});

test('installed models stay out of the Library with disconnected storage',async({page})=>{
  const {offsets,writes}=await managed(page,5,true);
  await page.goto('/');
  await expect(page.locator('.sk-saved')).toHaveCount(5);
  await expect(page.getByRole('button',{name:'Next models',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await expect(page.locator('.sk-location[data-default=true]')).toContainText('Studio NAS');
  await expect(page.locator('.sk-location[data-default=true]')).toContainText('Unavailable');
  await expect(page.getByRole('article',{name:'Built-in storage'})).toHaveCount(0);
  await expect(page.locator('.sk-pager button')).toHaveCount(0);
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await expect(page.getByText(/Model-0/)).toHaveCount(0);
  expect(offsets).not.toContain(4);
  expect(writes).toEqual([]);
});

for(const configured of [false,true])test('remote storage is visible and read-only, explicit folder '+configured,async({page})=>{
  const {state,writes}=await managed(page,5,configured);
  state.access='read';
  await page.goto('/');
  await expect(page.locator('.sk-saved')).toHaveCount(5);
  await expect(page.getByRole('button',{name:'Back up installed models'})).toHaveCount(0);
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await expect(page.getByText('To change storage, open Sovereign in a browser on studio.')).toBeVisible();
  await expect(page.locator('.sk-storage')).toContainText(configured?'Studio NAS':'Built-in storage');
  await expect(page.getByRole('button',{name:/Add folder or NAS|Use for new copies|Set up Preserve|Use built-in storage/})).toHaveCount(0);
  await expect(page.locator('.sk-pager button')).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('remote first use offers Find without duplicate setup',async({page})=>{
  const {state,writes}=await managed(page,0);
  state.access='read';
  await page.goto('/');
  await expect(page.getByText('Your Library is empty')).toBeVisible();
  await expect(page.getByRole('button',{name:'Find a model'})).toBeVisible();
  await expect(page.locator('.sk-guided')).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('Library host served by another computer has manual setup without a remote dialog',async({page})=>{
  const {state,writes}=await managed(page);
  state.access='manual';
  await page.goto('/');
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await page.getByRole('button',{name:'Add folder or NAS'}).click();
  await expect(page.getByLabel('Folder path')).toBeVisible();
  await expect(page.getByRole('button',{name:'Choose folder'})).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('a change of permission discards an unfinished storage selection',async({page})=>{
  await page.clock.install();
  const {state,writes}=await managed(page);
  state.access='manual';
  await page.goto('/');
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  const add=page.getByRole('button',{name:'Add folder or NAS',exact:true});
  await add.click();
  await page.getByLabel('Folder path').fill('/Volumes/Previous/Library');
  await page.getByLabel('Storage name').fill('Old drive');
  state.access='read';
  await page.clock.fastForward(31000);
  await expect(page.getByText('To change storage, open Sovereign in a browser on studio.')).toBeVisible();
  await expect(page.getByLabel('Folder path')).toHaveCount(0);
  state.access='manual';
  await page.clock.fastForward(31000);
  await add.click();
  await expect(page.getByLabel('Folder path')).toHaveValue('');
  await expect(page.getByLabel('Storage name')).toHaveValue('My backup');
  expect(writes).toEqual([]);
});

test('an unrecognized existing folder warns users to keep the Library intact',async({page})=>{
  const {state,writes}=await managed(page);
  state.access='manual';
  await page.route('**/api/folder-review',route=>route.fulfill({status:409,json:{error:'storage_folder_not_empty'}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await page.getByRole('button',{name:'Add folder or NAS'}).click();
  await page.getByLabel('Folder path').fill('/Volumes/Drive/Library');
  await page.getByRole('button',{name:'Review storage'}).click();
  await expect(page.getByRole('alert')).toContainText('keep it intact');
  await expect(page.getByRole('button',{name:'Use this storage'})).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('older saved copies survive even when also installed and on a later slice',async({page})=>{
  await managed(page,0,true);
  await page.route('**/api/library?offset=*',route=>{
    const offset=Number(new URL(route.request().url()).searchParams.get('offset'));
    const copy={copy_id:'a'.repeat(64),manifest_id:'b'.repeat(64),location_id:'device',model_id:'example/Kept',checked_at:1,size_bytes:99,member_count:1};
    return route.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:[device],default_location_id:'device',
      models:[{model_id:'example/Kept'},{model_id:'example/InstalledOnly'}],jobs:[],copies:offset?[copy]:[],
      public_copies:offset?[]:[{...copy,copy_id:'c'.repeat(64)}],next_offset:offset?null:4}});
  });
  await page.goto('/');
  await expect(page.getByRole('article',{name:'example/Kept'})).toHaveCount(1);
  await expect(page.getByText('Your Library is empty')).toHaveCount(0);
  await expect(page.getByText(/InstalledOnly/)).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Check files'})).toBeEnabled();
  await expect(page.getByRole('button',{name:'Preserve',exact:true})).toHaveCount(0);
});

test('scrolling reveals 100 distinct saved copies, preserves position and resets for search',async({page})=>{
  const {writes}=await managed(page,100,true);
  const pages:number[]=[];
  const rows=Array.from({length:100},(_,index)=>({...saved[0],name:'Example/Model '+String(index+1).padStart(3,'0'),copy_id:String(index+1).padStart(64,'0')}));
  await page.route('**/api/desktop-copy-search',route=>{
    const {query,offset}=route.request().postDataJSON();
    if(!query)pages.push(offset);
    const found=rows.filter(row=>row.name.includes(query));
    const results=found.slice(offset,offset+10);
    if(offset)results.unshift(found[offset-1]);
    return route.fulfill({json:{results,stored_total:100,total:found.length,next_offset:offset+10<found.length?offset+10:null}});
  });
  await page.goto('/');
  const cards=page.locator('.sk-saved h2');
  await expect(cards).toHaveCount(10);
  for(let i=10;i<100;i+=10){
    await cards.last().scrollIntoViewIfNeeded();
    await expect(cards).toHaveCount(i+10);
    expect(await page.evaluate(()=>scrollY)).toBeGreaterThan(0);
  }
  expect(await cards.allTextContents()).toEqual(rows.map(row=>row.name));
  expect(pages.filter(offset=>offset>0)).toEqual([10,20,30,40,50,60,70,80,90]);
  await expect(page.getByRole('button',{name:/Next models|Previous models|More saved models|Preserve/})).toHaveCount(0);
  await page.locator('#library-search').fill('100');
  await expect(cards).toHaveText(['Example/Model 100']);
  await page.locator('#library-search').clear();
  await expect(cards).toHaveCount(10);
  expect(writes).toEqual([]);
});

test('a failed scroll preserves the list until an explicit retry',async({page})=>{
  await managed(page);
  let fail=true;
  await page.route('**/api/desktop-copy-search',route=>{
    const {offset}=route.request().postDataJSON();
    if(offset&&fail){fail=false;return route.fulfill({status:503,json:{error:'host_unavailable'}});}
    return route.fulfill({json:{results:offset?saved.slice(1):saved.slice(0,1),total:5,stored_total:5,next_offset:offset?null:1}});
  });
  await page.goto('/');
  await expect(page.getByText(/Couldn’t load more saved models/)).toBeVisible();
  await expect(page.locator('.sk-saved')).toHaveCount(1);
  await page.getByRole('button',{name:'Try again',exact:true}).click();
  await expect(page.locator('.sk-saved')).toHaveCount(5);
});

test('Activity and Sharing append shared cursor batches without installed inventory',async({page})=>{
  const {writes}=await managed(page);
  const records=Array.from({length:12},(_,i)=>({
    copy_id:String(i+1).padStart(64,'0'),model_id:'example/Kept-'+i,manifest_id:'c'.repeat(64),
    location_id:'device',size_bytes:1024,member_count:1,checked_at:1,audience:'public',
  }));
  await page.route('**/api/library?offset=*',route=>{
    const offset=Number(new URL(route.request().url()).searchParams.get('offset'));
    const batch=records.slice(offset,offset+4);
    return route.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:[device],models:[{model_id:'InstalledOnly'}],copies:[],
      public_copies:batch,jobs:batch.map(row=>({...row,job_id:row.copy_id,state:'succeeded',kind:'check',stage:'complete',created_at:1,bytes_hashed:0,bytes_copied:0})),
      next_offset:offset<8?offset+4:null}});
  });
  await page.goto('/');
  for(const [area,selector] of [['Activity','.sk-job'],['Sharing','.sk-model h3']]){
    await page.getByRole('button',{name:area,exact:true}).click();
    const items=page.locator(selector);
    for(let count=4;count<=12;count+=4){
      await items.nth(count-1).scrollIntoViewIfNeeded();
    }
    await expect(items).toHaveCount(12);
    await expect(page.getByRole('button',{name:/Next jobs|Previous jobs|Next shared copies|Previous shared copies/})).toHaveCount(0);
    await expect(page.getByText(/InstalledOnly/)).toHaveCount(0);
  }
  expect(writes).toEqual([]);
});

test('Find searches an enabled source without importing installed inventory',async({page})=>{
  await managed(page,0,true);
  await page.route('**/api/discovery-read',route=>route.fulfill({json:{sources:[],jobs:[],next_offset:null}}));
  await page.route('**/api/discovery-search',route=>route.fulfill({json:{results:[],next_offset:null}}));
  await page.route('**/api/desktop-source-read',route=>route.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',route=>route.fulfill({json:{results:[],next_offset:null}}));
  await page.route('**/api/desktop-find-page',route=>route.fulfill({json:{hub_search:true,copy_count:0,jobs:[],copies:[],next_offset:null}}));
  await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-search',route=>route.fulfill({json:{results:[]}}));
  await page.route('**/api/desktop-hub-search',route=>route.fulfill({json:{results:[{name:'Model-remote',repository:'source/Model-remote',owner:'source',gated:false,likes:0,downloads:10,task:null,library:null}]}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Find a model'}).click();
  await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('Model');
  await expect(page.getByRole('article',{name:'source/Model-remote'})).toBeVisible();
  await expect(page.getByText(/Model-0|Model-4|From Skulk’s Model Store/)).toHaveCount(0);
});

test('mirror recovery is still available from Sharing without mixing holdings into Library',async({page})=>{
  await managed(page,0,true);
  await page.route('**/api/library?offset=*',route=>route.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:[device],default_location_id:'device',models:[],copies:[],public_copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/core-features',r=>r.fulfill({json:{'Retained recovery':true}}));
  await page.route('**/api/mirror-read',r=>r.fulfill({json:{configured:true,available:true,policy_id:'test',models:[{name:'example/MirrorOnly',manifest_id:'f'.repeat(64),state:'retained',size_bytes:12,member_count:1}],next_offset:null}}));
  await page.goto('/');
  await expect(page.getByText('Your Library is empty')).toBeVisible();
  await expect(page.getByText(/MirrorOnly/)).toHaveCount(0);
  await page.getByRole('button',{name:'Sharing',exact:true}).click();
  await expect(page.getByRole('article',{name:/MirrorOnly/})).toBeVisible();
});

for(const find of [true,false])test('loaded Activity batches update when an older job finishes in '+(find?'Find':'preservation'),async({page})=>{
  const {writes}=await managed(page);
  let finished=false;
  await page.route(find?'**/api/desktop-find-page':'**/api/library?offset=*',route=>{
    const offset=find?route.request().postDataJSON().offset:Number(new URL(route.request().url()).searchParams.get('offset'));
    const jobs=Array.from({length:12},(_,i)=>({
      job_id:String(i).padStart(32,'0'),kind:find?'receive':'check',name:'example/Job-'+i,model_id:'example/Job-'+i,
      stage:'check',state:i===11&&!finished?'running':'succeeded',created_at:1,updated_at:1,bytes_hashed:0,bytes_copied:0,
    })).slice(offset,offset+4);
    return route.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:[device],models:[],copies:[],jobs,next_offset:offset<8?offset+4:null}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Activity',exact:true}).click();
  const cards=page.locator('.sk-job');
  for(const index of [3,7,11])await cards.nth(index).scrollIntoViewIfNeeded();
  const last=cards.filter({hasText:'example/Job-11'});
  await expect(last).toContainText('example/Job-11');
  await expect(last).not.toContainText(/done/i);
  finished=true;
  await expect(last).toContainText(/done/i,{timeout:8000});
  await expect(cards).toHaveCount(12);
  expect(writes).toEqual([]);
});
