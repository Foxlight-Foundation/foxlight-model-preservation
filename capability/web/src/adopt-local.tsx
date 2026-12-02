import {useEffect,useState} from 'react';
import {api,bytes,errorText} from './client';
import {Callout,Details,Icon,Pill,Row,Sheet,Step} from './ui';

let noAdoptFolderDialog=false;
interface AdoptBridge {postMessage:(body:Record<string,never>)=>Promise<string|null>}
interface LocalFile {path:string;size_bytes:number;weight:boolean}
interface AdoptReview {path:string;name:string;detected_repository:string|null;detected_revision:string|null;format:string;licence:string|null;files:LocalFile[];default_files:string[];total_bytes:number;source_runtime?:string;same_volume?:boolean}
interface DiscoveredModel {path:string;name:string;source_runtime:string;format:string;detected_repository:string|null;detected_revision:string|null;licence:string|null;file_count:number;total_bytes:number;same_volume?:boolean|null;already_saved:boolean}
interface DiscoverResponse {models:DiscoveredModel[];scanned_roots:{runtime:string;path:string}[];truncated:boolean}
interface OriginConfirm {confirmed:boolean;repository:string;revision:string;matched_files:number;mismatched_files:string[];unverified_files:string[];extra_local_files:string[];missing_upstream_files:string[]}

const RUNTIME_LABELS:Record<string,string>={
  skulk:'Skulk',
  huggingface:'Hugging Face cache',
  lmstudio:'LM Studio',
  ollama:'Ollama',
  llamacpp:'llama.cpp',
  mlx:'MLX',
};

const adoptError=(code:string,explainError?:(code:string)=>string)=>({
  adopt_folder_invalid:'Enter the full path to a folder on this computer.',
  adopt_folder_unavailable:'That folder could not be opened. Check the path and try again.',
  adopt_folder_empty:'That folder has no regular model files to add.',
  adopt_too_many_files:'That folder has more than 1,000 files. Choose a single model folder instead.',
  adopt_file_missing:'One of the selected files disappeared before adding started. Inspect the folder again.',
  folder_picker_busy:'A folder chooser is already open. Complete or cancel it before opening another.',
  folder_picker_timed_out:'Folder selection timed out after ten minutes. Choose the folder again when you are ready.',
} as Record<string,string>)[code]??(explainError?explainError(code):errorText(code));

