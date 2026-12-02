import {useEffect,useRef,useState} from 'react';
import {api,bytes,errorText} from './client';
import {Callout,Consent,CopyButton,Details,Icon,Mono,Pill,Row,Sheet,Step} from './ui';

interface CopySummary {copy_id:string;manifest_id:string;name:string;size_bytes:number}

interface RuntimeOption {id:string;label:string;detected:boolean;default_dir:string|null;summary:string}
interface HandoffResult {runtime:string;manifest_id:string;name:string;destination:string;file_count:number;total_bytes:number;cloned_files:number;copied_files:number;zero_copy:boolean;primary_file:string|null;helper_files:string[];command:string|null;instructions:string}
interface CarExportResult {manifest_id:string;name:string;output_path:string;root_cid:string;ipfs_uri:string;car_bytes:number;block_count:number;file_count:number}
interface HfMirrorReview {manifest_id:string;name:string;target_repository:string;private:boolean;licence:string|null;licence_open_default:boolean;file_count:number;total_bytes:number;warnings:string[];provenance_preview:string}
interface HfMirrorPublished {published:boolean;manifest_id:string;target_repository:string;repository_url:string;commit_url:string;private:boolean;uploaded_lfs_files:number;uploaded_inline_files:number;embedded_files:string[]}

const bridgeError=(code:string,explainError?:(code:string)=>string)=>({
  handoff_destination_exists:'That destination folder already exists. Choose a new folder name or leave it blank to use a fresh Sovereign handoff folder.',
  car_output_exists:'That CAR output file already exists. Choose another path.',
  car_verification_failed:'The exported CAR archive failed readback verification and was removed.',
  hf_mirror_confirmation_required:'Confirm the licence and responsibility review before publishing to Hugging Face.',
  hf_mirror_unavailable:'Hugging Face could not be reached. Check your connection and try again.',
  hf_mirror_repo_create_failed:'Hugging Face rejected creating that repository. Check the namespace and token write permissions.',
  hf_mirror_visibility_mismatch:'That Hugging Face repository already exists with a different public or private setting than you selected. Match its visibility or choose a new repository name.',
  hf_mirror_upload_failed:'Uploading model files to Hugging Face LFS failed. Try again or check token write permissions.',
  hf_mirror_commit_failed:'Committing the mirrored files to Hugging Face failed. Your local Sovereign copy is unchanged.',
} as Record<string,string>)[code]??(explainError?explainError(code):errorText(code));

