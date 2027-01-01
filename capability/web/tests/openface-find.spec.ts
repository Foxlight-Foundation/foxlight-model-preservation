import {createHash} from 'node:crypto';
import {test,expect,type Page} from '@playwright/test';
import {join} from 'node:path';

const repo='example/demo',revision='a'.repeat(40),first='1'.repeat(64),second='2'.repeat(64);
const observed='2026-12-12T23:00:00Z';
const row=(selection_id=first,rev=revision)=>({selection_id,repository:repo,revision:rev,subset:selection_id===first?'':'weights-p001-of-002',part_index:selection_id===first?0:1,part_total:selection_id===first?0:2,size_bytes:2048,reported_full_copies:0,reported_partial_copies:null,observed_at:observed});

async function fixture(page:Page,{supported=true,links=false,enabled=false,otherSources=true,downloads=undefined as boolean|undefined,variants=false}={}){
  const state={tracker:false,links:[] as Record<string,unknown>[],enabled,hub:otherSources,pirate:otherSources,downloads,requests:[] as Record<string,unknown>[],started:[] as Record<string,unknown>[],source:'https://openface.co',searches:[] as Record<string,unknown>[],reviews:[] as Record<string,unknown>[],cancelled:[] as string[],plans:0,starts:0,refreshes:0,clears:0};
  await page.route('**/api/**',async route=>{
    const action=new URL(route.request().url()).pathname.split('/api/')[1],body=route.request().postData()?route.request().postDataJSON():{};
    let json:unknown={};
    switch(action){
      case 'library':json={host_kind:'sovereign',openface_tracker:state.tracker,openface_swarm:state.downloads,copies:[],jobs:[],next_offset:null,hub_search:state.hub,pirate_face_search:state.pirate,pirate_face_swarm:false,sovereign_swarm:false,...(supported?{openface_links:links,openface_discovery:true,openface_search:state.enabled,openface_source:state.source}:{})};break;
      case 'desktop-search':json={catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null};break;
      case 'desktop-source-read':json={sources:[]};break;
      case 'desktop-source-search':case 'desktop-copy-search':json={results:[],total:0,stored_total:0,next_offset:null};break;
      case 'desktop-held-refresh':state.refreshes++;json={mirrors:1};break;
      case 'desktop-held-search':json={results:otherSources?[{manifest:'d'.repeat(64),name:'A preserved variant',origin_repository:repo,origin_revision:'b'.repeat(40),format:'gguf',size_bytes:1024,mirror_count:1,computers:0}]:[]};break;
      case 'desktop-hub-consent':state.hub=body.enabled;json={hub_search:state.hub};break;
      case 'desktop-pirate-face-consent':state.pirate=body.enabled;json={pirate_face_search:state.pirate};break;
      case 'desktop-hub-search':json={results:[{repository:repo,name:'demo',owner:'example',downloads:10,likes:0,task:null,library:null,gated:false}]};break;
      case 'desktop-pirate-face-search':json={results:[{repository:repo,name:'demo',owner:'example',revision:'c'.repeat(40),infohash:'c'.repeat(40),size_bytes:1024,seeds:2}]};break;
      case 'desktop-openface-source':if('enabled' in body)state.enabled=body.enabled;if('source' in body)state.source=body.source;json={openface_search:state.enabled,openface_source:state.source};break;
      case 'desktop-openface-search':state.searches.push(body);json={results:[row(),row(second,'e'.repeat(40))],next_offset:null,total:2};break;
      case 'desktop-openface-link':
      case 'desktop-openface-review':{
        const linked=action==='desktop-openface-link';
        (linked?state.links:state.reviews).push(body);
        const id=linked?(body.subset?second:first):body.selection_id as string;
        json={...row(id,id===first?revision:'e'.repeat(40)),include_prefixes:id===first?[]:['weights/'],file_count:2,files:[{path:'config.json',size_bytes:20,sha256:'f'.repeat(64)},{path:'model.safetensors',size_bytes:2028,sha256:'e'.repeat(64)}],files_next_offset:null,entry_sha256:'5'.repeat(64),metainfo_sha256:'6'.repeat(64),infohash_v1:'7'.repeat(40),infohash_v2:'8'.repeat(64),cached:body.offline,witness_verification:{status:'unenrolled',valid_key_count:1,enrolled_key_count:0,witnesses:[{fingerprint:'ed25519:'+'9'.repeat(64),label:'signed witness label',label_bound:true,signed_at:observed,enrolled:false}]}};break;
      }
      case 'desktop-openface-cancel':state.cancelled.push(body.request_id);json={cancel_requested:true};break;
      case 'desktop-openface-cache-clear':state.clears++;json={cleared:true};break;
      case 'desktop-openface-tracker':state.tracker=body.enabled;json={openface_tracker:state.tracker};break;
      case 'desktop-openface-swarm':state.downloads=body.enabled;if(!body.enabled)state.tracker=false;json={openface_swarm:state.downloads};break;
      case 'desktop-hub-review':json={repository:repo,revision,variants:variants?['Q4.gguf','Q8.gguf']:[],files:[{path:'Q4.gguf',size_bytes:1024},{path:'Q8.gguf',size_bytes:2048}],default_files:[body.variant||'Q4.gguf']};break;
      case 'desktop-plan':
        state.plans++;state.requests.push(body);
        json={kind:'receive',plan_id:'a'.repeat(64),name:'Demo',size_bytes:2048,expires_at:Date.now()/1000+600,origin:body.origin,file_count:1,peer_sources:state.downloads?['openface']:[],details:body.origin==='openface'?{origin_check:'unconfirmed',part_index:1,part_total:2}:{license:'Apache-2.0'}};
        break;
      case 'desktop-start':state.starts++;state.started.push(body);break;
    }
    await route.fulfill({json});
  });
  return state;
}

test('one repository card keeps three networks and exact OpenFace variants distinct',async({page},info)=>{
  const errors:string[]=[];page.on('pageerror',error=>errors.push(error.message));page.on('console',message=>{if(['error','warning'].includes(message.type()))errors.push(message.text());});
  const state=await fixture(page);
  await page.goto('/');
  await expect(page).toHaveTitle(/Sovereign/);
  await expect(page.locator('vite-error-overlay')).toHaveCount(0);
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  await expect(page.getByRole('article',{name:repo,exact:true})).toHaveCount(1);
  expect(state.searches).toHaveLength(0);
  await page.getByRole('switch',{name:'OpenFace',exact:true}).click();
  await expect(page.getByRole('switch',{name:'OpenFace',exact:true})).toBeChecked();
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card.getByRole('button',{name:'Review OpenFace metadata'})).toHaveCount(2);
  await expect(card.getByText('Sovereign',{exact:true})).toBeVisible();
  await expect(card.getByText('Pirate Face',{exact:true})).toBeVisible();
  await expect(card.getByText('Hugging Face',{exact:true})).toBeVisible();
  await expect(card).toContainText('0 full copies; unknown partial copies');
  if(process.env.SOVEREIGN_QA_SCREENSHOT_DIR){await page.evaluate(()=>window.scrollTo(0,0));await page.screenshot({path:join(process.env.SOVEREIGN_QA_SCREENSHOT_DIR,`network-${info.project.name}.png`)});}
  await card.getByRole('button',{name:'Review OpenFace metadata'}).nth(1).click();
  await expect(page.getByRole('heading',{name:'OpenFace version and files'})).toBeVisible();
  await expect(page.getByText('No witness key',{exact:false})).toBeHidden();
  await page.getByText('Witness evidence',{exact:true}).click();
  await expect(page.getByText('signed witness label',{exact:false})).toBeVisible();
  await expect(page.getByText('No witness key has been enrolled for this review.',{exact:false})).toBeVisible();
  await expect(page.getByText('You can’t save this listing from OpenFace yet.',{exact:false})).toBeVisible();
  await page.getByText('Archive scope',{exact:true}).click();
  await expect(page.getByText('Part 1 of 2 · 2 files',{exact:false})).toBeVisible();
  await expect(page.getByText('weights/',{exact:true})).toBeVisible();
  expect(state.reviews[0]).toMatchObject({selection_id:second,offline:false});
  expect(state.plans).toBe(0);expect(state.starts).toBe(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
  expect(errors).toEqual([]);
  if(process.env.SOVEREIGN_QA_SCREENSHOT_DIR){await page.locator('[aria-label="OpenFace metadata review"]').evaluate(element=>window.scrollTo(0,element.getBoundingClientRect().top+window.scrollY-100));await page.screenshot({path:join(process.env.SOVEREIGN_QA_SCREENSHOT_DIR,`openface-${info.project.name}.png`)});}
});

test('source switches control searches independently and saved-only mode keeps the choices',async({page},info)=>{
  const state=await fixture(page,{enabled:true,downloads:true});
  const calls:string[]=[];
  page.on('request',request=>{
    const match=new URL(request.url()).pathname.match(/\/api\/desktop-(hub|pirate-face|openface)-search$/);
    if(match&&!request.postDataJSON().offline)calls.push(match[1]+(request.postDataJSON().listing==='organization'?'-publisher':''));
  });
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  const scope=page.locator('#sovereign-search-meta');
  const saved=page.getByRole('checkbox',{name:'Search saved listings only'});
  const switches=['Hugging Face','Pirate Face','OpenFace'].map(name=>page.getByRole('switch',{name,exact:true}));
  async function toggle(index:number,checked:boolean){
    // The switch follows the saved host preference, which updates asynchronously.
    await switches[index].click();
    await expect(switches[index]).toBeChecked({checked});
  }
  const card=page.getByRole('article',{name:repo,exact:true});
  for(const toggle of switches){
    await expect(toggle).toBeVisible();
    await expect(toggle).toBeChecked();
  }
  await expect(saved).toBeVisible();
  await expect(search).toHaveAttribute('placeholder','Search or paste a link');
  if(process.env.OPENFACE_SHOTS)await page.screenshot({path:join(process.env.OPENFACE_SHOTS,`controls-${info.project.name}.png`),animations:'disabled',scale:'css'});
  await page.getByRole('button',{name:'What can I search for?'}).click();
  await expect(page.getByRole('tooltip')).toContainText('magnet link, CID or file path');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('tooltip')).toHaveCount(0);
  await expect(scope).toContainText('huggingface.co, pirateface.co, https://openface.co');
  const box=await search.boundingBox(),line=await scope.boundingBox();
  expect(line!.y).toBeGreaterThan(box!.y+box!.height);
  await search.fill('demo');
  async function results(names:string,expected:string[]){
    await expect(card.getByText(names,{exact:true})).toBeVisible();
    await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
    expect(calls.splice(0).sort()).toEqual(expected);
  }
  await results('Sovereign · Hugging Face · Pirate Face · OpenFace',['hub','openface','pirate-face','pirate-face-publisher']);
  await toggle(0,false);
  await results('Sovereign · Pirate Face · OpenFace',['openface','pirate-face','pirate-face-publisher']);
  await toggle(1,false);
  await results('Sovereign · OpenFace',['openface']);
  await toggle(2,false);
  await results('Sovereign',[]);
  await expect(scope).toHaveText('Your search stays on this device.');
  await toggle(0,true);
  await results('Sovereign · Hugging Face',['hub']);
  await saved.check();
  await expect(scope).toContainText('Online search is paused');
  await expect(search).toHaveAttribute('placeholder','Search saved listings');
  await toggle(1,true);
  await toggle(2,true);
  await toggle(0,false);
  await expect(scope).toContainText('pirateface.co, https://openface.co');
  await expect(scope).not.toContainText('huggingface.co');
  await search.fill('another model');
  await expect.poll(()=>state.searches.at(-1)).toMatchObject({query:'another model',offline:true});
  await expect(card.getByRole('button',{name:'Review OpenFace metadata'})).toHaveCount(2);
  await expect(card.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  expect(calls).toEqual([]);
  await saved.uncheck();
  await results('Sovereign · Pirate Face · OpenFace',['openface','pirate-face','pirate-face-publisher']);
  await expect(switches[0]).not.toBeChecked();
  await expect(switches[1]).toBeChecked();
  await expect(switches[2]).toBeChecked();
  expect(state.starts).toBe(0);
  expect(state.plans).toBe(0);
});

