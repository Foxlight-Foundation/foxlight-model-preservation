import {expect,test} from '@playwright/test';

for(const managed of [false,true]){
  const surface=managed?'capability':'standalone';
  test(surface+' keeps recovery clear of the logo and aligned with header actions',async({page},info)=>{
    const errors:string[]=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('console',m=>{if(['error','warning'].includes(m.type()))errors.push(m.text());});
    const folder={location_id:'folder_nas',label:'My NAS',purpose:'private',reachable:true};
    const data={host_kind:'sovereign',hub_search:true,copies:[],library:{available:true,path:'/example'},jobs:[],next_offset:null};
    await page.route('**/api/**',r=>{
      const action=new URL(r.request().url()).pathname.split('/api/')[1];
      if(action==='library')return r.fulfill({json:managed?{sovereign_find:'sovereign.find.v1',copies:[],jobs:[],locations:[folder],default_location_id:folder.location_id,models:[],next_offset:null}:data});
      if(action==='desktop-find-page')return r.fulfill({json:data});
      return r.fulfill({json:{catalog_id:'b'.repeat(64),results:[],sources:[],jobs:[],total:0,next_offset:null}});
    });
    await page.goto('/');
    if(managed)await page.getByRole('button',{name:'Find',exact:true}).click();
    await expect(page.getByRole('searchbox',{name:'Search models'})).toBeVisible();
    await expect(page).toHaveTitle(/Sovereign/);
    await expect(page).toHaveURL('/');
    await expect(page.locator('vite-error-overlay')).toHaveCount(0);
    await page.evaluate(()=>document.fonts.ready);
    const header=page.locator('.sk-header');
    const recovery=header.locator('.sk-header-actions > .sk-btn');
    for(const width of [1280,981,980,820,801,800,768,721,720,390,360,351,350,320]){
      await page.setViewportSize({width,height:800});
      const layout=await header.evaluate(el=>{
        const box=(s:string)=>el.querySelector(s)!.getBoundingClientRect();
        const logo=box('.sovereign-logo'),actions=box('.sk-header-actions'),nav=box('.sk-nav');
        const controls=[...el.querySelectorAll('.sk-header-actions > :is(label,button)')];
        return {gap:innerWidth<=720?actions.left-logo.right:Math.min(nav.left-logo.right,actions.left-nav.right),
          margin:innerWidth-actions.right,
          sizes:controls.map(control=>{const {width,height}=control.getBoundingClientRect();return [width,height];})};
      });
      expect.soft(layout.gap,JSON.stringify({width,layout})).toBeGreaterThanOrEqual(8);
      expect.soft(layout.margin,JSON.stringify({width,layout})).toBeGreaterThanOrEqual(12);
      if(width<=800)expect.soft(layout.sizes,String(width)).toEqual(Array(managed?2:3).fill([44,44]));
      if(width===320||width===1280){
        for(const name of ['Open a sharing file','Signed collections']){
          const action=page.getByRole('button',{name,exact:true});
          if(managed)await expect(action).toHaveCount(0);
          else await expect(action).toBeVisible();
        }
        if(process.env.SOV_SCREEN_DIR&&((width===320)===(info.project.name==='mobile'))){
          await page.screenshot({path:process.env.SOV_SCREEN_DIR+'/'+surface+'-'+width+'.png',scale:'css',clip:{x:0,y:0,width,height:width===320?390:355}});
        }
      }
    }
    if(managed){
      await recovery.click();
      await expect(page.getByRole('dialog',{name:'Restore from a recovery kit'})).toBeVisible();
    }else{
      const picker=page.waitForEvent('filechooser');
      await recovery.click();
      expect(await (await picker).element().getAttribute('aria-label')).toBe('Open recovery kit');
      await page.getByRole('button',{name:'Signed collections',exact:true}).click();
      await expect(page.getByRole('dialog',{name:'Signed collections & budget planner'})).toBeVisible();
    }
    expect(errors).toEqual([]);
  });
}
