import {expect,test,type Page} from '@playwright/test';

const catalogId='a'.repeat(64);
const listing=(name:string,match?:string)=>({
  card_id:name,name,selection:'demo/'+name,details:{repository:'demo/'+name},search_match:match,
  format:'gguf',quantization:'Q4',size_bytes:200,workloads:['text'],download_support:'ready',complete_file_map:true,
});
const held=(name:string,title=name)=>({
  manifest:name,name:title,origin_repository:'demo/'+name,format:'gguf',size_bytes:1,mirror_count:2,
});

async function search(page:Page,managed:boolean){
  const empty={copies:[],jobs:[],locations:[],models:[],next_offset:null};
  const prefs={...empty,openface_discovery:true,openface_search:true,openface_swarm:false,
    hub_search:true,pirate_face_search:true,sovereign_swarm:false,pirate_face_swarm:false};
  const plans:unknown[]=[];
  await page.route('**/api/**',route=>{
    const action=new URL(route.request().url()).pathname.split('/api/')[1];
    const body=route.request().postDataJSON();
    let json:unknown={results:[],sources:[],jobs:[],total:0,stored_total:0,next_offset:null};
    if(action==='library')json=managed?{...empty,sovereign_find:'sovereign.find.v1'}:{...prefs,host_kind:'sovereign'};
    if(action==='desktop-find-page')json=prefs;
    if(action==='desktop-search'){
      const results=body.query?body.offset?[{...listing('Qwen-Next','prefix'),format:'mlx',quantization:'4-bit'}]:[
        listing('HTDemucs'),listing('nomic-embed-text'),listing('Qwen-Registry','prefix'),
        listing('FineTune','family'),{...listing('Z-Image','component'),matched_component:'text encoder'},
      ]:[];
      json={catalog_id:catalogId,results,total:6,next_offset:body.query&&!body.offset?5:null};
    }
    if(action==='desktop-held-search')json={results:[held('DeepSeek-Distill-Qwen'),held('FLUX','FLUX (Qwen encoder + VAE)')]};
    if(action==='desktop-hub-search')json={results:[{repository:'demo/Qwen-Hub',name:'Qwen-Hub',gated:false}]};
    if(action==='desktop-pirate-face-search')json={results:[{repository:'demo/Qwen-Pirate',name:'Qwen-Pirate',size_bytes:400,seeds:2}]};
    if(action==='desktop-openface-search')json={results:[{repository:'demo/Qwen',revision:'b'.repeat(40),
      selection_id:'a'.repeat(64),size_bytes:10000,reported_full_copies:0}],next_offset:null};
    if(action==='desktop-plan')plans.push(body);
    return route.fulfill({json});
  });
  await page.goto('/');
  if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
  await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('QwEn');
  return plans;
}

for(const managed of [false,true]){
  test((managed?'managed':'standalone')+' Qwen results rank names across providers and keep components collapsed',async({page})=>{
    const plans=await search(page,managed);
    const results=page.getByRole('region',{name:'Model network results'});
    const names=results.locator('article.sk-result .sk-model-title').locator('h2,h3');
    const expected=['Qwen','Qwen-Registry','Qwen-Pirate','Qwen-Hub','DeepSeek-Distill-Qwen','FineTune'];
    await expect(names).toHaveText(expected);
    await expect(page.getByText(/HTDemucs|nomic-embed-text/)).toHaveCount(0);
    await expect(page.getByRole('heading',{name:'FLUX'})).toHaveCount(0);
    await expect(page.getByRole('heading',{name:'Z-Image'})).toHaveCount(0);
    await page.getByRole('button',{name:'More models',exact:true}).click();
    await expect(names).toHaveText(['Qwen','Qwen-Next',...expected.slice(1)]);
    await expect(results.getByRole('article').filter({has:page.getByRole('heading',{name:'Qwen-Registry'})})
      .getByText('For Skulk on compatible Windows or Linux computers. Also used by LM Studio, Ollama and Jan.',{exact:true})).toBeVisible();
    await expect(results.getByRole('article').filter({has:page.getByRole('heading',{name:'Qwen-Next'})})
      .getByText('For Skulk or LM Studio on Macs with Apple silicon (M1 or newer).',{exact:true})).toBeVisible();
    await page.getByText('Related models',{exact:true}).click();
    await expect(page.getByRole('heading',{name:'FLUX'})).toBeVisible();
    await expect(page.getByText(/matches the text encoder/)).toBeVisible();
    await expect(page.getByRole('heading',{name:'Z-Image'})).toBeVisible();
    expect(plans).toEqual([]);
    await results.getByRole('article').filter({has:page.getByRole('heading',{name:'Qwen-Registry'})})
      .getByRole('button',{name:'Keep a copy'}).click();
    await expect.poll(()=>plans).toEqual([{kind:'receive',catalog_id:catalogId,card_id:'Qwen-Registry'}]);
  });
}