test('bare filenames search selected networks without a local lookup or an extra click',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:true});
  const requests:string[]=[];
  page.on('request',request=>{
    const match=new URL(request.url()).pathname.match(/\/api\/desktop-(resolve-input|(?:hub|pirate-face|openface|held)-search)$/);
    if(match&&!request.postDataJSON().offline)requests.push(match[1]+' '+request.postDataJSON().query);
  });
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  const saved=page.getByRole('checkbox',{name:'Search saved listings only'});
  for(const name of ['model.gguf','weights.safetensors','My Model.Q4_K_M.GGUF','checkpoint.bin']){
    await search.fill(name);
    await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
    await expect(page.getByRole('button',{name:'Search online',exact:true})).toHaveCount(0);
    await expect(page.getByRole('region',{name:'Local model path'})).toHaveCount(0);
    await expect(page.getByRole('button',{name:'Keep a copy',exact:true})).toHaveCount(1);
    const sent=requests.splice(0).filter(entry=>entry.endsWith(' '+name)).sort();
    expect(sent).toEqual(['held-search','hub-search','openface-search','pirate-face-search'].map(action=>action+' '+name));
  }
  await saved.check();
  await page.getByRole('switch',{name:'Pirate Face',exact:true}).click();
  await expect(page.getByRole('switch',{name:'Pirate Face',exact:true})).not.toBeChecked();
  await search.fill('other.gguf');
  await expect.poll(()=>state.searches.at(-1)).toMatchObject({offline:true,query:'other.gguf'});
  expect(requests.filter(entry=>!entry.startsWith('held-search '))).toEqual([]);
  requests.length=0;
  await saved.uncheck();
  await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
  expect(requests.sort()).toEqual(['held-search other.gguf','hub-search other.gguf','openface-search other.gguf']);
  expect(state.plans).toBe(0);
  expect(state.starts).toBe(0);
});

test('pasted links stay private and only the chosen model name can go online',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:true});
  const calls:string[]=[],resolved:string[]=[];
  page.on('request',request=>{
    const match=new URL(request.url()).pathname.match(/\/api\/desktop-(hub|pirate-face|openface)-search$/);
    if(match&&!request.postDataJSON().offline)calls.push(match[1]+' '+request.postDataJSON().query);
  });
  await page.route('**/api/desktop-resolve-input',route=>{
    const query=route.request().postDataJSON().query;
    resolved.push(query);
    return route.fulfill({json:query.includes('huggingface.co')
      ?{kind:'huggingface',repository:repo,display_name:'demo',normalized:repo}
      :{kind:'mirror',display_name:'Mirror link',normalized:query}});
  });
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  const online=page.getByRole('button',{name:'Search online',exact:true});
  const scope=page.locator('#sovereign-search-meta');
  const saved=page.getByRole('checkbox',{name:'Search saved listings only'});
  for(const link of [
    'https://openface.co/example/demo?token=private#fragment',
    'https://huggingface.co/example/demo/resolve/main/private.gguf?token=private',
    'https://pirateface.co/models/example/demo?key=private',
  ]){
    await search.fill(link);
    await expect.poll(()=>resolved.at(-1)).toBe(link);
    await expect(scope).toContainText('example/demo');
    await expect(scope).not.toContainText('private');
    await expect(online).toBeVisible();
    if(link.includes('huggingface.co'))await expect(page.getByRole('article',{name:'Direct example/demo'})).toBeVisible();
    await page.waitForTimeout(600); // Beyond the online search debounce.
    expect(calls).toEqual([]);
    await online.click();
    await expect.poll(()=>calls.slice().sort()).toEqual(['hub '+repo,'openface '+repo,'pirate-face '+repo]);
    calls.length=0;
  }
  await page.getByRole('switch',{name:'Pirate Face',exact:true}).click();
  await expect(scope).not.toContainText('pirateface.co');
  await expect(online).toBeVisible();
  await saved.check();
  await expect(online).toHaveCount(0);
  await saved.uncheck();
  await online.click();
  await expect.poll(()=>calls.slice().sort()).toEqual(['hub '+repo,'openface '+repo]);
  calls.length=0;
  for(const link of [
    'https://example.invalid/private?signature=hidden',
    'example.invalid?signature=hidden',
    'example.invalid:443/private?signature=hidden',
    'mailto:private@example.invalid',
    'https://user:pass@huggingface.co/example/demo',
    'https://openface.co.example.invalid/example/demo',
    'magnet:?xt=urn:btih:private&tr=https://tracker.invalid',
    's3://private-bucket/model.gguf',
    'file:///private/model.gguf?token=private',
    'see '+'x'.repeat(205)+' https://example.invalid/private',
  ]){
    await search.fill(link);
    await expect(scope).toContainText('This link stays on this device');
    await expect(online).toHaveCount(0);
    await page.waitForTimeout(550);
    expect(calls).toEqual([]);
  }
  expect(state.plans).toBe(0);
  expect(state.starts).toBe(0);
});

test('a local path stays private until requested for that exact text and source choice',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:true});
  const calls:string[]=[];
  page.on('request',request=>{
    const match=new URL(request.url()).pathname.match(/\/api\/desktop-(hub|pirate-face|openface)-search$/);
    if(match&&!request.postDataJSON().offline)calls.push(match[1]+' '+request.postDataJSON().query);
  });
  const path='/example/private/model.gguf';
  await page.route('**/api/desktop-resolve-input',route=>route.fulfill({json:{
    kind:'local_file',display_name:'model.gguf',local_path:route.request().postDataJSON().query,exists:true,
  }}));
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  const online=page.getByRole('button',{name:'Search online',exact:true});
  const saved=page.getByRole('checkbox',{name:'Search saved listings only'});
  const scope=page.locator('#sovereign-search-meta');
  await search.fill(path);
  await expect(page.getByRole('button',{name:/Inspect & add/})).toBeEnabled();
  await expect.poll(()=>state.searches.at(-1)).toMatchObject({offline:true,query:path});
  await expect(scope).toContainText('local path');
  await expect(scope).toContainText('huggingface.co, pirateface.co, https://openface.co');
  expect(calls).toEqual([]);
  await saved.check();
  await expect(online).toHaveCount(0);
  await saved.uncheck();
  await online.click();
  await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
  expect(calls.splice(0).sort()).toEqual(['hub '+path,'openface '+path,'pirate-face '+path]);
  await page.getByRole('switch',{name:'Pirate Face',exact:true}).click();
  await expect(scope).not.toContainText('pirateface.co');
  await expect(online).toBeVisible();
  await online.click();
  await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
  expect(calls.splice(0).sort()).toEqual(['hub '+path,'openface '+path]);
  for(const local of [String.raw`C:\private\folder`,path,'~/models','../folder',String.raw`\\computer\folder`,'./weights.safetensors','models/model.gguf','folder/subfolder/weights.bin','file:///private/model.gguf']){
    await search.fill(local);
    await expect(online).toBeVisible();
    await expect.poll(()=>state.searches.at(-1)).toMatchObject({offline:true,query:local});
  }
  expect(calls).toEqual([]);
  await search.fill(repo);
  await expect(online).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
  expect(calls.sort()).toEqual(['hub '+repo,'openface '+repo]);
  expect(state.plans).toBe(0);
  expect(state.starts).toBe(0);
});

test('an empty network search waits for the selected source and stays distinct from errors',async({page})=>{
  await fixture(page,{otherSources:false,enabled:true});
  let release!:()=>void;
  const wait=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/api/desktop-openface-search',async route=>{
    await wait;
    await route.fulfill({json:{total:0,results:[],next_offset:null}});
  });
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('absent');
  const retry=page.getByRole('button',{name:'Search again',exact:true});
  const empty=page.getByText('No matches on the networks searched.');
  await expect(page.locator('.sk-search-progress')).toBeVisible();
  await expect(retry).toBeDisabled();
  await expect(empty).toHaveCount(0);
  release();
  await expect(empty).toBeVisible();
  await page.route('**/api/desktop-openface-search',route=>route.fulfill({status:503,json:{error:'openface_unavailable'}}));
  await retry.click();
  await expect(page.getByRole('alert')).toContainText('OpenFace');
  await expect(empty).toHaveCount(0);
});

test('saved metadata search and review work with online source disabled',async({page})=>{
  const state=await fixture(page,{otherSources:false});
  await page.goto('/');
  await page.getByRole('checkbox',{name:'Search saved listings only'}).check();
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  await expect(page.getByRole('button',{name:'Review OpenFace metadata'})).toHaveCount(2);
  await page.getByRole('button',{name:'Review OpenFace metadata'}).first().click();
  await expect.poll(()=>state.reviews.length).toBe(1);
  expect(state.searches.every(body=>body.offline===true)).toBe(true);
  expect(state.reviews[0].offline).toBe(true);
  expect(state.enabled).toBe(false);expect(state.plans).toBe(0);expect(state.starts).toBe(0);
});

test('older hosts expose no unsupported OpenFace control',async({page})=>{
  const state=await fixture(page,{supported:false});
  await page.goto('/');
  await expect(page.getByRole('switch',{name:'OpenFace',exact:true})).toHaveCount(0);
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  await expect(page.getByRole('article',{name:repo,exact:true})).toBeVisible();
  expect(state.searches).toHaveLength(0);
  await page.getByRole('navigation',{name:'Sovereign areas'}).getByRole('button',{name:'Settings',exact:true}).click();
  await expect(page.getByRole('article',{name:'OpenFace search'})).toHaveCount(0);
});

test('changing the query cancels the old request and ignores its late result',async({page})=>{
  const state=await fixture(page,{enabled:true,otherSources:false});
  let release:()=>void=()=>{};const late=new Promise<void>(resolve=>{release=resolve;});
  let oldId='';
  await page.route('**/api/desktop-openface-search',async route=>{
    const body=route.request().postDataJSON();state.searches.push(body);
    if(body.query==='old'){oldId=body.request_id;await late;}
    await route.fulfill({json:{results:[{...row(),repository:`example/${body.query}`}],next_offset:null,total:1}});
  });
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('old');
  await expect.poll(()=>oldId).not.toBe('');
  await page.getByRole('searchbox',{name:'Search models'}).fill('new');
  await expect(page.getByRole('article',{name:'example/new',exact:true})).toBeVisible();
  await expect.poll(()=>state.cancelled.includes(oldId)).toBe(true);
  release();
  await expect(page.getByRole('article',{name:'example/old',exact:true})).toHaveCount(0);
  await expect(page.getByRole('article',{name:'example/new',exact:true})).toBeVisible();
});

test('source settings and clearing metadata do not start a search or save',async({page})=>{
  const state=await fixture(page,{otherSources:false});
  await page.goto('/');
  await page.getByRole('navigation',{name:'Sovereign areas'}).getByRole('button',{name:'Settings',exact:true}).click();
  const setting=page.getByRole('article',{name:'OpenFace search'});
  await setting.getByRole('switch',{name:'Search OpenFace'}).click();
  await expect(setting.getByRole('switch',{name:'Search OpenFace'})).toBeChecked();
  await setting.getByRole('textbox',{name:'OpenFace catalog address'}).fill('https://catalog.example/metadata');
  await setting.getByRole('button',{name:'Save catalog address'}).click();
  await expect.poll(()=>state.source).toBe('https://catalog.example/metadata');
  await setting.getByRole('button',{name:'Clear saved OpenFace metadata'}).click();
  await expect(setting.getByRole('status')).toHaveText('Saved OpenFace metadata cleared.');
  expect(state.clears).toBe(1);expect(state.searches).toHaveLength(0);expect(state.plans).toBe(0);expect(state.starts).toBe(0);
});

