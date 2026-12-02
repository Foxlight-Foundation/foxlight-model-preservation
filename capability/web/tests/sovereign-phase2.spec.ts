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
  const labels=await dialog.locator('input[name="runtime-target"]').evaluateAll(nodes=>nodes.map(n=>n.closest('label')?.textContent?.trim()??''));
  expect(labels[0]).toBe('Skulk');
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
