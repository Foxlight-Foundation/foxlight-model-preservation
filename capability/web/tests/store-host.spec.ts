import { test, expect } from '@playwright/test';

const refused={status:503,json:{error:'configure_model_store_on_this_host'}};

test('opened away from the store host, the page names that node and links to it',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:true,store_host:'kite4',dashboard_url:'http://100.88.129.94:52415/'}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Model Preservation runs on kite4'})).toBeVisible();
  const link=page.getByRole('link',{name:'Open Skulk on kite4'});
  await expect(link).toHaveAttribute('href','http://100.88.129.94:52415/');
  await expect(link).toHaveAttribute('target','_blank');
  await expect(page.getByText('Open this capability on your model-store host')).toHaveCount(0);
});

test('without a reachable address it still names the node',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:true,store_host:'kite4',dashboard_url:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Model Preservation runs on kite4'})).toBeVisible();
  await expect(page.getByText('Open Skulk on kite4 and launch Model Preservation from there.')).toBeVisible();
  await expect(page.getByRole('link')).toHaveCount(0);
});

test('with no model store at all it says to set one up',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:false,store_host:null,dashboard_url:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'No model store is set up yet'})).toBeVisible();
});

test('if the store host cannot be read, the original message stays',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({status:409,json:{error:'host_unavailable'}}));
  await page.goto('/');
  await expect(page.getByText('Open this capability on your model-store host.',{exact:false})).toBeVisible();
});
