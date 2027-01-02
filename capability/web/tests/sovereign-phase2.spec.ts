import {test,expect} from '@playwright/test';

const copyId='1'.repeat(64);
const manifestId='2'.repeat(64);
const sampleCopy={copy_id:copyId,manifest_id:manifestId,name:'Tiny Qwen 4B',size_bytes:4*1024**3,member_count:1};
const baseLibrary={host_kind:'sovereign',hub_search:true,pirate_face_search:false,copies:[sampleCopy],copy_count:1,jobs:[],next_offset:null};

async function mountLibrary(page:import('@playwright/test').Page){
  await page.route('**/api/library*',r=>r.fulfill({json:baseLibrary}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[sampleCopy],total:1,stored_total:1,next_offset:null}}));
  await page.route('**/api/desktop-impact-read',r=>r.fulfill({json:{saved_copies:1,saved_bytes:sampleCopy.size_bytes,sharing_copies:0,rare_saved_copies:1,uploaded_today_bytes:0,uploaded_this_month_bytes:0,sharing_running:false,scope_note:'Local only.',by_copy:{}}}));
}

test('Use this model lists Skulk first and prepares a verified zero-copy runtime handoff',async({page})=>{
  await mountLibrary(page);
  await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
    runtimes:[
      {id:'skulk',label:'Skulk',detected:true,default_dir:'/Users/test/.skulk/models',summary:'Prepares a verified model folder for Skulk.'},
      {id:'ollama',label:'Ollama',detected:true,default_dir:'/Users/test/.ollama/models',summary:'Prepares verified GGUF weights plus a ready Modelfile.'},
      {id:'llamacpp',label:'llama.cpp',detected:false,default_dir:null,summary:'Prepares verified GGUF weights and llama-server command.'},
      {id:'lmstudio',label:'LM Studio',detected:false,default_dir:null,summary:'Prepares a clean LM Studio model folder.'},
      {id:'mlx',label:'MLX',detected:false,default_dir:null,summary:'Prepares verified safetensors for mlx_lm.'},
      {id:'folder',label:'Any inference platform (plain folder)',detected:true,default_dir:null,summary:'Materializes verified files into a folder.'},
    ],
  }}));
  await page.route('**/api/desktop-runtime-handoff',r=>{
    const body=r.request().postDataJSON() as {runtime:string};
    return r.fulfill({json:{
      runtime:body.runtime,
      manifest_id:manifestId,
      name:sampleCopy.name,
      destination:`/tmp/handoffs/${body.runtime}/tiny-qwen-4b`,
      file_count:3,
      total_bytes:sampleCopy.size_bytes,
      cloned_files:3,
      copied_files:0,
      zero_copy:true,
      primary_file:'tiny-q4.gguf',
      helper_files:['.sovereign-handoff.json','Modelfile'],
      command:'ollama create tiny-qwen-4b -f /tmp/handoffs/ollama/tiny-qwen-4b/Modelfile',
      instructions:'Run the command below to register these verified GGUF weights in Ollama.',
    }});
  });

  await page.goto('/');
  await page.getByRole('button',{name:'Use this model'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('input[name="runtime-target"]').first()).toHaveAccessibleName('Skulk');
  await dialog.getByLabel('Ollama').check();
  await dialog.getByRole('button',{name:'Prepare for Ollama'}).click();
  await expect(dialog).toContainText('Zero extra disk blocks used via copy-on-write cloning');
  await expect(dialog).toContainText('ollama create tiny-qwen-4b');
});

