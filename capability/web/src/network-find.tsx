import {AdapterNote,adapterHint} from './adapters';
import {DraftNote} from './model-info';
import {useSave} from './find-session';
import {useQuantizations,type Options} from './discover-quantizations';
import {QuantizationAction,weightOptions,RegistryAction,RegistryPicks} from './quantization';
import {FileQuantization,type Weights} from './file-quantization';
import {bestMatch,catalogMatch,heldMatch,nameMatch,type RankedCard} from './find-rank';
import {defaultSaved,LibraryNote,OtherVersions,useFindLibrary} from './find-library';
import {useEffect,useMemo,useRef,useState,type ReactNode} from 'react';
import {CatalogModels,type CatalogListing} from './catalog-models';
import {api,requestId,bytes} from './client';
import type {DirectMatch} from './direct-find';
import {prepareHeldFind,subscribeHeldFind,type HeldModel} from './held-find';
import {HubFiles,type HubReview,type HubResult} from './hub-find';
import {PirateFiles,type PirateReview,type PirateResult} from './pirate-find';
import {OpenFaceReview,type OpenFaceResult} from './openface-find';
import {Callout,Details,Help,Monogram,initials} from './ui';

// Publisher listings contain names only. Never infer a version, size or peer count.
type PirateListing=PirateResult|{
  repository:string;name:string;infohash:null;revision:null;seeds:null;size_bytes:null;
};
const piratePageSize=24;
interface PiratePage {results:PirateResult[];organization_repositories?:string[]}

async function pirateListings(query:string,show:(items:PirateListing[])=>void,signal:AbortSignal){
  // Preserve the first visible rows. A keyword hit upgrades a name-only
  // publisher match in place, regardless of which request finished first.
  const listings=new Map<string,PirateListing>();
  async function read(organization:boolean){
    const page=await api<PiratePage>('desktop-pirate-face-search',organization?{query,listing:'organization'}:{query},signal);
    for(const item of page.results)listings.set(item.repository,item);
    for(const repository of page.organization_repositories??[]){
      if(!listings.has(repository))listings.set(repository,{
        repository,name:repository.split('/')[1],infohash:null,revision:null,seeds:null,size_bytes:null,
      });
    }
    if(listings.size)show([...listings.values()]);
  }
  const requests=[read(false)];
  // A spaced filename is still a keyword search, not a publisher name.
  const filename=/\.(gguf|safetensors|bin|onnx|pt|pth|pmf)$/i.test(query);
  if(!filename&&/^[a-z0-9][a-z0-9_-]{0,95}(?:\s|$)/i.test(query)&&!/[\\/:]/.test(query))requests.push(read(true));
  const [keywords,publisher]=await Promise.allSettled(requests);
  if(!listings.size){
    if(keywords.status==='rejected')throw keywords.reason;
    // An older managed owner understands only the keyword request.
    if(publisher?.status==='rejected'&&publisher.reason?.message!=='invalid_control')throw publisher.reason;
  }
  return [...listings.values()];
}

interface Rows {held:HeldModel[];hub:HubResult[];pirate:PirateListing[];openface:OpenFaceResult[]}
type Source=keyof Rows;
const empty=():Rows=>({held:[],hub:[],pirate:[],openface:[]});
const labels:Record<Source,string>={held:'Sovereign',hub:'Hugging Face',pirate:'Pirate Face',openface:'OpenFace'};
interface Group extends Rows {listings:CatalogListing[];key:string;repository:string;name:string}
function listingCount(group:Group){
  return group.held.length+group.hub.length+group.pirate.length+group.openface.length+group.listings.length;
}
function multipleChoices(group:Group){
  return listingCount(group)>1;
}
function SavedVersion({group,listed}:{group:Group;listed?:boolean}){
  const library=useFindLibrary();
  return <LibraryNote selected={listed||group.openface.some(item=>library.openface.has(item.selection_id))} repository={group.repository} manifests={group.held.map(item=>item.manifest)}
    mixed={multipleChoices(group)}/>;
}
type Open={kind:'hub';repository:string}|{kind:'pirate';repository:string}|{kind:'openface';repository:string;row:OpenFaceResult};
export interface NetworkPage {scope:string; loading:boolean; load?:()=>void; versions:number; failed:boolean}
interface OpenFacePage {skipped?:number;results:OpenFaceResult[];next_offset:number|null}