test('one Keep a copy chooses Hugging Face and pins only the matching archive',async({page},info)=>{
  const errors:string[]=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('console',message=>{if(['error','warning'].includes(message.type()))errors.push(message.text());});
  const state=await fixture(page,{enabled:true,downloads:true});
  await page.emulateMedia({colorScheme:'light'});
  await page.goto('/');
  await expect(page).toHaveURL('/');
  await expect(page).toHaveTitle(/Sovereign/);
  await expect(page.locator('vite-error-overlay')).toHaveCount(0);
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card.getByText(/Sovereign · Hugging Face · Pirate Face · OpenFace/)).toBeVisible();
  const keep=card.getByRole('button',{name:'Keep a copy',exact:true});
  await expect(keep).toHaveCount(1);
  await expect(card.getByRole('button')).toHaveCount(1);
  expect(state.plans).toBe(0);
  for(const theme of ['noon','night']){
    if(theme==='night')await page.getByRole('button',{name:'Change theme'}).click();
    // The page changes instantly, but the card and button transition separately.
    await expect(card).toHaveCSS('background-color',theme==='night'?'rgb(14, 20, 38)':'rgb(255, 255, 255)');
    await expect(keep).toHaveCSS('background-color',theme==='night'?'rgb(255, 162, 74)':'rgb(240, 138, 36)');
    await card.scrollIntoViewIfNeeded();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
    if(process.env.OPENFACE_SHOTS){
      await page.evaluate(()=>document.fonts.ready);
      await page.screenshot({path:join(process.env.OPENFACE_SHOTS,`keep-${theme}-${info.project.name}.png`),animations:'disabled',scale:'css'});
    }
  }
  await keep.click();
  await expect(page.getByText('private on this device',{exact:false})).toBeVisible();
  await expect(page.getByText('private on your model store host',{exact:false})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Start download'})).toBeEnabled();
  expect(state.requests).toEqual([{kind:'receive',origin:'hub',repository:repo,revision,files:['Q4.gguf'],openface_ids:[first],openface_source:state.source}]);
  expect(state.starts).toBe(0);
  expect(state.reviews).toHaveLength(0);
  await page.getByRole('button',{name:'Start download'}).click();
  await expect.poll(()=>state.starts).toBe(1);
  expect(errors).toEqual([]);
});

test('a genuine choice of versions stays explicit',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:false,variants:true});
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card.getByText(/Hugging Face · Pirate Face · OpenFace/)).toBeVisible();
  await expect(card.getByRole('button',{name:'Choose quantization'})).toBeVisible();
  await card.getByRole('button',{name:'Choose quantization'}).click();
  await card.getByRole('option',{name:'Q8'}).click();
  await expect(card.getByText('Q8',{exact:true})).toBeVisible();
  await card.getByRole('button',{name:'Change'}).click();
  await card.getByRole('option',{name:'Q4'}).click();
  expect(state.plans).toBe(0);
  await card.getByRole('button',{name:/Keep a copy/}).click();
  await expect.poll(()=>state.plans).toBe(1);
  expect(state.requests[0]).toEqual({kind:'receive',origin:'hub',repository:repo,revision,files:['Q4.gguf']});
  expect(state.downloads).toBe(false);
});

test('OpenFace requires explicit peer consent and an unconfirmed archive needs acknowledgement',async({page})=>{
  const state=await fixture(page,{enabled:true,otherSources:false,downloads:false});
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await card.getByRole('button',{name:'Choose a version'}).click();
  await expect(card.getByText('Versions and files')).toBeVisible();
  await expect(card.getByRole('button',{name:'Review archive'})).toHaveCount(2);
  expect(state.downloads).toBe(false);
  await card.getByText('Get help from OpenFace peers').click();
  await card.getByRole('button',{name:'Allow OpenFace peer downloads'}).click();
  await expect.poll(()=>state.downloads).toBe(true);
  await card.getByRole('button',{name:'Review archive'}).last().click();
  await expect(card.getByText('Sovereign checks each file when you save it.',{exact:false})).toBeVisible();
  await card.getByRole('button',{name:'Keep a copy'}).click();
  const start=page.getByRole('button',{name:'Start download'});
  await expect(start).toBeDisabled();
  expect(state.requests).toEqual([{kind:'receive',origin:'openface',selection_id:second,expected_source:state.source}]);
  await page.getByRole('checkbox',{name:/couldn’t confirm/}).check();
  await start.click();
  await expect.poll(()=>state.starts).toBe(1);
  expect(state.started[0]).toMatchObject({accept_unconfirmed_origin:true});
});

test('one archive opens its save review without enabling any peers',async({page})=>{
  const state=await fixture(page,{enabled:true,otherSources:false,downloads:false});
  await page.route('**/api/desktop-openface-search',route=>route.fulfill({json:{results:[row()],next_offset:null}}));
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
  const allow=page.getByRole('button',{name:'Allow OpenFace peers and review again'});
  await expect(allow).toBeVisible();
  expect(state.downloads).toBe(false);
  expect(state.starts).toBe(0);
  await allow.click();
  await expect.poll(()=>state.plans).toBe(2);
  expect(state.requests[0]).toEqual(state.requests[1]);
  await expect(page.getByRole('button',{name:'Start download'})).toBeDisabled();
  expect(state.starts).toBe(0);
});