/** Add existing models (Skulk, Hugging Face cache, Ollama, LM Studio, llama.cpp, MLX) without re-downloading. */
export function AdoptLocalSheet({initialPath='',busy,explainError,onClose,onPlan}:{initialPath?:string;busy:boolean;explainError?:(code:string)=>string;onClose:()=>void;onPlan:(body:Record<string,unknown>)=>Promise<boolean>}) {
  const [folder,setFolder]=useState(initialPath),[review,setReview]=useState<AdoptReview|null>(null),[selected,setSelected]=useState<Set<string>>(new Set());
  const [name,setName]=useState(''),[repo,setRepo]=useState(''),[licence,setLicence]=useState('');
  const [pickerMissing,setPickerMissing]=useState(noAdoptFolderDialog);
  const [discovered,setDiscovered]=useState<DiscoverResponse|null>(null),[scanning,setScanning]=useState(false);
  const [confirmingOrigin,setConfirmingOrigin]=useState(false),[originCheck,setOriginCheck]=useState<OriginConfirm|null>(null);
  const [working,setWorking]=useState(false),[error,setError]=useState('');

  async function inspectPath(targetPath:string){
    const trimmed=targetPath.trim();
    if(!trimmed)return;
    setWorking(true);setError('');setOriginCheck(null);
    try{
      const value=await api<AdoptReview>('desktop-adopt-review',{path:trimmed});
      setFolder(trimmed);setReview(value);setSelected(new Set(value.default_files));setName(value.name);setRepo(value.detected_repository??'');setLicence(value.licence??'');
    }catch(err){setError(err instanceof Error?err.message:'adopt_folder_unavailable');}
    finally{setWorking(false);}
  }

  useEffect(()=>{if(initialPath.trim())void inspectPath(initialPath);},[initialPath]);

  async function scanComputer(){
    setScanning(true);setError('');
    try{
      const found=await api<DiscoverResponse>('desktop-adopt-discover',{});
      setDiscovered(found);
    }catch(err){setError(err instanceof Error?err.message:'adopt_folder_unavailable');}
    finally{setScanning(false);}
  }

  async function choose(){
    setWorking(true);setError('');
    try{
      const bridge=(window as unknown as {webkit?:{messageHandlers?:{chooseAdoptFolder?:AdoptBridge}}}).webkit?.messageHandlers?.chooseAdoptFolder;
      const result=bridge?await bridge.postMessage({}):(await api<{path:string|null}>('desktop-adopt-folder-choose',{})).path;
      if(result){setFolder(result);setReview(null);setOriginCheck(null);setError('');}
    }catch(err){
      if(err instanceof Error&&err.message==='folder_picker_unavailable'){
        noAdoptFolderDialog=true;setPickerMissing(true);
        setTimeout(()=>document.querySelector<HTMLInputElement>('#adopt-folder-path')?.focus(),0);
        return;
      }
      setError(err instanceof Error?err.message:'adopt_folder_unavailable');
    }finally{setWorking(false);}
  }

  async function confirmOrigin(){
    if(!review||!repo.trim())return;
    setConfirmingOrigin(true);setError('');
    try{
      const res=await api<OriginConfirm>('desktop-adopt-confirm-origin',{
        path:review.path,
        repository:repo.trim(),
        ...(review.detected_revision?{revision:review.detected_revision}:{}),
      });
      setOriginCheck(res);
    }catch(err){setError(err instanceof Error?err.message:'hub_unavailable');}
    finally{setConfirmingOrigin(false);}
  }

  const toggle=(path:string)=>setSelected(current=>{const next=new Set(current);if(next.has(path))next.delete(path);else next.add(path);return next;});
  const total=review?review.files.filter(file=>selected.has(file.path)).reduce((sum,file)=>sum+file.size_bytes,0):0;

  async function continueToPlan(){
    if(!review||selected.size===0)return;
    setWorking(true);setError('');
    try{
      const effectiveRepo=(originCheck?.confirmed?originCheck.repository:null)||repo.trim();
      const effectiveRev=(originCheck?.confirmed?originCheck.revision:null)||review.detected_revision;
      const ok=await onPlan({
        kind:'receive',
        origin:'local',
        path:review.path,
        name:name.trim()||review.name,
        files:[...selected].sort(),
        ...(effectiveRepo?{repository:effectiveRepo}:{}),
        ...(effectiveRev?{revision:effectiveRev}:{}),
        ...(licence.trim()?{licence:licence.trim()}:{}),
        format:review.format,
      });
      if(ok)onClose();
    }catch(err){setError(err instanceof Error?err.message:'host_unavailable');}
    finally{setWorking(false);}
  }

  return <Sheet kicker="No re-download needed" title="Add models you already have" back="Close local folder import" onClose={onClose} footer={review?<button className="sk-btn sk-solid" disabled={busy||working||selected.size===0||!name.trim()} onClick={()=>void continueToPlan()}>{working?'Preparing…':`Review before adding · ${bytes(total)}`}</button>:<button className="sk-btn sk-solid" disabled={busy||working||!folder.trim()} onClick={()=>void inspectPath(folder)}>{working?'Reading folder…':'Inspect folder'}</button>}>
    {error&&<Callout tone="bad" role="alert">{adoptError(error,explainError)}</Callout>}
    <Step n={1} title="Find or choose a model on this computer">
      <p>Scan standard folders for Skulk, Hugging Face cache, Ollama, LM Studio, llama.cpp, and MLX models, or choose any folder yourself. Your original files are never modified or deleted.</p>
      <div className="sk-actions">
        <button className="sk-btn sk-solid" disabled={busy||working||scanning} onClick={()=>void scanComputer()}><Icon name="search"/>{scanning?'Scanning…':'Scan this computer'}</button>
        {!pickerMissing&&<button className="sk-btn sk-outline" disabled={busy||working} onClick={()=>void choose()}><Icon name="folder"/>Choose folder</button>}
      </div>
      {discovered&&<div className="sk-discover-list">
        {discovered.models.length===0?<p className="sk-hint">No local models found in standard runtime folders ({discovered.scanned_roots.length} {discovered.scanned_roots.length===1?'location':'locations'} checked). Choose a folder below instead.</p>
          :<ul className="sk-list">{discovered.models.map(item=><li className="sk-list-row" key={item.path}>
            <div>
              <strong>{item.name}</strong>
              <p className="sk-meta">{RUNTIME_LABELS[item.source_runtime]??item.source_runtime} · {item.format.toUpperCase()} · {bytes(item.total_bytes)}{item.same_volume?' · zero-copy clone':''}</p>
            </div>
            <div className="sk-actions">
              {item.already_saved&&<Pill tone="muted">In Library</Pill>}
              <button className="sk-btn sk-outline" disabled={busy||working} onClick={()=>void inspectPath(item.path)}>Select</button>
            </div>
          </li>)}</ul>}
      </div>}
      <label className="sk-field">Folder path<input id="adopt-folder-path" className="sk-input" value={folder} onChange={event=>{setFolder(event.target.value);setReview(null);setOriginCheck(null);setError('');}} placeholder="/path/to/model-folder or Ollama manifest" autoComplete="off" spellCheck={false}/></label>
    </Step>
    {review&&<Step n={2} title="Confirm model details">
      <Row k="Detected format">{review.format.toUpperCase()}{review.source_runtime?` · ${RUNTIME_LABELS[review.source_runtime]??review.source_runtime}`:''}</Row>
      {review.same_volume===true&&<p className="sk-hint">On the same drive as your Library: Sovereign uses copy-on-write cloning (zero extra disk blocks on APFS, Btrfs, and XFS) while keeping your archive fully isolated.</p>}
      {review.same_volume===false&&<p className="sk-hint">On a different drive from your Library: Sovereign will copy {bytes(total)} onto your Library drive to keep it safe.</p>}
      <label className="sk-field">Model name<input className="sk-input" value={name} maxLength={200} onChange={event=>setName(event.target.value)}/></label>
      <label className="sk-field">Hugging Face repository (optional, helps match Pirate Face &amp; mirrors)<input className="sk-input" value={repo} maxLength={200} placeholder="owner/model-name" autoComplete="off" spellCheck={false} onChange={event=>{setRepo(event.target.value);setOriginCheck(null);}}/></label>
      {repo.trim()&&<div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||working||confirmingOrigin} onClick={()=>void confirmOrigin()}>{confirmingOrigin?'Checking hashes…':'Confirm hashes against Hugging Face'}</button></div>}
      {originCheck&&<Callout tone={originCheck.confirmed?'ok':'warn'}>
        {originCheck.confirmed
          ?`Confirmed against ${originCheck.repository} (${originCheck.revision.slice(0,10)}): all ${originCheck.matched_files} local files match upstream Hugging Face hashes with zero weight download.`
          :`Partial or unconfirmed match against ${originCheck.repository}: ${originCheck.matched_files} matched, ${originCheck.mismatched_files.length} differed, ${originCheck.extra_local_files.length} local-only.`}
      </Callout>}
      <label className="sk-field">Licence identifier (optional, e.g. Apache-2.0 or MIT)<input className="sk-input" value={licence} maxLength={120} placeholder="Apache-2.0" autoComplete="off" spellCheck={false} onChange={event=>setLicence(event.target.value)}/></label>
      <Details summary={`Files · ${selected.size} of ${review.files.length} selected`}>
        <ul className="sk-list">{review.files.map(file=><li className="sk-list-row" key={file.path}><label className="sk-check"><input type="checkbox" checked={selected.has(file.path)} disabled={working||busy} onChange={()=>toggle(file.path)}/> <span className="sk-wrap">{file.path}</span></label><span className="sk-meta">{bytes(file.size_bytes)}</span></li>)}</ul>
      </Details>
      <p className="sk-hint">Sovereign hashes every selected file, signs your private copy, and (if Help keep models available is on and the licence allows it) starts sharing it automatically with zero re-download.</p>
    </Step>}
  </Sheet>;
}
