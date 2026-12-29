import type {MatchKind} from './find-rank';
import {useEffect,useRef,useState} from 'react';
import {api,bytes} from './client';
import {Callout,Details,Help,Icon,Mono,Monogram,initials} from './ui';

export interface HeldScarcity {tier:string;label:string;copies_seen:number}
export interface HeldModel {search_match?:MatchKind;manifest:string;name:string;origin_repository:string|null;origin_revision:string|null;format:string;size_bytes:number;file_count:number;licence:string|null;workloads:string[];mirrors:string[];mirror_count:number;computers?:number;scarcity?:HeldScarcity}

/** Who keeps a copy: community mirrors, and computers sharing it over BitTorrent. */
function keptBy(model:HeldModel):string{
  const computers=model.computers??0;
  const parts=[model.mirror_count>0&&`${model.mirror_count} ${model.mirror_count===1?'mirror':'mirrors'}`,computers>0&&`${computers} ${computers===1?'computer':'computers'} over BitTorrent`].filter((item):item is string=>!!item);
  return `Kept by ${parts.join(' and ')}`;
}

let discovered=false;
// One discovery per session, shared by every mounted search while it runs.
let discovering:Promise<void>|null=null;
// Turning swarm downloads on lets discovery read computers' listings: start it again.
let generation=0;
const rediscovered=new Set<()=>void>();
export function rediscoverHeld(){discovered=false;discovering=null;generation++;for(const listener of rediscovered)listener();}

/** Share one explicitly bounded mirror discovery across Find presentations. */
export function prepareHeldFind():Promise<void>{
  if(discovered)return Promise.resolve();
  const current=generation;
  discovering??=api('desktop-held-refresh',{}).then(()=>undefined,()=>undefined).finally(()=>{if(current===generation)discovered=true;});
  return discovering;
}

/** Observe a changed peer-discovery grant without refreshing other providers. */
export function subscribeHeldFind(listener:()=>void):()=>void{
  rediscovered.add(listener);return()=>{rediscovered.delete(listener);};
}

/** Copies community mirrors keep, found from their signed holdings and searched on this device. */
export function HeldFind({query,swarm=false,separate=false,busy,explainError,onSwarm,onPlan,onFound}:{query:string;swarm?:boolean;separate?:boolean;busy:boolean;explainError:(code:string)=>string;onSwarm?:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;onFound?:(rows:HeldModel[])=>void}) {
  const [results,setResults]=useState<HeldModel[]|null>(null),[error,setError]=useState(''),[refreshing,setRefreshing]=useState(!discovered);
  const searches=useRef(0),found=useRef(onFound);found.current=onFound;
  const [round,setRound]=useState(generation);
  useEffect(()=>{const listener=()=>{setRefreshing(true);setRound(generation);};rediscovered.add(listener);return()=>{rediscovered.delete(listener);};},[]);
  const words=query.trim();
  // Discover community mirrors once per session; searching then stays on this device.
  useEffect(()=>{
    if(discovered){setRefreshing(false);return;}
    let live=true;
    const currentGen=generation;
    discovering??=api('desktop-held-refresh',{}).then(()=>undefined,()=>undefined).finally(()=>{if(currentGen===generation)discovered=true;});
    // Whichever effect is current when discovery ends clears the waiting state.
    void discovering.then(()=>{if(live&&currentGen===generation)setRefreshing(false);});
    return()=>{live=false;};
  },[round]);
  useEffect(()=>{if(refreshing)return;const sequence=++searches.current;const timer=setTimeout(()=>{void api<{results:HeldModel[]}>('desktop-held-search',{query:words}).then(value=>{if(sequence===searches.current){setResults(value.results);setError('');found.current?.(value.results);}}).catch(err=>{if(sequence===searches.current)setError(err instanceof Error?err.message:'held_copy_unavailable');});},250);return()=>{clearTimeout(timer);searches.current++;};},[words,refreshing]);
  if(refreshing)return <p className="sk-hint sk-pad" role="status">Looking for models that community mirrors keep…</p>;
  if(error)return <Callout tone="bad" role="alert">{explainError(error)}</Callout>;
  if(!results?.length)return words?<p className="sk-hint sk-pad">No community mirror lists a model matching “{words}”.</p>:null;
  return <section className="sk-held" aria-label="Kept by community mirrors">
    <h2 className="sk-section-title">Kept by community mirrors <Help label="About copies community mirrors keep">People running Sovereign mirrors publish a signed list of the models they keep, so a model stays findable after its original host removes it. With swarm downloads on, Sovereign also reads the lists of computers that share over BitTorrent without an address anyone can reach. Searching these lists happens on this device.</Help></h2>
    <div className="sk-cards">{results.map(model=>{const swarmOnly=model.mirror_count===0&&(model.computers??0)>0;return <article className="sk-card sk-result" key={model.manifest} aria-label={model.name}>
      <div className="sk-model-head"><Monogram text={initials(model.name)}/><div className="sk-model-title"><h3>{model.name}</h3><p className="sk-meta">{model.origin_repository??'Origin not stated'} · {model.format.toUpperCase()} · {bytes(model.size_bytes)}{model.licence&&` · ${model.licence}`}</p></div><span className="sk-tag">{keptBy(model)}</span>{model.scarcity?.tier==='rare'&&<span className="sk-tag">Rare · needs copies</span>}</div>
      {swarmOnly&&!swarm&&separate&&<p className="sk-hint">Sovereign peer downloads let Find read public listings and download matching files. BitTorrent peers can see this computer’s address. Sharing stays separate.</p>}
      {swarmOnly&&!swarm&&onSwarm?<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>void onSwarm().then(ok=>{if(ok)return onPlan({kind:'receive',origin:'mirror',manifest:model.manifest});})}><Icon name="download"/>{separate?'Turn on Sovereign peer downloads & review':'Turn on swarm downloads & keep a copy'}</button></div>
        :<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>void onPlan({kind:'receive',origin:'mirror',manifest:model.manifest})}><Icon name="download"/>Keep a copy</button></div>}
      <Details summary="Verification details"><p>Names and origins are what the mirrors say. Before you keep it, Sovereign checks the origin against Hugging Face when it can, and every file is checked against its fingerprint while it downloads.</p><Mono value={model.manifest} label="copy identity"/>{model.origin_revision&&<Mono value={model.origin_revision} label="claimed version"/>}</Details>
    </article>;})}</div>
  </section>;
}