test('Find notes saved versions across pages without sending Library data to sources',async({page},info)=>{
  const state=await fixture(page,{enabled:true,downloads:false});
  const problems:string[]=[];
  page.on('pageerror',err=>problems.push(err.message));
  const other={copy_id:first,manifest_id:'5'.repeat(64),name:'demo',size_bytes:512,member_count:1,details:{repository:'elsewhere/demo'}};
  const saved={...other,copy_id:second,manifest_id:'d'.repeat(64),details:{repository:repo,format:'gguf',quantization:'Q4_K_M'}};
  await page.route('**/api/desktop-resolve-input',route=>route.fulfill({json:{kind:'huggingface',repository:repo,display_name:'demo',normalized:repo}}));
  let copies=[other,saved];
  const lookups:Record<string,unknown>[]=[];
  await page.route('**/api/library*',route=>route.fulfill({json:{host_kind:'sovereign',copies:[other],copy_count:copies.length,openface_discovery:true,openface_search:true,openface_swarm:false,hub_search:true,pirate_face_search:true,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',route=>{
    const body=route.request().postDataJSON();
    lookups.push(body);
    const offset=body.offset;
    return route.fulfill({json:{results:copies.slice(offset,offset+1),total:copies.length,stored_total:copies.length,next_offset:offset+1<copies.length?offset+1:null}});
  });
  const listing={name:'Demo GGUF',card_id:first,format:'gguf',quantization:'Q8',size_bytes:2000,complete_file_map:true,workloads:['text'],details:{repository:repo}};
  await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:second,results:[listing],total:1,next_offset:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  const note='A version is in your Library';
  await expect(card.getByText(note).first()).toBeVisible();
  await expect(card).toContainText('GGUF · Q4_K_M');
  await expect(card).toContainText('OpenFace');
  await expect(card.getByRole('button',{name:'Open in Library'})).toBeEnabled();
  await expect(card.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  const registry=card.getByRole('region',{name:'gguf Q8 version'});
  await expect(card).toContainText('Foxlight registry');
  await expect(page.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  await expect(page.locator('vite-error-overlay')).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  if(process.env.OPENFACE_SHOTS){
    if(info.project.name==='mobile')await page.getByRole('button',{name:'Change theme'}).click();
    await card.evaluate(el=>window.scrollTo(0,window.scrollY+el.getBoundingClientRect().top-310));
    await page.screenshot({path:join(process.env.OPENFACE_SHOTS,`saved-${info.project.name}.png`),animations:'disabled',scale:'css'});
  }
  await card.getByText('Versions and files').click();
  await expect(registry.getByRole('button',{name:'Keep a copy'})).toBeEnabled();
  await expect(registry.getByText('In your Library',{exact:true})).toHaveCount(0);
  await expect(card.getByText('In your Library',{exact:true})).toBeVisible();
  await expect(card.getByRole('button',{name:'Review copy'})).toHaveCount(0);
  await expect(card.getByRole('button',{name:'Review archive'})).toHaveCount(2);
  await expect(card.getByRole('button',{name:'Choose files on Hugging Face'})).toBeEnabled();
  const reads=lookups.length;
  await search.fill(repo);
  await expect.poll(()=>state.searches.length).toBeGreaterThan(1);
  await expect(page.getByRole('article',{name:'Direct '+repo})).toHaveCount(0);
  await expect(card.getByText(note).first()).toBeVisible();
  expect(lookups).toHaveLength(reads);
  expect(lookups.every(body=>body.query===''&&body.purpose==='')).toBe(true);
  expect(state.searches.map(body=>Object.keys(body).sort())).toEqual(state.searches.map(()=>['offline','query','request_id']));
  expect(state.plans).toBe(0);
  copies=[other];
  await expect(registry.getByText(note)).toHaveCount(0);
  await expect(card.getByText(note)).toHaveCount(0);
  await expect(card.getByRole('button',{name:'Keep a copy'})).toBeEnabled();
  expect(problems).toEqual([]);
});

test('a saved manifest with no repository is recognized even without optional metadata',async({page})=>{
  await fixture(page,{otherSources:false,downloads:false});
  const copy={copy_id:first,manifest_id:second,name:'Local archive',size_bytes:100,member_count:1};
  const related={...copy,copy_id:second,manifest_id:'f'.repeat(64),details:{repository:repo,format:'huggingface'}};
  await page.route('**/api/library*',route=>route.fulfill({json:{host_kind:'sovereign',openface_swarm:false,copies:[copy,related],copy_count:2,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',route=>route.fulfill({json:{results:[copy,related],total:2,stored_total:2,next_offset:null}}));
  const held={manifest:second,name:'Public archive',origin_repository:null,format:'mlx',size_bytes:100,mirror_count:1};
  await page.route('**/api/desktop-held-search',route=>route.fulfill({json:{results:[held,{...held,manifest:first,name:'Another archive'},{...held,origin_repository:repo,manifest:'c'.repeat(64)}]}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  await page.getByRole('searchbox',{name:'Search models'}).fill('archive');
  await expect(page.getByRole('article',{name:'Public archive'}).getByText('In your Library',{exact:true})).toBeVisible();
  const relatedResult=page.getByRole('article',{name:repo,exact:true});
  await expect(relatedResult.getByText('A version is in your Library')).toBeVisible();
  await expect(relatedResult).not.toContainText('HUGGINGFACE');
  await expect(page.getByRole('article',{name:'Another archive'}).getByText('In your Library',{exact:true})).toHaveCount(0);
});

const archiveId='d'.repeat(64);
const savedArchive={copy_id:second,manifest_id:archiveId,name:'Demo Q4',size_bytes:1024,member_count:1,details:{repository:repo,format:'gguf',quantization:'Q4_K_M'}};
const unrelated={...savedArchive,copy_id:first,manifest_id:'f'.repeat(64),details:{repository:'elsewhere/demo',format:'gguf',quantization:'Q4_K_M'}};
const listed={manifest:archiveId,name:'Demo Q4',origin_repository:repo,origin_revision:revision,format:'gguf',size_bytes:1024,mirror_count:0,computers:1};

async function savedResults(page:Page,{mixed=false,otherSaved=false}={}){
  const state=await fixture(page,{enabled:mixed,downloads:false,otherSources:mixed,variants:true});
  const local={copies:[unrelated,savedArchive],plans:0,permissionChanges:0,lookups:[] as number[]};
  const other={...listed,manifest:unrelated.manifest_id,name:'Demo Q8',mirror_count:1};
  if(otherSaved)local.copies[0]={...unrelated,name:other.name,details:{...savedArchive.details,quantization:'Q8'}};
  page.on('request',r=>{
    if(r.url().endsWith('/desktop-plan'))local.plans++;
    if(/desktop-.*(swarm|consent)$/.test(r.url()))local.permissionChanges++;
  });
  await page.route('**/api/library*',route=>route.fulfill({json:{host_kind:'sovereign',copies:local.copies.slice(0,1),copy_count:local.copies.length,openface_discovery:true,openface_search:mixed,openface_swarm:false,sovereign_swarm:false,hub_search:mixed,pirate_face_search:mixed,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',route=>{
    const {offset,query}=route.request().postDataJSON();
    local.lookups.push(offset);
    const found=query?[]:local.copies;
    return route.fulfill({json:{stored_total:local.copies.length,total:found.length,results:found.slice(offset,offset+1),next_offset:offset+1<found.length?offset+1:null}});
  });
  await page.route('**/api/desktop-held-search',route=>route.fulfill({json:{results:route.request().postDataJSON().query===archiveId?[]:otherSaved?[listed,other]:[listed]}}));
  await page.route('**/api/desktop-resolve-input',route=>route.fulfill({json:{kind:'manifest_id',manifest_id:archiveId,display_name:'Archive',matching_copy_name:savedArchive.name,matching_copy_id:second,already_saved:true}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  const find=page.getByRole('button',{name:'Find',exact:true});
  const search=page.getByRole('searchbox',{name:'Search models'});
  const card=page.getByRole('article',{name:repo,exact:true});
  const selected=page.getByRole('article',{name:savedArchive.name,exact:true});
  return {state,local,find,search,card,selected};
}

test('Open in Library focuses the exact later receipt, bypasses old filters and never asks peers',async({page},info)=>{
  const {state,local,find,search,card,selected}=await savedResults(page);
  await page.getByRole('searchbox',{name:'Search your saved models'}).fill('hidden by previous filter');
  await expect(page.getByText('No saved models match')).toBeVisible();
  await find.click();
  await search.fill('demo');
  const open=card.getByRole('button',{name:'Open in Library'});
  await expect(open).toBeEnabled();
  await expect(card.getByText('Versions and files')).toBeVisible();
  await expect(card.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  if(info.project.name==='mobile')await page.getByRole('button',{name:'Change theme'}).click();
  await expect(open).toHaveCSS('background-color',info.project.name==='mobile'?'rgb(255, 162, 74)':'rgb(240, 138, 36)');
  if(process.env.OPENFACE_SHOTS){
    await card.evaluate(el=>window.scrollTo(0,window.scrollY+el.getBoundingClientRect().top-315));
    await page.screenshot({path:join(process.env.OPENFACE_SHOTS,`find-open-${info.project.name}.png`),animations:'disabled',scale:'css'});
  }
  local.lookups=[];
  await open.press('Enter');
  await expect(selected).toBeFocused();
  await expect(selected.getByRole('heading',{name:savedArchive.name})).toBeInViewport();
  await expect(selected.getByRole('button',{name:'Use this model'})).toBeEnabled();
  await expect(page.locator('.sk-saved')).toHaveCount(1);
  expect(local.lookups).toEqual([0,1]);
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  if(process.env.OPENFACE_SHOTS)await page.screenshot({path:join(process.env.OPENFACE_SHOTS,`library-exact-${info.project.name}.png`),animations:'disabled',scale:'css'});
  await selected.getByText('Verification details',{exact:true}).click();
  await expect(selected).toContainText(archiveId);
  await page.getByRole('button',{name:'Show all saved models'}).click();
  await expect(page.getByRole('searchbox',{name:'Search your saved models'})).toHaveValue('');
  await page.getByRole('button',{name:'More saved models'}).click();
  await expect(page.locator('.sk-saved')).toHaveCount(2);
  expect([local.permissionChanges,local.plans,state.starts]).toEqual([0,0,0]);
});

test('an exact ID opens its saved copy and a changed receipt never opens a replacement',async({page})=>{
  const {state,local,find,search,selected}=await savedResults(page);
  await find.click();
  await search.fill(archiveId);
  const direct=page.getByRole('region',{name:'Direct manifest identity'});
  const open=direct.getByRole('button',{name:'Open in Library'});
  await expect(direct.getByText('Versions and files')).toBeVisible();
  await open.click();
  await expect(selected).toBeFocused();
  await find.click();
  await expect(open).toBeVisible();
  local.copies[1]={...savedArchive,copy_id:'8'.repeat(64)};
  await open.click();
  await expect(page.getByText('This copy is no longer in your Library.')).toBeVisible();
  await expect(page.locator('.sk-saved')).toHaveCount(0);
  expect([local.plans,state.starts]).toEqual([0,0]);
});

test('a different quantization remains available from a saved network result',async({page})=>{
  const {state,find,search,card}=await savedResults(page,{mixed:true});
  await find.click();
  await search.fill('demo');
  await expect(card).toContainText('OpenFace');
  await expect(card.getByRole('button',{name:'Open in Library'})).toBeEnabled();
  await card.getByText('Versions and files').click();
  await card.getByRole('button',{name:'Choose files on Hugging Face'}).click();
  await expect(card.getByText('Versions and files')).toBeVisible();
  await card.getByRole('combobox',{name:'Version'}).click();
  await page.getByRole('option',{name:/Q8/}).click();
  await card.getByRole('button',{name:/Keep a copy/}).click();
  await expect.poll(()=>state.requests.length).toBe(1);
  expect(state.requests[0].files).toEqual(['Q8.gguf']);
  expect(state.starts).toBe(0);
});

test('when two saved archives match, choose the receipt instead of opening the first',async({page})=>{
  const {state,find,search,card,selected}=await savedResults(page,{otherSaved:true});
  await find.click();
  await search.fill('demo');
  await expect(card.getByRole('button',{name:'Open in Library'})).toHaveCount(0);
  await card.getByRole('button',{name:'Choose a version'}).click();
  await card.getByRole('listitem').filter({hasText:'Demo Q4'}).getByRole('button',{name:'Open in Library'}).click();
  await expect(selected).toBeFocused();
  expect(state.plans).toBe(0);
});

test('an OpenFace selection opens locally, but another subset stays reviewable',async({page})=>{
  const state=await fixture(page,{enabled:true,otherSources:false,downloads:false});
  const copy={...savedArchive,saved_selection:{openface:first}};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',copies:[copy],openface_discovery:true,openface_search:true,openface_swarm:false,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[copy],total:1,stored_total:1,next_offset:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card.getByRole('button',{name:'Open in Library'})).toBeEnabled();
  await card.getByText('Versions and files').click();
  const variants=card.getByRole('listitem');
  await expect(variants.first().getByRole('button',{name:'Open in Library'})).toBeEnabled();
  await expect(variants.last().getByRole('button',{name:'Open in Library'})).toHaveCount(0);
  await variants.last().getByRole('button',{name:'Review archive'}).click();
  await expect(card.getByRole('button',{name:'Keep a copy'})).toBeEnabled();
  await card.getByText('Versions and files').click();
  await variants.first().getByRole('button',{name:'Review archive'}).click();
  await expect(card.getByText(/This selection is in your Library/)).toBeVisible();
  await card.locator('[aria-label="OpenFace metadata review"]').getByRole('button',{name:'Open in Library'}).click();
  await expect(page.getByRole('article',{name:copy.name})).toBeFocused();
  expect(state.plans).toBe(0);
  expect(state.downloads).toBe(false);
});

test('a registry save matches only its catalog and card and keeps other versions available',async({page})=>{
  const state=await fixture(page,{otherSources:false,downloads:false});
  const listing={card_id:'q4',name:'Example GGUF',details:{repository:repo},format:'gguf',quantization:'Q4',size_bytes:1024,workloads:['text'],complete_file_map:true};
  const saved={...savedArchive,saved_selection:{catalog_id:first,card_id:'q4'}};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',copies:[saved],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[saved],total:1,stored_total:1,next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:r.request().postDataJSON().query==='changed'?second:first,results:[listing,{...listing,card_id:'q8',quantization:'Q8'}],total:2,next_offset:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  const card=page.getByRole('article').filter({hasText:listing.name});
  await expect(card.getByRole('button',{name:'Open in Library'})).toBeEnabled();
  await card.getByText('Versions and files').click();
  await expect(card.getByRole('region',{name:'gguf Q4 version'}).getByRole('button',{name:'Open in Library'})).toBeEnabled();
  await expect(card.getByRole('region',{name:'gguf Q8 version'}).getByRole('button',{name:'Keep a copy'})).toBeEnabled();
  await page.getByRole('searchbox',{name:'Search models'}).fill('changed');
  await expect(card.getByRole('button',{name:'Open in Library'})).toHaveCount(0);
  expect(state.plans).toBe(0);
});

for(const source of ['hub','pirate'] as const){
  test(`${source} file review opens only the saved revision and selection, without peer consent`,async({page})=>{
    const state=await fixture(page,{downloads:false});
    const torrent='c'.repeat(40);
    const hash=createHash('sha256').update(JSON.stringify({files:['Q4.gguf'],repository:repo,revision})).digest('hex');
    const copy={...savedArchive,saved_selection:{files:(source==='pirate'?torrent+':':'')+'hub:'+hash}};
    await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',copies:[copy],jobs:[],next_offset:null,hub_search:true,pirate_face_search:true,pirate_face_swarm:false,openface_swarm:false}}));
    await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[copy],total:1,stored_total:1,next_offset:null}}));
    await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{results:[]}}));
    await page.route('**/api/desktop-pirate-face-review',r=>r.fulfill({json:{listed:true,repository:repo,revision,infohash:torrent,on_hub:false,files:[{path:'Q4.gguf',size_bytes:1024},{path:'Q8.gguf',size_bytes:2048}],default_files:['Q4.gguf']}}));
    await page.goto('/');
    await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
    await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
    const card=page.getByRole('article',{name:repo,exact:true});
    await expect(card.getByText(/A version is in your Library/)).toBeVisible();
    if(source==='hub')await card.getByRole('button',{name:'Keep a copy'}).click();
    else{
      await card.getByText('Versions and files').click();
      await card.getByRole('button',{name:'Review Pirate Face version'}).click();
    }
    const open=card.getByRole('button',{name:'Open in Library'});
    await expect(open).toBeEnabled();
    await expect(card.getByText('Versions and files')).toBeVisible();
    await expect(card.getByText('Turn on swarm downloads?')).toHaveCount(0);
    await card.getByText('Files · 1 of 2 selected').click();
    const extra=card.getByRole('checkbox',{name:'Q8.gguf'});
    await extra.check();
    await expect(open).toHaveCount(0);
    if(source==='hub')await expect(card.getByRole('button',{name:/Keep a copy/})).toBeEnabled();
    else await expect(card.getByText('Turn on swarm downloads?')).toBeVisible();
    await extra.uncheck();
    await open.click();
    await expect(page.getByRole('article',{name:copy.name})).toBeFocused();
    expect([state.plans,state.starts]).toEqual([0,0]);
  });
}

const sharedLink='https://openface.co/?repo=model%2Fexample%2Fdemo';
test('OpenFace link shows one exact part and keeps its selection through save review',async({page},info)=>{
  const state=await fixture(page,{links:true,enabled:true,downloads:false});
  await page.goto('/');
  const field=page.getByRole('searchbox',{name:'Search models'});
  await expect(field).toBeVisible();
  const sent:string[]=[];
  page.on('request',request=>{
    const name=new URL(request.url()).pathname.split('/api/desktop-')[1];
    if(name&&request.postData()&&JSON.stringify(request.postDataJSON()).includes('demo'))sent.push(name);
  });
  await field.fill(sharedLink+'&subset=weights-p001-of-002');
  const card=page.getByRole('article',{name:repo,exact:true});
  const keep=card.getByRole('button',{name:'Keep a copy',exact:true});
  await expect(keep).toBeEnabled();
  await expect(card).toContainText('Version '+'e'.repeat(12));
  await expect(field).toBeFocused();
  await expect(keep).toBeInViewport({ratio:1});
  expect(await keep.evaluate(button=>{
    const rect=button.getBoundingClientRect();
    return document.elementFromPoint(rect.left+rect.width/2,rect.top+rect.height/2)===button;
  })).toBe(true);
  await expect(card).toContainText('Part 1 of 2');
  await expect(page.getByRole('button',{name:'Keep a copy',exact:true})).toHaveCount(1);
  await expect(page.getByText('Community mirror URL recognized.',{exact:false})).toHaveCount(0);
  await expect(page.getByText('From Foxlight’s registry',{exact:false})).toHaveCount(0);
  expect(state.links).toEqual([{repository:repo,subset:'weights-p001-of-002',offline:false,expected_source:state.source,request_id:expect.any(String)}]);
  for(const theme of ['noon','night']){
    if(theme==='night')await page.getByRole('button',{name:'Change theme'}).click();
    await expect(keep).toHaveCSS('background-color',theme==='night'?'rgb(255, 162, 74)':'rgb(240, 138, 36)');
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
    if(process.env.OPENFACE_SHOTS)await page.screenshot({path:join(process.env.OPENFACE_SHOTS,'link-'+theme+'-'+info.project.name+'.png'),fullPage:true,animations:'disabled',scale:'css'});
  }
  await card.getByText('Versions and files').click();
  await expect(card.getByText('e'.repeat(40),{exact:true})).toBeVisible();
  await card.getByText(/Files · 1/).click();
  await expect(card.getByText('model.safetensors')).toBeVisible();
  expect(state.reviews).toHaveLength(0);
  expect(sent).toEqual(['openface-link']);
  expect(state.plans).toBe(0);
  await keep.click();
  await expect(page.getByRole('button',{name:'Start download'})).toBeDisabled();
  expect(state.requests).toEqual([{kind:'receive',origin:'openface',selection_id:second,expected_source:state.source}]);
  expect(state.starts).toBe(0);
  expect(state.downloads).toBe(false);
});

test('OpenFace link respects search off, saved only, and extra private URL fields',async({page})=>{
  const state=await fixture(page,{links:true,downloads:false});
  await page.goto('/');
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill(sharedLink);
  await expect(page.getByText('Turn on OpenFace above to check this model.')).toBeVisible();
  expect(state.links).toEqual([]);
  const saved=page.getByRole('checkbox',{name:'Search saved listings only'});
  await saved.check();
  await expect(page.getByText(/Saved listing · Version/)).toBeVisible();
  expect(state.links[0]).toMatchObject({offline:true,repository:repo,subset:''});
  await expect(page.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  await saved.uncheck();
  await search.fill(sharedLink+'&token=private#secret');
  await page.getByRole('switch',{name:'OpenFace',exact:true}).click();
  const check=page.getByRole('button',{name:'Check on OpenFace'});
  await expect(check).toBeVisible();
  expect(state.links).toHaveLength(1);
  await check.click();
  await expect(page.getByRole('button',{name:'Keep a copy'})).toBeEnabled();
  expect(state.links[1]).toEqual({request_id:expect.any(String),expected_source:state.source,repository:repo,subset:'',offline:false});
  expect(state.searches).toEqual([]);
  expect(state.plans).toBe(0);
});

test('OpenFace link refuses invalid references and a different revision',async({page})=>{
  const state=await fixture(page,{links:true,enabled:true,downloads:true});
  await page.goto('/');
  const field=page.getByRole('searchbox',{name:'Search models'});
  for(const link of [sharedLink+'&subset=../private',sharedLink+'&repo=model/other/copy',
    sharedLink+'&revision=main',sharedLink+'&part=1','https://name:private@openface.co/example/demo',
    'https://openface.co/?repo=dataset/example/demo']){
    await field.fill(link);
    await expect(page.getByText(/Paste a complete OpenFace model link|This is a dataset/)).toBeVisible();
  }
  expect(state.links).toHaveLength(0);
  await field.fill('https://openface.co/models/example/demo?revision='+'b'.repeat(40));
  await expect(page.getByRole('alert')).toContainText('different version');
  expect(state.links[0]).toMatchObject({revision:'b'.repeat(40),repository:repo});
  await expect(page.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  expect(state.plans).toBe(0);
});

test('OpenFace link cancellation ignores a late response and a custom catalog stays isolated',async({page})=>{
  const state=await fixture(page,{links:true,enabled:true,downloads:true});
  state.source='https://catalog.example.org/archive';
  let release!:()=>void;
  const later=new Promise<void>(resolve=>{release=resolve;});
  let request='';
  await page.route('**/api/desktop-openface-link',async route=>{
    const body=route.request().postDataJSON();
    if(body.subset)return route.fallback();
    request=body.request_id;
    await later;
    await route.fulfill({status:400,json:{error:'openface_not_listed'}});
  });
  await page.goto('/');
  const field=page.getByRole('searchbox',{name:'Search models'});
  await field.fill(sharedLink);
  await expect(page.getByText(/different OpenFace catalog/)).toBeVisible();
  await field.fill(state.source+'/?repo=model/example/demo');
  await expect.poll(()=>request).not.toBe('');
  await field.fill(state.source+'/api/v1/repos/model/example/demo?subset=weights-p001-of-002');
  await expect.poll(()=>state.cancelled).toContain(request);
  await expect(page.getByRole('button',{name:'Keep a copy'})).toBeEnabled();
  release();
  expect(state.links[0]).toMatchObject({expected_source:state.source,repository:repo,subset:'weights-p001-of-002'});
  await expect(page.getByText('Part 1 of 2 only',{exact:true})).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});

test('OpenFace link opens the exact Library copy and keeps other versions available',async({page})=>{
  const state=await fixture(page,{links:true,enabled:true,downloads:false});
  const copy={...savedArchive,saved_selection:{openface:first}};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',copies:[copy],openface_links:true,openface_discovery:true,openface_search:true,openface_swarm:false,jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[copy],total:1,stored_total:1,next_offset:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  await page.getByRole('searchbox',{name:'Search models'}).fill(sharedLink);
  const card=page.getByRole('article',{name:repo,exact:true});
  await card.getByText('Versions and files').click();
  await expect(card.getByRole('button',{name:/Search for other versions/})).toBeVisible();
  await expect(card.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  await card.getByRole('button',{name:'Open in Library'}).click();
  await expect(page.getByRole('article',{name:copy.name})).toBeFocused();
  expect(state.plans).toBe(0);
});

test('a plain repository has one main action and preserves every signed variant and source',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:false});
  const listing={name:'Demo GGUF',card_id:'q4',format:'gguf',quantization:'Q4',size_bytes:2048,complete_file_map:true,workloads:['text'],details:{repository:repo}};
  const results=[listing,{...listing,card_id:'q8',quantization:'Q8'},
    {...listing,card_id:'other',details:{repository:'another/demo'},name:'Other demo'}];
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:second,results,total:3,next_offset:null}}));
  await page.route('**/api/desktop-resolve-input',r=>r.fulfill({json:{kind:'huggingface',repository:repo,display_name:'demo',normalized:repo}}));
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill(repo);
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card).toContainText('OpenFace · Foxlight registry');
  await expect(page.getByRole('region',{name:'Direct model link'})).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'Other demo'})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Demo GGUF'})).toHaveCount(0);
  await expect(card.getByRole('button',{name:'Choose quantization'})).toHaveCount(1);
  await card.getByText('Versions and files',{exact:true}).click();
  await expect(card.getByRole('button',{name:'Review archive'})).toHaveCount(2);
  await expect(card.getByRole('button',{name:'Review Pirate Face version'})).toBeEnabled();
  await expect(card.getByRole('button',{name:'Choose files on Hugging Face'})).toBeEnabled();
  await expect(card.getByRole('button',{name:'Review copy'})).toBeEnabled();
  await expect(card.getByRole('region',{name:'gguf Q4 version'})).toBeVisible();
  const q8=card.getByRole('region',{name:'gguf Q8 version'});
  await expect(q8.getByText('Verification details')).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await q8.getByRole('button',{name:'Keep a copy'}).click();
  await expect.poll(()=>state.requests).toEqual([{kind:'receive',catalog_id:second,card_id:'q8'}]);
  expect(state.starts).toBe(0);
});

test('a grouped registry receipt opens the exact copy and keeps a different network version available',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:false});
  const saved={...savedArchive,manifest_id:'f'.repeat(64),saved_selection:{catalog_id:first,card_id:'q4'}};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',copies:[saved],jobs:[],next_offset:null,openface_swarm:false,hub_search:true}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[saved],total:1,stored_total:1,next_offset:null}}));
  const listing={card_id:'q4',name:'Example GGUF',details:{repository:repo},format:'gguf',quantization:'Q4',size_bytes:1024,workloads:['text'],complete_file_map:true};
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:first,results:[listing],total:1,next_offset:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card).toContainText('Hugging Face · Foxlight registry');
  await expect(card.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  await card.getByText('Versions and files',{exact:true}).click();
  await expect(card.getByRole('button',{name:'Review copy'})).toBeEnabled();
  await card.getByText('Versions and files',{exact:true}).click();
  await card.getByRole('button',{name:'Open in Library'}).click();
  await expect(page.getByRole('article',{name:saved.name})).toBeFocused();
  expect(state.plans).toBe(0);
});

