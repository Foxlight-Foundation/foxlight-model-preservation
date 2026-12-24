import {useEffect,useRef,useState} from 'react';
import {api,bytes} from './client';
import {useSavedFiles} from './find-library';
import {QuantizationAction,weightOptions} from './quantization';
import {Callout} from './ui';

export interface Weights {
  repository:string;revision:string;variants:string[];default_files:string[];
  files:{path:string;size_bytes:number}[];infohash?:string;
}

/** Ask the owner for the complete selection, including shards and companions.
 * Changing a quantization cannot advance the revision or the rescue receipt. */
export function FileQuantization({initialPath,askConsent=false,review,busy,onPlan,explainError,swarm,onSwarm}:{
  initialPath?:string;askConsent?:boolean;review:Weights;busy:boolean;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;
  explainError:(code:string)=>string;swarm:boolean;onSwarm:()=>Promise<boolean>;
}){
  const [selection,setSelection]=useState<{path:string;weights:Weights}|null>(initialPath?{path:initialPath,weights:review}:null);
  const [loading,setLoading]=useState(false),[error,setError]=useState('');
  const [consent,setConsent]=useState(askConsent);
  const sequence=useRef(0);
  useEffect(()=>()=>{sequence.current++;},[]);
  const {repository,revision,infohash}=review;
  const paths=selection?.weights.default_files??[];
  const {openSaved,saving}=useSavedFiles(selection?.weights??null,new Set(paths),infohash);
  const options=weightOptions(review.variants);
  const size=selection?.weights.files.reduce((sum,file)=>sum+(paths.includes(file.path)?file.size_bytes:0),0);
  const label=options.find(option=>option.value===selection?.path)?.label;
  async function pick(path:string){
    const request=++sequence.current;
    setLoading(true);setError('');setConsent(false);
    try{
      const weights=review.default_files.includes(path)?review:infohash?
        await api<Weights>('desktop-pirate-face-review',{repository,variant:path}):
        await api<Weights>('desktop-hub-review',{repository,revision,variant:path});
      if(request!==sequence.current)return;
      if(weights.repository!==repository||weights.revision!==revision||weights.infohash!==infohash||
        !weights.default_files?.includes(path)||!weights.files?.length){
        setError('This version changed. Search again to see the current files.');return;
      }
      setSelection({path,weights});
    }catch(err){
      if(request===sequence.current)setError(explainError(err instanceof Error?err.message:'host_unavailable'));
    }finally{if(request===sequence.current)setLoading(false);}
  }
  async function keep(){
    if(!selection||!paths.length)return;
    if(infohash&&!swarm){
      if(!consent){setConsent(true);return;}
      if(!await onSwarm())return;
    }
    await onPlan({kind:'receive',repository,files:[...paths].sort(),...(infohash?{origin:'pirateface'}:{origin:'hub',revision})});
  }
  return <>
    {error&&<Callout tone="bad" role="alert">{error}</Callout>}
    {loading&&<p role="status">Checking files…</p>}
    {consent&&!swarm?<div>
      <p>This copy needs Pirate Face peers. They can see your address. Downloading doesn’t turn on sharing.</p>
      <div className="sk-actions">
        <button className="sk-btn sk-solid" disabled={busy} onClick={keep}>Allow Pirate Face peers and review</button>
        <button className="sk-btn sk-quiet" disabled={busy} onClick={()=>setConsent(false)}>Cancel</button>
      </div>
    </div>:<QuantizationAction saving={saving} options={options} initiallyOpen={!initialPath} value={selection?.path??''}
      summary={[label,size?bytes(size):null].filter(Boolean).join(' · ')} onChange={pick} busy={busy||loading}
      open={openSaved} keep={keep}/>}

  </>;
}