test('Share sheet supports IPFS CAR v1 export and opt-in Also mirror to Hugging Face with review gate',async({page})=>{
  await mountLibrary(page);
  const cid='bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi';
  const carJobId='a'.repeat(64);
  const hfJobId='b'.repeat(64);
  const carReceipt={
    manifest_id:manifestId,
    name:sampleCopy.name,
    output_path:'/tmp/exports/tiny-qwen.car',
    root_cid:cid,
    ipfs_uri:`ipfs://${cid}`,
    car_bytes:4*1024**3+4096,
    block_count:42,
    file_count:3,
  };
  const hfReceipt={
    published:true,
    manifest_id:manifestId,
    target_repository:'tom/tiny-qwen-mirror',
    repository_url:'https://huggingface.co/tom/tiny-qwen-mirror',
    commit_url:'https://huggingface.co/tom/tiny-qwen-mirror/commit/deadbeef',
    private:false,
    uploaded_lfs_files:1,
    uploaded_inline_files:2,
    embedded_files:['SOVEREIGN_PROVENANCE.md','sovereign-manifest.json'],
  };
  await page.route('**/api/desktop-car-export',r=>r.fulfill({json:{
    job_id:carJobId,
    kind:'car_export',
    state:'running',
    stage:'copying',
    error_code:null,
    output:null,
    receipt:null,
  }}));
  await page.route('**/api/desktop-hf-mirror-review',r=>r.fulfill({json:{
    manifest_id:manifestId,
    name:sampleCopy.name,
    target_repository:'tom/tiny-qwen-mirror',
    private:false,
    licence:'apache-2.0',
    licence_open_default:true,
    file_count:3,
    total_bytes:sampleCopy.size_bytes,
    warnings:['You are publishing this mirror under your own Hugging Face account.'],
    provenance_preview:`# Preserved Mirror: Tiny Qwen 4B\nManifest: ${manifestId}`,
  }}));
  await page.route('**/api/desktop-hf-mirror-publish',r=>r.fulfill({json:{
    job_id:hfJobId,
    kind:'hf_mirror',
    state:'running',
    stage:'copying',
    error_code:null,
    output:null,
    receipt:null,
  }}));
  await page.route('**/api/desktop-job-read',async r=>{
    const body=r.request().postDataJSON() as {job_id:string};
    if(body.job_id===carJobId){
      await r.fulfill({json:{job_id:carJobId,kind:'car_export',state:'succeeded',stage:'succeeded',error_code:null,output:carReceipt.output_path,receipt:carReceipt}});
    }else{
      await r.fulfill({json:{job_id:hfJobId,kind:'hf_mirror',state:'succeeded',stage:'succeeded',error_code:null,output:hfReceipt.commit_url,receipt:hfReceipt}});
    }
  });

  await page.goto('/');
  await page.getByRole('button',{name:'Share',exact:true}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();

  await dialog.getByRole('button',{name:'Export IPFS CAR v1'}).click();
  await expect(dialog).toContainText('CAR v1 exported and verified (42 blocks');
  await expect(dialog).toContainText(cid);

  await dialog.getByLabel('Target Hugging Face repository (your own namespace)').fill('tom/tiny-qwen-mirror');
  await dialog.getByRole('button',{name:'Review mirror & licence'}).click();
  await expect(dialog).toContainText('apache-2.0');
  const publishBtn=dialog.getByRole('button',{name:'Publish mirror to Hugging Face'});
  await expect(publishBtn).toBeDisabled();
  await dialog.getByLabel(/I reviewed the licence and provenance card/).check();
  await expect(publishBtn).toBeEnabled();
  await publishBtn.click();
  await expect(dialog).toContainText('Published preserved mirror to tom/tiny-qwen-mirror');
  await expect(dialog).toContainText('deadbeef');
});

for(const theme of ['noon','night']){
  test(`Skulk offers recovery without repeating a failed start in ${theme}`,async({page})=>{
    await mountLibrary(page);
    const cluster_id='3'.repeat(64);
    await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
      skulk:{state:'connected',cluster_id,label:'Studio'},runtimes:[],
    }}));
    const calls:string[]=[];
    await page.route('**/api/desktop-skulk',r=>{
      const {action}=r.request().postDataJSON();
      calls.push(action);
      return r.fulfill({json:{state:action==='inspect'?'approval_required':'failed',operation_id:'4'.repeat(64)}});
    });
    await page.goto('/');
    if(theme==='night')await page.getByRole('button',{name:'Change theme'}).click();
    await page.getByRole('button',{name:'Use this model'}).click();
    const dialog=page.getByRole('dialog');
    await dialog.getByRole('button',{name:'Approve and start'}).click();
    await expect(dialog.getByRole('status')).toContainText('disk space and memory');
    await dialog.getByRole('button',{name:'Check again'}).click();
    await expect(dialog.getByRole('button',{name:'Approve and start'})).toBeEnabled();
    expect(calls).toEqual(['inspect','approve','inspect']);
  });

  for(const owner of [false,true]) test(`Skulk checks the selected ${owner?'owner':'registry'} copy before an explicit placement in ${theme}`,async({page})=>{
    const errors:string[]=[];
    page.on('pageerror',error=>errors.push(error.message));
    page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
    await mountLibrary(page);
    const cluster_id='3'.repeat(64),operation_id='4'.repeat(64);
    await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
      skulk:{state:'connected',cluster_id,label:'Studio'},runtimes:[],
    }}));
    const calls:string[]=[];
    await page.route('**/api/desktop-skulk',r=>{
      const body=r.request().postDataJSON();
      calls.push(body.action);
      if(body.action==='inspect'){
        expect(body).toEqual({action:'inspect',cluster_id,copy_id:copyId,manifest_id:manifestId});
        return r.fulfill({json:{state:owner?'approval_required':'available',operation_id}});
      }
      expect(body).toEqual({action:body.action,operation_id});
      return r.fulfill({json:{state:body.action===(owner?'approve':'place')?'starting':'ready',operation_id}});
    });
    await page.goto('/');
    await expect(page).toHaveTitle(/Sovereign/);
    if(theme==='night')await page.getByRole('button',{name:'Change theme'}).click();
    await page.getByRole('button',{name:'Use this model'}).click();
    const dialog=page.getByRole('dialog');
    await expect(dialog).toContainText('Studio');
    const use=dialog.getByRole('button',{name:owner?'Approve and start':'Use in Skulk',exact:true});
    if(owner)await expect(dialog).toContainText('Your Library signed this copy');
    await expect(use).toBeEnabled();
    await expect(use).toHaveCSS('background-color',theme==='night'?'rgb(255, 162, 74)':'rgb(240, 138, 36)');
    expect(calls).toEqual(['inspect']);
    await dialog.getByRole('button',{name:'Other apps'}).click();
    await expect(dialog.getByLabel('Ollama')).toBeVisible();
    await dialog.getByRole('button',{name:'Back to Skulk'}).click();
    expect(await dialog.evaluate(n=>n.scrollWidth<=n.clientWidth)).toBe(true);
    await use.click();
    await expect(dialog.getByRole('status')).toContainText('Starting in Skulk');
    await expect(dialog.getByRole('status')).toContainText('Ready in Skulk');
    await expect(use).toHaveCount(0);
    await dialog.getByRole('button',{name:'Done'}).click();
    expect(calls).toEqual(['inspect',owner?'approve':'place','observe']);
    await expect(page.locator('vite-error-overlay')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}

