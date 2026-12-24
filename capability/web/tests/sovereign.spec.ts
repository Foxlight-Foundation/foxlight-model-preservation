import {test,expect} from '@playwright/test';
const id='a'.repeat(64),card='card_'+ 'a'.repeat(52);
const model={card_id:card,name:'example/Portable model',format:'gguf',quantization:'Q4',size_bytes:2048,workloads:['TextGeneration'],complete_file_map:true};
const empty={host_kind:'sovereign',locations:[],models:[],copies:[],jobs:[],next_offset:null};

test.beforeEach(async({page})=>{
 await page.route('**/api/desktop-source-read',route=>route.fulfill({json:{sources:[]}}));
 await page.route('**/api/desktop-source-search',route=>route.fulfill({json:{results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-copy-search',route=>route.fulfill({json:{results:[],total:0,stored_total:0,next_offset:null}}));
});

test('returning users start in Library and can release private kit transfers',async({page})=>{
 const copy={copy_id:id,manifest_id:id,name:'My saved model',size_bytes:16,member_count:2};
 await page.route('**/api/desktop-copy-search',route=>route.fulfill({json:{results:[copy],total:1,stored_total:1,next_offset:null}}));
 let removed=false;
 await page.route('**/api/library*',route=>route.fulfill({json:{...empty,copies:[copy],uploads:removed?[]:[{upload_id:'b'.repeat(32),size_bytes:16,offset:16,complete:true}]}}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-upload-remove',route=>{expect(route.request().postDataJSON()).toEqual({upload_id:'b'.repeat(32)});removed=true;return route.fulfill({json:{removed:true}});});
 await page.goto('/');
 await expect(page.getByRole('heading',{name:'Your Library',exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Activity',exact:true}).click();
 await expect(page.getByText('Removing a transfer keeps your original file, saved models and completed kits.',{exact:false})).toBeVisible();
 await page.getByRole('button',{name:'Remove transfer',exact:true}).click();
 await expect(page.getByRole('button',{name:'Remove transfer',exact:true})).toHaveCount(0);
 await page.getByRole('button',{name:'Library',exact:true}).click();
 await expect(page.getByRole('heading',{name:copy.name,exact:true})).toBeVisible();
});

test('a kit selected from older activity still opens its trust review',async({page})=>{
 const calls:number[]=[];
 await page.route('**/api/library*',route=>{const offset=Number(new URL(route.request().url()).searchParams.get('offset')??0);calls.push(offset);return route.fulfill({json:{...empty,next_offset:offset===0?48:null}});});
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-upload-create',route=>route.fulfill({json:{upload_id:'b'.repeat(32),offset:0,size_bytes:16}}));
 await page.route('**/api/upload/*',route=>route.fulfill({json:{upload_id:'b'.repeat(32),offset:16,size_bytes:16,complete:true}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'kit_import',name:'From older activity',manifest_id:id,size_bytes:16,member_count:2,threshold:1,keys:['ed25519:'+id],expires_at:9999999999}}));
 await page.goto('/');await page.getByRole('button',{name:'Activity',exact:true}).click();
 await page.getByRole('button',{name:'More activity',exact:true}).click();
 // The older batch is added under the newer one; nothing pages back.
 await expect.poll(()=>calls).toContain(48);
 await expect(page.getByRole('button',{name:'More activity',exact:true})).toHaveCount(0);
 await expect(page.getByRole('button',{name:'Newer activity'})).toHaveCount(0);
 await page.getByLabel('Open recovery kit',{exact:true}).setInputFiles({name:'saved.foxkit',mimeType:'application/octet-stream',buffer:Buffer.alloc(16)});
 await expect(page.getByRole('button',{name:'Import verified copy',exact:true})).toBeDisabled();
 await expect(page.getByText('From older activity',{exact:true})).toBeVisible();
 expect(calls).toContain(48);expect(calls.at(-1)).toBe(0);
});
test('a kit chunk whose connection drops continues from where the transfer got',async({page})=>{
 const MiB=1024**2,size=10*MiB,upload='b'.repeat(32);
 let stored=0,dropped=false,statusCalls=0;const sent:number[]=[];
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-upload-create',route=>route.fulfill({json:{upload_id:upload,offset:0,size_bytes:size,complete:false}}));
 await page.route('**/api/desktop-upload-status',route=>{statusCalls++;expect(route.request().postDataJSON()).toEqual({upload_id:upload});return route.fulfill({json:{upload_id:upload,offset:stored,size_bytes:size,complete:stored===size}});});
 await page.route('**/api/upload/*',route=>{
  const offset=Number(new URL(route.request().url()).searchParams.get('offset'));sent.push(offset);
  if(offset!==stored)return route.fulfill({status:409,json:{error:'kit_transfer_refused'}});
  stored=Math.min(size,offset+4*MiB);
  // The second chunk lands, but its connection drops before the reply.
  if(offset===4*MiB&&!dropped){dropped=true;return route.abort('connectionreset');}
  return route.fulfill({json:{upload_id:upload,offset:stored,size_bytes:size,complete:stored===size}});
 });
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'kit_import',name:'Continued kit',manifest_id:id,size_bytes:size,member_count:2,threshold:1,keys:['ed25519:'+id],expires_at:9999999999}}));
 await page.goto('/');await page.getByRole('button',{name:'Activity',exact:true}).click();
 await page.getByLabel('Open recovery kit',{exact:true}).setInputFiles({name:'saved.foxkit',mimeType:'application/octet-stream',buffer:Buffer.alloc(size)});
 await expect(page.getByText('Continued kit',{exact:true})).toBeVisible();
 expect(sent).toEqual([0,4*MiB,8*MiB]);
 expect(statusCalls).toBe(1);
});

test('a refused kit chunk is not sent again',async({page})=>{
 const upload='b'.repeat(32);let puts=0,statusCalls=0;
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-upload-create',route=>route.fulfill({json:{upload_id:upload,offset:0,size_bytes:16,complete:false}}));
 await page.route('**/api/desktop-upload-status',route=>{statusCalls++;return route.fulfill({json:{upload_id:upload,offset:0,size_bytes:16,complete:false}});});
 await page.route('**/api/upload/*',route=>{puts++;return route.fulfill({status:409,json:{error:'kit_transfer_refused'}});});
 await page.goto('/');await page.getByRole('button',{name:'Activity',exact:true}).click();
 await page.getByLabel('Open recovery kit',{exact:true}).setInputFiles({name:'saved.foxkit',mimeType:'application/octet-stream',buffer:Buffer.alloc(16)});
 await expect.poll(()=>puts).toBe(1);
 await page.waitForTimeout(1500);
 expect(puts).toBe(1);expect(statusCalls).toBe(0);
});

test('standalone first launch browses preset without Core or bootstrap hunting',async({page})=>{
 let ready=false,updates=0;const requests:string[]=[];
 page.on('request',request=>{if(request.url().includes('/api/'))requests.push(request.url());});
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:ready?id:null,results:ready?[model]:[],total:ready?1:0,next_offset:null}}));
 await page.route('**/api/desktop-refresh',route=>{ready=true;updates++;return route.fulfill({json:{}});});
 await page.goto('/');
 await expect(page.getByRole('heading',{name:'Find a model. Keep your own copy.'})).toBeVisible();
 await expect(page.getByText('No account or source-file setup.')).toBeVisible();
 expect(updates).toBe(0);
 await page.getByRole('button',{name:'Browse public models'}).first().click();
 // No leftover notice: the listings themselves are the feedback.
 await expect(page.getByText('Listing update started',{exact:false})).toHaveCount(0);
 await page.getByLabel('Search models',{exact:true}).fill('Portable');
 await expect(page.getByRole('heading',{name:model.name,exact:true})).toBeVisible();
 expect(updates).toBe(1);expect(requests.some(url=>url.includes('core-features')||url.includes('source-follow'))).toBe(false);
 expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth)).toBe(false);
});
test('Keep a copy in the review is the confirmation and stays receive-only',async({page})=>{
 let submitted:Record<string,unknown>|null=null;
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'receive',name:model.name,card_id:card,size_bytes:4096,file_count:2,projector_included:true,members:['example/model','example/required-companion'],expires_at:9999999999}}));
 await page.route('**/api/desktop-start',route=>{submitted=route.request().postDataJSON();return route.fulfill({json:{}});});
 await page.goto('/');
 // Each file version says, in plain words, which apps can open it.
 await expect(page.getByText('For Skulk on compatible Windows or Linux computers. Also used by LM Studio, Ollama and Jan.',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
 await expect(page.getByText('example/required-companion',{exact:true})).toBeVisible();
 await expect(page.getByText('Included with this copy · needed for picture inputs',{exact:true})).toBeVisible();
 await expect(page.getByText('Files',{exact:true})).toBeVisible();
 // No second "proceed" box: choosing Keep a copy in the review is the confirmation.
 await expect(page.getByRole('dialog').getByRole('checkbox')).toHaveCount(0);
 const start=page.getByRole('dialog').getByRole('button',{name:'Keep a copy',exact:true});await expect(start).toBeEnabled();
 expect(submitted).toBeNull();await start.click();
 await expect(page.getByRole('heading',{name:'Activity',exact:true})).toBeVisible();
 await expect.poll(()=>submitted).toEqual({plan_id:id,operation_id:expect.any(String),confirmed:true});
});
test('a missing signed companion stays browsable with an explained disabled action',async({page})=>{
 let plans=0;
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[{...model,download_support:'complete_signed_companion_map_required'}],total:1,next_offset:null}}));
 await page.route('**/api/desktop-plan',route=>{plans++;return route.fulfill({json:{}});});
 await page.goto('/');
 await expect(page.getByRole('heading',{name:model.name,exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'Keep a copy',exact:true})).toBeDisabled();
 await expect(page.getByText('Sovereign will not save an incomplete copy.',{exact:false})).toBeVisible();
 expect(plans).toBe(0);
});
test('source authority is not granted by accepting an imported kit key',async({page})=>{
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-upload-create',route=>route.fulfill({json:{upload_id:'b'.repeat(32),offset:0,size_bytes:16}}));
 await page.route('**/api/upload/*',route=>route.fulfill({json:{upload_id:'b'.repeat(32),offset:16,size_bytes:16,complete:true}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'kit_import',name:'A portable kit',manifest_id:id,size_bytes:16,member_count:2,threshold:2,keys:['ed25519:'+id],expires_at:9999999999}}));
 await page.goto('/');await page.getByLabel('Open recovery kit',{exact:true}).setInputFiles({name:'saved.foxkit',mimeType:'application/octet-stream',buffer:Buffer.alloc(16)});
 await expect(page.getByText('A kit can verify itself without proving who created it.',{exact:false})).toBeVisible();
 await expect(page.getByRole('button',{name:'Import verified copy'})).toBeDisabled();
 await page.getByLabel('I checked and accept these keys for this exact capture.').check();
 await expect(page.getByRole('button',{name:'Import verified copy'})).toBeEnabled();
});

