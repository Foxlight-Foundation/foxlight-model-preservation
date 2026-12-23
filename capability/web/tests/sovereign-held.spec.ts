import {test,expect} from '@playwright/test';

const manifest='d'.repeat(64);
const held={manifest,name:'Rare model Q4_K_M',origin_repository:'gone-org/rare-model',origin_revision:'e'.repeat(40),format:'gguf',size_bytes:5_000_000,file_count:3,licence:'apache-2.0',workloads:['chat'],mirrors:['https://one.example','https://two.example'],mirror_count:2};

test('copies kept by community mirrors are found after browsing, and saved by their identity',async({page})=>{
  const calls:string[]=[];const plans:unknown[]=[];const starts:unknown[]=[];
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:true,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>{calls.push('refresh');return r.fulfill({json:{mirrors:2}});});
  await page.route('**/api/desktop-held-search',r=>{calls.push('search:'+r.request().postDataJSON().query);return r.fulfill({json:{source:'mirrors',results:[held]}});});
  await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{source:'huggingface',results:[{repository:'gone-org/rare-model',name:'rare-model',owner:'gone-org',downloads:10,likes:0,task:null,library:null,gated:false}]}}));
  await page.route('**/api/desktop-plan',r=>{plans.push(r.request().postDataJSON());return r.fulfill({json:{plan_id:'p'.repeat(64),kind:'receive',origin:'mirror',name:held.name,size_bytes:5_000_000,file_count:3,details:{license:'apache-2.0',origin_check:'unconfirmed',mirrors:['one.example','two.example']},members:['gone-org/rare-model'],required_free_bytes:1,free_bytes:10**12,terms:{accept:[],licences:[]}}});});
  await page.route('**/api/desktop-start',r=>{starts.push(r.request().postDataJSON());return r.fulfill({json:{job_id:'j'.repeat(64),kind:'receive',state:'queued',name:held.name}});});
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('rare');
  const card=page.getByRole('article',{name:held.origin_repository});
  await expect(card).toBeVisible();
  await expect(card.getByText('2 mirrors, 0 peer listings',{exact:false})).toBeVisible();
  await expect(card.getByText('Hugging Face',{exact:true})).toBeVisible();
  await expect(page.getByRole('article',{name:held.origin_repository})).toHaveCount(1);
  expect(calls[0]).toBe('refresh');
  await card.getByRole('button',{name:'Review Sovereign copy'}).click();
  await expect.poll(()=>plans.length).toBe(1);
  expect(plans[0]).toEqual({kind:'receive',origin:'mirror',manifest});
  await expect(page.getByText('Hugging Face couldn’t confirm where it came from',{exact:false})).toBeVisible();
  // Nothing independent vouches for it: keeping it needs an explicit acknowledgement.
  const keep=page.getByRole('button',{name:'Keep a copy'}).last();
  await expect(keep).toBeDisabled();
  await page.getByText('I understand Sovereign couldn’t confirm where this copy came from',{exact:false}).click();
  await expect(keep).toBeEnabled();
  await keep.click();
  await expect.poll(()=>starts.length).toBe(1);
  expect(starts[0]).toMatchObject({plan_id:'p'.repeat(64),confirmed:true,accept_unconfirmed_origin:true});
});

test('the first-launch screen has no search and contacts nothing; Browse has one search with source toggles',async({page})=>{
  const calls:string[]=[];
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:true,pirate_face_search:false,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>{calls.push('refresh');return r.fulfill({json:{mirrors:2}});});
  await page.route('**/api/desktop-held-search',r=>{calls.push('held');return r.fulfill({json:{source:'mirrors',results:[]}});});
  await page.route('**/api/desktop-hub-search',r=>{calls.push('hub');return r.fulfill({json:{source:'huggingface',results:[]}});});
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'What would you like to do?',exact:true})).toBeVisible();
  await expect(page.getByRole('searchbox')).toHaveCount(0);
  await expect(page.getByRole('switch')).toHaveCount(0);
  await page.waitForTimeout(1200);
  expect(calls).toEqual([]);
});