test('a completed download opens its own Library receipt beyond the first page',async({page})=>{
  const state=await fixture(page);
  const job={job_id:second,kind:'receive',state:'succeeded',name:repo,copy_id:second};
  const other={...unrelated,name:'Same model, different receipt',manifest_id:savedArchive.manifest_id};
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',copies:[other],copy_count:2,jobs:[job],next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>{
    const {offset}=r.request().postDataJSON();
    return r.fulfill({json:{results:offset?[savedArchive]:[other],total:2,stored_total:2,next_offset:offset?null:1}});
  });
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Your Library'})).toBeVisible();
  await page.getByRole('button',{name:'Activity',exact:true}).click();
  await page.getByRole('button',{name:'Open in Library'}).click();
  await expect(page.getByRole('article',{name:savedArchive.name})).toBeFocused();
  await expect(page.getByText(other.name)).toHaveCount(0);
  expect(state.plans).toBe(0);
});

test('late search results preserve a file choice already in progress',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:false});
  await page.route('**/api/desktop-resolve-input',r=>r.fulfill({json:{kind:'huggingface',repository:repo,display_name:'demo',normalized:repo}}));
  let release!:()=>void;
  const ready=new Promise<void>(resolve=>{release=resolve;});
  await page.route(/desktop-(held|hub|pirate-face|openface)-search$/,async route=>{
    const body=route.request().postDataJSON();
    if(body.query===repo)await ready;
    await route.fallback();
  });
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill(repo);
  const direct=page.getByRole('region',{name:'Direct model link'});
  await direct.getByRole('button',{name:'Choose files on Hugging Face'}).click();
  await direct.getByText(/Files · 1 of 2 selected/).click();
  const q8=direct.getByRole('checkbox',{name:/Q8.gguf/});
  await q8.check();
  release();
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card).toContainText('Hugging Face · Pirate Face · OpenFace');
  await expect(q8).toBeChecked();
  await direct.getByRole('button',{name:'Cancel',exact:true}).click();
  await expect(direct).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Keep a copy'})).toHaveCount(1);
  expect(state.plans).toBe(0);
});

