import { test, expect } from '@playwright/test';

const refused={status:503,json:{error:'configure_model_store_on_this_host'}};

test('opened away from the store host, the page names that node and links to it',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:true,store_host:'kite4',dashboard_url:'http://100.88.129.94:52415/'}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Can’t reach the model store on kite4'})).toBeVisible();
  const link=page.getByRole('link',{name:'Open Skulk on kite4'});
  await expect(link).toHaveAttribute('href','http://100.88.129.94:52415/');
  await expect(link).toHaveAttribute('target','_blank');
  await expect(page.getByText('Open this capability on your model-store host')).toHaveCount(0);
});

test('without a reachable address it still names the node',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:true,store_host:'kite4',dashboard_url:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Can’t reach the model store on kite4'})).toBeVisible();
  await expect(page.getByText(/both computers are in the same cluster/)).toBeVisible();
  await expect(page.getByRole('link')).toHaveCount(0);
});

test('with no model store at all it says to set one up',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:false,store_host:null,dashboard_url:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'No model store is set up yet'})).toBeVisible();
});

test('if the store host cannot be read, recovery steps stay available',async({page})=>{
  await page.route('**/api/library?offset=*',route=>route.fulfill(refused));
  await page.route('**/api/model-store-host',route=>route.fulfill({status:409,json:{error:'host_unavailable'}}));
  await page.goto('/');
  await expect(page.getByText(/choose a store in this cluster/)).toBeVisible();
});

test('retry asks the original node again without repeating a write',async({page})=>{
  let attempts=0;
  await page.route('**/api/library?offset=*',route=>{
    expect(route.request().method()).toBe('GET');
    attempts++;
    return route.fulfill(attempts===1?{status:503,json:{error:'model_store_host_unreachable'}}:refused);
  });
  await page.route('**/api/model-store-host',route=>route.fulfill({json:attempts===1?
    {enabled:true,store_host:'store-one',dashboard_url:null}:
    {enabled:false,store_host:null,dashboard_url:null}}));
  await page.goto('/');
  await expect(page.getByRole('heading',{name:/store-one/})).toBeVisible();
  await expect(page.getByText(/both computers are in the same cluster/)).toBeVisible();
  await page.getByRole('button',{name:'Try again'}).click();
  await expect(page.getByRole('heading',{name:'No model store is set up yet'})).toBeVisible();
  expect(attempts).toBe(2);
});

test('a Windows store owner explains how to recover without looping back to itself',async({page})=>{
  const methods:string[]=[];
  await page.route('**/api/library?offset=*',route=>{
    methods.push(route.request().method());
    return route.fulfill(methods.length===1?{status:503,json:{error:'preservation_requires_posix_store'}}:refused);
  });
  await page.route('**/api/model-store-host',route=>route.fulfill({json:{enabled:false,store_host:null,dashboard_url:null}}));
  await page.goto('/');
  const alert=page.getByRole('alert');
  await expect(alert).toContainText('This model store is on Windows');
  await expect(alert).toContainText('Mac or Linux computer in this cluster');
  await expect(alert).toContainText('standalone Sovereign');
  await expect(alert.getByRole('link')).toHaveCount(0);
  await alert.getByRole('button',{name:'Try again'}).click();
  await expect(page.getByRole('heading',{name:'No model store is set up yet'})).toBeVisible();
  expect(methods).toEqual(['GET','GET']);
});