test('saved-copy kit action prepares a download without regranting model trust',async({page})=>{
 let started=false;
 const copy={copy_id:id,manifest_id:id,name:'Kept model',size_bytes:16,member_count:2};
 await page.route('**/api/desktop-copy-search',route=>route.fulfill({json:{results:[copy],total:1,stored_total:1,next_offset:null}}));
 const job={job_id:id,kind:'kit_export',state:'succeeded',name:copy.name,error_code:null,output:null,copy_id:id};
 // A busy or size-bounded Activity page need not include this exact job.
 await page.route('**/api/library*',route=>route.fulfill({json:{...empty,copies:[copy],jobs:[]}}));
 await page.route('**/api/desktop-job-read',route=>{expect(started).toBe(true);expect(route.request().postDataJSON()).toEqual({job_id:id});return route.fulfill({json:job});});
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'kit_export',name:copy.name,size_bytes:16,member_count:2,expires_at:9999999999}}));
 await page.route('**/api/desktop-start',route=>{started=true;expect(route.request().postDataJSON()).toEqual({plan_id:id,operation_id:expect.any(String),confirmed:true});return route.fulfill({json:job});});
 await page.route('**/api/desktop-kit/*',route=>route.fulfill({headers:{'Content-Disposition':'attachment; filename="saved.foxkit"'},contentType:'application/octet-stream',body:Buffer.alloc(16)}));
 await page.goto('/');await page.getByRole('button',{name:'Library',exact:true}).click();
 const download=page.waitForEvent('download');await page.getByRole('button',{name:'Save recovery kit',exact:true}).click();
 await download;await expect(page.getByRole('heading',{name:'Activity',exact:true})).toBeVisible();
 await expect(page.getByRole('status')).toContainText('Your recovery kit is ready.');
 await expect(page.getByRole('status')).not.toContainText('Preparing your complete recovery kit.');
 await expect(page.getByLabel('Proceed with this exact private selection.')).toHaveCount(0);
});