async function managedFind(page:Page, saved=false, available=true, pending=false, configured=false){
  const choices:string[]=[];
  const state=await fixture(page,{links:true,enabled:true,downloads:false});
  await page.route('**/api/desktop-browse-sources',r=>{choices.push(r.request().postDataJSON().choice);pending=false;return r.fulfill({json:{}});});
  const copy={...savedArchive,saved_selection:{openface:first}};
  const jobs=saved?[{job_id:second,kind:'receive',state:'succeeded',name:repo,copy_id:copy.copy_id}]:[];
  const copies=saved?[copy]:[];
  await page.route('**/api/library*',r=>r.fulfill({json:{sovereign_find:'sovereign.find.v1',locations:configured?[{location_id:'folder_nas',label:'My NAS',purpose:'private',reachable:true}]:[],default_location_id:configured?'folder_nas':undefined,models:[],jobs:[],copies:[],next_offset:null}}));
  await page.route('**/api/desktop-find-page',r=>r.fulfill({json:{copies,jobs,source_choice_pending:pending,library:{available},openface_links:true,openface_discovery:true,openface_search:true,openface_source:state.source,openface_tracker:state.tracker,openface_swarm:state.downloads,hub_search:state.hub,pirate_face_search:state.pirate,sovereign_swarm:false,pirate_face_swarm:false,next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:copies,total:copies.length,stored_total:copies.length,next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/discovery-read',r=>r.fulfill({json:{sources:[],jobs:[],next_offset:null}}));
  await page.route('**/api/discovery-search',r=>r.fulfill({json:{results:[],next_offset:null}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Find',exact:true}).click();
  return {state,copy,choices};
}

test('managed Find accepts a pinned link before registry setup and preserves catalog controls',async({page})=>{
  const {state}=await managedFind(page);
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill(sharedLink+'&subset=weights-p001-of-002');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card).toContainText('Part 1 of 2');
  const keep=card.getByRole('button',{name:'Keep a copy',exact:true});
  await expect(keep).toHaveCSS('background-color','rgb(240, 138, 36)');
  await page.getByRole('button',{name:'Switch to Night theme'}).click();
  await expect(keep).toHaveCSS('background-color','rgb(255, 162, 74)');
  await expect(page.getByRole('main')).toHaveCount(1);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  await keep.click();
  await expect(page.getByRole('button',{name:'Start download'})).toBeDisabled();
  await expect(page.getByText('The site hosting the files can see your Library computer’s internet address',{exact:false})).toBeVisible();
  await expect(page.getByText('private in your Library',{exact:false})).toBeVisible();
  await expect(page.getByText('private on this device',{exact:false})).toHaveCount(0);
  expect(state.requests).toEqual([{kind:'receive',origin:'openface',selection_id:second,expected_source:state.source}]);
  await page.keyboard.press('Escape');
  await page.getByText('Sources you follow',{exact:true}).click();
  await expect(page.getByRole('button',{name:'Add a source'})).toBeVisible();
});

test('managed Find and Activity both open the exact saved copy after a reload',async({page})=>{
  const {state,copy}=await managedFind(page,true);
  await page.getByRole('searchbox',{name:'Search models'}).fill(sharedLink);
  const card=page.getByRole('article',{name:repo,exact:true});
  await card.getByText('Versions and files').click();
  await expect(card.getByRole('button',{name:/Search for other versions/})).toBeVisible();
  await card.getByRole('button',{name:'Open in Library'}).click();
  await expect(page.getByRole('article',{name:copy.name})).toBeFocused();
  await expect(page.getByRole('button',{name:'Change in Settings'})).toHaveCount(0);
  await expect(page.getByText('Model copies are kept on',{exact:false})).toHaveCount(0);
  await expect(page.getByText('These copies are in your Sovereign Library.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Use this model',exact:true})).toBeVisible();
  await expect(page.getByText('search stays on this device',{exact:false})).toHaveCount(0);
  await page.reload();
  await page.getByRole('button',{name:'Activity',exact:true}).click();
  await page.getByRole('button',{name:'Open in Library'}).click();
  await expect(page.getByRole('article',{name:copy.name})).toBeFocused();
  expect(state.plans).toBe(0);
});

test('managed Library shows only saved copies and finds other versions',async({page})=>{
  const {copy,state}=await managedFind(page,true,true,false,true);
  const llama={...copy,name:'mlx-community/Llama-3.2-1B-Instruct-4bit',details:{base_model:'mlx-community/Llama-3.2-1B-Instruct-bf16',format:'mlx'},saved_selection:{files:['model.safetensors']}};
  const qwen={...copy,name:'Qwen/Qwen3-0.6B-FP8',copy_id:first,details:{repository:'Qwen/Qwen3-0.6B-FP8',format:'safetensors'}};
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[qwen,llama],total:2,stored_total:2,next_offset:null}}));
  await page.getByRole('button',{name:'Library',exact:true}).click();
  const saved=page.locator('article.sk-saved');
  await expect(saved).toHaveCount(2);
  await expect(saved.getByRole('button',{name:'Use this model',exact:true})).toHaveCount(2);
  const lower=page.getByRole('heading',{name:'From Skulk’s Model Store',exact:true});
  await expect(lower).toHaveCount(0);
  const input=(await page.locator('#library-search').boundingBox())!;
  const selector=(await page.locator('.sk-library-toolbar .sk-select-button').boundingBox())!;
  expect(input.height).toEqual(selector.height);
  await saved.last().getByRole('button',{name:'Find other versions'}).click();
  await expect(page.getByRole('searchbox',{name:'Search models',exact:true})).toHaveValue('Llama-3.2-1B-Instruct');
  expect(state.plans).toBe(0);
});

test('managed Use this model checks the exact receipt and requires explicit approval before starting once',async({page})=>{
  const {copy,state}=await managedFind(page,true,true,false,true);
  const id='e'.repeat(64);
  const posts:{action:string;data:unknown}[]=[];
  let blocked=true;
  await page.route('**/api/managed-use-*',route=>{
    const action=route.request().url().split('managed-use-').at(-1)!;
    posts.push({action,data:route.request().postDataJSON()});
    if(blocked)return route.fulfill({status:409,json:{error:'needs_vllm_gpu'}});
    return route.fulfill({json:action==='review'?{review_id:id,model_id:'sovereign/example',requires_owner_approval:true}:{state:action==='place'?'starting':'ready'}});
  });
  await page.getByRole('button',{name:'Library',exact:true}).click();
  const use=page.getByRole('button',{name:'Use this model',exact:true});
  await use.click();
  const sheet=page.getByRole('dialog');
  await expect(sheet).toContainText('CUDA or ROCm');
  await expect(sheet.getByRole('button',{name:'Approve and start'})).toHaveCount(0);
  await sheet.getByRole('button',{name:'Close',exact:true}).click();
  blocked=false;
  await use.click();
  const start=sheet.getByRole('button',{name:'Approve and start'});
  await expect(start).toBeVisible();
  const receipt={action:'review',data:{copy_id:copy.copy_id,manifest_id:copy.manifest_id}};
  expect(posts).toEqual([receipt,receipt]);
  await start.click();
  await expect(sheet).toContainText('Ready in Skulk.');
  expect(posts.slice(2)).toEqual([{action:'place',data:{review_id:id,approve_owner_copy:true}},{action:'status',data:{review_id:id}}]);
  expect(state.plans).toEqual(0);
});

test('managed Use this model recognizes the exact live runner without another approval',async({page})=>{
  await managedFind(page,true,true,false,true);
  const actions:string[]=[];
  await page.route('**/api/managed-use-*',route=>{
    actions.push(route.request().url().split('managed-use-').at(-1)!);
    return route.fulfill({json:{review_id:first,model_id:repo,requires_owner_approval:true,already_ready:true}});
  });
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await page.getByRole('button',{name:'Use this model',exact:true}).click();
  const sheet=page.getByRole('dialog');
  await expect(sheet).toContainText('Ready in Skulk.');
  await expect(sheet.getByRole('button',{name:'Approve and start'})).toHaveCount(0);
  expect(actions).toEqual(['review']);
});

test('managed Use this model checks status without resubmitting an uncertain start',async({page})=>{
  await managedFind(page,true,true,false,true);
  let starts=0;
  await page.route('**/api/managed-use-review',route=>route.fulfill({json:{review_id:first,model_id:repo,requires_owner_approval:false}}));
  await page.route('**/api/managed-use-place',route=>{starts++;return route.abort();});
  await page.route('**/api/managed-use-status',route=>route.fulfill({json:{state:'ready'}}));
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await page.getByRole('button',{name:'Use this model',exact:true}).click();
  const sheet=page.getByRole('dialog');
  await sheet.getByRole('button',{name:'Use in Skulk',exact:true}).click();
  await sheet.getByRole('button',{name:'Check status'}).click();
  await expect(sheet).toContainText('Ready in Skulk.');
  expect(starts).toEqual(1);
});

test('managed Activity shows an empty state only when both job lists are empty',async({page})=>{
  await managedFind(page);
  await page.getByRole('button',{name:'Activity',exact:true}).click();
  await expect(page.getByText('Nothing running',{exact:true})).toBeVisible();
  const job={job_id:second,name:repo,kind:'receive',state:'running',progress:{done:0,total:100}};
  await page.route('**/api/desktop-find-page',r=>r.fulfill({json:{jobs:[job],copies:[],library:{available:true}}}));
  await page.reload();
  await page.getByRole('button',{name:'Activity',exact:true}).click();
  await expect(page.getByRole('heading',{name:repo,exact:true})).toBeVisible();
  await expect(page.getByText('Nothing running',{exact:true})).toHaveCount(0);
  await expect(page.getByRole('heading',{level:1,name:'Activity'})).toHaveCount(1);
});

test('managed Library explains a disconnected store without offering standalone settings',async({page})=>{
  await managedFind(page,true,false);
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await expect(page.getByRole('alert').filter({hasText:'Reconnect the drive or check the folder in Storage.'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Change in Settings'})).toHaveCount(0);
});

test('managed search keeps paths private and respects filename, source and saved-only choices',async({page})=>{
  const {state}=await managedFind(page);
  const calls:string[]=[];
  page.on('request',request=>{
    const match=new URL(request.url()).pathname.match(/\/api\/desktop-(.*)$/);
    if(match&&request.postData()&&request.postDataJSON().query&&!request.postDataJSON().offline){
      calls.push(match[1]+' '+request.postDataJSON().query);
    }
  });
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill('/private/weights/model.gguf');
  await expect(page.getByRole('button',{name:'Search online',exact:true})).toBeVisible();
  await page.waitForTimeout(750);
  expect(calls).toEqual([]);
  await search.fill('model.gguf');
  await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
  await expect(page.getByRole('button',{name:'Keep a copy',exact:true})).toHaveCount(1);
  expect(calls.sort()).toEqual(['held-search','hub-search','openface-search','pirate-face-search','search'].map(action=>action+' model.gguf'));
  await page.getByRole('checkbox',{name:'Search saved listings only'}).check();
  const pirate=page.getByRole('switch',{name:'Pirate Face',exact:true});
  await pirate.click();
  await expect(pirate).not.toBeChecked();
  calls.length=0;
  await search.fill('saved.gguf');
  await expect.poll(()=>state.searches.at(-1)).toMatchObject({offline:true,query:'saved.gguf'});
  expect(calls.filter(call=>/^(hub|pirate-face|openface)-/.test(call))).toEqual([]);
  await page.getByText('Peer downloads',{exact:true}).click();
  const peers=page.getByRole('switch',{name:'OpenFace peer downloads'});
  await peers.click();
  await expect(peers).toBeChecked();
  await peers.click();
  await expect(peers).not.toBeChecked();
});

test('managed Find never sends an OpenFace URL to other sources or substitutes another revision',async({page})=>{
  const {state}=await managedFind(page);
  const seen:string[]=[];
  page.on('request',request=>{
    if(/\/api\/(?:desktop-.*search|discovery-search)/.test(request.url()))seen.push(request.postData()??'');
  });
  const field=page.getByRole('searchbox',{name:'Search models'});
  const link='https://openface.co/models/example/demo?revision='+'b'.repeat(40);
  await field.fill(link);
  await expect(page.getByText(/different version/)).toBeVisible();
  expect(state.links).toEqual([expect.objectContaining({revision:'b'.repeat(40),repository:repo})]);
  expect(seen.filter(body=>body.includes('openface.co')||body.includes(repo))).toEqual([]);
  await expect(page.getByRole('button',{name:'Keep a copy'})).toHaveCount(0);
  expect(state.plans).toBe(0);
});

for(const managed of [false,true]){
  test(`OpenFace tracker is a separate download choice in ${managed?'managed Find':'Settings'}`,async({page})=>{
    const state=managed?(await managedFind(page)).state:await fixture(page,{enabled:true,downloads:false});
    if(managed)await page.getByText('Peer downloads',{exact:true}).click();
    else{
      await page.goto('/');
      await page.getByRole('button',{name:'Settings',exact:true}).first().click();
    }
    const peers=page.getByRole('switch',{name:'OpenFace peer downloads'});
    const tracker=page.getByRole('switch',{name:'Ask OpenFace for more peers'});
    await expect(tracker).toHaveCount(0);
    await peers.click();
    await expect(tracker).not.toBeChecked();
    await expect(page.getByText(/OpenFace’s tracker can help/)).toBeVisible();
    await tracker.click();
    await expect(tracker).toBeChecked();
    await tracker.click();
    await expect(tracker).not.toBeChecked();
    await expect(peers).toBeChecked();
    await tracker.click();
    await expect(tracker).toBeChecked();
    await peers.click();
    await expect(tracker).toHaveCount(0);
    expect(state.tracker).toBe(false);
    expect(state.starts).toBe(0);
  });
}

test('managed first browse names the shared host before choosing sources',async({page})=>{
  const {choices}=await managedFind(page,false,true,true);
  await expect(page.getByText(/everyone using this store/)).toBeVisible();
  await expect(page.getByText(/OpenFace and Pirate Face trackers/)).toBeVisible();
  expect(choices).toEqual([]);
  await page.getByRole('button',{name:'Use all sources'}).click();
  await expect(page.getByRole('searchbox',{name:'Search models'})).toBeVisible();
  expect(choices).toEqual(['all']);
});

test('managed Find searches both catalogs when the browser lacks randomUUID',async({page})=>{
  await page.addInitScript(()=>Object.defineProperty(crypto,'randomUUID',{value:undefined}));
  const errors:string[]=[];
  page.on('pageerror',error=>errors.push(error.message));
  const {state}=await managedFind(page);
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card).toContainText('Pirate Face');
  expect(errors).toEqual([]);
  await expect(card).toContainText('Pirate Face · OpenFace');
  expect(state.searches[0].request_id).toMatch(/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/);
  await card.getByText('Versions and files',{exact:true}).click();
  await expect(card.getByRole('button',{name:'Review Pirate Face version'})).toBeVisible();
  await card.getByRole('button',{name:'Review archive'}).first().click();
  await expect.poll(()=>state.reviews.length).toBe(1);
  expect(state.starts).toBe(0);
});

test('managed custom sources start with all eight options and save only selected permissions',async({page})=>{
  const {choices}=await managedFind(page,false,true,true);
  const writes:[string,boolean][]=[];
  await page.route(/\/api\/desktop-.*-(consent|source|tracker|swarm)$/,r=>{
    writes.push([r.request().url().split('desktop-')[1],r.request().postDataJSON().enabled]);
    return r.fulfill({json:{}});
  });
  await page.getByRole('button',{name:'Choose sources',exact:true}).click();
  const draft=page.getByRole('article').filter({has:page.getByRole('heading',{name:'Choose sources'})});
  const boxes=draft.getByRole('checkbox');
  await expect(boxes).toHaveCount(8);
  for(const option of await boxes.all())await expect(option).toBeChecked();
  await expect(draft).toContainText('everyone using this store');
  await draft.getByLabel('Hugging Face').uncheck();
  await draft.getByLabel('Pirate Face downloads').uncheck();
  await expect(draft.getByLabel('Pirate Face tracker')).toBeDisabled();
  await expect(draft.getByLabel('Pirate Face tracker')).not.toBeChecked();
  await expect(draft.getByLabel('Pirate Face',{exact:true})).toBeChecked();
  await expect(draft.getByLabel('OpenFace tracker')).toBeChecked();
  expect(writes).toEqual([]);expect(choices).toEqual([]);
  await draft.getByRole('button',{name:'Save choices'}).click();
  await expect(page.getByRole('searchbox',{name:'Search models'})).toBeVisible();
  expect(choices).toEqual(['custom']);
  expect(writes).toEqual([['hub-consent',false],['openface-source',true],['pirate-face-consent',true],
    ['sovereign-swarm',true],['openface-swarm',true],['openface-tracker',true]]);
});

test('one Keep a copy resolves Pirate Face and OpenFace without a source picker',async({page})=>{
  const state=await fixture(page,{enabled:true,downloads:true});
  state.hub=false;
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{results:[]}}));
  await page.route('**/api/desktop-openface-search',r=>r.fulfill({json:{results:[row()],next_offset:null}}));
  await page.route('**/api/desktop-pirate-face-review',r=>r.fulfill({json:{listed:true,repository:repo,on_hub:true,revision}}));
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await expect(card.getByText('Pirate Face · OpenFace')).toBeVisible();
  await expect(card.getByRole('button',{name:/Choose a version|Review archive/})).toHaveCount(0);
  await card.getByRole('button',{name:'Keep a copy'}).click();
  await expect.poll(()=>state.requests).toEqual([{kind:'receive',origin:'hub',repository:repo,revision,files:['Q4.gguf'],openface_ids:[first],openface_source:state.source}]);
  expect(state.starts).toBe(0);
});