/** Group repository claims for presentation, without merging exact selections. */
export function NetworkFind({stopped,onProgress,onRepeat,plainQuery,catalog,listings,renderResults,openfacePeers,onOpenFacePeers,query,hub,pirate,openface,supportsOpenFace,source,offline,swarm,pirateSwarm,separatePeers,busy,onSovereignPeers,onPiratePeers,onPlan,explainError}:{
  stopped:boolean;onProgress:(progress:{busy:boolean;found:boolean})=>void;onRepeat:()=>void;
  plainQuery:boolean;catalog?:string|null;listings:CatalogListing[];
  renderResults:(network:ReactNode,remaining:CatalogListing[],direct?:DirectMatch,related?:ReactNode,page?:NetworkPage)=>ReactNode;
  openfacePeers?:boolean;onOpenFacePeers:()=>Promise<boolean>;query:string;hub:boolean;pirate:boolean;openface:boolean;supportsOpenFace:boolean;source:string;offline:boolean;swarm:boolean;pirateSwarm:boolean;separatePeers:boolean;busy:boolean;onSovereignPeers:()=>Promise<boolean>;onPiratePeers:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;explainError:(code:string)=>string}){
  const library=useFindLibrary();
  const [rows,setRows]=useState<Rows>(empty),[pending,setPending]=useState<Partial<Record<Source,boolean>>>({}),[errors,setErrors]=useState<Partial<Record<Source,string>>>({});
  const [open,setOpen]=useState<Open|null>(null),[next,setNext]=useState<number|null>(null),[shown,setShown]=useState('');
  const [partialOpenFace,setPartialOpenFace]=useState(false);
  const [pirateLimit,setPirateLimit]=useState(piratePageSize);
  const [round,setRound]=useState(0);
  const controller=useRef<AbortController|null>(null);
  const sequence=useRef(0),requests=useRef(new Set<string>()),reloadHeld=useRef(()=>{});
  const words=query.trim().slice(0,200),key=JSON.stringify([words,hub,pirate,openface,supportsOpenFace,source,offline,round]);
  useEffect(()=>subscribeHeldFind(()=>reloadHeld.current()),[]);
  useEffect(()=>{
    const current=++sequence.current,active=new Set<string>();requests.current=active;
    if(stopped){setPending({});return;}
    const abort=new AbortController();
    controller.current=abort;
    const signal=abort.signal;
    // Count the debounce interval as searching so an empty result never flashes.
    const scheduled={
      hub:Boolean(hub&&!offline&&words),
      pirate:Boolean(pirate&&!offline&&words),
      openface:supportsOpenFace&&(offline||Boolean(openface&&words)),
    };
    setPirateLimit(piratePageSize);setRows(empty());setErrors({});setPartialOpenFace(false);setPending(scheduled);setNext(null);setOpen(null);setShown(key);
    function load<K extends Source>(provider:K,read:()=>Promise<Rows[K]>){
      setPending(old=>({...old,[provider]:true}));
      void read().then(found=>{if(sequence.current===current)setRows(old=>({...old,[provider]:found}));})
        .catch(err=>{if(sequence.current===current)setErrors(old=>({...old,[provider]:err instanceof Error?err.message:'host_unavailable'}));})
        .finally(()=>{if(sequence.current===current)setPending(old=>({...old,[provider]:false}));});
    }
    const held=()=>load('held',()=>Promise.resolve(offline?undefined:prepareHeldFind()).then(()=>api<{results:HeldModel[]}>('desktop-held-search',{query:words},signal)).then(value=>value.results));
    reloadHeld.current=held;held();
    const timer=setTimeout(()=>{
      if(scheduled.hub)load('hub',()=>api<{results:HubResult[]}>('desktop-hub-search',{query:words},signal).then(value=>value.results));
      if(scheduled.pirate)load('pirate',()=>pirateListings(words,items=>{
        if(sequence.current===current)setRows(old=>({...old,pirate:items}));
      },signal));
      if(scheduled.openface)load('openface',()=>{
        const request_id=requestId();active.add(request_id);
        return api<OpenFacePage>('desktop-openface-search',{query:words,offline,request_id},signal).then(value=>{if(sequence.current===current){
          setPartialOpenFace(Boolean(value.skipped));setNext(value.next_offset);
        }return value.results;}).finally(()=>active.delete(request_id));
      });
    },450);
    return()=>{abort.abort();clearTimeout(timer);sequence.current++;reloadHeld.current=()=>{};for(const request_id of active)void api('desktop-openface-cancel',{request_id}).catch(()=>{});};
  },[stopped,key,words,hub,pirate,openface,supportsOpenFace,source,offline]);
  const ranked=plainQuery&&Boolean(words);
  const combine=Boolean(words)&&typeof openfacePeers==='boolean'&&!offline&&shown===key;
  // The keyword endpoint is already bounded to one page. Page only the
  // publisher names so that neither response can bury the other.
  const visiblePirate=useMemo(()=>{
    let names=0;
    return rows.pirate.filter(row=>row.size_bytes!==null||names++<pirateLimit);
  },[rows.pirate,pirateLimit]);
  const {groups,remaining,direct}=useMemo(()=>{
    const result=new Map<string,Group>();
    function group(repository:string|null,name:string,identity:string){const id=repository??`manifest:${identity}`;let value=result.get(id);if(!value){value={key:id,repository:repository??'',name:repository?.split('/').at(-1)??name,listings:[],...empty()};result.set(id,value);}return value;}
    for(const item of rows.held)group(item.origin_repository,item.name,item.manifest).held.push(item);
    for(const item of rows.hub)group(item.repository,item.name,item.repository).hub.push(item);
    for(const item of visiblePirate)group(item.repository,item.name,item.repository).pirate.push(item);
    for(const item of rows.openface)group(item.repository,item.repository,item.selection_id).openface.push(item);
    // Keep every variant for a repository together when a network card can review it.
    const remaining:CatalogListing[]=[];
    for(const listing of listings){
      if(ranked&&!catalogMatch(listing,words))continue;
      const repository=listing.details?.repository;
      const match=combine&&repository?result.get(repository):undefined;
      if(match?.repository&&match.repository===repository)match.listings.push(listing);
      else remaining.push(listing);
    }
    const match=combine?result.get(words):undefined;
    const direct=match?.repository===words?{hub:!!match.hub.length,pirate:!!match.pirate.length}:undefined;
    return {groups:[...result.values()].sort((a,b)=>a.key.localeCompare(b.key)),remaining,direct};
  },[rows,listings,combine,words,ranked,visiblePirate]);
  async function more(){
    if(shown!==key||pending.openface)return;
    if(visiblePirate.length<rows.pirate.length)setPirateLimit(limit=>limit+piratePageSize);
    if(next===null)return;
    setErrors(old=>{const copy={...old};delete copy.openface;return copy;});
    const current=sequence.current,request_id=requestId();requests.current.add(request_id);setPending(old=>({...old,openface:true}));
    try{const value=await api<OpenFacePage>('desktop-openface-search',{query:words,offline,offset:next,request_id},controller.current?.signal);if(sequence.current===current){
      if(value.skipped)setPartialOpenFace(true);
      setRows(old=>({...old,openface:[...new Map([...old.openface,...value.results].map(row=>[row.selection_id,row])).values()]}));setNext(value.next_offset!=null&&value.next_offset>next?value.next_offset:null);}}
    catch(err){if(sequence.current===current)setErrors(old=>({...old,openface:err instanceof Error?err.message:'openface_unavailable'}));}
    finally{requests.current.delete(request_id);if(sequence.current===current)setPending(old=>({...old,openface:false}));}
  }
  async function heldReview(item:HeldModel){
    if(item.mirror_count===0&&(item.computers??0)>0&&!swarm&&!await onSovereignPeers())return;
    await onPlan({kind:'receive',origin:'mirror',manifest:item.manifest});
  }
  const searching=!stopped&&(shown!==key||Object.values(pending).some(Boolean));
  const found=shown===key&&(groups.length>0||remaining.length>0);
  useEffect(()=>onProgress({busy:searching,found}),[onProgress,searching,found]);
  const renderGroup=(group:Group)=>typeof openfacePeers==='boolean'&&!offline?
      <KeepResult paused={stopped} discover={ranked&&!pending.hub&&shown===key} directPirate={plainQuery&&words===group.repository&&pirate} catalog={catalog} key={JSON.stringify([key,group.key])} group={group} source={source} busy={busy||Boolean(pending.hub)}
        swarm={swarm} pirateSwarm={pirateSwarm} openfacePeers={openfacePeers}
        onSovereignPeers={onSovereignPeers} onOpenFacePeers={onOpenFacePeers} onPiratePeers={onPiratePeers}
        onPlan={onPlan} explainError={explainError}/>:
      <article className="sk-card sk-result" data-find-id={group.key} data-find-count={listingCount(group)} key={group.key} aria-label={group.repository||group.name}>
      <div className="sk-model-head"><Monogram text={initials(group.name)}/><div className="sk-model-title"><h3>{group.name}</h3><p className="sk-meta sk-wrap">{group.repository||'Origin not stated'}</p><SavedVersion group={group}/></div></div>
      <ul className="sk-list">
        {group.held.map(item=>{const saved=library.manifests.get(item.manifest);const needsPeers=!saved&&item.mirror_count===0&&(item.computers??0)>0&&!swarm;return <li className="sk-list-row" key={item.manifest} aria-label={item.name}><div className="sk-wrap"><strong>Sovereign</strong><p className="sk-meta">{item.name}</p>{multipleChoices(group)&&<LibraryNote manifests={[item.manifest]}/>}<p className="sk-meta">{item.origin_revision?.slice(0,12)||'Revision not stated'} · {item.format.toUpperCase()} · {bytes(item.size_bytes)} · {item.mirror_count} {item.mirror_count===1?'mirror':'mirrors'}, {item.computers??0} peer {(item.computers??0)===1?'listing':'listings'}</p>{needsPeers&&<p className="sk-hint">Public peers can see this computer’s address. Receiving does not enable sharing.</p>}</div>{saved?<button className="sk-btn sk-outline" disabled={busy} onClick={()=>library.open(saved)}>Open in Library</button>
          :<button className="sk-btn sk-outline" disabled={busy||offline} onClick={()=>void heldReview(item)}>{needsPeers?(separatePeers?'Enable Sovereign peer downloads & review':'Enable swarm downloads & review'):'Review Sovereign copy'}</button>}</li>;})}
        {group.hub.map(item=><li className="sk-list-row" key={item.repository}><div><strong>Hugging Face</strong><p className="sk-meta">Exact version and files chosen in review{item.gated?' · account permission required':''}</p></div><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen({kind:'hub',repository:item.repository})}>Choose Hugging Face files</button></li>)}
        {group.pirate.map(item=><li className="sk-list-row" key={item.repository}><div><strong>Pirate Face</strong><p className="sk-meta">{item.size_bytes===null?'Check files and availability':<>{item.revision?.slice(0,12)||'Revision not stated'} · {bytes(item.size_bytes)} · {item.seeds} reported peers</>}</p></div><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen({kind:'pirate',repository:item.repository})}>Choose Pirate Face files</button></li>)}
        {group.openface.map(item=>{
          const copy=library.openface.get(item.selection_id);
          return <li className="sk-list-row" key={item.selection_id}><div className="sk-wrap"><strong>OpenFace</strong><p className="sk-meta">{item.revision.slice(0,12)} · {item.subset||'whole archive'} · {bytes(item.size_bytes)}</p><p className="sk-hint">Gateway reports {item.reported_full_copies??'unknown'} full copies; {item.reported_partial_copies??'unknown'} partial copies. Observed {new Date(item.observed_at).toLocaleString()}.</p></div>
          {copy&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>library.open(copy)}>Open in Library</button>}
          <button className="sk-btn sk-outline" disabled={busy||(!openface&&!offline)} onClick={()=>setOpen({kind:'openface',repository:item.repository,row:item})}>Review OpenFace metadata</button></li>;})}
      </ul>
      {(group.held.some(row=>library.manifests.has(row.manifest))||group.openface.some(row=>library.openface.has(row.selection_id)))&&
        <Details summary="Versions and files"><OtherVersions repository={group.repository}/></Details>}
      {open?.repository===group.repository&&(open.kind==='hub'?<HubFiles key={`hub-${group.repository}`} repository={group.repository} busy={busy} pirateFace={pirate} explainError={explainError} onClose={()=>setOpen(null)} onPlan={onPlan}/>:open.kind==='pirate'?<PirateFiles key={`pirate-${group.repository}`} result={{repository:group.repository,revision:group.pirate[0]?.revision??null}} swarm={pirateSwarm} busy={busy} explainError={explainError} onSwarm={onPiratePeers} onClose={()=>setOpen(null)} onPlan={onPlan}/>:<OpenFaceReview canSave={typeof openfacePeers==='boolean'} key={open.row.selection_id} row={open.row} offline={offline} explainError={explainError} onClose={()=>setOpen(null)}/>)}
    </article>;
  const rankedCards:RankedCard[]=ranked&&shown===key?groups.map(group=>{
    const evidence=group.held.map(row=>heldMatch(row,words));
    for(const listing of group.listings)evidence.push(catalogMatch(listing,words)??'details');
    const match=nameMatch(group.repository||group.name.split(/\(| \+ /,1)[0].trim(),words)??bestMatch(evidence);
    const sizes=[...group.held,...group.openface,...group.pirate,...group.listings]
      .map(item=>item.size_bytes).filter((n):n is number=>n!=null&&n>0);
    const model=renderGroup(group);
    const companion=group.held.find(row=>heldMatch(row,words)==='component')?.name;
    return {
      match,name:group.name,size:sizes.length?Math.min(...sizes):Infinity,
      available:group.held.length>0||group.hub.some(item=>!item.gated)||
        group.pirate.some(item=>item.seeds!==null&&item.seeds>0)||group.openface.some(item=>(item.reported_full_copies??0)>0)||
        group.listings.some(item=>item.download_support==='ready'),
      card:match==='component'?<div key={group.key}>
        <p className="sk-hint sk-wrap">{companion??`“${words}” matches an included component.`}</p>{model}
      </div>:model,
    };
  }):[];
  function results(related:boolean){
    const network=rankedCards.filter(row=>(row.match==='component')===related);
    const models=remaining.filter(row=>(row.search_match==='component')===related);
    if(!models.length&&!network.length)return null;
    return <CatalogModels models={models} mix={{query:words,network}} catalog={catalog} busy={busy} explainError={explainError}
      onReview={model=>void onPlan({kind:'receive',catalog_id:catalog,card_id:model.card_id})}/>;
  }
  const related=ranked?results(true):null;
  const emptySources:string[]=[];
  if(words&&!stopped&&!offline&&!searching){
    if(hub&&!errors.hub&&!rows.hub.length)emptySources.push(labels.hub);
    if(pirate&&!errors.pirate&&!rows.pirate.length)emptySources.push(labels.pirate);
    if(openface&&supportsOpenFace&&!partialOpenFace&&!errors.openface&&!rows.openface.length&&next===null)emptySources.push(labels.openface);
  }
  const network=<section className="sk-hub" aria-label="Model network results">
    <div className="sk-network-heading">
      <h2 className="sk-section-title">Across model networks <Help label="About network sources">Sovereign searches community listings on this device. Listings with the same repository name appear together. Each version keeps its own files, signatures and permissions. Each source reports its own availability.</Help></h2>
      <button className="sk-btn sk-quiet" disabled={busy||searching||(!words&&!offline)} onClick={()=>{onRepeat();setRound(value=>value+1);}}>{offline?'Search saved listings again':'Search again'}</button>
    </div>
    {Object.entries(errors).map(([provider,code])=><Callout key={provider} tone="bad" role="alert">{labels[provider as Source]}: {explainError(code)}</Callout>)}
    {partialOpenFace&&!errors.openface&&<p className="sk-hint sk-pad" role="status">Some OpenFace results couldn’t be displayed.</p>}
    {emptySources.length>0&&(groups.length>0||listings.length>0)&&<p className="sk-hint sk-pad">No matches on {new Intl.ListFormat('en',{type:'disjunction'}).format(emptySources)}.</p>}
    {searching&&!words&&<p className="sk-hint sk-pad" role="status">Looking for model sources…</p>}
    {words&&!stopped&&!searching&&!groups.length&&(!ranked||!remaining.length)&&!Object.keys(errors).length&&next===null&&<p className="sk-hint" role="status">
      {offline?'No matches in saved network listings.':'No matches on the networks searched.'}
    </p>}
    {ranked?results(false):<div className="sk-cards">{shown===key&&groups.map(renderGroup)}</div>}
  </section>;
  return <RegistryPicks scope={JSON.stringify([key,catalog])}>{renderResults(network,ranked?[]:remaining,direct,related&&
    <Details key={key} summary="Related models">
      <p className="sk-hint">These models include a component matching “{words}”.</p>
      {related}
    </Details>,{
      scope:key,loading:shown===key&&Boolean(pending.openface),
      load:!stopped&&(next!==null||visiblePirate.length<rows.pirate.length)&&shown===key?()=>void more():undefined,
      versions:rows.openface.length+visiblePirate.length,failed:next!==null&&Boolean(errors.openface),
    })}</RegistryPicks>;
}

