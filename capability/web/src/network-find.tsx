import {useEffect,useMemo,useRef,useState} from 'react';
import {api,bytes} from './client';
import {prepareHeldFind,subscribeHeldFind,type HeldModel} from './held-find';
import {HubFiles,type HubResult} from './hub-find';
import {PirateFiles,type PirateResult} from './pirate-find';
import {OpenFaceReview,type OpenFaceResult} from './openface-find';
import {Callout,Help,Monogram,initials} from './ui';

interface Rows {held:HeldModel[];hub:HubResult[];pirate:PirateResult[];openface:OpenFaceResult[]}
type Source=keyof Rows;
const empty=():Rows=>({held:[],hub:[],pirate:[],openface:[]});
const labels:Record<Source,string>={held:'Sovereign',hub:'Hugging Face',pirate:'Pirate Face',openface:'OpenFace'};
interface Group extends Rows {key:string;repository:string;name:string}
type Open={kind:'hub';repository:string}|{kind:'pirate';repository:string}|{kind:'openface';repository:string;row:OpenFaceResult};
interface OpenFacePage {results:OpenFaceResult[];next_offset:number|null}

/** Group repository claims for presentation, without merging exact selections. */
export function NetworkFind({query,hub,pirate,openface,supportsOpenFace,source,offline,onOffline,swarm,pirateSwarm,separatePeers,busy,onSovereignPeers,onPiratePeers,onPlan,explainError}:{query:string;hub:boolean;pirate:boolean;openface:boolean;supportsOpenFace:boolean;source:string;offline:boolean;onOffline:(value:boolean)=>void;swarm:boolean;pirateSwarm:boolean;separatePeers:boolean;busy:boolean;onSovereignPeers:()=>Promise<boolean>;onPiratePeers:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;explainError:(code:string)=>string}){
  const [rows,setRows]=useState<Rows>(empty),[pending,setPending]=useState<Partial<Record<Source,boolean>>>({}),[errors,setErrors]=useState<Partial<Record<Source,string>>>({});
  const [open,setOpen]=useState<Open|null>(null),[next,setNext]=useState<number|null>(null),[shown,setShown]=useState('');
  const [round,setRound]=useState(0);
  const sequence=useRef(0),requests=useRef(new Set<string>()),reloadHeld=useRef(()=>{});
  const words=query.trim().slice(0,200),key=JSON.stringify([words,hub,pirate,openface,supportsOpenFace,source,offline,round]);
  useEffect(()=>subscribeHeldFind(()=>reloadHeld.current()),[]);
  useEffect(()=>{
    const current=++sequence.current,active=new Set<string>();requests.current=active;
    setRows(empty());setErrors({});setPending({});setNext(null);setOpen(null);setShown(key);
    function load<K extends Source>(provider:K,read:()=>Promise<Rows[K]>){
      setPending(old=>({...old,[provider]:true}));
      void read().then(found=>{if(sequence.current===current)setRows(old=>({...old,[provider]:found}));})
        .catch(err=>{if(sequence.current===current)setErrors(old=>({...old,[provider]:err instanceof Error?err.message:'host_unavailable'}));})
        .finally(()=>{if(sequence.current===current)setPending(old=>({...old,[provider]:false}));});
    }
    const held=()=>load('held',()=>Promise.resolve(offline?undefined:prepareHeldFind()).then(()=>api<{results:HeldModel[]}>('desktop-held-search',{query:words})).then(value=>value.results));
    reloadHeld.current=held;held();
    const timer=setTimeout(()=>{
      if(!words&&!offline)return;
      if(hub&&!offline&&words)load('hub',()=>api<{results:HubResult[]}>('desktop-hub-search',{query:words}).then(value=>value.results));
      if(pirate&&!offline&&words)load('pirate',()=>api<{results:PirateResult[]}>('desktop-pirate-face-search',{query:words}).then(value=>value.results));
      if(supportsOpenFace&&(openface||offline))load('openface',()=>{
        const request_id=crypto.randomUUID();active.add(request_id);
        return api<OpenFacePage>('desktop-openface-search',{query:words,offline,request_id}).then(value=>{if(sequence.current===current)setNext(value.next_offset);return value.results;}).finally(()=>active.delete(request_id));
      });
    },450);
    return()=>{clearTimeout(timer);sequence.current++;reloadHeld.current=()=>{};for(const request_id of active)void api('desktop-openface-cancel',{request_id}).catch(()=>{});};
  },[key,words,hub,pirate,openface,supportsOpenFace,source,offline]);
  const groups=useMemo(()=>{
    const result=new Map<string,Group>();
    function group(repository:string|null,name:string,identity:string){const id=repository??`manifest:${identity}`;let value=result.get(id);if(!value){value={key:id,repository:repository??'',name:repository?.split('/').at(-1)??name,...empty()};result.set(id,value);}return value;}
    for(const item of rows.held)group(item.origin_repository,item.name,item.manifest).held.push(item);
    for(const item of rows.hub)group(item.repository,item.name,item.repository).hub.push(item);
    for(const item of rows.pirate)group(item.repository,item.name,item.infohash).pirate.push(item);
    for(const item of rows.openface)group(item.repository,item.repository,item.selection_id).openface.push(item);
    return [...result.values()].sort((a,b)=>a.key.localeCompare(b.key));
  },[rows]);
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
  return <section className="sk-hub" aria-label="Model network results">
    <h2 className="sk-section-title">Across model networks <Help label="About network sources">Repository names group related listings. Versions, files, signatures and permissions remain distinct. Availability counts are each source’s observations.</Help></h2>
    <button className="sk-btn sk-quiet" disabled={busy||Object.values(pending).some(Boolean)||(!words&&!offline)} onClick={()=>setRound(value=>value+1)}>{offline?'Search saved metadata again':'Search again'}</button>
    <label className="sk-check sk-pad"><input type="checkbox" checked={offline} onChange={event=>onOffline(event.target.checked)}/> Search saved metadata only</label>
    <p className="sk-hint sk-pad sk-wrap">{offline?'Search stays on this device and covers previously observed Sovereign and OpenFace entries.':`Community listings are searched on this device. Online searches also send words to ${[hub&&'huggingface.co',pirate&&'pirateface.co',supportsOpenFace&&openface&&source].filter(Boolean).join(', ')||'no enabled external search source'}.`}</p>
    {Object.entries(errors).map(([provider,code])=><Callout key={provider} tone="bad" role="alert">{labels[provider as Source]}: {explainError(code)}</Callout>)}
    {Object.values(pending).some(Boolean)&&<p className="sk-hint sk-pad" role="status">Looking for model sources…</p>}
    <div className="sk-cards">{shown===key&&groups.map(group=><article className="sk-card sk-result" key={group.key} aria-label={group.repository||group.name}>
      <div className="sk-model-head"><Monogram text={initials(group.name)}/><div className="sk-model-title"><h3>{group.name}</h3><p className="sk-meta sk-wrap">{group.repository||'Origin not stated'}</p></div></div>
      <ul className="sk-list">
        {group.held.map(item=>{const needsPeers=item.mirror_count===0&&(item.computers??0)>0&&!swarm;return <li className="sk-list-row" key={item.manifest} aria-label={item.name}><div className="sk-wrap"><strong>Sovereign</strong><p className="sk-meta">{item.name}</p><p className="sk-meta">{item.origin_revision?.slice(0,12)||'Revision not stated'} · {item.format.toUpperCase()} · {bytes(item.size_bytes)} · {item.mirror_count} {item.mirror_count===1?'mirror':'mirrors'}, {item.computers??0} peer {(item.computers??0)===1?'listing':'listings'}</p>{needsPeers&&<p className="sk-hint">Public peers can see this computer’s address. Receiving does not enable sharing.</p>}</div><button className="sk-btn sk-outline" disabled={busy||offline} onClick={()=>void heldReview(item)}>{needsPeers?(separatePeers?'Enable Sovereign peer downloads & review':'Enable swarm downloads & review'):'Review Sovereign copy'}</button></li>;})}
        {group.hub.map(item=><li className="sk-list-row" key={item.repository}><div><strong>Hugging Face</strong><p className="sk-meta">Exact version and files chosen in review{item.gated?' · account permission required':''}</p></div><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen({kind:'hub',repository:item.repository})}>Choose Hugging Face files</button></li>)}
        {group.pirate.map(item=><li className="sk-list-row" key={item.infohash}><div><strong>Pirate Face</strong><p className="sk-meta">{item.revision?.slice(0,12)||'Revision not stated'} · {bytes(item.size_bytes)} · {item.seeds} reported peers</p></div><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen({kind:'pirate',repository:item.repository})}>Choose Pirate Face files</button></li>)}
        {group.openface.map(item=><li className="sk-list-row" key={item.selection_id}><div className="sk-wrap"><strong>OpenFace</strong><p className="sk-meta">{item.revision.slice(0,12)} · {item.subset||'whole archive'} · {bytes(item.size_bytes)}</p><p className="sk-hint">Gateway reports {item.reported_full_copies??'unknown'} full copies; {item.reported_partial_copies??'unknown'} partial copies. Observed {new Date(item.observed_at).toLocaleString()}.</p></div><button className="sk-btn sk-outline" disabled={busy||(!openface&&!offline)} onClick={()=>setOpen({kind:'openface',repository:item.repository,row:item})}>Review OpenFace metadata</button></li>)}
      </ul>
      {open?.repository===group.repository&&(open.kind==='hub'?<HubFiles key={`hub-${group.repository}`} repository={group.repository} busy={busy} pirateFace={pirate} explainError={explainError} onClose={()=>setOpen(null)} onPlan={onPlan}/>:open.kind==='pirate'?<PirateFiles key={`pirate-${group.repository}`} result={{repository:group.repository,revision:group.pirate[0]?.revision??null}} swarm={pirateSwarm} busy={busy} explainError={explainError} onSwarm={onPiratePeers} onClose={()=>setOpen(null)} onPlan={onPlan}/>:<OpenFaceReview key={open.row.selection_id} row={open.row} offline={offline} explainError={explainError} onClose={()=>setOpen(null)}/>)}
    </article>)}</div>
    {next!==null&&<button className="sk-btn sk-outline" disabled={Boolean(pending.openface)} onClick={()=>void more()}>More OpenFace versions</button>}
  </section>;
}