const shot=(name:string,info:{project:{name:string};outputPath:(name:string)=>string})=>process.env.LIBRARY_SCREENSHOTS?`${process.env.LIBRARY_SCREENSHOTS}/${info.project.name}-${name}.png`:info.outputPath(`${name}.png`);
const gatedTerms={definition:1,accept:['llama3.1'],licences:[{license_id:'llama3.1',name:'Llama 3.1 Community License',family:'custom',summary:'Meta’s acceptable use policy applies; attribution “Built with Llama” required; copies must include the licence.',requires_acceptance:true,references:[{members:['weights'],reference:'LICENSE',url:'https://huggingface.co/meta-llama/Llama-3.1-8B/blob/'+'b'.repeat(40)+'/LICENSE'}]},{license_id:'mit',name:'MIT',family:'permissive',summary:'Anyone may copy and share, keeping the licence and copyright notice.',requires_acceptance:false,references:[{members:['tokenizer'],reference:'LICENSE',url:null}]}]};
test('a model under use-restricted terms is kept only after I accept these terms',async({page},info)=>{
 let submitted:Record<string,unknown>|null=null;
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'receive',name:model.name,card_id:card,size_bytes:4096,file_count:2,members:['example/model'],expires_at:9999999999,terms:gatedTerms}}));
 await page.route('**/api/desktop-start',route=>{submitted=route.request().postDataJSON();return route.fulfill({json:{}});});
 await page.goto('/');await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
 const terms=page.getByLabel('Licence terms');
 await expect(terms.getByText('Llama 3.1 Community License',{exact:true})).toBeVisible();
 await expect(terms.getByText(/Built with Llama/)).toBeVisible();
 await expect(terms.getByRole('link',{name:/Read the full terms \(LICENSE, carried with the model\)/})).toHaveAttribute('href',/huggingface\.co\/meta-llama\/Llama-3\.1-8B\/blob\/b{40}\/LICENSE$/);
 await expect(terms.getByText('isn’t legal advice',{exact:false})).toBeVisible();
 const start=page.getByRole('dialog').getByRole('button',{name:'Keep a copy',exact:true});
 // Terms that need acceptance gate the download, as on Hugging Face.
 await expect(start).toBeDisabled();
 // The acceptance is its own section, names the licence, and only gated entries carry the badge.
 const accept=terms.getByRole('region',{name:'Terms to accept'});
 await expect(accept.getByRole('heading',{name:'Terms to accept'})).toBeVisible();
 await expect(terms.getByText('Needs your acceptance',{exact:true})).toHaveCount(1);
 await expect(terms.getByRole('listitem').filter({hasText:'Llama 3.1 Community License'}).getByText('Needs your acceptance')).toBeVisible();
 await expect(terms.getByRole('listitem').filter({hasText:'MIT'}).getByText('Needs your acceptance')).toHaveCount(0);
 await accept.getByRole('checkbox',{name:'I accept the Llama 3.1 Community License.'}).scrollIntoViewIfNeeded();
 await page.screenshot({path:shot('terms-acceptance',info)});
 await accept.getByRole('checkbox',{name:'I accept the Llama 3.1 Community License.'}).check();
 await start.click();
 await expect.poll(()=>submitted).toEqual({plan_id:id,operation_id:expect.any(String),confirmed:true,accepted_terms:['llama3.1']});
});
test('plain permissive terms are shown but ask for no acceptance',async({page})=>{
 let submitted:Record<string,unknown>|null=null;
 const permissive={definition:1,accept:[],licences:[{license_id:'apache-2.0',name:'Apache License 2.0',family:'permissive',summary:'Anyone may copy and share, keeping the licence and copyright notice.',requires_acceptance:false,references:[{members:['weights'],reference:'LICENSE',url:null}]}]};
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'receive',name:model.name,card_id:card,size_bytes:4096,members:['example/model'],expires_at:9999999999,terms:permissive}}));
 await page.route('**/api/desktop-start',route=>{submitted=route.request().postDataJSON();return route.fulfill({json:{}});});
 await page.goto('/');await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
 await expect(page.getByLabel('Licence terms').getByRole('checkbox')).toHaveCount(0);
 await expect(page.getByText('Needs your acceptance',{exact:true})).toHaveCount(0);
 await page.getByRole('dialog').getByRole('button',{name:'Keep a copy',exact:true}).click();
 await expect.poll(()=>submitted).toEqual({plan_id:id,operation_id:expect.any(String),confirmed:true});
});

