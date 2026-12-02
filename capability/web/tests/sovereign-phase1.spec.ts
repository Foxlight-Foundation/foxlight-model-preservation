import {test,expect} from '@playwright/test';

const baseLibrary={host_kind:'sovereign',hub_search:true,pirate_face_search:false,copies:[],jobs:[],next_offset:null};

test('universal paste resolves IPFS CID, exact manifest ID, and local folder path into adopt',async({page})=>{
  const manifest='a'.repeat(64);
  const cid='bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi';
  await page.route('**/api/library*',r=>r.fulfill({json:baseLibrary}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>r.fulfill({json:{mirrors:0}}));
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[]}}));
  await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{source:'huggingface',results:[]}}));
  await page.route('**/api/desktop-resolve-input',async r=>{
    const body=r.request().postDataJSON() as {query:string};
    if(body.query.startsWith('ipfs://')){
      return r.fulfill({json:{kind:'ipfs',normalized:`ipfs://${cid}/model.gguf`,display_name:'model.gguf',cid,subpath:'model.gguf'}});
    }
    if(body.query===manifest){
      return r.fulfill({json:{kind:'manifest_id',normalized:manifest,display_name:`Manifest ${manifest.slice(0,12)}`,manifest_id:manifest,already_saved:false}});
    }
    if(body.query==='/tmp/local-gguf'){
      return r.fulfill({json:{kind:'local_folder',normalized:'/tmp/local-gguf',display_name:'local-gguf',local_path:'/tmp/local-gguf',exists:true}});
    }
    return r.fulfill({status:400,json:{error:'input_unrecognized'}});
  });
  await page.route('**/api/desktop-adopt-review',r=>r.fulfill({json:{path:'/tmp/local-gguf',name:'local-gguf',detected_repository:null,detected_revision:null,format:'gguf',licence:'apache-2.0',files:[{path:'model.gguf',size_bytes:2048,weight:true}],default_files:['model.gguf'],total_bytes:2048,same_volume:true}}));

  await page.goto('/');
  const search=page.getByPlaceholder('Search by name, use, or paste a Hugging Face link');

  await search.fill(`ipfs://${cid}/model.gguf`);
  await expect(page.getByRole('region',{name:'Recognized model reference'})).toBeVisible();
  await expect(page.getByText('IPFS reference',{exact:true})).toBeVisible();

  await search.fill(manifest);
  await expect(page.getByRole('region',{name:'Direct manifest identity'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Fetch from community mirrors'})).toBeVisible();

  await search.fill('/tmp/local-gguf');
  await expect(page.getByRole('region',{name:'Local model path'})).toBeVisible();
  await page.getByRole('button',{name:/Inspect & add without re-downloading/}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel('Model name')).toHaveValue('local-gguf');
  await expect(dialog).toContainText('copy-on-write cloning');
});

test('Hub review shows local deduplication savings and reduced download size',async({page})=>{
  await page.route('**/api/library*',r=>r.fulfill({json:baseLibrary}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>r.fulfill({json:{mirrors:0}}));
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[]}}));
  await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{source:'huggingface',results:[]}}));
  await page.route('**/api/desktop-resolve-input',r=>r.fulfill({json:{kind:'huggingface',normalized:'acme/tiny',display_name:'tiny',repository:'acme/tiny'}}));
  await page.route('**/api/desktop-hub-review',r=>r.fulfill({json:{
    repository:'acme/tiny',
    revision:'b'.repeat(40),
    licence:'apache-2.0',
    gated:false,
    task:'text-generation',
    library:'gguf',
    variants:[],
    files:[
      {path:'tokenizer.json',size_bytes:1024*1024,weight:false},
      {path:'model.gguf',size_bytes:4*1024*1024,weight:true},
    ],
    default_files:['tokenizer.json','model.gguf'],
    dedup:{
      total_files:2,
      total_bytes:5*1024*1024,
      reused_files:1,
      reused_bytes:1024*1024,
      download_files:1,
      download_bytes:4*1024*1024,
      unknown_hash_files:0,
      reused_paths:['tokenizer.json'],
    },
  }}));

  await page.goto('/');
  await page.getByPlaceholder('Search by name, use, or paste a Hugging Face link').fill('acme/tiny');
  await page.getByRole('button',{name:'Choose files on Hugging Face'}).click();
  await expect(page.getByText(/Already on this device:/)).toBeVisible();
  await expect(page.getByRole('button',{name:/to download/})).toBeVisible();
});