/** Explicit one-click "Use this model" handoff sheet (Skulk first, then Ollama, llama.cpp, LM Studio, MLX, or folder). */
export function RuntimeHandoffSheet({copy,busy,explainError,onClose}:{copy:CopySummary;busy:boolean;explainError?:(code:string)=>string;onClose:()=>void}) {
  const [runtimes,setRuntimes]=useState<RuntimeOption[]>([
    {id:'skulk',label:'Skulk',detected:false,default_dir:null,summary:'Prepares a verified model folder with a Sovereign handoff descriptor for direct import into Skulk.'},
    {id:'ollama',label:'Ollama',detected:false,default_dir:null,summary:'Prepares verified GGUF weights plus a ready Modelfile and the exact ollama create command.'},
    {id:'llamacpp',label:'llama.cpp',detected:false,default_dir:null,summary:'Prepares verified GGUF weights and the exact llama-server command.'},
    {id:'lmstudio',label:'LM Studio',detected:false,default_dir:null,summary:'Prepares a clean model folder ready to load in LM Studio without duplicating disk blocks.'},
    {id:'mlx',label:'MLX',detected:false,default_dir:null,summary:'Prepares verified safetensors and config files ready for mlx_lm.'},
    {id:'folder',label:'Any inference platform (plain folder)',detected:true,default_dir:null,summary:'Materializes clean verified model files into a new folder for any tool.'},
  ]);
  const [selected,setSelected]=useState('skulk');
  const [destination,setDestination]=useState('');
  const [working,setWorking]=useState(false);
  const [error,setError]=useState('');
  const [result,setResult]=useState<HandoffResult|null>(null);

  useEffect(()=>{
    let live=true;
    void api<{runtimes:RuntimeOption[]}>('desktop-runtimes-detect',{}).then(value=>{
      if(live&&value.runtimes?.length)setRuntimes(value.runtimes);
    }).catch(()=>undefined);
    return()=>{live=false;};
  },[]);

  const current=runtimes.find(item=>item.id===selected)??runtimes[0];

  async function prepare(){
    setWorking(true);setError('');
    try{
      const value=await api<HandoffResult>('desktop-runtime-handoff',{
        copy_id:copy.copy_id,
        runtime:selected,
        ...(destination.trim()?{destination:destination.trim()}:{}),
      });
      setResult(value);
    }catch(err){setError(err instanceof Error?err.message:'host_unavailable');}
    finally{setWorking(false);}
  }

  return <Sheet kicker="Use a verified model" title={copy.name} back="Close runtime handoff" onClose={onClose} footer={!result?<button className="sk-btn sk-solid" disabled={busy||working} onClick={()=>void prepare()}>{working?'Verifying & preparing…':`Prepare for ${current?.label??selected}`}</button>:<button className="sk-btn sk-solid" onClick={onClose}>Done</button>}>
    {error&&<Callout tone="bad" role="alert">{bridgeError(error,explainError)}</Callout>}
    {!result?<>
      <Step n={1} title="Choose an inference platform">
        <p>Sovereign verifies every byte and creates an isolated copy-on-write handoff folder (zero extra disk blocks on APFS, Btrfs, and XFS). Preparing files never installs or starts inference automatically.</p>
        <ul className="sk-list">{runtimes.map(item=><li className="sk-list-row" key={item.id}>
          <label className="sk-check">
            <input type="radio" name="runtime-target" checked={selected===item.id} disabled={working||busy} onChange={()=>setSelected(item.id)}/>
            <span><strong>{item.label}</strong></span>
          </label>
          {item.detected&&item.id!=='folder'&&<Pill tone="ok">Detected</Pill>}
        </li>)}</ul>
        {current&&<p className="sk-hint">{current.summary}</p>}
      </Step>
      <Step n={2} title="Destination folder (optional)">
        <label className="sk-field">New folder path (leave blank to create inside Sovereign’s handoffs folder)<input className="sk-input" value={destination} placeholder={current?.default_dir?`${current.default_dir}/${copy.name.toLowerCase().replace(/[^a-z0-9._-]+/g,'-')}`:'/optional/new/folder/path'} autoComplete="off" spellCheck={false} onChange={event=>setDestination(event.target.value)}/></label>
      </Step>
    </>:<>
      <Callout tone="ok">Verified and ready for <strong>{current?.label??result.runtime}</strong>. {result.zero_copy?'Zero extra disk blocks used via copy-on-write cloning.':`${result.file_count} verified ${result.file_count===1?'file':'files'} materialized (${bytes(result.total_bytes)}).`}</Callout>
      <Row k="Handoff folder"><span className="sk-wrap">{result.destination}</span></Row>
      <div className="sk-actions"><CopyButton value={result.destination} label="handoff folder path"/></div>
      <p>{result.instructions}</p>
      {result.command&&<><Mono value={result.command} label="run command"/><div className="sk-actions"><CopyButton value={result.command} label="command"/></div></>}
    </>}
  </Sheet>;
}

