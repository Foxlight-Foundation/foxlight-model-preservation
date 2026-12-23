import {test,expect} from '@playwright/test';

const baseLibrary={host_kind:'sovereign',hub_search:true,pirate_face_search:false,copies:[],jobs:[],next_offset:null};

test('direct paste ignores reserved Hugging Face sections like datasets and spaces',async({page})=>{
  await page.route('**/api/library*',r=>r.fulfill({json:baseLibrary}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>r.fulfill({json:{mirrors:0}}));
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[]}}));
  await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{source:'huggingface',results:[]}}));
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill('https://huggingface.co/datasets/org/sample-data');
  await expect(page.getByRole('region',{name:'Direct model link'})).toHaveCount(0);
  await search.fill('https://huggingface.co/spaces/org/demo');
  await expect(page.getByRole('region',{name:'Direct model link'})).toHaveCount(0);
  await search.fill('https://huggingface.co/org/real-model');
  await expect(page.getByRole('region',{name:'Direct model link'})).toBeVisible();
  await expect(page.getByRole('heading',{name:'real-model'})).toBeVisible();
});

test('add from folder supports native folder picker and stays open on plan error',async({page})=>{
  let chooseCalls=0;
  await page.route('**/api/library*',r=>r.fulfill({json:{...baseLibrary,copies:[],copy_count:0}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-adopt-folder-choose',r=>{chooseCalls++;return r.fulfill({json:{path:'/tmp/picked-model'}});});
  await page.route('**/api/desktop-adopt-review',r=>r.fulfill({json:{path:'/tmp/picked-model',name:'Picked Model',detected_repository:null,detected_revision:null,format:'gguf',licence:'apache-2.0',files:[{path:'model.gguf',size_bytes:1024,weight:true}],default_files:['model.gguf'],total_bytes:1024}}));
  await page.route('**/api/desktop-plan',r=>r.fulfill({status:409,json:{error:'adopt_file_missing'}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await page.getByRole('button',{name:'Add from folder',exact:true}).first().click();
  const dialog=page.getByRole('dialog');
  await dialog.getByRole('button',{name:'Choose folder',exact:true}).click();
  await expect.poll(()=>chooseCalls).toBe(1);
  await expect(dialog.getByLabel('Folder path')).toHaveValue('/tmp/picked-model');
  await dialog.getByRole('button',{name:'Inspect folder',exact:true}).click();
  await expect(dialog.getByLabel('Model name')).toHaveValue('Picked Model');
  await dialog.getByRole('button',{name:/Review before adding/}).click();
  // Sheet stays open when planning fails so the user can adjust or retry.
  await expect(dialog.getByRole('alert')).toContainText('Inspect the folder again');
  await expect(dialog).toHaveCount(1);
  await expect(dialog.getByLabel('Model name')).toHaveValue('Picked Model');
});

test('updates check surfaces unknown installed build status and direct installer download',async({page})=>{
  let replyStatus:'unknown'|'update_available'='unknown';
  await page.route('**/api/library*',r=>r.fulfill({json:{...baseLibrary,software:{channel:'macos',label:'Sovereign for Mac (dev)',tag:null,core_version:'0.40.0',library_version:'0.36.0',update_command:null}}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  await page.route('**/api/desktop-update-check',r=>r.fulfill({json:{installed:{channel:'macos',label:'Sovereign for Mac (dev)',tag:null,core_version:'0.40.0',library_version:'0.36.0',update_command:null},status:replyStatus,latest:{tag:'sovereign-macos-v0.1.0-build25',label:'Sovereign for Mac 0.1.0 build 25',release_url:'https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/sovereign-macos-v0.1.0-build25',published_at:'2026-12-05T00:00:00Z',asset:{name:'Sovereign-0.1.0-macos-arm64.dmg',url:'https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/download/sovereign-macos-v0.1.0-build25/Sovereign-0.1.0-macos-arm64.dmg',size_bytes:39000000,sha256:'a'.repeat(64)}}}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  const card=page.getByRole('article',{name:'Software updates'});
  await card.getByRole('button',{name:'Check for updates'}).click();
  await expect(card).toContainText('Latest published');
  await expect(card).toContainText('compare versions on the release page');
  replyStatus='update_available';
  await card.getByRole('button',{name:'Check for updates'}).click();
  await expect(card).toContainText('Update available');
  await expect(card.getByRole('link',{name:/Download Sovereign-0\.1\.0-macos-arm64\.dmg/})).toBeVisible();
});

test('upload limits accept decimal gigabytes and allow clearing without snapping to zero',async({page})=>{
  const community={
    policy:{enabled:false,share:'eligible',licenses:['apache-2.0'],chosen:[],withheld:[],daily_upload_bytes:null,monthly_upload_bytes:null,port:8411,consent_expires:null},
    consented:false,default_licenses:['apache-2.0'],copies:[],sharing_count:0,running:false,http_port:null,
    reachability:{status:'private_network',local_address:'192.168.1.5',port:8411,mirror_url:'http://192.168.1.5:8411'},
    last_error:null,bucket:null,bucket_providers:[],
  };
  await page.route('**/api/library*',r=>r.fulfill({json:baseLibrary}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-sharing-read',r=>r.fulfill({json:{public_copies:[],next_offset:null}}));
  await page.route('**/api/desktop-community-read',r=>r.fulfill({json:community}));
  await page.goto('/');
  await page.getByRole('button',{name:'Sharing',exact:true}).click();
  await page.getByRole('button',{name:'Turn on',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await dialog.getByText('Customize licences, limits & network').click();
  await dialog.getByRole('switch',{name:/Limit uploads/}).click();
  const daily=dialog.getByLabel('Upload limit per day (GB)');
  await expect(daily).toHaveValue('20');
  await daily.fill('');
  await expect(daily).toHaveValue('');
  await expect(dialog.getByText('Each limit needs a positive value')).toBeVisible();
  await daily.fill('0.5');
  await expect(daily).toHaveValue('0.5');
  await expect(dialog.getByText('Each limit needs a positive value')).toHaveCount(0);
});