test('a genuine choice on Pirate Face keeps shards, never enables peers on selection',async({page})=>{
  const state=await fixture(page,{downloads:false});
  state.hub=false;
  await page.route('**/api/desktop-pirate-face-search',r=>r.fulfill({json:{results:[],organization_repositories:[repo]}}));
  const variants=['Demo-Q4_K_M.gguf','Demo-UD-Q8_0-00001-of-00002.gguf'];
  const paths=[...variants,'Demo-UD-Q8_0-00002-of-00002.gguf','mmproj.gguf'];
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{results:[]}}));
  await page.route('**/api/desktop-pirate-face-review',r=>r.fulfill({json:{
    listed:true,repository:repo,revision,infohash:'c'.repeat(40),on_hub:false,variants,
    files:paths.map(path=>({path,size_bytes:1024})),default_files:r.request().postDataJSON().variant?paths.slice(1):[paths[0],paths[3]],
  }}));
  const approvals:unknown[]=[];
  await page.route('**/api/desktop-pirate-face-swarm',r=>{approvals.push(r.request().postDataJSON());return r.fulfill({json:{}});});
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await card.getByRole('button',{name:'Choose quantization'}).click();
  await card.getByRole('option',{name:'UD-Q8_0'}).click();
  await expect(card.getByText('UD-Q8_0',{exact:true})).toBeVisible();
  await card.getByRole('button',{name:'Keep a copy'}).click();
  await expect(card.getByRole('button',{name:'Allow Pirate Face peers and review'})).toBeEnabled();
  expect(approvals).toEqual([]);
  expect(state.requests).toEqual([]);
  await card.getByRole('button',{name:'Allow Pirate Face peers and review'}).click();
  await expect.poll(()=>state.requests).toEqual([{kind:'receive',origin:'pirateface',repository:repo,files:paths.slice(1)}]);
  expect(approvals).toEqual([{enabled:true}]);
  expect(state.starts).toBe(0);
});

for(const [code,message] of [
  ['library_host_unreachable','Skulk can’t reach your Library'],
  ['model_store_host_unreachable','Skulk can’t reach the Model Store'],
])test('managed Use this model keeps the original review after '+code,async({page})=>{
  await managedFind(page,true,true,false,true);
  const actions:string[]=[];
  await page.route('**/api/managed-use-*',route=>{
    const action=route.request().url().split('managed-use-').at(-1)!;
    actions.push(action);
    if(action==='review')return route.fulfill({json:{review_id:first,model_id:repo,requires_owner_approval:true}});
    if(action==='place')return route.fulfill({status:409,json:{error:code}});
    expect(route.request().postDataJSON()).toEqual({review_id:first});
    return route.fulfill({json:{state:'ready'}});
  });
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await page.getByRole('button',{name:'Use this model',exact:true}).click();
  const sheet=page.getByRole('dialog');
  await sheet.getByRole('button',{name:'Approve and start'}).click();
  await expect(sheet).toContainText(message);
  await sheet.getByRole('button',{name:'Check status'}).click();
  await expect(sheet).toContainText('Ready in Skulk.');
  expect(actions).toEqual(['review','place','status']);
});

for(const scenario of ['existing session','files changed','source choices unavailable'])test('Library setup resumes the exact Find quantization once, '+scenario,async({page})=>{
  const changed=scenario==='files changed';
  const {state}=await managedFind(page);
  const computer={name:'Studio',install_id:'studio',can_hold:true,online:true,can_pick:false};
  const drive={name:'External SSD',drive_id:'ssd',kind:'external',free_bytes:4*1024**3,total_bytes:8*1024**3,can_hold:true};
  const location={label:drive.name,location_id:'folder_ssd',purpose:'private',reachable:true,free_bytes:drive.free_bytes};
  let created=false;
  // Exercise both a known missing Library and a location lost during preflight.
  await page.route('**/api/library-host',r=>changed&&!created&&!state.requests.length?r.fulfill({json:{
    computers:[computer],can_choose:false,revision:0,storage_access:'read',state:'ready',name:computer.name,
  }}):r.fulfill({json:{
    computers:[computer],can_choose:!created,revision:created?2:1,storage_access:'read',
    state:created?'ready':'unconfigured',name:created?computer.name:null,
  }}));
  await page.route('**/api/library-drives',r=>r.fulfill({json:{drives:[drive]}}));
  await page.route('**/api/library-review',r=>r.fulfill({json:{review_id:'choose-ssd',install_id:'studio',
    computer:computer.name,drive:drive.name,folder:'Sovereign Library',free_bytes:drive.free_bytes}}));
  await page.route('**/api/library-create',r=>{
    created=true;
    return r.fulfill({json:{created:true}});
  });
  await page.route('**/api/library?*',r=>r.fulfill({json:{sovereign_find:'sovereign.find.v1',
    library_state:created||changed?'ready':undefined,model_store:created?'unreachable':null,
    locations:created?[location]:[],default_location_id:created?location.location_id:null,
    models:[],jobs:[],copies:[],next_offset:null}}));
  if(scenario==='source choices unavailable')await page.route('**/api/desktop-find-page',r=>created?
    r.fulfill({json:{source_choice_pending:true,copies:[],jobs:[],next_offset:null}}):r.fallback());
  const shards=['Q8-00001-of-00002.gguf','Q8-00002-of-00002.gguf','config.json'];
  await page.route('**/api/desktop-hub-review',r=>r.fulfill({json:{
    repository:repo,revision,variants:['Q4.gguf',shards[0]],
    files:['Q4.gguf',...shards].map(path=>({path,size_bytes:1024})),
    default_files:r.request().postDataJSON().variant===shards[0]?shards:['Q4.gguf'],
  }}));
  await page.route('**/api/desktop-plan',r=>{
    state.requests.push(r.request().postDataJSON());
    if(!created)return r.fulfill({status:409,json:{error:'library_not_configured'}});
    if(changed)return r.fulfill({status:409,json:{error:'hub_file_changed'}});
    return r.fulfill({json:{kind:'receive',origin:'hub',name:'Demo',size_bytes:3072,plan_id:first,
      file_count:3,expires_at:Date.now()/1000+600,location_id:location.location_id,free_bytes:drive.free_bytes}});
  });
  await page.reload();
  await page.getByRole('button',{name:'Find',exact:true}).click();
  const search=page.getByRole('searchbox',{name:'Search models'});
  await search.fill('demo');
  const card=page.getByRole('article',{name:repo,exact:true});
  await card.getByRole('button',{name:'Choose quantization'}).click();
  await card.getByRole('option',{name:/Q8/}).click();
  await card.getByRole('button',{name:/Keep a copy/}).click();
  const selection={kind:'receive',origin:'hub',repository:repo,revision,files:shards};
  await page.getByRole('button',{name:/External SSD/}).click();
  expect(state.requests).toEqual(changed?[selection]:[]);
  await page.getByRole('button',{name:'Create Library'}).click();
  const sheet=page.getByRole('dialog');
  const start=sheet.getByRole('button',{name:'Start download'});
  if(scenario==='source choices unavailable'){
    await expect(page.getByRole('button',{name:'Use all sources'})).toBeVisible();
    expect(state.requests).toEqual([]);
    expect(state.starts).toBe(0);
    return;
  }
  if(changed){
    await expect(sheet).toContainText('files don’t match');
    await expect(start).toHaveCount(0);
    await page.keyboard.press('Escape');
    await expect(search).toHaveValue('demo');
    await expect(card.getByText('Q8',{exact:true})).toBeVisible();
    await page.getByRole('button',{name:'Library',exact:true}).click();
    // An unavailable Model Store does not make the selected Sovereign Library unavailable.
    await expect(page.getByText('Your Library is empty')).toBeVisible();
    await expect(page.getByRole('button',{name:'Find a model'})).toBeVisible();
    await expect(page.getByText(/can’t reach the Model Store computer|No installed models to back up/)).toHaveCount(0);
  }else{
    await expect(sheet).toContainText('Demo');
    await expect(sheet.getByText('Quantization',{exact:true})).toBeVisible();
    await expect(sheet.getByText('Q8',{exact:true})).toBeVisible();
    await expect(sheet).toContainText('External SSD');
    await expect(start).toBeEnabled();
  }
  expect(state.requests).toEqual(changed?[selection,selection]:[selection]);
  expect(state.starts).toBe(0);
  if(!changed){
    await start.click();
    await expect.poll(()=>state.started).toEqual([{plan_id:first,operation_id:expect.any(String),confirmed:true}]);
  }
});