/** Phase 2B bridges embedded inside the Share sheet: IPFS CAR v1 export + opt-in "Also mirror to Hugging Face" (AND, not ONLY). */
export function BridgeMirrorSection({copy,busy,explainError}:{copy:CopySummary;busy:boolean;explainError?:(code:string)=>string}) {
  const [carWorking,setCarWorking]=useState(false),[carResult,setCarResult]=useState<CarExportResult|null>(null),[carError,setCarError]=useState('');
  const [targetRepo,setTargetRepo]=useState(''),[isPrivate,setIsPrivate]=useState(false),[writeToken,setWriteToken]=useState('');
  const [hfReview,setHfReview]=useState<HfMirrorReview|null>(null),[hfAccepted,setHfAccepted]=useState(false);
  const [hfWorking,setHfWorking]=useState(false),[hfPublished,setHfPublished]=useState<HfMirrorPublished|null>(null),[hfError,setHfError]=useState('');
  const reviewSeq=useRef(0);

  async function exportCar(){
    setCarWorking(true);setCarError('');
    try{
      const res=await api<CarExportResult>('desktop-car-export',{copy_id:copy.copy_id});
      setCarResult(res);
    }catch(err){setCarError(err instanceof Error?err.message:'host_unavailable');}
    finally{setCarWorking(false);}
  }

  async function reviewHf(){
    const requestedRepo=targetRepo.trim();
    const requestedPrivate=isPrivate;
    if(!requestedRepo)return;
    const seq=++reviewSeq.current;
    setHfWorking(true);setHfError('');setHfPublished(null);setHfAccepted(false);
    try{
      const res=await api<HfMirrorReview>('desktop-hf-mirror-review',{
        copy_id:copy.copy_id,
        target_repository:requestedRepo,
        private:requestedPrivate,
      });
      if(seq!==reviewSeq.current)return;
      setHfReview(res);
    }catch(err){if(seq===reviewSeq.current)setHfError(err instanceof Error?err.message:'host_unavailable');}
    finally{if(seq===reviewSeq.current)setHfWorking(false);}
  }

  async function publishHf(){
    if(!hfReview||!hfAccepted)return;
    setHfWorking(true);setHfError('');
    try{
      const res=await api<HfMirrorPublished>('desktop-hf-mirror-publish',{
        copy_id:copy.copy_id,
        target_repository:hfReview.target_repository,
        private:hfReview.private,
        confirmed:true,
        ...(writeToken.trim()?{token:writeToken.trim()}:{}),
      });
      setHfPublished(res);
    }catch(err){setHfError(err instanceof Error?err.message:'hf_mirror_unavailable');}
    finally{setHfWorking(false);}
  }

  return <>
    <Step n={3} title="Export IPFS CAR archive">
      <p>Create a deterministic, self-verified IPFS CAR v1 file (<code>.car</code>) with its exact root CIDv1 so you can pin or share this copy on IPFS, Kubo, Storacha, or any IPFS gateway.</p>
      {carError&&<Callout tone="bad" role="alert">{bridgeError(carError,explainError)}</Callout>}
      {!carResult?<div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||carWorking} onClick={()=>void exportCar()}><Icon name="download"/>{carWorking?'Building & verifying CAR…':'Export IPFS CAR v1'}</button></div>
        :<><Callout tone="ok">CAR v1 exported and verified ({carResult.block_count} blocks, {bytes(carResult.car_bytes)}).</Callout>
          <Mono value={carResult.root_cid} label="IPFS root CIDv1"/>
          <Row k="CAR file"><span className="sk-wrap">{carResult.output_path}</span></Row>
          <div className="sk-actions"><CopyButton value={carResult.ipfs_uri} label="IPFS URI"/><CopyButton value={carResult.output_path} label="CAR file path"/></div>
        </>}
    </Step>
    <Step n={4} title="Also mirror to your Hugging Face account">
      <p>Keep decentralized sharing on as your primary backup, and optionally publish an additional verified mirror to your own Hugging Face repository. Every mirror embeds <code>SOVEREIGN_PROVENANCE.md</code> and your exact Sovereign manifest ID so visitors can verify or recover the copy independently if Hugging Face ever removes it.</p>
      {hfError&&<Callout tone="bad" role="alert">{bridgeError(hfError,explainError)}</Callout>}
      {hfPublished?<Callout tone="ok">Published preserved mirror to <strong>{hfPublished.target_repository}</strong> ({hfPublished.uploaded_lfs_files} LFS + {hfPublished.uploaded_inline_files} inline files + Sovereign provenance card). Commit: <span className="sk-wrap">{hfPublished.commit_url}</span></Callout>
        :<>
          <label className="sk-field">Target Hugging Face repository (your own namespace)<input className="sk-input" value={targetRepo} disabled={busy||hfWorking} placeholder="your-username/model-mirror" autoComplete="off" spellCheck={false} onChange={event=>{reviewSeq.current+=1;setTargetRepo(event.target.value);setHfReview(null);setHfAccepted(false);}}/></label>
          <label className="sk-check"><input type="checkbox" checked={isPrivate} disabled={busy||hfWorking} onChange={event=>{reviewSeq.current+=1;setIsPrivate(event.target.checked);setHfReview(null);setHfAccepted(false);}}/> <span>Create as a private Hugging Face repository</span></label>
          <div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||hfWorking||!targetRepo.trim()} onClick={()=>void reviewHf()}>{hfWorking&&!hfReview?'Checking archive & licence…':'Review mirror & licence'}</button></div>
          {hfReview&&<div className="sk-card">
            <Row k="Detected licence">{hfReview.licence??'Not detected'}</Row>
            <Row k="Files to mirror">{hfReview.file_count} files ({bytes(hfReview.total_bytes)}) + Sovereign provenance card</Row>
            {hfReview.warnings.map(warning=><Callout tone="warn" key={warning}>{warning}</Callout>)}
            <Details summary="Preview SOVEREIGN_PROVENANCE.md"><pre className="sk-public-descriptor">{hfReview.provenance_preview}</pre></Details>
            <label className="sk-field">Hugging Face write token (optional if your Settings token has write scope)<input className="sk-input" type="password" value={writeToken} placeholder="hf_…" autoComplete="off" spellCheck={false} onChange={event=>setWriteToken(event.target.value)}/></label>
            <Consent checked={hfAccepted} onChange={setHfAccepted}>I reviewed the licence and provenance card, understand this publishes under my own Hugging Face account, and want to mirror this copy alongside decentralized preservation.</Consent>
            <div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy||hfWorking||!hfAccepted} onClick={()=>void publishHf()}>{hfWorking?'Uploading verified mirror…':'Publish mirror to Hugging Face'}</button></div>
          </div>}
        </>}
    </Step>
  </>;
}
