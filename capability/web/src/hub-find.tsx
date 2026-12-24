import {AdapterNote,adapterFiles} from './adapters';
import {useSavedFiles} from './find-library';
import {useEffect,useRef,useState} from 'react';
import {api,bytes} from './client';
import {Callout,Details,Help,Icon,Mono,Monogram,Pill,initials} from './ui';
import {Select} from './select';

export interface HubResult {repository:string;name:string;owner:string;downloads:number;likes:number;task:string|null;library:string|null;gated:boolean}
interface HubFile {path:string;size_bytes:number;weight:boolean}
export interface DedupPreview {total_files:number;total_bytes:number;reused_files:number;reused_bytes:number;download_files:number;download_bytes:number;unknown_hash_files:number;reused_paths:string[]}
export interface HubReview {base_model?:string|null;repository:string;revision:string;licence:string|null;gated:boolean;task:string|null;library:string|null;variants:string[];files:HubFile[];default_files:string[];dedup?:DedupPreview}

const count=(value:number)=>value>=1e6?`${(value/1e6).toFixed(1)}M`:value>=1e3?`${Math.round(value/1e3)}k`:String(value);
const fileName=(path:string)=>path.split('/').at(-1)??path;

/** Hugging Face as a Find source: opt-in search, then an exact file review. */
export function HubFind({query,enabled,busy,kept={},seeds={},pirateFace=false,explainError,onEnabled,onPlan,onFound}:{query:string;enabled:boolean;busy:boolean;kept?:Record<string,number>;seeds?:Record<string,number>;pirateFace?:boolean;explainError:(code:string)=>string;onEnabled:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;onFound?:(repositories:string[])=>void}) {
  const [results,setResults]=useState<HubResult[]|null>(null),[error,setError]=useState(''),[searching,setSearching]=useState(false),[open,setOpen]=useState<string|null>(null);
  const searches=useRef(0),found=useRef(onFound);found.current=onFound;
  const words=query.trim();
  useEffect(()=>{found.current?.(results?.map(item=>item.repository)??[]);},[results]);
  useEffect(()=>{if(!enabled||!words){setResults(null);setError('');setSearching(false);return;}const sequence=++searches.current;setSearching(true);const timer=setTimeout(()=>{void api<{results:HubResult[]}>('desktop-hub-search',{query:words}).then(value=>{if(sequence===searches.current){setResults(value.results);setError('');}}).catch(err=>{if(sequence===searches.current)setError(err instanceof Error?err.message:'hub_unavailable');}).finally(()=>{if(sequence===searches.current)setSearching(false);});},450);return()=>{clearTimeout(timer);searches.current++;};},[enabled,words]);
  // Turned on and off from Browse's source toggles.
  if(!enabled)return null;
  if(!words)return null;
  return <section className="sk-hub" aria-label="Results from Hugging Face">
    <h2 className="sk-section-title">From Hugging Face {searching&&<span className="sk-meta">· searching…</span>}</h2>
    <p className="sk-hint sk-pad">Your search words also go to huggingface.co. You can turn this off in Settings.</p>
    {error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}
    {results?.length===0&&!searching&&<p className="sk-hint sk-pad">No public Hugging Face models match “{words}”.</p>}
    <div className="sk-cards">{results?.map(item=><article className="sk-card sk-result" key={item.repository} aria-label={item.repository}>
      <div className="sk-model-head"><Monogram text={initials(item.name)}/><div className="sk-model-title"><h3>{item.name}</h3><p className="sk-meta">{item.owner}{item.task&&` · ${item.task.replaceAll('-',' ')}`} · {count(item.downloads)} downloads</p></div><span className="sk-tag">Hugging Face</span>{kept[item.repository]?<span className="sk-tag">Community mirrors keep {kept[item.repository]} {kept[item.repository]===1?'version':'versions'}</span>:null}{seeds[item.repository]!=null?<span className="sk-tag">{seeds[item.repository]} {seeds[item.repository]===1?'computer':'computers'} sharing on Pirate Face</span>:null}</div>
      {item.gated&&<p className="sk-hint sk-warn">Hugging Face asks for an account and permission before downloading this model. If you’ve been given access, add your Hugging Face token in Settings, under Search sources and privacy.</p>}
      {open===item.repository?<HubFiles repository={item.repository} busy={busy} pirateFace={pirateFace} explainError={explainError} onClose={()=>setOpen(null)} onPlan={onPlan}/>:<div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy} onClick={()=>setOpen(item.repository)}>Choose files</button></div>}
    </article>)}</div>
  </section>;
}

