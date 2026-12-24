import {expect,test} from '@playwright/test';

for(const managed of [false,true])test((managed?'capability':'standalone')+' keeps the Find session and follows the exact save',async({page},testInfo)=>{
  if(testInfo.project.name==='mobile')await page.setViewportSize({width:320,height:720});
  const errors:string[]=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{if(['error','warning'].includes(m.type()))errors.push(m.text());});
  const folder={location_id:'folder_nas',label:'My NAS',purpose:'private',reachable:true};
  const job={job_id:'1'.repeat(64),kind:'receive',state:'running',stage:'download',bytes_received:50,bytes_total:100,name:'Qwen 76',copy_id:null};
  const history=Array.from({length:15},(_,i)=>({...job,job_id:'old'+i,state:'succeeded',name:'Earlier '+i}));
  const models=Array.from({length:100},(_,i)=>({name:'Qwen '+i,card_id:String(i).padStart(64,'0'),format:'gguf',size_bytes:100,workloads:['text'],download_support:'ready',complete_file_map:true}));
  let started=false,searches=0,net=0;
  let release!:()=>void;
  const hold=new Promise<void>(resolve=>{release=resolve;});
  await page.route('**/api/**',async r=>{
    const action=new URL(r.request().url()).pathname.split('/api/')[1];
    let json:unknown={results:[],sources:[],jobs:[],total:0,next_offset:null};
    const data={host_kind:'sovereign',openface_swarm:false,hub_search:true,copies:[],library:{available:true,path:'/example'},jobs:started?[...history,job]:history,next_offset:null};
    if(action==='library')json=managed?{sovereign_find:'sovereign.find.v1',copies:[],jobs:[],locations:[folder],default_location_id:folder.location_id,models:[],next_offset:null}:data;
    if(action==='desktop-find-page')json=data;
    if(action==='desktop-search'){
      searches++;
      json={catalog_id:'b'.repeat(64),results:r.request().postDataJSON().query?models:[],total:100,next_offset:null};
    }
    if(action==='desktop-hub-search'){net++;await hold;json={results:[{repository:'else/Qwen',name:'Late Qwen'}]};}
    if(action==='desktop-plan')json={kind:'receive',plan_id:'a'.repeat(64),name:job.name,size_bytes:100,location_id:folder.location_id,free_bytes:1000,required_free_bytes:200,expires_at:9999999999};
    if(action==='desktop-start'){started=true;json=job;}
    return r.fulfill({json});
  });
  await page.goto('/');
  if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
  const input=page.getByRole('searchbox',{name:'Search models'});
  await expect(input).toBeVisible();
  expect(page.url()).toContain('127.0.0.1');
  expect(await page.title()).toContain('Sovereign');
  await expect(page.locator('vite-error-overlay')).toHaveCount(0);
  const top=await input.evaluate(el=>el.getBoundingClientRect().top);
  await input.fill('Qwen');
  await expect(page.locator('.sk-search-progress')).toContainText('Finding matches...');
  await expect(page.locator('.sk-search-progress')).toContainText('Still finding...');
  await expect.poll(()=>net).toBe(1);
  expect(await input.evaluate(el=>el.getBoundingClientRect().top)).toBe(top);
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBe(true);
  const tools=page.getByRole('group',{name:'Find tools'});
  const badge=page.locator('.sk-search-progress');
  const tooltip=tools.getByRole('tooltip');
  const center=async(el:typeof tools)=>el.evaluate(node=>{const r=node.getBoundingClientRect();return r.y+r.height/2;});
  await expect(tools.getByRole('button')).toHaveCount(managed?1:3);
  expect(Math.abs(await center(tools)-await center(badge))).toBeLessThan(1);
  const screen=async(suffix:string)=>{
    if(process.env.SOV_SCREEN_DIR)await page.screenshot({path:process.env.SOV_SCREEN_DIR+'/'+(managed?'capability':'standalone')+'-'+testInfo.project.name+suffix+'.png',scale:'css'});
  };
  await screen('');
  if(testInfo.project.name==='desktop'){
    const first=tools.getByRole('button').first();
    await first.hover();
    await expect(tooltip).toContainText(managed?'Foxlight registry':'.foxhandoff');
    if(!managed){
      await tools.getByRole('button',{name:'Signed collections'}).hover();
      await expect(tooltip).toContainText('space you choose');
    }
    await tooltip.evaluate(el=>Promise.all(el.getAnimations().map(a=>a.finished)));
    await screen('-hover');
    await page.keyboard.press('Escape');
    await expect(tooltip).toHaveCount(0);
    await expect(input).toHaveValue('Qwen');
    await page.mouse.move(1,1);
    await input.focus();
    await page.keyboard.press('Shift+Tab');
    await expect(page.getByRole('button',{name:'Stop search'})).toBeFocused();
    await page.keyboard.press('Shift+Tab');
    await expect(tooltip).toContainText('Foxlight registry');
    await page.keyboard.press('Escape');
    await expect(tooltip).toHaveCount(0);
  }else{
    const refresh=tools.getByRole('button',{name:'Refresh catalog'});
    const box=(await refresh.boundingBox())!;
    const client=await page.context().newCDPSession(page);
    await client.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:box.x+22,y:box.y+22}]});
    await expect(tooltip).toContainText('Foxlight registry');
    await client.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
    await client.detach();
    await expect(tooltip).toBeVisible();
    await page.locator('.sk-hero h1').tap();
    await expect(tooltip).toHaveCount(0);
  }
  expect(await input.evaluate(el=>el.getBoundingClientRect().top)).toBe(top);
  await page.getByRole('button',{name:'Stop search'}).click();
  release();
  await expect(page.getByRole('button',{name:'Search again',exact:true})).toBeEnabled();
  const row=page.locator('[data-find-id]').filter({has:page.getByRole('heading',{name:job.name,exact:true})}).first();
  await row.evaluate(el=>el.scrollIntoView({block:'center'}));
  await row.evaluate(el=>Promise.all(el.getAnimations().map(a=>a.finished)));
  const offset=await row.evaluate(el=>el.getBoundingClientRect().top);
  await row.getByRole('button',{name:'Keep a copy',exact:true}).click();
  const count=searches;
  await page.getByRole('button',{name:'Start download'}).click();
  await expect(page.locator('.sk-job').first()).toContainText(job.name);
  await expect.poll(()=>page.evaluate(()=>scrollY)).toBe(0);
  await page.evaluate(()=>window.scrollTo(0,600));
  await page.getByRole('button',{name:'Find',exact:true}).click();
  await expect(input).toHaveValue('Qwen');
  await expect(row.getByRole('button',{name:'View in Activity'})).toBeVisible();
  await expect.poll(async()=>Math.abs(await row.evaluate(el=>el.getBoundingClientRect().top)-offset)).toBeLessThan(1);
  await expect(row.getByRole('button',{name:'Keep a copy',exact:true})).toHaveCount(0);
  await expect(page.getByText('Late Qwen')).toHaveCount(0);
  expect(searches).toBe(count);
  expect(net).toBe(1);
  await row.getByRole('button',{name:'View in Activity'}).click();
  await expect(page.locator('.sk-job').first()).toContainText(job.name);
  job.state='failed';
  await page.getByRole('button',{name:'Find',exact:true}).click();
  await expect(row.getByRole('button',{name:'Keep a copy',exact:true})).toBeVisible();
  expect(errors).toEqual([]);
});