for(const managed of [false,true]){
  test((managed?'managed':'standalone')+' uses one pager for all sources and shows where new models went',async({page})=>{
    await search(page,managed);
    const offsets:number[]=[];
    await page.route('**/api/desktop-pirate-face-search',r=>r.fulfill({json:{results:[]}}));
    await page.route('**/api/desktop-openface-search',r=>{
      const offset=r.request().postDataJSON().offset??0;
      offsets.push(offset);
      return r.fulfill({json:{results:[{repository:'demo/Qwen-OF'+offset,revision:'e'.repeat(40),
        selection_id:String(offset).repeat(64),size_bytes:123,reported_full_copies:1}],next_offset:offset===0?7:null}});
    });
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('Qwen');
    await expect(page.getByText('No matches on Pirate Face.',{exact:true})).toBeVisible();
    await expect(page.getByRole('heading',{name:'Qwen-OF0'})).toBeVisible();
    await expect(page.getByRole('button',{name:'More OpenFace versions'})).toHaveCount(0);
    const more=page.getByRole('button',{name:'More models',exact:true});
    await expect(more).toHaveCount(1);
    const rect=await more.boundingBox();
    const bottom=await page.getByRole('region',{name:'Model network results'}).locator('article.sk-result').last().boundingBox();
    expect(rect!.y-bottom!.y-bottom!.height).toBeGreaterThanOrEqual(16);
    await more.click();
    await expect(page.getByRole('heading',{name:'Qwen-Next'})).toBeVisible();
    await expect(page.getByRole('heading',{name:'Qwen-OF7'})).toBeVisible();
    await expect(page.getByText('Added 2 models.')).toBeVisible();
    expect(offsets.at(-1)).toBe(7);
    await expect(more).toHaveCount(0);
    await page.getByRole('button',{name:'Show new models'}).click();
    await expect(page.locator('article :focus')).toHaveText(/Qwen-Next|Qwen-OF7/);
  });
}

for(const managed of [false,true]){
  test((managed?'managed':'standalone')+' Pirate Face publisher and keyword searches overlap, page locally and review the exact repository',async({page})=>{
    const ids=Array.from({length:26},(_,i)=>'Qwen/Qwen-Test-'+i);
    const empty={copies:[],jobs:[],locations:[],models:[],next_offset:null};
    const prefs={...empty,pirate_face_search:true,hub_search:false,openface_search:false,openface_swarm:false};
    const requests:string[]=[],reviews:unknown[]=[];
    let finish!:()=>void;
    const slow=new Promise<void>(resolve=>{finish=resolve;});
    await page.route('**/api/**',async route=>{
      const action=new URL(route.request().url()).pathname.split('/api/')[1];
      let json:unknown={results:[],jobs:[],sources:[],stored_total:0,total:0,next_offset:null};
      if(action==='desktop-search')json={catalog_id:catalogId,results:[],total:0,next_offset:null};
      if(action==='library')json=managed?{...empty,sovereign_find:'sovereign.find.v1'}:{...prefs,host_kind:'sovereign'};
      if(action==='desktop-find-page')json=prefs;
      if(action==='desktop-pirate-face-search'){
        const {query,listing}=route.request().postDataJSON();
        requests.push(query+' '+(listing??'keyword'));
        if(!listing)await slow;
        json=listing?{source:'pirateface',results:[],organization_repositories:ids}:
          {source:'pirateface',results:[ids[0],'other/Qwen'].map(repository=>({repository,size_bytes:4096,seeds:7,revision:'d'.repeat(40)}))};
      }
      if(action==='desktop-pirate-face-review'){
        if(!route.request().postDataJSON().discovery)reviews.push(route.request().postDataJSON());
        json={listed:false,repository:ids[25]};
      }
      return route.fulfill({json});
    });
    await page.goto('/');
    if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('Qwen');
    const results=page.getByRole('region',{name:'Model network results'});
    await expect(results.getByRole('article')).toHaveCount(24);
    await expect(results.getByText(/0 B|0 reported peers|null|NaN/)).toHaveCount(0);
    expect(requests.sort()).toEqual(['Qwen keyword','Qwen organization']);
    finish();
    await expect(results.getByRole('article',{name:ids[0],exact:true}).getByText(/4.0 KB/)).toBeVisible();
    await expect(results.getByRole('article',{name:'other/Qwen'})).toHaveCount(1);
    await expect(results.getByRole('article')).toHaveCount(26);
    const more=page.getByRole('button',{name:'More models',exact:true});
    await more.click();
    await expect(results.getByRole('article')).toHaveCount(27);
    await expect(more).toHaveCount(0);
    await expect(page.getByText('Added 1 model.')).toBeVisible();
    await expect(results.getByRole('article',{name:'other/Qwen'})).toHaveCount(1);
    expect(reviews).toEqual([]);
    await results.getByRole('article',{name:ids[25],exact:true}).scrollIntoViewIfNeeded();
    await results.getByRole('article',{name:ids[25],exact:true}).getByRole('button',{name:'Keep a copy'}).click();
    await expect.poll(()=>reviews).toEqual([{repository:ids[25]}]);
  });
}