test('Scan this computer discovers local runtime models and confirms Hugging Face origin hashes',async({page})=>{
  await page.route('**/api/library*',r=>r.fulfill({json:{...baseLibrary,copies:[],copy_count:0}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
  await page.route('**/api/desktop-impact-read',r=>r.fulfill({json:{saved_copies:0,saved_bytes:0,sharing_copies:0,rare_saved_copies:0,uploaded_today_bytes:0,uploaded_this_month_bytes:0,sharing_running:false,scope_note:'Local only.',by_copy:{}}}));
  await page.route('**/api/desktop-adopt-discover',r=>r.fulfill({json:{
    models:[{
      path:'/tmp/hf/snapshots/'+'f'.repeat(40),
      name:'tiny-hf',
      source_runtime:'huggingface',
      format:'gguf',
      detected_repository:'acme/tiny-hf',
      detected_revision:'f'.repeat(40),
      licence:'apache-2.0',
      file_count:2,
      total_bytes:2*1024*1024,
      same_volume:true,
      already_saved:false,
    }],
    scanned_roots:[{runtime:'huggingface',path:'/tmp/hf'}],
    truncated:false,
  }}));
  await page.route('**/api/desktop-adopt-review',r=>r.fulfill({json:{
    path:'/tmp/hf/snapshots/'+'f'.repeat(40),
    name:'tiny-hf',
    source_runtime:'huggingface',
    detected_repository:'acme/tiny-hf',
    detected_revision:'f'.repeat(40),
    format:'gguf',
    licence:'apache-2.0',
    files:[{path:'model.gguf',size_bytes:2*1024*1024,weight:true}],
    default_files:['model.gguf'],
    total_bytes:2*1024*1024,
    same_volume:true,
  }}));
  await page.route('**/api/desktop-adopt-confirm-origin',r=>r.fulfill({json:{
    confirmed:true,
    repository:'acme/tiny-hf',
    revision:'f'.repeat(40),
    matched_files:1,
    mismatched_files:[],
    unverified_files:[],
    extra_local_files:[],
    missing_upstream_files:[],
  }}));

  await page.goto('/');
  await page.getByRole('button',{name:'Library',exact:true}).click();
  await page.getByRole('button',{name:'Add from folder',exact:true}).first().click();
  const dialog=page.getByRole('dialog');
  await dialog.getByRole('button',{name:'Scan this computer'}).click();
  await expect(dialog).toContainText('tiny-hf');
  await expect(dialog).toContainText('Hugging Face cache');
  await dialog.getByRole('button',{name:'Select',exact:true}).click();
  await dialog.getByRole('button',{name:'Confirm hashes against Hugging Face'}).click();
  await expect(dialog).toContainText('Confirmed against acme/tiny-hf');
});

test('Library surfaces local impact summary and per-copy scarcity badges',async({page})=>{
  const copyId='1'.repeat(64);
  const manifestId='2'.repeat(64);
  const copy={copy_id:copyId,manifest_id:manifestId,name:'Rare Open Model',size_bytes:4*1024**3,member_count:2};
  await page.route('**/api/library*',r=>r.fulfill({json:{...baseLibrary,copies:[copy],copy_count:1}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-copy-search',r=>r.fulfill({json:{results:[copy],total:1,stored_total:1,next_offset:null}}));
  await page.route('**/api/desktop-impact-read',r=>r.fulfill({json:{
    saved_copies:1,
    saved_bytes:4*1024**3,
    sharing_copies:1,
    rare_saved_copies:1,
    uploaded_today_bytes:512*1024**2,
    uploaded_this_month_bytes:2*1024**3,
    sharing_running:true,
    scope_note:'Measured locally on this device and across checked community sources.',
    by_copy:{
      [copyId]:{tier:'rare',label:'Rare · 1 copy seen',copies_seen:1,sharing_locally:true},
    },
  }}));

  await page.goto('/');
  await expect(page.getByText(/safeguarded/)).toBeVisible();
  await expect(page.getByText(/1 rare copy kept/)).toBeVisible();
  await expect(page.getByText(/shared this month/)).toBeVisible();
  await expect(page.getByText('Rare · 1 copy seen')).toBeVisible();
});

test('named Hugging Face branch URL does not forward non-hex revision to hub review',async({page})=>{
  const seenBodies:Record<string,unknown>[]=[];
  await page.route('**/api/library*',r=>r.fulfill({json:baseLibrary}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-source-search',r=>r.fulfill({json:{results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-held-refresh',r=>r.fulfill({json:{mirrors:0}}));
  await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{source:'mirrors',results:[]}}));
  await page.route('**/api/desktop-hub-search',r=>r.fulfill({json:{source:'huggingface',results:[]}}));
  await page.route('**/api/desktop-resolve-input',r=>r.fulfill({json:{
    kind:'huggingface',
    normalized:'https://huggingface.co/acme/tiny/tree/main',
    display_name:'tiny',
    repository:'acme/tiny',
    revision:'main',
  }}));
  await page.route('**/api/desktop-hub-review',r=>{
    seenBodies.push(r.request().postDataJSON() as Record<string,unknown>);
    return r.fulfill({json:{
      repository:'acme/tiny',
      revision:'b'.repeat(40),
      licence:'apache-2.0',
      gated:false,
      task:'text-generation',
      library:'gguf',
      variants:[],
      files:[{path:'model.gguf',size_bytes:1024,weight:true}],
      default_files:['model.gguf'],
    }});
  });
  await page.goto('/');
  await page.getByPlaceholder('Search by name, use, or paste a Hugging Face link').fill('https://huggingface.co/acme/tiny/tree/main');
  await page.getByRole('button',{name:'Choose files on Hugging Face'}).click();
  await expect.poll(()=>seenBodies.length).toBe(1);
  expect(seenBodies[0]).toEqual({repository:'acme/tiny'});
});