test('a running, unconnected Skulk still has manual handoff only',async({page})=>{
  await mountLibrary(page);
  await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{runtimes:[],skulk:{state:'running'}}}));
  const actions:string[]=[];
  page.on('request',r=>{if(r.url().endsWith('/desktop-skulk'))actions.push(r.url());});
  await page.goto('/');
  await page.getByRole('button',{name:'Use this model'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog.getByText('Running',{exact:true})).toBeVisible();
  await expect(dialog.getByRole('button',{name:'Prepare for Skulk'})).toBeEnabled();
  await expect(dialog.getByRole('button',{name:'Use in Skulk'})).toHaveCount(0);
  expect(actions).toEqual([]);
});

test('no placement without an exact match, check again safely finds a running instance',async({page})=>{
  await mountLibrary(page);
  await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
    runtimes:[],skulk:{state:'connected',cluster_id:'3'.repeat(64),label:'Studio'},
  }}));
  const actions:string[]=[];
  await page.route('**/api/desktop-skulk',r=>{
    actions.push(r.request().postDataJSON().action);
    return r.fulfill({json:actions.length===1?{state:'unavailable'}:{state:'ready',operation_id:'4'.repeat(64)}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Use this model'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toContainText('couldn’t confirm this exact copy');
  await expect(dialog.getByRole('button',{name:'Use in Skulk'})).toHaveCount(0);
  await dialog.getByRole('button',{name:'Check again'}).click();
  await expect(dialog).toContainText('Ready in Skulk');
  expect(actions).toEqual(['inspect','inspect']);
});

for(const theme of ['noon','night']){
  test(`Skulk startup remembers consent until revoked in ${theme}`,async({page})=>{
    await mountLibrary(page);
    let allowed=false;
    const calls:string[]=[];
    await page.route('**/api/library*',r=>r.fulfill({json:{...baseLibrary,skulk_start:allowed}}));
    await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{runtimes:[],startup:{available:true,allowed}}}));
    await page.route('**/api/desktop-skulk-permission',r=>{
      allowed=r.request().postDataJSON().enabled;
      calls.push(allowed?'grant':'revoke');
      return r.fulfill({json:{enabled:allowed}});
    });
    await page.route('**/api/desktop-skulk-start',r=>{
      expect(r.request().postDataJSON()).toEqual({copy_id:copyId,manifest_id:manifestId});
      calls.push('start');
      return r.fulfill({json:{state:'ready'}});
    });
    page.on('request',r=>{if(r.url().endsWith('/desktop-skulk'))calls.push('placement');});
    await page.goto('/');
    if(theme==='night')await page.getByRole('button',{name:'Change theme'}).click();
    const use=page.getByRole('button',{name:'Use this model'});
    const dialog=page.getByRole('dialog');
    const grant=dialog.getByRole('button',{name:'Allow and start'});
    await use.click();
    await expect(grant).toHaveCSS('background-color',theme==='night'?'rgb(255, 162, 74)':'rgb(240, 138, 36)');
    await expect(dialog).toContainText('configured cluster');
    expect(await dialog.evaluate(n=>n.scrollWidth<=n.clientWidth)).toBe(true);
    await dialog.getByRole('button',{name:'Other apps & folders'}).click();
    await expect(dialog.getByLabel('Ollama')).toBeVisible();
    await dialog.getByRole('button',{name:'Back to Skulk'}).click();
    await dialog.getByRole('button',{name:'Close runtime handoff'}).click();
    expect(calls).toEqual([]);
    await use.click();
    await grant.click();
    await expect(dialog).toContainText('Skulk is running.');
    await expect(dialog).toContainText('hasn’t been loaded');
    await dialog.getByRole('button',{name:'Done'}).click();
    await use.click();
    await expect(dialog).toContainText('Skulk is running.');
    await dialog.getByRole('button',{name:'Done'}).click();
    expect(calls).toEqual(['grant','start','start']);
    await page.getByRole('button',{name:'Settings',exact:true}).first().click();
    const setting=page.getByRole('switch',{name:'Start Skulk when I use a model'});
    await expect(setting).toBeChecked();
    await setting.click();
    await expect(setting).not.toBeChecked();
    await page.getByRole('button',{name:'Library',exact:true}).first().click();
    await use.click();
    await expect(grant).toBeVisible();
    expect(calls).toEqual(['grant','start','start','revoke']);
  });
}