export function HubFiles({repository,revision,initial,busy,pirateFace=false,explainError,onClose,onPlan,onCheckPirate}:{repository:string;revision?:string|null;initial?:HubReview;busy:boolean;pirateFace?:boolean;explainError:(code:string)=>string;onClose:()=>void;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;onCheckPirate?:()=>void}) {
  const [review,setReview]=useState<HubReview|null>(null),[selected,setSelected]=useState<Set<string>>(new Set()),[variant,setVariant]=useState<string|null>(null),[error,setError]=useState(''),[loading,setLoading]=useState(true);
  const {openSaved,saving}=useSavedFiles(review,selected);
  const reads=useRef(0),pinnedFor=useRef<{repo:string;rev:string}|null>(null);
  useEffect(()=>{if(pinnedFor.current&&pinnedFor.current.repo!==repository){pinnedFor.current=null;setReview(null);setVariant(null);setSelected(new Set());setError('');}},[repository]);
  useEffect(()=>{const sequence=++reads.current;setLoading(true);const rev=pinnedFor.current?.repo===repository?pinnedFor.current.rev:revision;const read=initial&&!variant&&initial.repository===repository&&initial.revision===rev?Promise.resolve(initial):api<HubReview>('desktop-hub-review',{repository,...(rev?{revision:rev}:{}),...(variant?{variant}:{})});void read.then(value=>{if(sequence!==reads.current)return;pinnedFor.current={repo:repository,rev:value.revision};setReview(value);setSelected(new Set(value.default_files));setError('');}).catch(err=>{if(sequence===reads.current)setError(err instanceof Error?err.message:'hub_unavailable');}).finally(()=>{if(sequence===reads.current)setLoading(false);});return()=>{reads.current++;};
  },[repository,revision,variant,initial]);
  if(error)return <><Callout tone="bad" role="alert">{explainError(error)}</Callout>{error==='hub_not_found'&&onCheckPirate&&<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={onCheckPirate}>Check Pirate Face for a rescued copy</button><button className="sk-btn sk-quiet" onClick={onClose}>Close</button></div>}{!(error==='hub_not_found'&&onCheckPirate)&&<div className="sk-actions"><button className="sk-btn sk-quiet" onClick={onClose}>Close</button></div>}</>;
  if(!review)return <p className="sk-hint" role="status">Reading this model’s files…</p>;
  const total=review.files.filter(file=>selected.has(file.path)).reduce((sum,file)=>sum+file.size_bytes,0);
  const reusedSet=new Set(review.dedup?.reused_paths??[]);
  const reusedFiles=review.files.filter(file=>selected.has(file.path)&&reusedSet.has(file.path));
  const reusedBytes=reusedFiles.reduce((sum,file)=>sum+file.size_bytes,0);
  const toDownload=Math.max(0,total-reusedBytes);
  const toggle=(path:string)=>setSelected(current=>{const next=new Set(current);if(next.has(path))next.delete(path);else next.add(path);return next;});
  return <div className="sk-hub-files">
    {adapterFiles(selected)&&<AdapterNote name={review.repository} base={review.base_model}/>}
    <p className="sk-meta">Licence: {review.licence??'not stated'} · version <span className="sk-num">{review.revision.slice(0,10)}</span></p>
    {reusedFiles.length>0&&<p className="sk-hint">Already on this device: <strong>{reusedFiles.length} of {selected.size}</strong> selected files ({bytes(reusedBytes)}) match your Library and will be reused locally without re-downloading.</p>}
    {review.variants.length>1&&<div className="sk-field"><span>Version <Help label="About model versions">These are the same model compressed by different amounts. Q4_K_M is a good balance of size and quality; larger numbers keep more quality and take more space.</Help></span><Select label="Version" value={variant??review.variants.find(name=>review.default_files.includes(name))??''} disabled={loading||busy} onChange={setVariant} options={review.variants.map(name=>{const size=review.files.filter(file=>file.path===name||file.path.startsWith(name.replace(/-00001-of-\d{5}\.gguf$/i,'')+'-')).reduce((sum,file)=>sum+file.size_bytes,0);return {value:name,label:`${fileName(name).replace(/\.gguf$/i,'')} · ${bytes(size)}`};})}/></div>}
    <Details summary={`Files · ${selected.size} of ${review.files.length} selected`}><ul className="sk-list">{review.files.map(file=><li className="sk-list-row" key={file.path}><label className="sk-check"><input type="checkbox" checked={selected.has(file.path)} disabled={loading||busy} onChange={()=>toggle(file.path)}/> <span className="sk-wrap">{file.path}</span></label><span className="sk-meta">{reusedSet.has(file.path)?'On disk · ':''}{bytes(file.size_bytes)}</span></li>)}</ul><p className="sk-hint">Sovereign picks the model’s files and skips extra copies of the same weights in other formats. Change the selection if you need them.</p></Details>
    <div className="sk-actions">{saving?saving:openSaved?<button className="sk-btn sk-solid" disabled={busy||loading} onClick={openSaved}>Open in Library</button>
      :<button className="sk-btn sk-solid" disabled={busy||loading||selected.size===0} onClick={()=>void onPlan({kind:'receive',origin:'hub',repository:review.repository,revision:review.revision,files:[...selected].sort()})}>Keep a copy · {reusedBytes>0?`${bytes(toDownload)} to download`:bytes(total)}</button>}<button className="sk-btn sk-quiet" onClick={onClose}>Cancel</button></div>
    <Details summary="Verification details"><p>This copy comes straight from Hugging Face, not from a reviewed listing. Sovereign pins it to this exact version, checks every file against its fingerprint, and can fetch the same files from community mirrors if Hugging Face can’t provide them.</p><Mono value={review.revision} label="exact version"/></Details>
    {review.gated&&<Pill tone="bad">Access required on Hugging Face</Pill>}
    {pirateFace&&<PirateFaceListing repository={repository} explainError={explainError}/>}
  </div>;
}

