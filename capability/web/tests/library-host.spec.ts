import {test,expect,type Page} from '@playwright/test';

const computer={install_id:'a'.repeat(32),name:'Studio Mac',online:true,can_hold:true,can_pick:true};
const fresh={state:'unconfigured',name:null,revision:5,can_choose:true,computers:[
  computer,{...computer,install_id:'b'.repeat(32),name:'Offline Mac',online:false},
  {...computer,install_id:'c'.repeat(32),name:'PC',can_hold:false},
]};
async function unavailable(page:Page,code:string,host:object){
  const posts:unknown[]=[];
  await page.route('**/api/**',route=>{
    const action=new URL(route.request().url()).pathname.split('/api/')[1];
    if(action==='core-features')return route.fulfill({json:{}});
    if(route.request().method()==='POST')posts.push(route.request().postDataJSON());
    if(action==='library-host')return route.fulfill({json:host});
    return route.fulfill({status:409,json:{error:code}});
  });
  return posts;
}

test('an existing offline Library never invites replacement or store setup',async({page})=>{
  const writes=await unavailable(page,'library_host_unreachable',{...fresh,state:'unreachable',name:'Studio Mac'});
  await page.goto('/');
  await expect(page.getByRole('alert')).toContainText('Studio Mac');
  await expect(page.getByRole('combobox')).toHaveCount(0);
  await expect(page.getByText(/Model Store/i)).toHaveCount(0);
  await page.getByRole('button',{name:'Try again'}).click();
  await expect(page.getByRole('alert')).toContainText('Studio Mac');
  expect(writes).toEqual([]);
});