for(const managed of [false,true]){
  const mode=managed?'managed':'standalone';
  const adapterRepo='example/Tiny-LoRA';
  const paths=['adapter_model.safetensors','adapter_config.json'];
  const files='hub:'+createHash('sha256').update(JSON.stringify({files:[...paths].sort(),repository:adapterRepo,revision})).digest('hex');
  const adapter={...savedArchive,name:adapterRepo,saved_selection:{files},
    details:{repository:adapterRepo,format:'huggingface',metadata_source:'portable-archive',
      ...(!managed&&{adapter_kind:'lora',base_model:'example/Tiny'})}};
  async function adapterFixture(page:Page,saved:boolean,kind:'adapter'|'full'|'draft'|'knownBase'='adapter'){
    // On a remote HTTP dashboard crypto.subtle is absent.
    await page.addInitScript(()=>Object.defineProperty(window.crypto,'subtle',{value:undefined}));
    const state=managed?(await managedFind(page,false,true,false,true)).state:await fixture(page,{downloads:false});
    const full=kind==='full';
    const copy=kind==='draft'
      ?{...adapter,name:'Example/DFlash2',details:{draft_only:true,repository:'Example/DFlash2',format:'huggingface',metadata_source:'portable-archive'}}
      :full?{...adapter,details:{repository:adapterRepo,format:'huggingface',metadata_source:'portable-archive'}}
      :kind==='knownBase'?{...adapter,details:{...adapter.details,adapter_kind:'lora',base_model:'example/Tiny'}}
      :adapter;
    const copies=saved?[copy]:[];
    const home=()=>({copies,copy_count:copies.length,library:{available:true},jobs:[],next_offset:null,hub_search:true,openface_swarm:false});
    if(managed)await page.route('**/api/desktop-find-page',r=>r.fulfill({json:home()}));
    else await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',...home()}}));
    await page.route('**/api/desktop-copy-search',r=>{
      const {query}=r.request().postDataJSON();
      const rows=copies.filter(copy=>!query||copy.name.includes(query)||query.includes('adapter_model.safetensors')||(full&&query.includes('"path":"config.json"')));
      return r.fulfill({json:{results:rows,stored_total:copies.length,total:rows.length,next_offset:null}});
    });
    await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{results:[]}}));
    await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{results:[{repository:adapterRepo,name:'Tiny-LoRA',owner:'example',library:'peft',gated:false}]}}));
    await page.route('**/api/desktop-hub-review',r=>r.fulfill({json:{
      repository:adapterRepo,revision,library:'peft',variants:[],files:paths.map(path=>({path,size_bytes:1024})),default_files:paths,
    }}));
    await page.route('**/api/desktop-plan',r=>{
      state.plans++;
      return r.fulfill({json:{kind:'receive',origin:'hub',repository:adapterRepo,revision,name:adapterRepo,size_bytes:2048,
        location_id:managed?'folder_nas':undefined,files:Object.fromEntries(paths.map(path=>[path,[1024,first]])),plan_id:first,file_count:2,expires_at:Date.now()/1000+600,
        details:{library:'peft',...(!managed&&{base_model:'example/Tiny'})}}});
    });
    await page.goto('/');
    return {state,copies};
  }

  test(mode+' saved draft models explain why they cannot run independently',async({page})=>{
    const {state}=await adapterFixture(page,true,'draft');
    const card=page.locator('.sk-saved').filter({hasText:'Example/DFlash2'});
    await expect(card).toContainText('Draft model');
    await expect(card).toContainText('can’t run on its own');
    await expect(card.getByRole('button',{name:'Use this model'})).toHaveCount(0);
    expect(state.plans).toBe(0);
  });

  test(mode+' a full model with LoRA in the name keeps its launch action',async({page})=>{
    await adapterFixture(page,true,'full');
    const card=page.locator('.sk-saved').filter({hasText:adapterRepo});
    await expect(card.getByRole('button',{name:'Use this model'})).toBeVisible();
    await expect(card).not.toContainText('can’t run on its own');
  });

  test(mode+' adapter confirmation retries a failed Library check and allows a different revision',async({page})=>{
    const {state,copies}=await adapterFixture(page,false);
    await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('tiny');
    await page.getByRole('article',{name:adapterRepo}).getByRole('button',{name:'Keep a copy'}).click();
    const sheet=page.getByRole('dialog');
    const start=sheet.getByRole('button',{name:'Start download'});
    await expect(start).toBeVisible();
    copies.push({...adapter,saved_selection:{files:'hub:'+'a'.repeat(64)}});
    await page.route('**/api/desktop-copy-search',r=>r.fulfill({status:503,json:{error:'host_unavailable'}}),{times:1});
    await start.click();
    await expect(sheet).toContainText('No download started');
    expect(state.starts).toBe(0);
    await start.click();
    await expect.poll(()=>state.starts).toBe(1);
  });

  test(mode+' saved model actions stay side by side and search for the selected model',async({page})=>{
    await adapterFixture(page,true,'knownBase');
    const baseRepo='example/Tiny';
    await page.route('**/api/desktop-resolve-input',route=>route.fulfill({json:{
      kind:'huggingface',repository:baseRepo,display_name:'Tiny',normalized:baseRepo,
    }}));
    const card=page.locator('.sk-saved').filter({hasText:adapterRepo});
    const base=card.getByRole('button',{name:'Find base model'});
    const other=card.getByRole('button',{name:'Find other versions'});
    await expect(base).toBeVisible();
    await expect(other).toBeVisible();
    await page.evaluate(()=>document.fonts.ready);
    const [left,right]=await Promise.all([base.boundingBox(),other.boundingBox()]);
    expect(left!.y).toBe(right!.y);
    expect(left!.height).toBe(right!.height);
    expect(left!.x+left!.width).toBeLessThan(right!.x);
    await base.click();
    const search=page.getByRole('searchbox',{name:'Search models',exact:true});
    await expect(search).toHaveValue(baseRepo);
    await page.getByRole('button',{name:'Library',exact:true}).click();
    await other.click();
    await expect(search).toHaveValue('Tiny-LoRA');
  });

  test(mode+' adapter Library card explains the dependency and keeps recovery actions',async({page})=>{
    await adapterFixture(page,true);
    const card=page.locator('.sk-saved').filter({hasText:adapterRepo});
    await expect(card).toContainText('LoRA adapter');
    await expect(card).toContainText('can’t run on its own');
    await expect(card.getByRole('button',{name:'Use this model'})).toHaveCount(0);
    await expect(card.getByText('Verification details')).toBeVisible();
    if(!managed){
      await expect(card.getByRole('button',{name:'Find base model'})).toBeVisible();
      await expect(card.getByRole('button',{name:'Back up'})).toBeVisible();
      await expect(card.getByRole('button',{name:'Restore files'})).toBeVisible();
    }
  });

  test(mode+' adapter Find explains the dependency before saving and catches a concurrent completed save',async({page})=>{
    const {state,copies}=await adapterFixture(page,false);
    await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('tiny');
    const card=page.getByRole('article',{name:adapterRepo});
    await expect(card).toContainText('LoRA adapter');
    await card.getByRole('button',{name:'Keep a copy'}).click();
    const sheet=page.getByRole('dialog');
    await expect(sheet).toContainText('can’t run on its own');
    if(!managed)await expect(sheet).toContainText('example/Tiny');
    copies.push(adapter);
    await sheet.getByRole('button',{name:'Start download'}).click();
    await expect(page.getByText('You already have this copy.')).toBeVisible();
    await expect(page.locator('.sk-saved')).toHaveCount(1);
    expect(state.starts).toBe(0);
  });

  test(mode+' adapter exact selection opens from HTTP Find without another plan',async({page})=>{
    const {state}=await adapterFixture(page,true);
    await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('tiny');
    const card=page.getByRole('article',{name:adapterRepo});
    await expect(card.getByText(/A version is in your Library/)).toBeVisible();
    await card.getByRole('button',{name:'Keep a copy'}).click();
    await card.getByRole('button',{name:'Open in Library'}).click();
    await expect(page.locator('.sk-saved')).toHaveCount(1);
    expect(state.plans).toBe(0);
    expect(state.starts).toBe(0);
  });
}

test('an OpenFace archive with adapter files explains the dependency before download',async({page})=>{
  const state=await fixture(page,{enabled:true,otherSources:false,downloads:false});
  await page.route('**/api/desktop-openface-search',route=>route.fulfill({json:{results:[row()],next_offset:null}}));
  await page.route('**/api/desktop-plan',route=>route.fulfill({json:{
    kind:'receive',origin:'openface',plan_id:first,selection_id:first,name:repo,repository:repo,revision,
    size_bytes:2048,file_count:2,details:{origin_check:'matches'},expires_at:Date.now()/1000+600,
    files:['adapter_config.json','adapter_model.safetensors'].map(path=>[repo,revision,path,1024,'sha256:'+second]),
  }}));
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
  const sheet=page.getByRole('dialog');
  await expect(sheet).toContainText('can’t run on its own');
  await expect(sheet.getByRole('button',{name:'Start download'})).toBeEnabled();
  expect(state.starts).toBe(0);
});

test('Keep prefers one weight layout and offers the original archive before saving',async({page})=>{
  const state=await fixture(page,{enabled:true,otherSources:false,downloads:false});
  await page.route('**/api/desktop-openface-search',route=>route.fulfill({json:{results:[{...row(),supports_indexed_save:true}],next_offset:null}}));
  const choices:boolean[]=[];
  await page.route('**/api/desktop-plan',route=>{
    const {prefer_indexed,selection_id}=route.request().postDataJSON();
    expect(selection_id).toBe(first);
    choices.push(prefer_indexed);
    return route.fulfill({json:{kind:'receive',origin:'openface',plan_id:prefer_indexed?first:second,
      name:repo,repository:repo,revision,size_bytes:prefer_indexed?47000000000:94000000000,
      alternate_bytes:prefer_indexed?47000000000:undefined,expires_at:Date.now()/1000+600,
      details:{origin_check:'matches'},file_count:prefer_indexed?12:13}});
  });
  await page.goto('/');
  await page.getByRole('searchbox',{name:'Search models'}).fill('demo');
  await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
  await expect(page.getByText(/one complete set of weights/)).toBeVisible();
  await page.getByRole('button',{name:'Review full archive'}).click();
  await expect(page.getByText(/one complete set of weights/)).toHaveCount(0);
  expect(choices).toEqual([true,false]);
  expect(state.starts).toBe(0);
});

for(const scenario of ['immediate','after closing','unknown','legacy'] as const){
  test('managed Use this model explains a failed load '+scenario,async({page})=>{
    await managedFind(page,true,true,false,true);
    const id='e'.repeat(64);
    const failure={state:'failed',reason:scenario==='unknown'?'/private/model':scenario==='legacy'?undefined:'unsupported_projector'};
    let starts=0;
    await page.route('**/api/managed-use-review',route=>route.fulfill({json:{review_id:id,model_id:repo,requires_owner_approval:false}}));
    await page.route('**/api/managed-use-place',route=>{
      starts++;
      return route.fulfill({json:scenario==='after closing'?{state:'starting'}:failure});
    });
    await page.route('**/api/managed-use-status',route=>{
      expect(route.request().postDataJSON()).toEqual({review_id:id});
      return route.fulfill({json:failure});
    });
    await page.getByRole('button',{name:'Library',exact:true}).click();
    const use=page.getByRole('button',{name:'Use this model',exact:true});
    await use.click();
    const dialog=page.getByRole('dialog');
    await dialog.getByRole('button',{name:'Use in Skulk',exact:true}).click();
    if(scenario==='after closing'){
      await expect(dialog).toContainText('Starting in Skulk');
      await dialog.getByRole('button',{name:'Close',exact:true}).click();
      await expect(dialog).toHaveCount(0);
      await expect(page.getByRole('alert').filter({hasText:'vision projector'})).toContainText('Update Skulk');
      await use.click();
    }
    await expect(dialog).toContainText(scenario==='unknown'||scenario==='legacy'?'failed placement':'vision projector');
    await expect(dialog).not.toContainText('/private/model');
    await expect(dialog).not.toContainText('memory');
    await expect(dialog.getByRole('button',{name:'Check again'})).toBeVisible();
    if(scenario==='immediate'){
      await dialog.getByRole('button',{name:'Close model review'}).click();
      const notice=page.getByRole('alert').filter({hasText:'vision projector'});
      await expect(notice).toBeInViewport();
      await notice.getByRole('button',{name:'Dismiss'}).click();
      await expect(notice).toHaveCount(0);
    }
    expect(starts).toBe(1);
  });
}

test('managed Use this model observes a submitted start after close and rechecks a past success',async({page})=>{
  await managedFind(page,true,true,false,true);
  let starts=0, reviews=0;
  let resume!:()=>void;
  const wait=new Promise<void>(resolve=>{resume=resolve;});
  await page.route('**/api/managed-use-review',route=>{
    reviews++;
    return route.fulfill({json:{review_id:first,model_id:repo,requires_owner_approval:false}});
  });
  await page.route('**/api/managed-use-place',async route=>{
    starts++;await wait;
    await route.fulfill({json:{state:'starting'}});
  });
  await page.route('**/api/managed-use-status',route=>route.fulfill({json:{state:'ready'}}));
  await page.getByRole('button',{name:'Library',exact:true}).click();
  const use=page.getByRole('button',{name:'Use this model',exact:true});
  await use.click();
  const sheet=page.getByRole('dialog');
  await sheet.getByRole('button',{name:'Use in Skulk',exact:true}).click();
  await expect(sheet).toContainText('Checking your saved files');
  await sheet.getByRole('button',{name:'Close',exact:true}).click();
  resume();
  await expect(page.getByText('Started in Skulk.',{exact:true})).toBeVisible();
  await use.click();
  await expect(sheet.getByRole('button',{name:'Use in Skulk',exact:true})).toBeVisible();
  expect(reviews).toBe(2);
  expect(starts).toBe(1);
});
