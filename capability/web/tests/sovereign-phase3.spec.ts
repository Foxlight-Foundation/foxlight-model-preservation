import {test,expect} from '@playwright/test';

const copyId='1'.repeat(64);
const manifestId='2'.repeat(64);
const sampleCopy={copy_id:copyId,manifest_id:manifestId,name:'Field Guide 3B',size_bytes:2*1024**3,member_count:1};

test('Library exports a verified portable offline USB drive kit',async({page})=>{
  const secondCopy={copy_id:'3'.repeat(64),manifest_id:'4'.repeat(64),name:'Rural Triage 1B',size_bytes:1*1024**3,member_count:1};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,pirate_face_search:false,copies:[sampleCopy],copy_count:2,copies_next_offset:1,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',async r=>{
    const body=r.request().postDataJSON() as {offset?:number};
    if((body.offset??0)===0){
      await r.fulfill({json:{results:[sampleCopy],total:2,stored_total:2,next_offset:1}});
    }else{
      await r.fulfill({json:{results:[secondCopy],total:2,stored_total:2,next_offset:null}});
    }
  });
  await page.route('**/api/desktop-impact-read',r=>r.fulfill({json:{saved_copies:2,saved_bytes:sampleCopy.size_bytes+secondCopy.size_bytes,sharing_copies:0,rare_saved_copies:2,uploaded_today_bytes:0,uploaded_this_month_bytes:0,sharing_running:false,scope_note:'Local only.',by_copy:{}}}));
  const portableJobId='5'.repeat(64);
  const portableReceipt={
    destination:'/Volumes/USB/sovereign-offline',
    label:'Clinic Offline Kit',
    model_count:2,
    total_files:4,
    total_bytes:sampleCopy.size_bytes+secondCopy.size_bytes,
    manifest_path:'/Volumes/USB/sovereign-offline/PORTABLE_MANIFEST.json',
    verifier_script:'/Volumes/USB/sovereign-offline/verify_offline.py',
    verifier_command:'python3 /Volumes/USB/sovereign-offline/verify_offline.py',
  };
  await page.route('**/api/desktop-portable-drive-export',r=>r.fulfill({json:{
    job_id:portableJobId,
    kind:'portable_export',
    state:'running',
    stage:'copying',
    error_code:null,
    output:null,
    receipt:null,
  }}));
  await page.route('**/api/desktop-job-read',r=>r.fulfill({json:{
    job_id:portableJobId,
    kind:'portable_export',
    state:'succeeded',
    stage:'succeeded',
    error_code:null,
    output:portableReceipt.destination,
    receipt:portableReceipt,
  }}));

  await page.goto('/');
  await page.getByRole('button',{name:'Save to USB / Offline Drive'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('Rural Triage 1B');
  await dialog.getByLabel('Kit label').fill('Clinic Offline Kit');
  await dialog.getByRole('button',{name:/Export 2 models/}).click();
  await expect(dialog).toContainText('Exported and verified 2 models');
  await expect(dialog).toContainText('verify_offline.py');
});

test('Find signed collections planner verifies curator trust and filters by disk budget',async({page})=>{
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,pirate_face_search:false,copies:[],copy_count:0,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>r.fulfill({json:{mirrors:0}}));
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[]}}));
  await page.route('**/api/desktop-collection-plan',r=>r.fulfill({json:{
    collection_id:'compact-offline-essentials',
    title:'Compact Offline Essentials',
    curator:'Community Preservation Collective',
    strategy:'rarest_first',
    budget_bytes:20*1024**3,
    planned_bytes:3*1024**3,
    remaining_budget_bytes:17*1024**3,
    selected:[{
      manifest_id:'b'.repeat(64),
      name:'Rare Medical Compact',
      total_bytes:3*1024**3,
      format:'gguf',
      licence:'mit',
      tags:['medical','compact'],
      rationale:'Few mirrors keep this compact model.',
      copies_seen:1,
    }],
    already_saved:[],
    skipped:[],
    trust_note:'Collection lists curate candidates only.',
  }}));

  await page.goto('/');
  await page.getByRole('button',{name:'Signed collections'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('Signed collection JSON').fill('{"payloadType":"collection"}');
  await dialog.getByLabel('Independent curator trust profile JSON').fill('{"schema_version":"trust"}');
  await dialog.getByRole('button',{name:'Verify & plan within budget'}).click();
  await expect(dialog).toContainText('Compact Offline Essentials');
  await expect(dialog).toContainText('Rare Medical Compact');
  await expect(dialog).toContainText('1 copy seen');
});