test('a mirror discovery that ends while the search changes never leaves Browse waiting',async({page})=>{
  let release:()=>void=()=>{};const refreshed=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:true,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',async r=>{await refreshed;return r.fulfill({json:{mirrors:2}});});
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[held]}}));
  await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{source:'huggingface',results:[]}}));
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill('rare');
  await expect(page.getByText('Looking for model sources…')).toBeVisible();
  await search.fill('');
  release();
  await search.fill('rare');
  await expect(page.getByRole('article',{name:held.origin_repository})).toBeVisible();
  await expect(page.getByText('Looking for model sources…')).toHaveCount(0);
  await expect(page.getByText('Your search also goes to huggingface.co',{exact:false})).toBeVisible();
});

test('copies kept by computers sharing over BitTorrent say so, and need swarm downloads to keep',async({page})=>{
  const homeOnly={...held,manifest:'a'.repeat(64),name:'Home-only model',mirrors:[],mirror_count:0,computers:2};
  const both={...held,name:'Widely kept model',mirror_count:1,mirrors:['https://one.example'],computers:1};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>r.fulfill({json:{mirrors:1,listings:2}}));
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[both,homeOnly]}}));
  let swarm=false;
  await page.route('**/api/desktop-pirate-face-swarm',r=>r.fulfill({json:{}}));
  await page.route('**/api/desktop-plan',r=>swarm?r.fulfill({json:{plan_id:'p'.repeat(64),kind:'receive',origin:'mirror',peer_sources:['sovereign','pirateface'],name:homeOnly.name,size_bytes:5_000_000,file_count:3,details:{license:'apache-2.0',origin_check:'unconfirmed',mirrors:[],computers:2},members:['gone-org/rare-model'],required_free_bytes:1,free_bytes:10**12,expires_at:2000000000}}):r.fulfill({status:409,json:{error:'held_copy_needs_swarm'}}));
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('model');
  await expect(page.getByRole('listitem',{name:'Widely kept model'}).getByText('1 mirror, 1 peer listing',{exact:false})).toBeVisible();
  const home=page.getByRole('listitem',{name:'Home-only model'});
  await expect(home.getByText('0 mirrors, 2 peer listings',{exact:false})).toBeVisible();
  await home.getByRole('button',{name:/Enable.*downloads/}).click();
  await expect(page.getByText('In Settings, turn on Sovereign peer downloads',{exact:false})).toBeVisible();
  const review=page.getByRole('dialog');
  await expect(review.getByText('No download has started.')).toBeVisible();
  await review.getByRole('button',{name:'Close',exact:true}).click();
  // With swarm downloads on, the review says where the copy comes from.
  swarm=true;
  await home.getByRole('button',{name:/Enable.*downloads/}).click();
  await expect(page.getByText(/Sovereign peers and Pirate Face peers for the same files/)).toBeVisible();
  await expect(page.getByText('This copy is listed by 2 computers sharing it over BitTorrent.',{exact:false})).toBeVisible();
});

for(const split of [false,true])test('turning on peer downloads refreshes listings on '+(split?'current':'legacy')+' hosts',async({page})=>{
  const state={swarm:false};let refreshes=0;
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,pirate_face_swarm:split||state.swarm,sovereign_swarm:split?state.swarm:undefined,library:{path:null,system:true,available:true,private:true,free_bytes:40e9,previous:[],elsewhere_copies:0,elsewhere_bytes:0,move:null},copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>{refreshes++;return r.fulfill({json:{mirrors:0,listings:state.swarm?1:0}});});
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:state.swarm?[{...held,mirrors:[],mirror_count:0,computers:1}]:[]}}));
  await page.route(split?'**/api/desktop-sovereign-swarm':'**/api/desktop-pirate-face-swarm',r=>{state.swarm=r.request().postDataJSON().enabled;return r.fulfill({json:{}});});
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('rare');
  await expect.poll(()=>refreshes).toBe(1);
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  await page.getByRole('article',{name:split?'Sovereign peer downloads':'Swarm downloads'}).getByRole('switch',{name:split?'Sovereign peer downloads':'Swarm downloads'}).click();
  await expect.poll(()=>state.swarm).toBe(true);
  await page.getByRole('button',{name:'Find',exact:true}).first().click();
  await page.getByRole('searchbox',{name:'Search models'}).fill('rare');
  await expect.poll(()=>refreshes).toBe(2);
  await expect(page.getByRole('article',{name:held.origin_repository}).getByText('0 mirrors, 1 peer listing',{exact:false})).toBeVisible();
});