type KeepProps = Pick<Parameters<typeof NetworkFind>[0],
  'catalog'|'busy'|'swarm'|'pirateSwarm'|'onOpenFacePeers'|'onSovereignPeers'|'onPiratePeers'|'source'|'onPlan'|'explainError'
> & {paused:boolean;discover:boolean;directPirate:boolean;group:Group;openfacePeers:boolean};
type Choice = {kind:'quantization';review:Weights;selected?:string;consent?:boolean}|{kind:'hub';review?:HubReview}|{kind:'pirate'}|{kind:'openface';row:OpenFaceResult}|{kind:'held';row:HeldModel}|{kind:'versions'};

function archiveName(row:OpenFaceResult){
  const scope=row.part_total?`Part ${row.part_index} of ${row.part_total}`:row.subset||'Archive';
  return `${scope} · Version ${row.revision.slice(0,10)} · ${bytes(row.size_bytes)}`;
}

/** One ordinary save path. Repository names group choices, never file identities. */
function KeepResult({paused,discover,directPirate,group,catalog,source,busy,swarm,pirateSwarm,openfacePeers,onSovereignPeers,onPiratePeers,onOpenFacePeers,onPlan,explainError}:KeepProps){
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
    ...openface.flatMap(item=>library.openface.get(item.selection_id)??library.openfaceModels.get(item.selection_id)??[]),
  ])];
  const exact=saved.length===1?saved[0]:undefined;
  // An extra provider is never a quantization. Only genuine alternatives
  // within one source (including partial archives) need a version decision.
  const registry=(group.listings.length>1||group.listings.some(item=>item.quantization_choices?.length))&&!held.some(row=>library.manifests.has(row.manifest))&&
    !openface.some(row=>library.openface.has(row.selection_id));
  const choose=saved.length>1||(!hub.length&&!registry&&(held.length>1||(!held.length&&openface.length>1)));
  // Only inspect a supplier that returned its own match. Fixed archives,
  // signed choices and saved copies already have a concrete action.
  const provider=!discover||exact||registry||choose?undefined:
    hub.length&&!hub[0].gated?'hub':!hub.length&&pirate.length&&!held.length&&!group.listings.length?'pirate-face':undefined;
  const discovery=useQuantizations(repository,provider,provider==='pirate-face'?pirate[0].revision:null,paused);
  const [picked,setPicked]=useState<{options:Options;path:string}|null>(null);
  const options=discovery.options;
  const variant=picked&&picked.options===options?picked.path:undefined;
  const saving=useSave(input=>{
    if(input.manifest)return held.some(row=>row.manifest===input.manifest);
    if(input.selection_id)return openface.some(row=>row.selection_id===input.selection_id);
    if(input.card_id)return input.catalog_id===catalog&&group.listings.some(item=>item.card_id===input.card_id);
    if(!repository||input.repository!==repository||!options?.revision||input.revision!==options.revision)return false;
    if(options.infohash&&options.infohash!==input.infohash)return false;
    const path=variant??(options.variants.length===1?options.variants[0]:undefined);
    return Array.isArray(input.files)&&(path?input.files.includes(path):options.variants.length===0);
  });
  const names=(Object.keys(labels) as Source[]).filter(name=>group[name].length).map(name=>labels[name]);
  if(group.listings.length)names.push('Foxlight registry');
  const close=()=>{current.current++;setChoice(null);setError('');setReading(false);};
  const disabled=busy||reading;
  function plan(body:Record<string,unknown>){
    const ids=body.origin==='hub'&&openfacePeers?openface.filter(item=>item.revision===body.revision).slice(0,4).map(item=>item.selection_id):[];
    return onPlan(ids.length?{...body,openface_ids:ids,openface_source:source}:body);
  }
  function fromArchive(row:OpenFaceResult,exactArchive=false){
    return plan({kind:'receive',origin:'openface',selection_id:row.selection_id,expected_source:source,
      ...(row.supports_indexed_save&&!exactArchive&&!row.subset&&!row.part_total?{prefer_indexed:true}:{})});
  }
  async function fromHeld(row:HeldModel){
    if(row.mirror_count===0&&(row.computers??0)>0&&!swarm){setChoice({kind:'held',row});return;}
    await plan({kind:'receive',origin:'mirror',manifest:row.manifest});
  }
  async function keep(selected?:string){
    const pinned=selected?options:undefined;
    if(selected&&(!pinned||!pinned.variants.includes(selected)))return;
    if(!hub.length){
      if(held.length)return fromHeld(held[0]);
      const listing=group.listings[0];
      if(listing&&(!listing.download_support||listing.download_support==='ready')){
        await plan({kind:'receive',catalog_id:catalog,card_id:listing.card_id});return;
      }
      if(!pirate.length){
        if(openface.length)await fromArchive(openface[0]);
        return;
      }
    }
    const request=++current.current;
    setReading(true);setError('');
    try{
      let revision:string|null|undefined=pinned?.revision;
      if(!hub.length){
        const entry=await api<PirateReview>('desktop-pirate-face-review',{repository,...(selected?{variant:selected}:{})});
        if(request!==current.current)return;
        if(pinned&&(entry.repository!==repository||entry.revision!==pinned.revision||entry.infohash!==pinned.infohash))throw new Error('hub_file_changed');
        if(!entry.listed){
          if(openface.length===1){await fromArchive(openface[0]);return;}
          setError('pirate_face_not_listed');return;
        }
        if(!entry.on_hub){
          const {revision,infohash,variants,files,default_files}=entry;
          if(selected&&!default_files?.includes(selected))throw new Error('hub_file_changed');
          if(!revision||!infohash||!files||!default_files?.length){setChoice({kind:'pirate'});return;}
          if(!selected&&variants&&variants.length>1){
            setChoice({kind:'quantization',review:{repository,revision,infohash,variants,files,default_files}});return;
          }
          const saved=defaultSaved(library.files,{repository,revision,default_files},infohash);
          if(request!==current.current)return;
          if(saved||!pirateSwarm){
            if(selected&&variants)setChoice({kind:'quantization',review:{repository,revision,infohash,variants,files,default_files},selected,consent:!saved});
            else setChoice({kind:'pirate'});
            return;
          }
          await plan({kind:'receive',origin:'pirateface',repository,files:[...default_files].sort()});return;
        }
        revision=entry.revision??pirate[0]?.revision;
      }
      const review=await api<HubReview>('desktop-hub-review',{repository,...(revision?{revision}:{}),...(selected?{variant:selected}:{})});
      if(request!==current.current)return;
      if(selected&&(review.repository!==repository||review.revision!==pinned?.revision||!review.default_files.includes(selected)))throw new Error('hub_file_changed');
      if(!selected&&review.variants.length>1){setChoice({kind:'quantization',review});return;}
      const showFiles=!review.default_files.length||defaultSaved(library.files,review);
      if(request!==current.current)return;
      if(showFiles){
        setChoice(selected?{kind:'quantization',review,selected}:{kind:'hub',review});return;
      }
      await plan({kind:'receive',origin:'hub',repository,revision:review.revision,files:[...review.default_files].sort()});
    }catch(err){
      if(request!==current.current)return;
      const code=err instanceof Error?err.message:'hub_unavailable';
      if(!selected&&!hub.length&&openface.length===1&&['pirate_face_unavailable','pirate_face_not_listed','hub_not_found','hub_unavailable','hub_rate_limited'].includes(code)){
        await fromArchive(openface[0]);return;
      }
      setError(code);
      if(['hub_not_found','hub_unavailable','hub_rate_limited'].includes(code)&&multipleChoices(group))setChoice({kind:'versions'});
    }finally{if(request===current.current)setReading(false);}
  }
  const sources=<ul className="sk-list">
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
  return <article ref={discovery.ref} className="sk-card sk-result" data-find-id={group.key} data-find-count={listingCount(group)} aria-label={repository||group.name}>
    <div className="sk-model-head"><Monogram text={initials(group.name)}/><div className="sk-model-title"><h3>{group.name}</h3><p className="sk-meta sk-wrap">{repository||'Origin not stated'}</p><SavedVersion group={group} listed={listed.length>0}/></div></div>
    <p className="sk-hint sk-wrap">{names.join(' · ')}</p>
    {options?.draft_only&&<DraftNote/>}
    {options?.upstream_coding&&<p className="sk-hint">Text generation · The original model was evaluated on programming tasks.</p>}
    {(options?.adapter||adapterHint(repository||group.name,hub[0]?.library))&&
      <AdapterNote name={repository||group.name} hint={!options?.adapter&&hub[0]?.library!=='peft'} base={options?.base_model}/>}
    {!registry&&group.listings.length===1&&!hub.length&&!held.length&&<p className="sk-meta sk-wrap">
      {[group.listings[0].format.toUpperCase(),group.listings[0].quantization,group.listings[0].size_bytes?bytes(group.listings[0].size_bytes):null].filter(Boolean).join(' · ')}
    </p>}
    {!multipleChoices(group)&&openface.length===1&&<p className="sk-meta sk-wrap">{archiveName(openface[0])}</p>}
    {!multipleChoices(group)&&held.length===1&&<p className="sk-meta sk-wrap">{held[0].format.toUpperCase()} · {bytes(held[0].size_bytes)}{held[0].origin_revision&&' · Version '+held[0].origin_revision.slice(0,10)}</p>}
    {!multipleChoices(group)&&pirate.length===1&&!discovery.checking&&(!options||options.variants.length<=1)&&pirate[0].size_bytes!==null&&<p className="sk-meta sk-wrap">{bytes(pirate[0].size_bytes)}{pirate[0].revision&&' · Version '+pirate[0].revision.slice(0,10)}</p>}
    {error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}
    {choice?.kind==='quantization'&&<FileQuantization askConsent={choice.consent} initialPath={choice.selected} review={choice.review} busy={disabled} onPlan={plan}
      explainError={explainError} swarm={pirateSwarm} onSwarm={onPiratePeers}/>}
    {!choice&&registry&&<RegistryAction key={catalog} models={group.listings} catalog={catalog} busy={disabled}
      onReview={model=>void plan({kind:'receive',catalog_id:catalog,card_id:model.card_id})}/>}
    {!choice&&!registry&&!(options&&options.variants.length>1)&&saving}
    {!choice&&!registry&&options&&options.variants.length>1&&<QuantizationAction
      saving={saving} options={weightOptions(options.variants)} value={variant??''} busy={disabled}
      onChange={path=>setPicked({options,path})} keep={()=>void keep(variant)}/>}
    {!saving&&!choice&&!registry&&!(options&&options.variants.length>1)&&<div className="sk-actions">
      {exact?<button className="sk-btn sk-solid" disabled={busy} onClick={()=>library.open(exact)}>Open in Library</button>
        :choose?<button className="sk-btn sk-solid" disabled={disabled} onClick={()=>setChoice({kind:'versions'})}>Choose a version</button>
        :discovery.checking?<button className="sk-btn sk-solid" disabled>Checking options…</button>
        :<button className="sk-btn sk-solid" disabled={disabled} onClick={()=>void keep()}>{reading?'Checking files…':'Keep a copy'}</button>}
    </div>}
    <Details summary="Versions and files" key={choice?.kind??'default'} open={choice?.kind==='versions'}>
      {sources}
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
      <OpenFaceReview row={choice.row} offline={false} canSave busy={busy} onSave={()=>void fromArchive(choice.row,true)} explainError={explainError} onClose={close}/>
    </>}
    {!openfacePeers&&openface.length>0&&(!hub.length||choice?.kind==='openface')&&<Details summary="Get help from OpenFace peers">
      <p>Public peers can see this computer’s address. This lets Sovereign download matching files from them. It doesn’t turn on sharing.</p>
      <button className="sk-btn sk-outline" disabled={disabled} onClick={()=>void onOpenFacePeers()}>Allow OpenFace peer downloads</button>
    </Details>}
  </article>;
}