test('getting listings for the first time shows a loader, not a silent wait',async({page})=>{
 let refreshing=false;
 const job={job_id:'c'.repeat(32),kind:'catalog_refresh',state:'running',created_at:0,updated_at:0};
 await page.route('**/api/library*',route=>route.fulfill({json:{host_kind:'sovereign',copies:[],jobs:refreshing?[job]:[],next_offset:null}}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-refresh',route=>{refreshing=true;return route.fulfill({json:{}});});
 await page.goto('/');
 await page.getByRole('button',{name:'Browse public models'}).first().click();
 await expect(page.getByRole('status').filter({hasText:'Getting model listings from Foxlight’s registry'})).toBeVisible();
});

test('a listing that names no licence asks to follow the model’s own terms, not to accept a non-licence',async({page})=>{
 const unnamed={definition:1,accept:['see-original-card'],licences:[{license_id:'see-original-card',name:'Licence not named',family:null,summary:'This listing doesn’t say which licence applies. Read the model’s own terms before using it.',requires_acceptance:true,references:[{members:['example/model'],reference:'https://huggingface.co/example/model/tree/'+'b'.repeat(40),url:'https://huggingface.co/example/model/tree/'+'b'.repeat(40)}]}]};
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.route('**/api/desktop-plan',route=>route.fulfill({json:{plan_id:id,kind:'receive',name:model.name,card_id:card,size_bytes:4096,file_count:2,members:['example/model'],expires_at:9999999999,terms:unnamed}}));
 await page.goto('/');await page.getByRole('button',{name:'Keep a copy',exact:true}).click();
 const terms=page.getByLabel('Licence terms');
 await expect(terms.getByText('Licence not named',{exact:true})).toBeVisible();
 // The internal marker is never shown as if it were a licence identifier.
 await expect(terms.getByText('see-original-card')).toHaveCount(0);
 await expect(terms.getByRole('checkbox',{name:'I’ll read and follow the model’s own terms before using it.'})).toBeVisible();
 await expect(page.getByText('I accept the Licence not named',{exact:false})).toHaveCount(0);
});

test('an Activity entry named after its job does not repeat that name',async({page})=>{
 const job={job_id:'d'.repeat(32),kind:'catalog_refresh',state:'succeeded',name:'Update public model listings',error_code:null,output:null,copy_id:null};
 await page.route('**/api/library*',route=>route.fulfill({json:{...empty,jobs:[job]}}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.goto('/');await page.getByRole('button',{name:'Activity',exact:true}).click();
 await expect(page.getByText('Update public model listings',{exact:true})).toHaveCount(1);
});

test('a save that neither Hugging Face nor any mirror could supply says so plainly',async({page})=>{
 const job={job_id:'e'.repeat(32),kind:'receive',state:'failed',name:'example/model',error_code:'origin_unavailable',output:null,copy_id:null};
 await page.route('**/api/library*',route=>route.fulfill({json:{...empty,jobs:[job]}}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.goto('/');await page.getByRole('button',{name:'Activity',exact:true}).click();
 await expect(page.getByText('Try saving the same version again.',{exact:false})).toBeVisible();
});

test('a finished save says where its files came from',async({page})=>{
 const done={job_id:'f'.repeat(32),kind:'receive',state:'succeeded',name:'example/model',error_code:null,output:null,copy_id:null,sources:{origin_files:7,mirror_files:3,mirrors:['starter.foxlight.ai']}};
 const plain={...done,job_id:'a'.repeat(32),name:'example/other',sources:{origin_files:4,mirror_files:0,mirrors:[]}};
 const peers={...done,job_id:'b'.repeat(32),name:'example/peer',sources:{origin_files:0,mirror_files:0,swarm_files:1,pirateface_files:1,mirrors:[]}};
 const legacy={...done,job_id:'d'.repeat(32),name:'example/old',sources:{origin_files:0,mirror_files:0,swarm_files:2,mirrors:[]}};
 await page.route('**/api/library*',route=>route.fulfill({json:{...empty,jobs:[done,plain,peers,legacy]}}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.goto('/');await page.getByRole('button',{name:'Activity',exact:true}).click();
 await expect(page.getByText('From Pirate Face peers',{exact:true})).toBeVisible();
 await expect(page.getByText('From community swarm',{exact:true})).toBeVisible();
 await expect(page.getByText('From Hugging Face and community mirrors (starter.foxlight.ai): 3 of 10 files',{exact:true})).toBeVisible();
 await expect(page.getByText('From Hugging Face',{exact:true})).toBeVisible();
});

test('More activity adds older jobs under the newer ones, with nothing to page back to',async({page})=>{
 const job=(letter:string,name:string)=>({job_id:letter.repeat(64),kind:'receive',state:'succeeded',name,bytes_received:1024,error_code:null,output:null,copy_id:null});
 await page.route('**/api/library*',route=>{const offset=Number(new URL(route.request().url()).searchParams.get('offset')??0);return route.fulfill({json:{...empty,jobs:offset===0?[job('c','Newer save')]:[job('d','Older save')],next_offset:offset===0?48:null}});});
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.goto('/');await page.getByRole('button',{name:/^Activity/}).click();
 await expect(page.getByText('Newer save',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'More activity',exact:true}).click();
 await expect(page.getByText('Older save',{exact:true})).toBeVisible();
 await expect(page.getByText('Newer save',{exact:true})).toBeVisible();
 await expect(page.getByRole('button',{name:'More activity',exact:true})).toHaveCount(0);
});

test('Third-party notices open in the app, in its own typeface, and close back to where you were',async({page},info)=>{
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.goto('/');
 const link=page.getByRole('link',{name:'Third-party notices',exact:true});
 await link.click();
 await expect(page).not.toHaveURL(/THIRD_PARTY_NOTICES/);
 await expect(page.getByRole('heading',{name:'Third-party notices',exact:true})).toBeVisible();
 const notices=page.getByLabel('Third-party notices text');
 // Each package is a heading, and wrapped licence lines flow as one paragraph.
 await expect(notices.getByRole('heading',{name:/^react \d/})).toBeVisible();
 const permission=notices.locator('p').filter({hasText:'Permission is hereby granted'}).first();
 expect(await permission.textContent()).not.toContain('\n');
 const font=await notices.evaluate(element=>getComputedStyle(element).fontFamily);
 const body=await page.evaluate(()=>getComputedStyle(document.body).fontFamily);
 expect(font).toBe(body);
 if(process.env.SHOTS&&info.project.name==='desktop')await page.screenshot({path:process.env.SHOTS+'/notices.png'});
 await page.getByRole('button',{name:'Close third-party notices'}).click();
 await expect(notices).toHaveCount(0);
 await expect(link).toHaveAttribute('href','THIRD_PARTY_NOTICES.txt');
});

test('losing the connection names Sovereign, not Skulk, and clears once it answers again',async({page})=>{
 let down=false;
 await page.route('**/api/library*',route=>down?route.fulfill({status:503,json:{error:'host_unavailable'}}):route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
 await page.goto('/');await expect(page.getByRole('heading',{name:/What would you like to do/})).toBeVisible();
 down=true;
 const alert=page.getByRole('alert');
 await expect(alert).toContainText('Sovereign on this computer isn’t responding');
 await expect(alert).not.toContainText('Skulk');
 down=false;
 await expect(alert).toHaveCount(0);
});

test('loading a view shows a large spinner with words, not a faint line of text',async({page},info)=>{
 let release:()=>void=()=>{};const held=new Promise<void>(resolve=>{release=resolve;});
 await page.route('**/api/library*',route=>route.fulfill({json:empty}));
 await page.route('**/api/desktop-search',async route=>{await held;await route.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}});});
 await page.goto('/');
 const loading=page.getByRole('status').filter({hasText:'Loading…'});
 await expect(loading).toBeVisible();
 const spinner=(await loading.locator('.sk-spinner').boundingBox())!;
 expect(spinner.width).toBeGreaterThanOrEqual(32);
 if(process.env.SHOTS&&info.project.name==='desktop')await page.screenshot({path:process.env.SHOTS+'/loading.png',clip:{x:0,y:80,width:1280,height:420}});
 release();
 await expect(loading).toHaveCount(0);
});

test('opening a side sheet while scrolled keeps the header in place',async({page})=>{
 const many=Array.from({length:40},(_,index)=>({card_id:'card_'+index.toString(16).padStart(52,'0'),name:`Model ${index}`,publisher:'example',format:'gguf',quantization:'Q4',size_bytes:1024,workloads:['TextGeneration'],download_support:'ready'}));
 await page.route('**/api/library*',route=>route.fulfill({json:{...empty,copies:[]}}));
 await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:'a'.repeat(64),results:many,total:40,next_offset:null}}));
 await page.goto('/');await page.getByRole('button',{name:'Find',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Model 39',exact:true})).toBeAttached();
 await page.mouse.wheel(0,1500);await expect.poll(()=>page.evaluate(()=>scrollY)).toBeGreaterThan(500);
 await page.getByRole('button',{name:'Getting started',exact:true}).click();
 await expect(page.getByRole('heading',{name:'Your model, kept safe'})).toBeVisible();
 const header=await page.locator('.sk-header').boundingBox();
 expect(header?.y).toBe(0);
});

for(const all of [true,false])test('new Library discloses searches and peer directories before '+(all?'all sources':'individual choices'),async({page})=>{
 let pending=true,updates=0;
 const choices:string[]=[];
 await page.route('**/api/library*',r=>r.fulfill({json:{...empty,source_choice_pending:pending,openface_tracker:!pending&&all,pirate_face_tracker:!pending&&all,sovereign_swarm:!pending&&all}}));
 await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:updates?id:null,results:[],total:0,next_offset:null}}));
 await page.route('**/api/desktop-browse-sources',r=>{choices.push(r.request().postDataJSON().choice);pending=false;return r.fulfill({json:{}});});
 await page.route('**/api/desktop-refresh',r=>{updates++;return r.fulfill({json:{}});});
 await page.goto('/');
 await expect(page.getByText(/Search Sovereign and send search words/)).toBeVisible();
 await expect(page.getByText(/OpenFace and Pirate Face trackers/)).toBeVisible();
 await expect(page.getByText(/Sharing stays off/)).toBeVisible();
 expect(choices).toEqual([]);expect(updates).toBe(0);
 await page.getByRole('button',{name:all?'Use all sources':'Choose sources',exact:true}).click();
 if(!all){
   const options=page.getByRole('checkbox');
   await expect(options).toHaveCount(8);
   for(const option of await options.all())await expect(option).toBeChecked();
   await page.getByRole('checkbox',{name:'OpenFace peer downloads'}).uncheck();
   await expect(page.getByRole('checkbox',{name:'OpenFace tracker'})).not.toBeChecked();
   await page.getByRole('button',{name:'Back',exact:true}).click();
   expect(choices).toEqual([]);expect(updates).toBe(0);
   await page.getByRole('button',{name:'Choose sources'}).click();
   await expect(page.getByRole('checkbox',{name:'OpenFace tracker'})).toBeChecked();
   await page.getByRole('button',{name:'Save choices'}).click();
 }
 await expect(page.getByRole('searchbox',{name:'Search models'})).toBeVisible();
 expect(choices).toEqual(['all']);expect(updates).toBe(1);
 await expect(page.getByRole('button',{name:'Use all sources'})).toHaveCount(0);
});

