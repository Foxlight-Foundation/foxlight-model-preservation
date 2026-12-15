import {defaultSaved,LibraryNote,OtherVersions,useFindLibrary} from './find-library';
import {useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {CatalogModels,type CatalogListing} from './catalog-models';
import {api,bytes} from './client';
import type {DirectMatch} from './direct-find';
import {prepareHeldFind,subscribeHeldFind,type HeldModel} from './held-find';
import {HubFiles,type HubReview,type HubResult} from './hub-find';
import {PirateFiles,type PirateResult} from './pirate-find';
import {OpenFaceReview,type OpenFaceResult} from './openface-find';
import {Callout,Details,Help,Monogram,initials} from './ui';

interface Rows {held:HeldModel[];hub:HubResult[];pirate:PirateResult[];openface:OpenFaceResult[]}
type Source=keyof Rows;
const empty=():Rows=>({held:[],hub:[],pirate:[],openface:[]});
const labels:Record<Source,string>={held:'Sovereign',hub:'Hugging Face',pirate:'Pirate Face',openface:'OpenFace'};
interface Group extends Rows {listings:CatalogListing[];key:string;repository:string;name:string}
function multipleChoices(group:Group){
  return group.held.length+group.hub.length+group.pirate.length+group.openface.length+group.listings.length>1;
}
function SavedVersion({group,listed}:{group:Group;listed?:boolean}){
  const library=useFindLibrary();
  return <LibraryNote selected={listed||group.openface.some(item=>library.openface.has(item.selection_id))} repository={group.repository} manifests={group.held.map(item=>item.manifest)}
    mixed={multipleChoices(group)}/>;
}
type Open={kind:'hub';repository:string}|{kind:'pirate';repository:string}|{kind:'openface';repository:string;row:OpenFaceResult};
interface OpenFacePage {results:OpenFaceResult[];next_offset:number|null}

/** Group repository claims for presentation, without merging exact selections. */
export function NetworkFind({plainQuery,catalog,listings,renderResults,openfacePeers,onOpenFacePeers,query,hub,pirate,openface,supportsOpenFace,source,offline,swarm,pirateSwarm,separatePeers,busy,onSovereignPeers,onPiratePeers,onPlan,explainError}:{
  plainQuery:boolean;catalog?:string|null;listings:CatalogListing[];
  renderResults:(network:ReactNode,remaining:CatalogListing[],direct?:DirectMatch)=>ReactNode;
  openfacePeers?:boolean;onOpenFacePeers:()=>Promise<boolean>;query:string;hub:boolean;pirate:boolean;openface:boolean;supportsOpenFace:boolean;source:string;offline:boolean;swarm:boolean;pirateSwarm:boolean;separatePeers:boolean;busy:boolean;onSovereignPeers:()=>Promise<boolean>;onPiratePeers:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;explainError:(code:string)=>string}){
  const library=useFindLibrary();
  const [rows,setRows]=useState<Rows>(empty),[pending,setPending]=useState<Partial<Record<Source,boolean>>>({}),[errors,setErrors]=useState<Partial<Record<Source,string>>>({});
  const [open,setOpen]=useState<Open|null>(null),[next,setNext]=useState<number|null>(null),[shown,setShown]=useState('');
  const [round,setRound]=useState(0);
  const sequence=useRef(0),requests=useRef(new Set<string>()),reloadHeld=useRef(()=>{});
  const words=query.trim().slice(0,200),key=JSON.stringify([words,hub,pirate,openface,supportsOpenFace,source,offline,round]);
  useEffect(()=>subscribeHeldFind(()=>reloadHeld.current()),[]);
  useEffect(()=>{
    const current=++sequence.current,active=new Set<string>();requests.current=active;
    // Count the debounce interval as searching so an empty result never flashes.
    const scheduled={
      hub:Boolean(hub&&!offline&&words),
      pirate:Boolean(pirate&&!offline&&words),
      openface:supportsOpenFace&&(offline||Boolean(openface&&words)),
    };
    setRows(empty());setErrors({});setPending(scheduled);setNext(null);setOpen(null);setShown(key);
    function load<K extends Source>(provider:K,read:()=>Promise<Rows[K]>){
      setPending(old=>({...old,[provider]:true}));
      void read().then(found=>{if(sequence.current===current)setRows(old=>({...old,[provider]:found}));})
        .catch(err=>{if(sequence.current===current)setErrors(old=>({...old,[provider]:err instanceof Error?err.message:'host_unavailable'}));})
        .finally(()=>{if(sequence.current===current)setPending(old=>({...old,[provider]:false}));});
    }
    const held=()=>load('held',()=>Promise.resolve(offline?undefined:prepareHeldFind()).then(()=>api<{results:HeldModel[]}>('desktop-held-search',{query:words})).then(value=>value.results));
    reloadHeld.current=held;held();
    const timer=setTimeout(()=>{
      if(scheduled.hub)load('hub',()=>api<{results:HubResult[]}>('desktop-hub-search',{query:words}).then(value=>value.results));
      if(scheduled.pirate)load('pirate',()=>api<{results:PirateResult[]}>('desktop-pirate-face-search',{query:words}).then(value=>value.results));
      if(scheduled.openface)load('openface',()=>{
        const request_id=crypto.randomUUID();active.add(request_id);
        return api<OpenFacePage>('desktop-openface-search',{query:words,offline,request_id}).then(value=>{if(sequence.current===current)setNext(value.next_offset);return value.results;}).finally(()=>active.delete(request_id));
      });
    },450);
    return()=>{clearTimeout(timer);sequence.current++;reloadHeld.current=()=>{};for(const request_id of active)void api('desktop-openface-cancel',{request_id}).catch(()=>{});};
  },[key,words,hub,pirate,openface,supportsOpenFace,source,offline]);
  const combine=Boolean(words)&&typeof openfacePeers==='boolean'&&!offline&&shown===key;
  const {groups,remaining,direct}=useMemo(()=>{
    const result=new Map<string,Group>();
    function group(repository:string|null,name:string,identity:string){const id=repository??`manifest:${identity}`;let value=result.get(id);if(!value){value={key:id,repository:repository??'',name:repository?.split('/').at(-1)??name,listings:[],...empty()};result.set(id,value);}return value;}
    for(const item of rows.held)group(item.origin_repository,item.name,item.manifest).held.push(item);
    for(const item of rows.hub)group(item.repository,item.name,item.repository).hub.push(item);
    for(const item of rows.pirate)group(item.repository,item.name,item.infohash).pirate.push(item);
    for(const item of rows.openface)group(item.repository,item.repository,item.selection_id).openface.push(item);
    // Keep unrelated cards, browsing, offline results and older hosts unchanged.
    const remaining:CatalogListing[]=[];
    for(const listing of listings){
      const repository=listing.details?.repository;
      const match=combine&&repository?result.get(repository):undefined;
      if(match?.repository&&match.repository===repository)match.listings.push(listing);
      else remaining.push(listing);
    }
    const match=combine?result.get(words):undefined;
    const direct=match?.repository===words?{hub:!!match.hub.length,pirate:!!match.pirate.length}:undefined;
    return {groups:[...result.values()].sort((a,b)=>a.key.localeCompare(b.key)),remaining,direct};
  },[rows,listings,combine,words]);
  async function more(){
    if(next===null||pending.openface)return;
    const current=sequence.current,request_id=crypto.randomUUID();requests.current.add(request_id);setPending(old=>({...old,openface:true}));
    try{const value=await api<OpenFacePage>('desktop-openface-search',{query:words,offline,offset:next,request_id});if(sequence.current===current){setRows(old=>({...old,openface:[...new Map([...old.openface,...value.results].map(row=>[row.selection_id,row])).values()]}));setNext(value.next_offset);}}
    catch(err){if(sequence.current===current)setErrors(old=>({...old,openface:err instanceof Error?err.message:'openface_unavailable'}));}
    finally{requests.current.delete(request_id);if(sequence.current===current)setPending(old=>({...old,openface:false}));}
  }
  async function heldReview(item:HeldModel){
    if(item.mirror_count===0&&(item.computers??0)>0&&!swarm&&!await onSovereignPeers())return;
    await onPlan({kind:'receive',origin:'mirror',manifest:item.manifest});
  }
  const searching=shown!==key||Object.values(pending).some(Boolean);
  const network=<section className="sk-hub" aria-label="Model network results">
    <div className="sk-network-heading">
      <h2 className="sk-section-title">Across model networks <Help label="About network sources">Sovereign searches community listings on this device. Listings with the same repository name appear together. Each version keeps its own files, signatures and permissions. Each source reports its own availability.</Help></h2>
      <button className="sk-btn sk-quiet" disabled={busy||searching||(!words&&!offline)} onClick={()=>setRound(value=>value+1)}>{offline?'Search saved listings again':'Search again'}</button>
    </div>
    {Object.entries(errors).map(([provider,code])=><Callout key={provider} tone="bad" role="alert">{labels[provider as Source]}: {explainError(code)}</Callout>)}
    {searching&&<p className="sk-hint sk-pad" role="status">Looking for model sources…</p>}
    {words&&!searching&&!groups.length&&!Object.keys(errors).length&&next===null&&<p className="sk-hint" role="status">
      {offline?'No matches in saved network listings.':'No matches on the networks searched.'}
    </p>}
    <div className="sk-cards">{shown===key&&groups.map(group=>typeof openfacePeers==='boolean'&&!offline?
      <KeepResult directPirate={plainQuery&&words===group.repository&&pirate} catalog={catalog} key={JSON.stringify([key,group.key])} group={group} source={source} busy={busy||Boolean(pending.hub)}
        swarm={swarm} pirateSwarm={pirateSwarm} openfacePeers={openfacePeers}
        onSovereignPeers={onSovereignPeers} onOpenFacePeers={onOpenFacePeers} onPiratePeers={onPiratePeers}
        onPlan={onPlan} explainError={explainError}/>:
      <article className="sk-card sk-result" key={group.key} aria-label={group.repository||group.name}>
      <div className="sk-model-head"><Monogram text={initials(group.name)}/><div className="sk-model-title"><h3>{group.name}</h3><p className="sk-meta sk-wrap">{group.repository||'Origin not stated'}</p><SavedVersion group={group}/></div></div>
      <ul className="sk-list">
        {group.held.map(item=>{const saved=library.manifests.get(item.manifest);const needsPeers=!saved&&item.mirror_count===0&&(item.computers??0)>0&&!swarm;return <li className="sk-list-row" key={item.manifest} aria-label={item.name}><div className="sk-wrap"><strong>Sovereign</strong><p className="sk-meta">{item.name}</p>{multipleChoices(group)&&<LibraryNote manifests={[item.manifest]}/>}<p className="sk-meta">{item.origin_revision?.slice(0,12)||'Revision not stated'} · {item.format.toUpperCase()} · {bytes(item.size_bytes)} · {item.mirror_count} {item.mirror_count===1?'mirror':'mirrors'}, {item.computers??0} peer {(item.computers??0)===1?'listing':'listings'}</p>{needsPeers&&<p className="sk-hint">Public peers can see this computer’s address. Receiving does not enable sharing.</p>}</div>{saved?<button className="sk-btn sk-outline" disabled={busy} onClick={()=>library.open(saved)}>Open in Library</button>
          :<button className="sk-btn sk-outline" disabled={busy||offline} onClick={()=>void heldReview(item)}>{needsPeers?(separatePeers?'Enable Sovereign peer downloads & review':'Enable swarm downloads & review'):'Review Sovereign copy'}</button>}</li>;})}
        {group.hub.map(item=><li className="sk-list-row" key={item.repository}><div><strong>Hugging Face</strong><p className="sk-meta">Exact version and files chosen in review{item.gated?' · account permission required':''}</p></div><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen({kind:'hub',repository:item.repository})}>Choose Hugging Face files</button></li>)}
        {group.pirate.map(item=><li className="sk-list-row" key={item.infohash}><div><strong>Pirate Face</strong><p className="sk-meta">{item.revision?.slice(0,12)||'Revision not stated'} · {bytes(item.size_bytes)} · {item.seeds} reported peers</p></div><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen({kind:'pirate',repository:item.repository})}>Choose Pirate Face files</button></li>)}
        {group.openface.map(item=>{
          const copy=library.openface.get(item.selection_id);
          return <li className="sk-list-row" key={item.selection_id}><div className="sk-wrap"><strong>OpenFace</strong><p className="sk-meta">{item.revision.slice(0,12)} · {item.subset||'whole archive'} · {bytes(item.size_bytes)}</p><p className="sk-hint">Gateway reports {item.reported_full_copies??'unknown'} full copies; {item.reported_partial_copies??'unknown'} partial copies. Observed {new Date(item.observed_at).toLocaleString()}.</p></div>
          {copy&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>library.open(copy)}>Open in Library</button>}
          <button className="sk-btn sk-outline" disabled={busy||(!openface&&!offline)} onClick={()=>setOpen({kind:'openface',repository:item.repository,row:item})}>Review OpenFace metadata</button></li>;})}
      </ul>
      {(group.held.some(row=>library.manifests.has(row.manifest))||group.openface.some(row=>library.openface.has(row.selection_id)))&&
        <Details summary="Versions and files"><OtherVersions repository={group.repository}/></Details>}
      {open?.repository===group.repository&&(open.kind==='hub'?<HubFiles key={`hub-${group.repository}`} repository={group.repository} busy={busy} pirateFace={pirate} explainError={explainError} onClose={()=>setOpen(null)} onPlan={onPlan}/>:open.kind==='pirate'?<PirateFiles key={`pirate-${group.repository}`} result={{repository:group.repository,revision:group.pirate[0]?.revision??null}} swarm={pirateSwarm} busy={busy} explainError={explainError} onSwarm={onPiratePeers} onClose={()=>setOpen(null)} onPlan={onPlan}/>:<OpenFaceReview canSave={typeof openfacePeers==='boolean'} key={open.row.selection_id} row={open.row} offline={offline} explainError={explainError} onClose={()=>setOpen(null)}/>)}
    </article>)}</div>
    {next!==null&&<button className="sk-btn sk-outline" disabled={Boolean(pending.openface)} onClick={()=>void more()}>More OpenFace versions</button>}
  </section>;
  return renderResults(network,remaining,direct);
}