test('a timeout needs a deliberate retry and a newly connected Skulk only inspects',async({page})=>{
  await mountLibrary(page);
  const calls:string[]=[];
  let connected=false;
  await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
    runtimes:[],startup:{available:true,allowed:true},
    skulk:connected?{state:'connected',cluster_id:'3'.repeat(64),label:'Studio'}:null,
  }}));
  await page.route('**/api/desktop-skulk-start',r=>{
    connected=calls.length>0;
    calls.push('start');
    return r.fulfill({json:{state:connected?'ready':'timeout'}});
  });
  await page.route('**/api/desktop-skulk',r=>{
    calls.push(r.request().postDataJSON().action);
    return r.fulfill({json:{state:'available',operation_id:'4'.repeat(64)}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Use this model'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toContainText('taking longer');
  expect(calls).toEqual(['start']);
  await dialog.getByRole('button',{name:'Try again'}).click();
  await expect(dialog.getByRole('button',{name:'Use in Skulk',exact:true})).toBeEnabled();
  expect(calls).toEqual(['start','start','inspect']);
});

test('a running installation needs its own Library approval and Settings can revoke it',async({page})=>{
  await mountLibrary(page);
  const offer={installation:'a'.repeat(64),cluster_id:'b'.repeat(64),label:'Home studio'};
  let access=false;
  const actions:string[]=[];
  await page.route('**/api/library*',r=>r.fulfill({json:{...baseLibrary,skulk_access:access,skulk_start:true}}));
  await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
    skulk:access?{state:'connected',label:offer.label,cluster_id:offer.cluster_id}:{state:'running'},
    connection_offer:offer,startup:{allowed:true,available:true},runtimes:[],
  }}));
  await page.route('**/api/desktop-skulk-access',r=>{
    const body=r.request().postDataJSON();
    expect(body).toEqual(body.enabled?{enabled:true,connection:offer}:{enabled:false});
    access=body.enabled;
    return r.fulfill({json:{enabled:access}});
  });
  await page.route('**/api/desktop-skulk',r=>{
    actions.push(r.request().postDataJSON().action);
    return r.fulfill({json:{state:'available',operation_id:'c'.repeat(64)}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Use this model'}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toContainText('Home studio');
  expect(actions).toEqual([]);
  await dialog.getByRole('button',{name:'Connect to Skulk'}).click();
  await expect(dialog.getByRole('button',{name:'Use in Skulk',exact:true})).toBeEnabled();
  expect(actions).toEqual(['inspect']);
  await page.keyboard.press('Escape');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  await page.getByRole('button',{name:'Disconnect Skulk'}).click();
  await expect(page.getByRole('button',{name:'Disconnect Skulk'})).toHaveCount(0);
  expect(access).toBe(false);
  expect(actions).toEqual(['inspect']);
});

for(const closed of [true,false]) test(`desktop failure survives review closure ${closed}`,async({page})=>{
  await mountLibrary(page);
  const cluster_id='3'.repeat(64),operation_id='4'.repeat(64);
  await page.route('**/api/desktop-runtimes-detect',r=>r.fulfill({json:{
    skulk:{state:'connected',cluster_id,label:'Studio'},runtimes:[],
  }}));
  const calls:string[]=[];
  await page.route('**/api/desktop-skulk',r=>{
    const action=r.request().postDataJSON().action;
    calls.push(action);
    return r.fulfill({json:action==='observe'?{state:'failed',operation_id,reason:'unsupported_projector'}
      :{state:action==='inspect'?'available':'starting',operation_id}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Use this model'}).click();
  const dialog=page.getByRole('dialog');
  await dialog.getByRole('button',{name:'Use in Skulk',exact:true}).click();
  if(closed)await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await expect(closed?page.getByRole('alert').filter({hasText:'vision projector'}):dialog).toContainText('vision projector');
  expect(calls).toEqual(['inspect','place','observe']);
  if(closed){
    await page.getByRole('alert').getByRole('button',{name:'Dismiss'}).click();
    await expect(page.getByText(/vision projector/)).toHaveCount(0);
  }
});

for(const disconnected of [false,true]) test(`desktop rechecks a completed start on reopen, offline ${disconnected}`,async({page})=>{
  await mountLibrary(page);
  const cluster_id='3'.repeat(64),operation_id='4'.repeat(64);
  const calls:string[]=[];
  await page.route('**/api/desktop-runtimes-detect',r=>{
    const offline=disconnected&&calls.length>0;
    calls.push('detect');
    return r.fulfill({json:offline?{runtimes:[],startup:{available:true,allowed:true}}:
      {skulk:{state:'connected',cluster_id,label:'Studio'},runtimes:[]}});
  });
  await page.route('**/api/desktop-skulk-start',r=>{
    calls.push('start');
    return r.fulfill({json:{state:'unavailable'}});
  });
  await page.route('**/api/desktop-skulk',r=>{
    const action=r.request().postDataJSON().action;
    calls.push(action);
    return r.fulfill({json:{state:action==='inspect'?'available':'ready',operation_id}});
  });
  await page.goto('/');
  const open=page.getByRole('button',{name:'Use this model'});
  const dialog=page.getByRole('dialog');
  const place=dialog.getByRole('button',{name:'Use in Skulk',exact:true});
  await open.click();
  await place.click();
  await expect(dialog).toContainText('Ready in Skulk');
  await dialog.getByRole('button',{name:'Done',exact:true}).click();
  await open.click();
  if(disconnected)await expect(dialog.getByRole('button',{name:'Prepare for Skulk'})).toBeEnabled();
  else await expect(place).toBeEnabled();
  await expect(dialog).not.toContainText('Ready in Skulk');
  expect(calls).toEqual(['detect','inspect','place','detect',...(disconnected?[]:['inspect'])]);
});

test('desktop reopens a pending start without replacing its observation',async({page})=>{
  await mountLibrary(page);
  const cluster_id='3'.repeat(64),operation_id='4'.repeat(64);
  const calls:string[]=[];
  let finish!:()=>void;
  const pending=new Promise<void>(resolve=>{finish=resolve;});
  await page.route('**/api/desktop-runtimes-detect',r=>{
    calls.push('detect');
    return r.fulfill({json:{skulk:{state:'connected',cluster_id,label:'Studio'},runtimes:[]}});
  });
  await page.route('**/api/desktop-skulk',async r=>{
    const action=r.request().postDataJSON().action;
    calls.push(action);
    if(action==='observe')await pending;
    return r.fulfill({json:{state:action==='inspect'?'available':action==='place'?'starting':'ready',operation_id}});
  });
  await page.goto('/');
  const open=page.getByRole('button',{name:'Use this model'});
  const dialog=page.getByRole('dialog');
  await open.click();
  await dialog.getByRole('button',{name:'Use in Skulk',exact:true}).click();
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await expect.poll(()=>calls.at(-1)).toBe('observe');
  await open.click();
  await expect(dialog).toContainText('Starting in Skulk');
  finish();
  await expect(dialog).toContainText('Ready in Skulk');
  expect(calls).toEqual(['detect','inspect','place','observe']);
});