for(const managed of [false,true]){
  const host=managed?'managed':'standalone';
  test(host+' Qwen results keep a later-page choice when a second source arrives',async({page})=>{
    const base=listing('Qwen-GGUF','prefix');
    const empty={copies:[],jobs:[],locations:[],models:[],next_offset:null};
    const prefs={...empty,pirate_face_search:true,hub_search:false,openface_search:false,openface_swarm:false};
    const plans:unknown[]=[];
    let release!:()=>void;
    const late=new Promise<void>(resolve=>{release=resolve;});
    await page.route('**/api/**',async route=>{
      const action=new URL(route.request().url()).pathname.split('/api/')[1];
      const body=route.request().postDataJSON();
      let json:unknown={results:[],jobs:[],sources:[],stored_total:0,total:0,next_offset:null};
      if(action==='desktop-search')json={catalog_id:catalogId,results:[{...base,quantization_choices:[
        {...base,card_id:'q8',quantization:'Q8',size_bytes:4096},
        {...base,card_id:'other-q4'},
      ]}],total:3,next_offset:1};
      if(action==='library')json=managed?{...empty,sovereign_find:'sovereign.find.v1'}:{...prefs,host_kind:'sovereign'};
      if(action==='desktop-find-page')json=prefs;
      if(action==='desktop-pirate-face-search'&&body.listing){
        await late;
        json={results:[],organization_repositories:[base.details.repository]};
      }
      if(action==='desktop-plan'){
        plans.push(body);
        return route.fulfill({status:400,json:{error:'catalog_changed'}});
      }
      return route.fulfill({json});
    });
    await page.goto('/');
    if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('Qwen');
    const region=page.getByRole('region',{name:'Model network results'});
    await region.getByRole('button',{name:'Choose quantization'}).click();
    await expect(region.getByRole('option')).toHaveCount(2);
    await region.getByRole('option',{name:/Q8/}).click();
    release();
    await expect(region.getByText('Pirate Face · Foxlight registry')).toBeVisible();
    await expect(region.getByText('Q8 · 4.0 KB')).toBeVisible();
    expect(plans).toEqual([]);
    await region.getByRole('button',{name:'Keep a copy'}).click();
    await expect.poll(()=>plans).toEqual([{kind:'receive',catalog_id:catalogId,card_id:'q8'}]);
  });
}

for(const managed of [false,true]){
  test((managed?'managed':'standalone')+' background options only read visible Pirate Face hits and remember the revision',async({page})=>{
    const empty={copies:[],jobs:[],locations:[],models:[],next_offset:null};
    const prefs={...empty,pirate_face_search:true,hub_search:false,openface_search:false,openface_swarm:false};
    const revision='b'.repeat(40);
    const rows=Array.from({length:18},(_,i)=>({name:'Qwen-'+String(i).padStart(2,'0'),repository:'Qwen/Qwen-'+String(i).padStart(2,'0'),revision,seeds:1,size_bytes:1024}));
    const lookups:string[]=[],unexpected:string[]=[];
    let release!:()=>void;
    const wait=new Promise<void>(resolve=>{release=resolve;});
    await page.route('**/api/**',async route=>{
      const action=new URL(route.request().url()).pathname.split('/api/')[1];
      const body=route.request().postDataJSON();
      let json:unknown={results:[],jobs:[],sources:[],stored_total:0,total:0,next_offset:null};
      if(action==='library')json=managed?{...empty,sovereign_find:'sovereign.find.v1'}:{...prefs,host_kind:'sovereign'};
      if(action==='desktop-find-page')json=prefs;
      if(action==='desktop-search')json={catalog_id:catalogId,results:[],total:0,next_offset:null};
      if(action==='desktop-pirate-face-search'&&!body.listing)json={results:rows};
      if(action==='desktop-pirate-face-review'&&body.discovery){
        lookups.push(body.repository);
        await wait;
        json={repository:body.repository,revision,infohash:'c'.repeat(40),variants:['model-Q4_K_M.gguf','model-Q8_0.gguf']};
      }else if(/^desktop-(hub|start|plan|pirate-face-review|pirate-face-swarm|openface)/.test(action))unexpected.push(action);
      return route.fulfill({json});
    });
    await page.goto('/');
    if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
    await page.getByRole('searchbox',{name:'Search models',exact:true}).fill('Qwen');
    const card=page.getByRole('article',{name:rows[0].repository,exact:true});
    await card.scrollIntoViewIfNeeded();
    await expect.poll(()=>lookups.length).toBe(2);
    await expect(card.getByText('Checking options…')).toBeVisible();
    release();
    const choose=card.getByRole('button',{name:'Choose quantization'});
    await choose.click();
    await card.getByRole('option',{name:'Q8_0'}).click();
    await expect(card.getByRole('button',{name:'Keep a copy'})).toBeEnabled();
    await expect(card.getByText(/1.0 KB/)).toHaveCount(0);
    await page.getByRole('button',{name:'Search again',exact:true}).click();
    await expect(choose).toBeVisible();
    expect(lookups.filter(name=>name===rows[0].repository)).toHaveLength(1);
    expect(lookups).not.toContain(rows.at(-1)!.repository);
    expect(unexpected).toEqual([]);
  });
}