test('conflicting Libraries are never silently picked',async({page})=>{
  const writes=await unavailable(page,'library_host_conflict',{...fresh,state:'conflict'});
  await page.goto('/');
  await expect(page.getByRole('alert')).toContainText('More than one Library');
  await expect(page.getByRole('combobox')).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('a screen without direct setup access stays read only',async({page})=>{
  const writes=await unavailable(page,'library_not_configured',{...fresh,can_choose:false});
  await page.goto('/');
  await expect(page.getByRole('alert')).toContainText('Open Sovereign directly');
  await expect(page.getByRole('combobox')).toHaveCount(0);
  expect(writes).toEqual([]);
});

const drive={drive_id:'disk',name:'External SSD',kind:'external',free_bytes:400*1024**3,total_bytes:500*1024**3,can_hold:true,reason:null};
const review={review_id:'exact-review',install_id:computer.install_id,computer:computer.name,drive:drive.name,folder:'Sovereign Library',free_bytes:drive.free_bytes,creates_folder:true,expires_at:2000000000};
async function withDrives(page:Page){
  const writes=await unavailable(page,'library_not_configured',fresh);
  await page.route('**/api/library-drives',route=>route.fulfill({json:{install_id:computer.install_id,drives:[
    drive,{...drive,name:'Network share',kind:'network',drive_id:'nas',can_hold:false,reason:'no_permission'},
  ]}}));
  await page.route('**/api/library-review',route=>{
    writes.push(route.request().postDataJSON());
    return route.fulfill({json:review});
  });
  return writes;
}
test('Library setup comes first even if this host supports Find before storage',async({page})=>{
  const writes=await withDrives(page);
  await page.route('**/api/library?*',r=>r.fulfill({json:{sovereign_find:'sovereign.find.v1',
    library_state:'unconfigured',locations:[],models:[],jobs:[],copies:[],next_offset:null}}));
  await page.goto('/');
  await expect(page.getByRole('button',{name:'Create Library'})).toBeVisible();
  await expect(page.getByRole('button',{name:/^(Browse models first|Find)$/})).toHaveCount(0);
  expect(writes).toEqual([]);
});

test('a stale drive choice must be reviewed again and is never replayed',async({page})=>{
  const writes=await withDrives(page);
  await page.route('**/api/library-create',r=>{
    writes.push(r.request().postDataJSON());
    return r.fulfill({status:409,json:{error:'library_host_changed'}});
  });
  await page.goto('/');
  const create=page.getByRole('button',{name:'Create Library'});
  await expect(create).toBeDisabled();
  await expect(page.getByRole('textbox')).toHaveCount(0);
  await expect(page.getByRole('button',{name:/Network share.*Access denied/})).toBeDisabled();
  await expect(page.getByRole('region',{name:'Offline Mac'})).toContainText('Offline');
  await expect(page.getByRole('region',{name:'PC'})).toContainText('can’t store it here');
  await page.getByRole('button',{name:/External SSD.*429.5 GB/}).click();
  await expect(create).toBeEnabled();
  expect(writes).toEqual([{install_id:computer.install_id,drive_id:'disk'}]);
  await create.click();
  await expect(page.getByRole('alert')).toContainText('Library choice changed');
  await expect(create).toBeDisabled();
  await page.getByRole('button',{name:'Refresh'}).click();
  await expect(create).toBeDisabled();
  expect(writes).toEqual([{install_id:computer.install_id,drive_id:'disk'},{install_id:computer.install_id,review_id:review.review_id,expected_revision:5}]);
});
test('cancelling a native picker clears an earlier drive review',async({page})=>{
  const writes=await withDrives(page);
  await page.route('**/api/library-choose',r=>r.fulfill({json:{cancelled:true}}));
  await page.goto('/');
  await page.getByRole('button',{name:/External SSD/}).click();
  const create=page.getByRole('button',{name:'Create Library'});
  await expect(create).toBeEnabled();
  await page.getByRole('button',{name:'Choose a folder'}).click();
  await expect(page.getByRole('status')).toContainText('Select a drive');
  await expect(create).toBeDisabled();
  expect(writes).toHaveLength(1);
});

test('create on a remote external drive, then show that destination without local edit controls',async({page})=>{
  const writes=await withDrives(page);
  let created=false;
  const current={...fresh,state:'ready',install_id:computer.install_id,name:computer.name,can_choose:false,storage_access:'read',revision:6};
  await page.route('**/api/library-host',r=>r.fulfill({json:created?current:{...fresh,computers:[{...computer,can_pick:false}]}}));
  await page.route('**/api/library-create',r=>{
    writes.push(r.request().postDataJSON());
    created=true;
    return r.fulfill({json:{created:true}});
  });
  await page.route('**/api/library?*',r=>created?r.fulfill({json:{
    managed_storage:true,locations:[{location_id:'external',label:drive.name,purpose:'private',reachable:true,free_bytes:drive.free_bytes,publisher_key_id:'key'}],
    default_location_id:'external',models:[],copies:[],jobs:[],next_offset:null,
  }}):r.fallback());
  await page.goto('/');
  await expect(page.getByRole('button',{name:'Choose a folder'})).toHaveCount(0);
  await page.getByRole('button',{name:/External SSD/}).click();
  await page.getByRole('button',{name:'Create Library'}).click();
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await expect(page.getByRole('heading',{name:drive.name})).toBeVisible();
  await expect(page.getByText(/open Sovereign in a browser on Studio Mac/)).toBeVisible();
  await expect(page.getByRole('button',{name:'Add storage'})).toHaveCount(0);
  expect(writes).toHaveLength(2);
});

test('a second drive stays on the Library computer and earlier copies stay put',async({page})=>{
  const writes=await withDrives(page);
  const receipt={...fresh,state:'ready',install_id:computer.install_id,name:computer.name,can_choose:false,storage_access:'local'};
  const first={location_id:'device',label:'Internal drive',purpose:'private',reachable:true,free_bytes:100000000,publisher_key_id:'key'};
  const next={...first,label:drive.name,location_id:'external'};
  let added=false;
  await page.route('**/api/library-host',r=>r.fulfill({json:receipt}));
  await page.route('**/api/library?*',r=>r.fulfill({json:{managed_storage:true,locations:added?[first,next]:[first],
    default_location_id:added?next.location_id:first.location_id,models:[],copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/library-create',r=>{
    writes.push(r.request().postDataJSON());
    added=true;
    return r.fulfill({json:{created:true}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Storage',exact:true}).click();
  await page.getByRole('button',{name:'Add storage'}).click();
  await expect(page.getByText(/Your existing copies stay where they are/)).toBeVisible();
  await expect(page.getByText('Offline Mac')).toHaveCount(0);
  await expect(page.getByRole('textbox')).toHaveCount(0);
  await page.getByRole('button',{name:/External SSD/}).click();
  await page.getByRole('button',{name:'Use for new copies'}).click();
  await expect(page.getByRole('article',{name:drive.name})).toContainText('Sovereign Library · New copies go here');
  await expect(page.getByRole('article',{name:'Internal drive'})).toContainText('Existing copies stay here');
  expect(writes).toEqual([{install_id:computer.install_id,drive_id:'disk'},{install_id:computer.install_id,review_id:review.review_id,expected_revision:5}]);
});

test('Library setup explains a drive that cannot keep the folder private',async({page})=>{
  await withDrives(page);
  await page.route('**/api/library-create',r=>r.fulfill({status:409,json:{error:'storage_private_folder_required'}}));
  await page.goto('/');
  await page.getByRole('button',{name:/External SSD/}).click();
  const create=page.getByRole('button',{name:'Create Library'});
  await create.click();
  await expect(page.getByRole('alert')).toContainText('This folder can’t keep your Library private. Choose another folder or drive.');
  await expect(create).toBeDisabled();
});

test('Library activity explains how to reconnect after a drive disappears',async({page})=>{
  await unavailable(page,'archive_unavailable',fresh);
  const job={job_id:'b'.repeat(64),operation_id:'operation',plan_id:'c'.repeat(64),kind:'preserve',
    model_id:'example/demo',state:'failed',stage:'checking',created_at:1,bytes_copied:0,
    bytes_hashed:0,copy_id:null,error_code:'archive_unavailable'};
  await page.route('**/api/library?*',r=>r.fulfill({json:{library_state:'ready',
    locations:[{location_id:'folder',label:'SSD',purpose:'private',reachable:false}],
    default_location_id:'folder',models:[],jobs:[job],copies:[],next_offset:null}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Activity',exact:true}).click();
  await expect(page.getByText(/Reconnect the drive or network share, then try again/)).toBeVisible();
});