for(const managed of [false,true])test('Find checks catalog age once per visit and keeps manual refresh in '+(managed?'Skulk':'standalone'),async({page})=>{
 const checks:unknown[]=[];
 const saved={...empty,source_choice_pending:false,hub_search:false,pirate_face_search:false,openface_search:false,sovereign_swarm:false};
 await page.route('**/api/library*',r=>r.fulfill({json:managed?{locations:[],models:[],jobs:[],copies:[],sovereign_find:'sovereign.find.v1'}:saved}));
 await page.route('**/api/desktop-find-page',r=>r.fulfill({json:saved}));
 await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:id,results:[model],total:1,next_offset:null}}));
 await page.route('**/api/desktop-held-search',r=>r.fulfill({json:{results:[]}}));
 await page.route('**/api/desktop-refresh',r=>{
   checks.push(r.request().postDataJSON());
   return r.fulfill({json:{started:false}});
 });
 await page.goto('/');
 const find=page.getByRole('button',{name:'Find',exact:true});
 const library=page.getByRole('button',{name:'Library',exact:true});
 if(managed){
   await expect(find).toBeVisible();
   expect(checks).toEqual([]);
   await find.click();
 }
 await expect.poll(()=>checks).toEqual([{if_stale:true}]);
 const refresh=page.getByRole('button',{name:'Refresh catalog'});
 await refresh.click();
 await expect.poll(()=>checks).toEqual([{if_stale:true},{}]);
 const offline=page.getByRole('checkbox',{name:'Search saved listings only'});
 await offline.check();
 await library.click();
 await find.click();
 await expect(offline).toBeChecked();
 await expect(refresh).toHaveCount(0);
 expect(checks).toHaveLength(2);
 await offline.uncheck();
 await expect.poll(()=>checks).toEqual([{if_stale:true},{},{if_stale:true}]);
});

test('a background catalog refresh keeps the current search usable and updates its results',async({page})=>{
 let state='running',checks=0;
 const job={job_id:id,kind:'catalog_refresh',created_at:1,updated_at:1};
 await page.route('**/api/library*',r=>r.fulfill({json:{...empty,source_choice_pending:false,jobs:checks?[{...job,state}]:[]}}));
 await page.route('**/api/desktop-refresh',r=>{
   checks++;
   return r.fulfill({json:{...job,state}});
 });
 await page.route('**/api/desktop-search',r=>{
   const done=state==='succeeded';
   const results=[{...model,name:done?'Qwen refreshed':'Qwen saved'}];
   return r.fulfill({json:{catalog_id:done?card:id,results,total:1,next_offset:null}});
 });
 await page.goto('/');
 await expect(page.getByText('Updating model listings…')).toBeVisible();
 const search=page.getByRole('searchbox',{name:'Search models',exact:true});
 await search.fill('Qwen');
 await expect(page.getByText('Qwen saved',{exact:true}).first()).toBeVisible();
 state='succeeded';
 await expect(page.getByText('Qwen refreshed',{exact:true}).first()).toBeVisible();
 await expect(search).toHaveValue('Qwen');
 expect(checks).toBe(1);
});
