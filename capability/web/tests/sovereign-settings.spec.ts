import {test,expect} from '@playwright/test';

test('settings gather search sources, privacy, storage and appearance',async({page})=>{
  const state={hub:false,pf:true,swarm:false};const calls:{path:string;body:unknown}[]=[];
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:state.hub,pirate_face_search:state.pf,pirate_face_swarm:state.swarm,library:{path:null,system:true,available:true,private:true,free_bytes:40e9,previous:[],elsewhere_copies:0,elsewhere_bytes:0,move:null},copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  for(const [path,key] of [['desktop-hub-consent','hub'],['desktop-pirate-face-consent','pf'],['desktop-pirate-face-swarm','swarm']] as const)
    await page.route('**/api/'+path,r=>{const body=r.request().postDataJSON();calls.push({path,body});state[key]=body.enabled;return r.fulfill({json:{}});});
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  for(const heading of ['Storage','Search sources and privacy','Sharing','Appearance'])
    await expect(page.getByRole('heading',{name:heading,exact:true})).toBeVisible();
  await expect(page.getByRole('region',{name:'Where model copies are kept'})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Backup folders'})).toBeVisible();
  const hub=page.getByRole('article',{name:'Search Hugging Face'});
  const hubSwitch=hub.getByRole('switch',{name:'Search Hugging Face'});
  await expect(hubSwitch).not.toBeChecked();
  await hubSwitch.click();
  await expect.poll(()=>calls.at(-1)).toEqual({path:'desktop-hub-consent',body:{enabled:true}});
  await expect(hubSwitch).toBeChecked();
  await expect(hub.getByText('On',{exact:true})).toBeVisible();
  const swarm=page.getByRole('article',{name:'Swarm downloads'});
  await expect(swarm.getByText('They can see the downloading computer’s IP address and which model you want',{exact:false})).toBeVisible();
  await page.getByRole('article',{name:'Search Pirate Face'}).getByRole('switch',{name:'Search Pirate Face'}).click();
  await expect.poll(()=>calls.at(-1)).toEqual({path:'desktop-pirate-face-consent',body:{enabled:false}});
  await expect(page.getByRole('article',{name:'Hugging Face access token'})).toBeVisible();
  await page.getByRole('button',{name:'Open sharing settings'}).click();
  await expect(page.getByRole('button',{name:'Sharing',exact:true}).first()).toHaveAttribute('aria-current','page');
});


test('a setting that fails to save says so',async({page})=>{
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  await page.route('**/api/desktop-hub-consent',r=>r.fulfill({status:503,json:{error:'host_unavailable'}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  const hub=page.getByRole('article',{name:'Search Hugging Face'});
  await hub.getByRole('switch',{name:'Search Hugging Face'}).click();
  await expect(hub.getByRole('alert')).toContainText('wasn’t saved');
  await expect(page.getByRole('article',{name:'Start Sovereign when I sign in'})).toHaveCount(0);
});

test('native desktop shells expose optional start at sign-in in settings',async({page})=>{
  await page.addInitScript(()=>{
    let enabled=false;
    (window as unknown as {__autostartCalls?:unknown[]}).__autostartCalls=[];
    Object.defineProperty(window,'webkit',{value:{messageHandlers:{startAtSignIn:{
      postMessage:async(body:{enabled?:boolean})=>{
        (window as unknown as {__autostartCalls:unknown[]}).__autostartCalls.push(body);
        if(typeof body?.enabled==='boolean')enabled=body.enabled;
        return {supported:true,enabled,requiresApproval:false};
      },
    }}}});
  });
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  const card=page.getByRole('article',{name:'Start Sovereign when I sign in'});
  const toggle=card.getByRole('switch',{name:'Start Sovereign when I sign in'});
  await expect(toggle).toBeVisible();
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(toggle).toBeChecked();
  await expect(card.getByText('On',{exact:true})).toBeVisible();
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  const calls=await page.evaluate(()=>(window as unknown as {__autostartCalls:unknown[]}).__autostartCalls);
  expect(calls).toEqual([{},{enabled:true},{enabled:false}]);
});

test('pending macOS login-item approval can be cancelled from settings',async({page})=>{
  await page.addInitScript(()=>{
    let pending=false;
    (window as unknown as {__autostartCalls?:unknown[]}).__autostartCalls=[];
    Object.defineProperty(window,'webkit',{value:{messageHandlers:{startAtSignIn:{
      postMessage:async(body:{enabled?:boolean})=>{
        (window as unknown as {__autostartCalls:unknown[]}).__autostartCalls.push(body);
        if(body?.enabled===true)pending=true;
        if(body?.enabled===false)pending=false;
        return {supported:true,enabled:false,requiresApproval:pending};
      },
    }}}});
  });
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',hub_search:false,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  const card=page.getByRole('article',{name:'Start Sovereign when I sign in'});
  const toggle=card.getByRole('switch',{name:'Start Sovereign when I sign in'});
  await toggle.click();
  await expect(toggle).toBeChecked();
  await expect(card.getByText('Pending approval',{exact:true})).toBeVisible();
  await expect(card.getByText('Login Items',{exact:false})).toBeVisible();
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  await expect(card.getByText('Off',{exact:true})).toBeVisible();
  const calls=await page.evaluate(()=>(window as unknown as {__autostartCalls:unknown[]}).__autostartCalls);
  expect(calls).toEqual([{},{enabled:true},{enabled:false}]);
});

test('updates check runs only on explicit click and surfaces checksums and release links',async({page})=>{
  let checks=0;
  await page.route('**/api/library*',r=>r.fulfill({json:{host_kind:'sovereign',software:{channel:'macos',label:'Sovereign for Mac 0.1.0 build 24',tag:'sovereign-macos-v0.1.0-build24',core_version:'0.39.0',library_version:'0.35.0',update_command:'brew upgrade --cask Foxlight-Foundation/skulk/sovereign'},hub_search:false,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',r=>r.fulfill({json:{catalog_id:null,results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',r=>r.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',r=>r.fulfill({json:{destinations:[],next_offset:null}}));
  await page.route('**/api/desktop-update-check',r=>{
    checks+=1;
    return r.fulfill({json:{installed:{channel:'macos',label:'Sovereign for Mac 0.1.0 build 24',tag:'sovereign-macos-v0.1.0-build24',core_version:'0.39.0',library_version:'0.35.0',update_command:'brew upgrade --cask Foxlight-Foundation/skulk/sovereign'},status:'update_available',latest:{tag:'sovereign-macos-v0.1.0-build25',label:'Sovereign for Mac 0.1.0 build 25',release_url:'https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/sovereign-macos-v0.1.0-build25',published_at:'2026-12-05T00:00:00Z',asset:{name:'Sovereign-0.1.0-macos-arm64.dmg',url:'https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/download/sovereign-macos-v0.1.0-build25/Sovereign-0.1.0-macos-arm64.dmg',size_bytes:39000000,sha256:'a'.repeat(64)}}}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  const card=page.getByRole('article',{name:'Software updates'});
  await expect(card).toContainText('Sovereign for Mac 0.1.0 build 24');
  expect(checks).toBe(0);
  await card.getByRole('button',{name:'Check for updates'}).click();
  await expect(card).toContainText('Update available');
  await expect(card).toContainText('Sovereign for Mac 0.1.0 build 25');
  await expect(card).toContainText('brew upgrade --cask Foxlight-Foundation/skulk/sovereign');
  expect(checks).toBe(1);
});

test('each peer download switch changes only its own permission',async({page})=>{
  const state={sovereign_swarm:false,pirate_face_swarm:true};
  const changed:string[]=[];
  await page.route('**/api/library*',route=>route.fulfill({json:{host_kind:'sovereign',...state,copies:[],jobs:[],next_offset:null}}));
  await page.route('**/api/desktop-search',route=>route.fulfill({json:{catalog_id:'c'.repeat(64),results:[],total:0,next_offset:null}}));
  await page.route('**/api/desktop-source-read',route=>route.fulfill({json:{sources:[]}}));
  await page.route('**/api/desktop-backup-read',route=>route.fulfill({json:{destinations:[],next_offset:null}}));
  for(const [action,key] of [['desktop-sovereign-swarm','sovereign_swarm'],['desktop-pirate-face-swarm','pirate_face_swarm']] as const){
    await page.route('**/api/'+action,route=>{
      changed.push(action);
      state[key]=route.request().postDataJSON().enabled;
      return route.fulfill({json:{[key]:state[key]}});
    });
  }
  await page.goto('/');
  await page.getByRole('button',{name:'Settings',exact:true}).first().click();
  const sovereign=page.getByRole('switch',{name:'Sovereign peer downloads'});
  const pirate=page.getByRole('switch',{name:'Pirate Face downloads'});
  await expect(sovereign).not.toBeChecked();
  await expect(pirate).toBeChecked();
  await expect(page.getByText(/Looking for listings and downloading files both show/)).toBeVisible();
  await sovereign.click();
  await expect(sovereign).toBeChecked();
  await expect(pirate).toBeChecked();
  await pirate.click();
  await expect(pirate).not.toBeChecked();
  await expect(sovereign).toBeChecked();
  expect(changed).toEqual(['desktop-sovereign-swarm','desktop-pirate-face-swarm']);
});
