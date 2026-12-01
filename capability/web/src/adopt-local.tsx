import {useState} from 'react';
import {api,bytes,errorText} from './client';
import {Callout,Details,Icon,Row,Sheet,Step} from './ui';

let noAdoptFolderDialog=false;
interface AdoptBridge {postMessage:(body:Record<string,never>)=>Promise<string|null>}
interface LocalFile {path:string;size_bytes:number;weight:boolean}
interface AdoptReview {path:string;name:string;detected_repository:string|null;detected_revision:string|null;format:string;licence:string|null;files:LocalFile[];default_files:string[];total_bytes:number}

const adoptError=(code:string,explainError?:(code:string)=>string)=>({
  adopt_folder_invalid:'Enter the full path to a folder on this computer.',
  adopt_folder_unavailable:'That folder could not be opened. Check the path and try again.',
  adopt_folder_empty:'That folder has no regular model files to add.',
  adopt_too_many_files:'That folder has more than 1,000 files. Choose a single model folder instead.',
  adopt_file_missing:'One of the selected files disappeared before adding started. Inspect the folder again.',
  folder_picker_busy:'A folder chooser is already open. Complete or cancel it before opening another.',
  folder_picker_timed_out:'Folder selection timed out after ten minutes. Choose the folder again when you are ready.',
} as Record<string,string>)[code]??(explainError?explainError(code):errorText(code));

/** Add an existing model folder (GGUF, LM Studio, llama.cpp, Hugging Face cache) without re-downloading. */
export function AdoptLocalSheet({busy,explainError,onClose,onPlan}:{busy:boolean;explainError?:(code:string)=>string;onClose:()=>void;onPlan:(body:Record<string,unknown>)=>Promise<boolean>}) {
  const [folder,setFolder]=useState(''),[review,setReview]=useState<AdoptReview|null>(null),[selected,setSelected]=useState<Set<string>>(new Set());
  const [name,setName]=useState(''),[repo,setRepo]=useState(''),[licence,setLicence]=useState('');
  const [pickerMissing,setPickerMissing]=useState(noAdoptFolderDialog);
  const [working,setWorking]=useState(false),[error,setError]=useState('');

  async function choose(){
    setWorking(true);setError('');
    try{
      const bridge=(window as unknown as {webkit?:{messageHandlers?:{chooseAdoptFolder?:AdoptBridge}}}).webkit?.messageHandlers?.chooseAdoptFolder;
      const result=bridge?await bridge.postMessage({}):(await api<{path:string|null}>('desktop-adopt-folder-choose',{})).path;
      if(result){setFolder(result);setReview(null);setError('');}
    }catch(err){
      if(err instanceof Error&&err.message==='folder_picker_unavailable'){
        noAdoptFolderDialog=true;setPickerMissing(true);
        setTimeout(()=>document.querySelector<HTMLInputElement>('#adopt-folder-path')?.focus(),0);
        return;
      }
      setError(err instanceof Error?err.message:'adopt_folder_unavailable');
    }finally{setWorking(false);}
  }

  async function inspect(){
    setWorking(true);setError('');
    try{
      const value=await api<AdoptReview>('desktop-adopt-review',{path:folder.trim()});
      setReview(value);setSelected(new Set(value.default_files));setName(value.name);setRepo(value.detected_repository??'');setLicence(value.licence??'');
    }catch(err){setError(err instanceof Error?err.message:'adopt_folder_unavailable');}
    finally{setWorking(false);}
  }

  const toggle=(path:string)=>setSelected(current=>{const next=new Set(current);if(next.has(path))next.delete(path);else next.add(path);return next;});
  const total=review?review.files.filter(file=>selected.has(file.path)).reduce((sum,file)=>sum+file.size_bytes,0):0;

  async function continueToPlan(){
    if(!review||selected.size===0)return;
    setWorking(true);setError('');
    try{
      const ok=await onPlan({
        kind:'receive',
        origin:'local',
        path:review.path,
        name:name.trim()||review.name,
        files:[...selected].sort(),
        ...(repo.trim()?{repository:repo.trim()}:{}),
        ...(review.detected_revision?{revision:review.detected_revision}:{}),
        ...(licence.trim()?{licence:licence.trim()}:{}),
        format:review.format,
      });
      if(ok)onClose();
    }catch(err){setError(err instanceof Error?err.message:'host_unavailable');}
    finally{setWorking(false);}
  }

  return <Sheet kicker="No re-download needed" title="Add models you already have" back="Close local folder import" onClose={onClose} footer={review?<button className="sk-btn sk-solid" disabled={busy||working||selected.size===0||!name.trim()} onClick={()=>void continueToPlan()}>{working?'Preparing…':`Review before adding · ${bytes(total)}`}</button>:<button className="sk-btn sk-solid" disabled={busy||working||!folder.trim()} onClick={()=>void inspect()}>{working?'Reading folder…':'Inspect folder'}</button>}>
    {error&&<Callout tone="bad" role="alert">{adoptError(error,explainError)}</Callout>}
    <Step n={1} title="Choose a model folder on this computer">
      <p>Point Sovereign at a folder you already downloaded — for example a GGUF folder, an LM Studio or llama.cpp model directory, or a Hugging Face cache snapshot (<code>~/.cache/huggingface/hub/models--…/snapshots/…</code>). Your original files are never modified or deleted.</p>
      {!pickerMissing&&<div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||working} onClick={()=>void choose()}><Icon name="folder"/>Choose folder</button></div>}
      <label className="sk-field">Folder path<input id="adopt-folder-path" className="sk-input" value={folder} onChange={event=>{setFolder(event.target.value);setReview(null);setError('');}} placeholder="/path/to/model-folder" autoComplete="off" spellCheck={false}/></label>
    </Step>
    {review&&<Step n={2} title="Confirm model details">
      <Row k="Detected format">{review.format.toUpperCase()}</Row>
      <label className="sk-field">Model name<input className="sk-input" value={name} maxLength={200} onChange={event=>setName(event.target.value)}/></label>
      <label className="sk-field">Hugging Face repository (optional, helps match Pirate Face &amp; mirrors)<input className="sk-input" value={repo} maxLength={200} placeholder="owner/model-name" autoComplete="off" spellCheck={false} onChange={event=>setRepo(event.target.value)}/></label>
      <label className="sk-field">Licence identifier (optional, e.g. Apache-2.0 or MIT)<input className="sk-input" value={licence} maxLength={120} placeholder="Apache-2.0" autoComplete="off" spellCheck={false} onChange={event=>setLicence(event.target.value)}/></label>
      <Details summary={`Files · ${selected.size} of ${review.files.length} selected`}>
        <ul className="sk-list">{review.files.map(file=><li className="sk-list-row" key={file.path}><label className="sk-check"><input type="checkbox" checked={selected.has(file.path)} disabled={working||busy} onChange={()=>toggle(file.path)}/> <span className="sk-wrap">{file.path}</span></label><span className="sk-meta">{bytes(file.size_bytes)}</span></li>)}</ul>
      </Details>
      <p className="sk-hint">Sovereign hashes every selected file, signs your private copy, and — if Help keep models available is on and the licence allows it — starts sharing it automatically with zero re-download.</p>
    </Step>}
  </Sheet>;
}
