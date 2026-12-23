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

test('empty managed Library offers setup only after the Find read completes',async({page})=>{
  const {writes}=await managed(page,0);
  let release!:()=>void;
  const delayed=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/api/desktop-find-page',async route=>{await delayed;return route.fallback();});
  await page.goto('/');
  await expect(page.getByRole('button',{name:'Storage',exact:true})).toBeVisible();
  await expect(page.locator('.sk-guided')).toHaveCount(0);
  release();
  await expect(page.locator('.sk-guided')).toBeVisible();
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

test('installed model pagination stays with its list and respects disconnected storage',async({page})=>{
  const {offsets,writes}=await managed(page,5,true);
  await page.goto('/');
  await expect(page.locator('.sk-saved')).toHaveCount(5);
  await page.getByRole('button',{name:'Next models',exact:true}).click();
  await expect(page.getByText(/Model-4/)).toBeVisible();
  await expect(page.locator('.sk-saved')).toHaveCount(5);
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await expect(page.locator('.sk-location[data-default=true]')).toContainText('Studio NAS');
  await expect(page.locator('.sk-location[data-default=true]')).toContainText('Unavailable');
  await expect(page.getByRole('article',{name:'Built-in storage'})).toHaveCount(0);
  await expect(page.locator('.sk-pager button')).toHaveCount(0);
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await expect(page.getByText(/Model-0/)).toBeVisible();
  expect(offsets).toContain(4);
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

test('remote first use offers Find and names the computer for setup',async({page})=>{
  const {state,writes}=await managed(page,0);
  state.access='read';
  await page.goto('/');
  await expect(page.getByText(/Use a browser on studio/)).toBeVisible();
  await expect(page.getByRole('button',{name:'Find a model'})).toBeVisible();
  await expect(page.locator('.sk-guided')).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('Library host served by another computer has manual setup without a remote dialog',async({page})=>{
  const {state,writes}=await managed(page);
  state.access='manual';
  await page.goto('/');
  await page.getByRole('button',{name:'Back up installed models'}).click();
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
  await page.getByRole('button',{name:'Back up installed models'}).click();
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
  await page.getByRole('button',{name:'Back up installed models'}).click();
  await page.getByRole('button',{name:'Add folder or NAS'}).click();
  await page.getByLabel('Folder path').fill('/Volumes/Drive/Library');
  await page.getByRole('button',{name:'Review storage'}).click();
  await expect(page.getByRole('alert')).toContainText('keep it intact');
  await expect(page.getByRole('button',{name:'Use this storage'})).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('pagination skips unrelated slices and returns to the last visible list',async({page})=>{
  await managed(page,5,true);
  await page.route('**/api/library?offset=*',route=>{
    const offset=Number(new URL(route.request().url()).searchParams.get('offset'));
    const models=offset===8?[{model_id:'example/Visible',generation_id:'b'.repeat(64),size_bytes:100,verification:'custom'}]:[];
    return route.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:[device],default_location_id:'device',models,copies:[],jobs:[],next_offset:offset<12?offset+4:null}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Next models'}).click();
  await expect(page.getByText(/Visible/)).toBeVisible();
  await expect(page.getByRole('button',{name:'Next models'})).toHaveCount(0);
  await page.getByRole('button',{name:'Previous models'}).click();
  await expect(page.getByRole('button',{name:'Next models'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Previous models'})).toHaveCount(0);
});

test('a stable cursor reflects models added and removed on the next slice',async({page})=>{
  await page.clock.install();
  await managed(page,5,true);
  let present=false;
  await page.route('**/api/library?offset=4',route=>{
    const models=present?[{model_id:'example/New',generation_id:'c'.repeat(64),size_bytes:100,verification:'custom'}]:[];
    return route.fulfill({json:{locations:[device],models,copies:[],jobs:[],next_offset:null}});
  });
  const read=()=>page.waitForResponse(response=>response.url().endsWith('library?offset=4'));
  const initial=read();
  await page.goto('/');
  await initial;
  await expect(page.locator('.sk-saved')).toHaveCount(5);
  const next=page.getByRole('button',{name:'Next models'});
  await expect(next).toHaveCount(0);
  present=true;
  await page.clock.fastForward(16000);
  await expect(next).toBeVisible();
  present=false;
  await page.clock.fastForward(16000);
  await expect(next).toHaveCount(0);
});