/** A Hugging Face token: checked with Hugging Face, kept in the system keychain, never shown again. */
export function HubToken({user,busy,explainError,onChange}:{user:string|null;busy:boolean;explainError:(code:string)=>string;onChange:()=>Promise<void>}) {
  const [token,setToken]=useState(''),[working,setWorking]=useState(false),[error,setError]=useState('');
  async function run(action:string,body:Record<string,unknown>){setWorking(true);setError('');try{await api(action,body);setToken('');await onChange();}catch(err){setError(err instanceof Error?err.message:'hub_unavailable');}finally{setWorking(false);}}
  if(user)return <div className="sk-hub-token"><p>Connected to Hugging Face as <strong>{user}</strong>. Downloads use your account’s higher limits and can include models you’ve been given access to.</p><button className="sk-btn sk-quiet" disabled={busy||working} onClick={()=>void run('desktop-hub-token-remove',{})}>Remove Hugging Face token</button>{error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}</div>;
  const validToken=/^hf_[A-Za-z0-9]{20,200}$/.test(token);
  return <div className="sk-hub-token"><p>Optional: add a Hugging Face access token for faster downloads and models you’ve been given access to. Create a <strong>read</strong> token at huggingface.co under Settings → Access Tokens. Sovereign checks it with Hugging Face, keeps it in this computer’s keychain, and sends it only to huggingface.co.</p>
    <label className="sk-field" htmlFor="hub-token"><span>Hugging Face token</span><input id="hub-token" className="sk-input" type="password" autoComplete="off" spellCheck={false} placeholder="hf_…" maxLength={210} value={token} onChange={event=>setToken(event.target.value.trim())}/></label>
    {token.length>0&&!validToken&&<p className="sk-hint">Tokens start with <code>hf_</code> followed by 20–200 letters and numbers.</p>}
    <div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||working||!validToken} onClick={()=>void run('desktop-hub-token-set',{token})}>{working?'Checking…':'Save token'}</button></div>
    {error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}</div>;
}

interface PirateListing {listed:boolean;seeders?:number}

/** Whether Pirate Face has a torrent of this model; asking it to add one is a click, never automatic. */
function PirateFaceListing({repository,explainError}:{repository:string;explainError:(code:string)=>string}) {
  const [listing,setListing]=useState<PirateListing|null>(null),[asked,setAsked]=useState(false),[working,setWorking]=useState(false),[error,setError]=useState('');
  useEffect(()=>{let live=true;void api<PirateListing>('desktop-pirate-face-review',{repository}).then(value=>{if(live)setListing(value);}).catch(()=>undefined);return()=>{live=false;};},[repository]);
  if(!listing)return null;
  if(listing.listed)return <p className="sk-hint">Also on Pirate Face · {listing.seeders??0} {listing.seeders===1?'computer':'computers'} sharing. With swarm downloads on, peers there are a last-resort source.</p>;
  return <div className="sk-hint"><p>Pirate Face doesn’t have a torrent of this model yet. Asking it to add one sends only the model’s name to pirateface.co.</p>{asked?<p role="status">Asked Pirate Face to add this model.</p>:<button className="sk-btn sk-quiet" disabled={working} onClick={()=>{setWorking(true);setError('');void api('desktop-pirate-face-rescue',{repository}).then(()=>setAsked(true)).catch(err=>setError(err instanceof Error?err.message:'pirate_face_unavailable')).finally(()=>setWorking(false));}}>Ask Pirate Face to rescue this</button>}{error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}</div>;
}