type KeepProps = Pick<Parameters<typeof NetworkFind>[0],
  'catalog'|'busy'|'swarm'|'pirateSwarm'|'onOpenFacePeers'|'onSovereignPeers'|'onPiratePeers'|'source'|'onPlan'|'explainError'
> & {directPirate:boolean;group:Group;openfacePeers:boolean};
type Choice = {kind:'hub';review?:HubReview}|{kind:'pirate'}|{kind:'openface';row:OpenFaceResult}|{kind:'held';row:HeldModel}|{kind:'versions'};

function archiveName(row:OpenFaceResult){
  const scope=row.part_total?`Part ${row.part_index} of ${row.part_total}`:row.subset||'Archive';
  return `${scope} · Version ${row.revision.slice(0,10)} · ${bytes(row.size_bytes)}`;
}

/** One ordinary save path. Repository names group choices, never file identities. */
function KeepResult({directPirate,group,catalog,source,busy,swarm,pirateSwarm,openfacePeers,onSovereignPeers,onPiratePeers,onOpenFacePeers,onPlan,explainError}:KeepProps){
  const [choice,setChoice]=useState<Choice|null>(null);
  const [reading,setReading]=useState(false),[error,setError]=useState('');
  const current=useRef(0);
  useEffect(()=>()=>{current.current++;},[]);
  const {repository,held,hub,pirate,openface}=group;
  const library=useFindLibrary();
  const listed=catalog?group.listings.flatMap(item=>library.cards.get(JSON.stringify([catalog,item.card_id]))??[]):[];
  const saved=[...new Set([
    ...listed,
    ...held.flatMap(item=>library.manifests.get(item.manifest)??[]),
    ...openface.flatMap(item=>library.openface.get(item.selection_id)??[]),
  ])];
  const exact=saved.length===1?saved[0]:undefined;
  // A provider count is not a version count. The Hub may have one default
  // available via several mirrors. Get its variants on demand, never on search.
  const choose=saved.length>1||(!hub.length&&multipleChoices(group));
  const names=(Object.keys(labels) as Source[]).filter(name=>group[name].length).map(name=>labels[name]);
  if(group.listings.length)names.push('Foxlight registry');
  const close=()=>{current.current++;setChoice(null);setError('');setReading(false);};
  const disabled=busy||reading;
  function plan(body:Record<string,unknown>){
    const ids=body.origin==='hub'&&openfacePeers?openface.filter(item=>item.revision===body.revision).slice(0,4).map(item=>item.selection_id):[];
    return onPlan(ids.length?{...body,openface_ids:ids,openface_source:source}:body);
  }
  function fromArchive(row:OpenFaceResult){
    return plan({kind:'receive',origin:'openface',selection_id:row.selection_id,expected_source:source});
  }
  async function fromHeld(row:HeldModel){
    if(row.mirror_count===0&&(row.computers??0)>0&&!swarm){setChoice({kind:'held',row});return;}
    await plan({kind:'receive',origin:'mirror',manifest:row.manifest});
  }
  async function keep(){
    if(!hub.length){
      if(held.length)return fromHeld(held[0]);
      if(pirate.length){setChoice({kind:'pirate'});return;}
      await fromArchive(openface[0]);return;
    }
    const request=++current.current;
    setReading(true);setError('');
    try{
      const review=await api<HubReview>('desktop-hub-review',{repository});
      if(request!==current.current)return;
      const showFiles=review.variants.length>1||!review.default_files.length||await defaultSaved(library.files,review);
      if(request!==current.current)return;
      if(showFiles){
        setChoice({kind:'hub',review});return;
      }
      await plan({kind:'receive',origin:'hub',repository,revision:review.revision,files:[...review.default_files].sort()});
    }catch(err){
      if(request!==current.current)return;
      const code=err instanceof Error?err.message:'hub_unavailable';
      setError(code);
      if(['hub_not_found','hub_unavailable','hub_rate_limited'].includes(code)&&multipleChoices(group))setChoice({kind:'versions'});
    }finally{if(request===current.current)setReading(false);}
  }
  const options=<ul className="sk-list">
    {hub.length>0&&<li className="sk-list-row"><button className="sk-btn sk-outline" disabled={disabled} onClick={()=>setChoice({kind:'hub'})}>Choose files on Hugging Face</button></li>}
    {held.map(row=>{
      const copy=library.manifests.get(row.manifest);
      return <li key={row.manifest} className="sk-list-row"><div className="sk-wrap"><strong>{row.name}</strong><p className="sk-meta">Sovereign · {row.format.toUpperCase()} · {row.origin_revision?.slice(0,10)||'Version unknown'} · {bytes(row.size_bytes)}</p>{multipleChoices(group)&&<LibraryNote manifests={[row.manifest]}/>}</div>
        {copy?multipleChoices(group)&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>library.open(copy)}>Open in Library</button>
          :<button className="sk-btn sk-outline" disabled={disabled} onClick={()=>void fromHeld(row)}>Review copy</button>}
      </li>;
    })}
    {openface.map(row=>{
      const copy=library.openface.get(row.selection_id);
      return <li key={row.selection_id} className="sk-list-row"><div className="sk-wrap"><strong>OpenFace</strong><p className="sk-meta">{archiveName(row)}</p>
        {copy&&multipleChoices(group)&&<LibraryNote selected/>}</div>
        {copy&&multipleChoices(group)&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>library.open(copy)}>Open in Library</button>}
        <button className="sk-btn sk-outline" disabled={disabled} onClick={()=>setChoice({kind:'openface',row})}>Review archive</button>
      </li>;
    })}
    {pirate.length>0&&<li className="sk-list-row"><button className="sk-btn sk-outline" disabled={disabled} onClick={()=>setChoice({kind:'pirate'})}>Review Pirate Face version</button></li>}
  </ul>;
  return <article className="sk-card sk-result" aria-label={repository||group.name}>
    <div className="sk-model-head"><Monogram text={initials(group.name)}/><div className="sk-model-title"><h3>{group.name}</h3><p className="sk-meta sk-wrap">{repository||'Origin not stated'}</p><SavedVersion group={group} listed={listed.length>0}/></div></div>
    <p className="sk-hint sk-wrap">{names.join(' · ')}</p>
    {!multipleChoices(group)&&openface.length===1&&<p className="sk-meta sk-wrap">{archiveName(openface[0])}</p>}
    {!multipleChoices(group)&&held.length===1&&<p className="sk-meta sk-wrap">{held[0].format.toUpperCase()} · {bytes(held[0].size_bytes)}{held[0].origin_revision&&' · Version '+held[0].origin_revision.slice(0,10)}</p>}
    {!multipleChoices(group)&&pirate.length===1&&<p className="sk-meta sk-wrap">{bytes(pirate[0].size_bytes)}{pirate[0].revision&&' · Version '+pirate[0].revision.slice(0,10)}</p>}
    {error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}
    {!choice&&<div className="sk-actions">
      {exact?<button className="sk-btn sk-solid" disabled={busy} onClick={()=>library.open(exact)}>Open in Library</button>
        :choose?<button className="sk-btn sk-solid" disabled={disabled} onClick={()=>setChoice({kind:'versions'})}>Choose a version</button>
        :<button className="sk-btn sk-solid" disabled={disabled} onClick={()=>void keep()}>{reading?'Checking files…':'Keep a copy'}</button>}
    </div>}
    <Details summary="Versions and files" key={choice?.kind??'default'} open={choice?.kind==='versions'}>
      {options}
      {group.listings.length>0&&<>
        <h4>From Foxlight’s registry</h4>
        <CatalogModels embedded catalog={catalog} models={group.listings} busy={disabled} explainError={explainError}
          onReview={model=>void onPlan({kind:'receive',catalog_id:catalog,card_id:model.card_id})}/>
      </>}
      {exact&&!multipleChoices(group)&&<OtherVersions repository={exact.details?.repository??repository}/>}
    </Details>
    {choice?.kind==='versions'&&<button className="sk-btn sk-quiet" onClick={close}>Cancel</button>}
    {choice?.kind==='hub'&&<HubFiles repository={repository} busy={busy} revision={choice.review?.revision} initial={choice.review}
      pirateFace={directPirate&&!choice.review} onCheckPirate={directPirate?()=>setChoice({kind:'pirate'}):undefined} explainError={explainError} onClose={close} onPlan={plan}/>}
    {choice?.kind==='pirate'&&<PirateFiles result={{repository,revision:pirate[0]?.revision??null}} swarm={pirateSwarm} busy={busy} explainError={explainError} onSwarm={onPiratePeers} onClose={close} onPlan={plan}/>}
    {choice?.kind==='held'&&<>
      <p>This copy needs Sovereign peers. Public peers can see this computer’s address. Downloading doesn’t turn on sharing.</p>
      <div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={async()=>{if(await onSovereignPeers())await plan({kind:'receive',origin:'mirror',manifest:choice.row.manifest});}}>Allow Sovereign peers and review</button><button className="sk-btn sk-quiet" onClick={close}>Cancel</button></div>
    </>}
    {choice?.kind==='openface'&&<>
      <OpenFaceReview row={choice.row} offline={false} canSave busy={busy} onSave={()=>void fromArchive(choice.row)} explainError={explainError} onClose={close}/>
    </>}
    {!openfacePeers&&openface.length>0&&(!hub.length||choice?.kind==='openface')&&<Details summary="Get help from OpenFace peers">
      <p>Public peers can see this computer’s address. This lets Sovereign download matching files from them. It doesn’t turn on sharing.</p>
      <button className="sk-btn sk-outline" disabled={disabled} onClick={()=>void onOpenFacePeers()}>Allow OpenFace peer downloads</button>
    </Details>}
  </article>;
}
