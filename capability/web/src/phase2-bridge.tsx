import {placementFailure,PlacementNotice} from './placement-failure';
import {useEffect,useRef,useState} from 'react';
import type {ModelDetails} from './model-info';
import {api,bytes,errorText} from './client';
import {Callout,Consent,CopyButton,Details,Icon,Mono,Pill,Row,Sheet,Step} from './ui';

interface CopySummary {copy_id:string;manifest_id:string;name:string;size_bytes:number;details?:ModelDetails}

interface RuntimeOption {id:string;label:string;detected:boolean;running?:boolean;default_dir:string|null;summary:string}
type ConnectionOffer={installation:string;cluster_id:string;label:string};
type Session={state:'running'}|{state:'connected';cluster_id:string;label:string};
type Startup={available:boolean;allowed:boolean};
type StartState='ask'|'waiting'|'ready'|'failed'|'timeout'|'unavailable'|'denied'|'busy'|'permissionError';
type Placement={state:'available'|'approval_required'|'starting'|'ready'|'failed'|'unavailable'|'expired'|'disconnected'|'busy';operation_id?:string;reason?:string};
interface HandoffResult {runtime:string;manifest_id:string;name:string;destination:string;file_count:number;total_bytes:number;cloned_files:number;copied_files:number;zero_copy:boolean;primary_file:string|null;helper_files:string[];command:string|null;instructions:string}
interface CarExportResult {manifest_id:string;name:string;output_path:string;root_cid:string;ipfs_uri:string;car_bytes:number;block_count:number;file_count:number}
interface HfMirrorReview {manifest_id:string;name:string;target_repository:string;private:boolean;licence:string|null;licence_open_default:boolean;file_count:number;total_bytes:number;warnings:string[];provenance_preview:string}
interface HfMirrorPublished {published:boolean;manifest_id:string;target_repository:string;repository_url:string;commit_url:string;private:boolean;uploaded_lfs_files:number;uploaded_inline_files:number;embedded_files:string[]}
interface TrackedJob<R> {job_id:string;kind:string;state:string;stage?:string;error_code:string|null;output:string|null;receipt?:R|null}

const isJobActive=(state:string)=>state==='queued'||state==='running';
const carStages:Record<string,string>={queued:'Waiting for earlier work…',starting:'Starting CAR export…',checking:'Verifying every file and block…',copying:'Streaming CAR v1 blocks to disk…',publishing:'Finalizing CAR archive…'};
const hfStages:Record<string,string>={queued:'Waiting for earlier work…',starting:'Checking repository and archive…',checking:'Verifying archive integrity…',copying:'Uploading verified files to Hugging Face…',publishing:'Publishing mirror commit…'};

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

interface HandoffProps {
  busy:boolean;
  explainError?:(code:string)=>string;
  onClose:()=>void;
}

const keyOf=(copy:CopySummary)=>copy.copy_id+copy.manifest_id;

/** Keep submitted desktop operations alive until the owner dismisses their result. */
export function DesktopUses({active,...props}:HandoffProps&{active:CopySummary|null}){
  const [watching,setWatching]=useState<CopySummary[]>([]);
  const current=active&&keyOf(active);
  const copies=active&&!watching.some(c=>keyOf(c)===current)?[...watching,active]:watching;
  return copies.map(copy=>{
    const key=keyOf(copy);
    return <RuntimeHandoffSheet {...props} key={key} copy={copy} open={current===key}
      watch={()=>setWatching(previous=>previous.some(c=>keyOf(c)===key)?previous:[...previous,copy])}
      dismiss={()=>setWatching(previous=>previous.filter(c=>keyOf(c)!==key))}/>;
  });
}

function RuntimeHandoffSheet({copy,busy,explainError,onClose,open,watch,dismiss}:HandoffProps&{
  copy:CopySummary;open:boolean;watch:()=>void;dismiss:()=>void;
}) {
  const [runtimes,setRuntimes]=useState<RuntimeOption[]>([
    {id:'skulk',label:'Skulk',detected:false,default_dir:null,summary:'Prepare a folder for Skulk. This won’t start the model.'},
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

  const [offer,setOffer]=useState<ConnectionOffer>();
  const [session,setSession]=useState<Session>();
  const [placement,setPlacement]=useState<Placement>();
  const [manual,setManual]=useState(false);
  const [checking,setChecking]=useState(true);
  const [attempt,setAttempt]=useState(0);
  const [startup,setStartup]=useState<StartState>();
  const requested=useRef(false);

  const wasOpen=useRef(open);
  useEffect(()=>{
    const reopened=open&&!wasOpen.current;
    wasOpen.current=open;
    // A completed start may have stopped since the notice appeared. Keep
    // pending observations and failures intact, and never replay a start.
    if(reopened&&placement?.state==='ready'){
      dismiss();
      setManual(false);setStartup(undefined);setSession(undefined);
      setPlacement(undefined);setChecking(true);setAttempt(a=>a+1);
    }
  },[open,placement?.state,dismiss]);

  async function startSkulk(grant:boolean){
    if(requested.current)return;
    requested.current=true;
    setStartup('waiting');
    try{
      if(grant){
        const saved=await api<{enabled:boolean}>('desktop-skulk-permission',{enabled:true});
        if(saved.enabled!==true)throw new Error();
        grant=false;
      }
      const result=await api<{state:StartState}>('desktop-skulk-start',{
        copy_id:copy.copy_id,manifest_id:copy.manifest_id,
      });
      if(result.state==='ready'){
        setChecking(true);
        setAttempt(a=>a+1);
      }
      setStartup(result.state);
    }catch{
      setStartup(grant?'permissionError':'unavailable');
    }finally{requested.current=false;}
  }

  useEffect(()=>{
    let live=true;
    async function inspect(){
      try{
        const info=await api<{runtimes:RuntimeOption[];skulk?:Session;startup?:Startup;connection_offer?:ConnectionOffer}>('desktop-runtimes-detect',{});
        if(!live)return;
        if(info.runtimes?.length)setRuntimes(info.runtimes);
        setSession(info.skulk);
        setOffer(info.skulk?.state==='running'?info.connection_offer:undefined);
        // Only the first check after an explicit Use this model can request startup.
        // A health refresh, retry of inspection or placement can never start Skulk.
        if(!info.skulk&&info.startup?.available&&attempt===0){
          if(info.startup.allowed===true)void startSkulk(false);
          else setStartup('ask');
        }
        if(info.skulk?.state!=='connected')return;
        const review=await api<Placement>('desktop-skulk',{
          action:'inspect',cluster_id:info.skulk.cluster_id,copy_id:copy.copy_id,manifest_id:copy.manifest_id,
        });
        if(live){if(review.state==='starting')watch();setPlacement(review);}
      }catch{
        if(live)setPlacement({state:'unavailable'});
      }finally{
        if(live)setChecking(false);
      }
    }
    void inspect();
    return()=>{live=false;};
  },[copy.copy_id,copy.manifest_id,attempt]);

  useEffect(()=>{
    if(placement?.state!=='starting'||!placement.operation_id)return;
    let live=true;
    const operation_id=placement.operation_id;
    const timer=window.setTimeout(()=>{
      void api<Placement>('desktop-skulk',{action:'observe',operation_id}).then(value=>{
        if(live)setPlacement(value);
      }).catch(()=>{if(live)setPlacement({state:'unavailable'});});
    },1500);
    return()=>{live=false;window.clearTimeout(timer);};
  },[placement]);

  async function place(){
    if(working||(placement?.state!=='available'&&placement?.state!=='approval_required')||!placement.operation_id)return;
    watch();
    setWorking(true);
    try{
      setPlacement(await api<Placement>('desktop-skulk',{action:placement.state==='approval_required'?'approve':'place',operation_id:placement.operation_id}));
    }catch{
      setPlacement({state:'unavailable'});
    }finally{setWorking(false);}
  }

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

  if(!open){
    const pending=working||placement?.state==='starting';
    const ready=placement?.state==='ready';
    return <PlacementNotice name={copy.name} pending={pending} ready={ready} dismiss={dismiss}
      message={placement?.state==='failed'?placementFailure(placement.reason)
        :'Skulk couldn’t confirm the result. Check the dashboard before trying again.'}/>;
  }

  if(!manual&&offer&&session?.state==='running'){
    async function connect(){
      setWorking(true);setError('');
      try{
        await api('desktop-skulk-access',{enabled:true,connection:offer});
        setOffer(undefined);setChecking(true);setAttempt(value=>value+1);
      }catch{setError('Skulk changed or stopped responding. Close this window and try again.');}
      finally{setWorking(false);}
    }
    return <Sheet kicker="Use in Skulk" title="Connect your Library?" back="Close runtime handoff" onClose={onClose}
      footer={<><button className="sk-btn sk-outline" disabled={working} onClick={()=>setManual(true)}>Other apps</button>
      <button className="sk-btn sk-solid" disabled={working||busy} onClick={()=>void connect()}>Connect to Skulk</button></>}>
      <Row k="Skulk cluster">{offer.label}</Row>
      <p>Let this Skulk installation read your Library to find compatible models. You choose when to start a model. You can disconnect in Settings.</p>
      <Details summary="Connection details"><Mono value={offer.cluster_id} label="cluster"/><Mono value={offer.installation} label="installation"/></Details>
      {error&&<Callout tone="bad" role="alert">{error}</Callout>}
    </Sheet>;
  }

  if(!manual&&session?.state==='connected'){
    const owner=placement?.state==='approval_required';
    const available=(owner||placement?.state==='available')&&!!placement.operation_id;
    const ready=placement?.state==='ready';
    const starting=placement?.state==='starting';
    return <Sheet kicker="Use in Skulk" title={copy.name} back="Close runtime handoff" onClose={onClose}
      footer={<>
        <button className="sk-btn sk-outline" disabled={working} onClick={()=>setManual(true)}>Other apps</button>
        {available?<button className="sk-btn sk-solid" disabled={busy||working} onClick={()=>void place()}>{working?'Checking files…':owner?'Approve and start':'Use in Skulk'}</button>
          :checking||starting||ready?<button className="sk-btn sk-solid" onClick={onClose}>{ready?'Done':'Close'}</button>
          :<button className="sk-btn sk-solid" onClick={()=>{dismiss();setChecking(true);setPlacement(undefined);setAttempt(a=>a+1);}}>Check again</button>}
      </>}>
      <Row k="Saved copy"><span className="sk-wrap">{[copy.details?.format?.toUpperCase(),copy.details?.quantization,bytes(copy.size_bytes)].filter(Boolean).join(' · ')}</span></Row>
      <Row k="Skulk cluster"><span className="sk-wrap">{session.label}</span></Row>
      <div role="status">
        {checking?<p>Checking this copy with Skulk…</p>
          :available?<p>{working?'Verifying your saved files…':owner?'Your Library signed this copy. Approving adds it to Skulk as a custom model for this cluster.':'Start this copy on your cluster. It stays in your Library. Skulk reuses matching files and may need space for a local copy.'}</p>
          :ready?<Callout tone="ok">Ready in Skulk.</Callout>
          :starting?<p>Starting in Skulk… You can close this window.</p>
          :<Callout tone="warn">{placement?.state==='disconnected'?'Skulk’s connection changed. Check the cluster before starting.'
            :placement?.state==='failed'?placementFailure(placement.reason)
            :placement?.state==='expired'?'Check this copy again to refresh its status.'
            :placement?.state==='busy'?'Skulk is checking another request. Try again in a moment.'
            :'Skulk couldn’t confirm this exact copy. You can still prepare a folder.'}</Callout>}
      </div>
    </Sheet>;
  }

  if(!manual&&startup){
    const ask=startup==='ask'||startup==='denied'||startup==='permissionError';
    const waiting=startup==='waiting'||checking;
    const ready=startup==='ready';
    return <Sheet kicker="Use in Skulk" title={copy.name} back="Close runtime handoff" onClose={onClose}
      footer={<>
        <button className="sk-btn sk-outline" onClick={()=>setManual(true)}>Other apps & folders</button>
        {waiting||ready?<button className="sk-btn sk-solid" onClick={onClose}>{waiting?'Close':'Done'}</button>
          :<button className="sk-btn sk-solid" disabled={busy} onClick={()=>void startSkulk(ask)}>{ask?'Allow and start':'Try again'}</button>}
      </>}>
      <div role="status">
        {waiting?<p>Waiting for Skulk to start… You can close this window.</p>
          :ask?<>
            {startup==='permissionError'&&<Callout tone="warn">Your choice couldn’t be saved. Skulk hasn’t been asked to start.</Callout>}
            <h3>Allow Sovereign to start Skulk when you use a model?</h3>
            <p>Skulk can join your configured cluster. Starting Skulk won’t load this model.</p>
            <p className="sk-hint">We’ll remember your choice. You can turn it off in Settings.</p>
          </>
          :ready?<><Callout tone="ok">Skulk is running.</Callout><p>This model hasn’t been loaded. You can prepare a folder for Skulk or another app.</p></>
          :<Callout tone="warn">{startup==='timeout'?'Skulk is taking longer than usual. Check Skulk before trying again.'
            :startup==='busy'?'Another request is starting Skulk. Give it a moment.'
            :startup==='failed'?'Skulk couldn’t start. Open Skulk to check what happened.'
            :'Sovereign couldn’t reach Skulk. You can open it yourself or prepare a folder.'}</Callout>}
      </div>
    </Sheet>;
  }

  if(checking&&!manual&&!session){
    return <Sheet kicker="Use this model" title={copy.name} back="Close runtime handoff" onClose={onClose}>
      <p role="status">Checking available apps…</p>
    </Sheet>;
  }

  return <Sheet kicker="Use a verified model" title={copy.name} back="Close runtime handoff" onClose={onClose} footer={!result?<button className="sk-btn sk-solid" disabled={busy||working||checking} onClick={()=>void prepare()}>{working?'Verifying & preparing…':`Prepare for ${current?.label??selected}`}</button>:<button className="sk-btn sk-solid" onClick={onClose}>Done</button>}>
    {error&&<Callout tone="bad" role="alert">{bridgeError(error,explainError)}</Callout>}
    {!result?<>
      {manual&&<button className="sk-btn sk-quiet" disabled={working} onClick={()=>setManual(false)}>Back to Skulk</button>}
      <Step n={1} title="Choose an app">
        <p>Sovereign checks your files and prepares a new folder. It won’t install software or run the model.</p>
        <ul className="sk-list">{runtimes.map(item=><li className="sk-list-row" key={item.id}>
          <label className="sk-check">
            <input type="radio" name="runtime-target" checked={selected===item.id} disabled={working||busy} onChange={()=>setSelected(item.id)}/>
            <span><strong>{item.label}</strong></span>
          </label>
          {item.id==='skulk'
            ?session?.state==='connected'?<Pill tone="ok">Connected</Pill>
              :startup==='ready'||session?.state==='running'||item.running?<Pill tone="ok">Running</Pill>
              :item.detected&&<Pill tone="ok">Installed</Pill>
            :item.detected&&item.id!=='folder'&&<Pill tone="ok">Detected</Pill>}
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
export function BridgeMirrorSection({copy,busy,explainError,onJobStarted,onOpenActivity}:{copy:CopySummary;busy:boolean;explainError?:(code:string)=>string;onJobStarted?:()=>void;onOpenActivity?:()=>void}) {
  const [carWorking,setCarWorking]=useState(false),[carJob,setCarJob]=useState<TrackedJob<CarExportResult>|null>(null),[carResult,setCarResult]=useState<CarExportResult|null>(null),[carError,setCarError]=useState('');
  const [targetRepo,setTargetRepo]=useState(''),[isPrivate,setIsPrivate]=useState(false),[writeToken,setWriteToken]=useState('');
  const [hfReview,setHfReview]=useState<HfMirrorReview|null>(null),[hfAccepted,setHfAccepted]=useState(false);
  const [hfWorking,setHfWorking]=useState(false),[hfJob,setHfJob]=useState<TrackedJob<HfMirrorPublished>|null>(null),[hfPublished,setHfPublished]=useState<HfMirrorPublished|null>(null),[hfError,setHfError]=useState('');
  const reviewSeq=useRef(0);
  const onJobStartedRef=useRef(onJobStarted);
  onJobStartedRef.current=onJobStarted;

  useEffect(()=>{
    if(!carJob||!isJobActive(carJob.state))return;
    let live=true;
    const jobId=carJob.job_id;
    const poll=async()=>{
      try{
        const next=await api<TrackedJob<CarExportResult>>('desktop-job-read',{job_id:jobId});
        if(!live)return;
        setCarJob(next);
        if(next.state==='succeeded'&&next.receipt){
          setCarResult(next.receipt);
          setCarWorking(false);
          onJobStartedRef.current?.();
        }else if(!isJobActive(next.state)){
          setCarWorking(false);
          setCarError(next.state==='cancelled'?'cancelled':(next.error_code??'car_verification_failed'));
          onJobStartedRef.current?.();
        }
      }catch(err){
        if(!live)return;
        setCarWorking(false);
        setCarError(err instanceof Error?err.message:'host_unavailable');
      }
    };
    const timer=setInterval(()=>{void poll();},600);
    void poll();
    return()=>{live=false;clearInterval(timer);};
  },[carJob?.job_id,carJob?.state]);

  useEffect(()=>{
    if(!hfJob||!isJobActive(hfJob.state))return;
    let live=true;
    const jobId=hfJob.job_id;
    const poll=async()=>{
      try{
        const next=await api<TrackedJob<HfMirrorPublished>>('desktop-job-read',{job_id:jobId});
        if(!live)return;
        setHfJob(next);
        if(next.state==='succeeded'&&next.receipt){
          setHfPublished(next.receipt);
          setHfWorking(false);
          onJobStartedRef.current?.();
        }else if(!isJobActive(next.state)){
          setHfWorking(false);
          setHfError(next.state==='cancelled'?'cancelled':(next.error_code??'hf_mirror_unavailable'));
          onJobStartedRef.current?.();
        }
      }catch(err){
        if(!live)return;
        setHfWorking(false);
        setHfError(err instanceof Error?err.message:'hf_mirror_unavailable');
      }
    };
    const timer=setInterval(()=>{void poll();},600);
    void poll();
    return()=>{live=false;clearInterval(timer);};
  },[hfJob?.job_id,hfJob?.state]);

  async function exportCar(){
    setCarWorking(true);setCarError('');setCarResult(null);
    try{
      const job=await api<TrackedJob<CarExportResult>>('desktop-car-export',{
        copy_id:copy.copy_id,
        operation_id:crypto.randomUUID(),
      });
      setCarJob(job);
      onJobStarted?.();
      if(job.state==='succeeded'&&job.receipt){
        setCarResult(job.receipt);
        setCarWorking(false);
      }else if(!isJobActive(job.state)){
        setCarWorking(false);
        setCarError(job.error_code??'car_verification_failed');
      }
    }catch(err){setCarWorking(false);setCarError(err instanceof Error?err.message:'host_unavailable');}
  }

  async function stopCar(){
    if(!carJob)return;
    try{await api('desktop-cancel',{job_id:carJob.job_id});}catch{undefined;}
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
      const job=await api<TrackedJob<HfMirrorPublished>>('desktop-hf-mirror-publish',{
        copy_id:copy.copy_id,
        target_repository:hfReview.target_repository,
        private:hfReview.private,
        confirmed:true,
        operation_id:crypto.randomUUID(),
        ...(writeToken.trim()?{token:writeToken.trim()}:{}),
      });
      setHfJob(job);
      onJobStarted?.();
      if(job.state==='succeeded'&&job.receipt){
        setHfPublished(job.receipt);
        setHfWorking(false);
      }else if(!isJobActive(job.state)){
        setHfWorking(false);
        setHfError(job.error_code??'hf_mirror_unavailable');
      }
    }catch(err){setHfWorking(false);setHfError(err instanceof Error?err.message:'hf_mirror_unavailable');}
  }

  async function stopHf(){
    if(!hfJob)return;
    try{await api('desktop-cancel',{job_id:hfJob.job_id});}catch{undefined;}
  }

  return <>
    <Step n={3} title="Export IPFS CAR archive">
      <p>Create a deterministic, self-verified IPFS CAR v1 file (<code>.car</code>) with its exact root CIDv1 so you can pin or share this copy on IPFS, Kubo, Storacha, or any IPFS gateway.</p>
      {carError&&<Callout tone={carError==='cancelled'?'warn':'bad'} role="alert">{carError==='cancelled'?'CAR export stopped at your request.':bridgeError(carError,explainError)}</Callout>}
      {carJob&&isJobActive(carJob.state)?<div className="sk-card">
          <p role="status">{carStages[carJob.stage??carJob.state]??'Building & verifying CAR…'}</p>
          <p className="sk-hint">Runs in the background. You can close this sheet and follow progress in Activity.</p>
          <div className="sk-actions">{onOpenActivity&&<button className="sk-btn sk-outline" onClick={onOpenActivity}>View in Activity</button>}<button className="sk-btn sk-quiet" onClick={()=>void stopCar()}>Stop</button></div>
        </div>
        :!carResult?<div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||carWorking} onClick={()=>void exportCar()}><Icon name="download"/>{carWorking?'Starting CAR export…':'Export IPFS CAR v1'}</button></div>
        :<><Callout tone="ok">CAR v1 exported and verified ({carResult.block_count} blocks, {bytes(carResult.car_bytes)}).</Callout>
          <Mono value={carResult.root_cid} label="IPFS root CIDv1"/>
          <Row k="CAR file"><span className="sk-wrap">{carResult.output_path}</span></Row>
          <div className="sk-actions"><CopyButton value={carResult.ipfs_uri} label="IPFS URI"/><CopyButton value={carResult.output_path} label="CAR file path"/></div>
        </>}
    </Step>
    <Step n={4} title="Also mirror to your Hugging Face account">
      <p>Keep decentralized sharing on as your primary backup, and optionally publish an additional verified mirror to your own Hugging Face repository. Every mirror embeds <code>SOVEREIGN_PROVENANCE.md</code> and your exact Sovereign manifest ID so visitors can verify or recover the copy independently if Hugging Face ever removes it.</p>
      {hfError&&<Callout tone={hfError==='cancelled'?'warn':'bad'} role="alert">{hfError==='cancelled'?'Hugging Face mirror upload stopped at your request.':bridgeError(hfError,explainError)}</Callout>}
      {hfJob&&isJobActive(hfJob.state)?<div className="sk-card">
          <p role="status">{hfStages[hfJob.stage??hfJob.state]??'Uploading verified mirror…'}</p>
          <p className="sk-hint">Runs in the background. You can close this sheet and follow progress in Activity.</p>
          <div className="sk-actions">{onOpenActivity&&<button className="sk-btn sk-outline" onClick={onOpenActivity}>View in Activity</button>}<button className="sk-btn sk-quiet" onClick={()=>void stopHf()}>Stop</button></div>
        </div>
        :hfPublished?<Callout tone="ok">Published preserved mirror to <strong>{hfPublished.target_repository}</strong> ({hfPublished.uploaded_lfs_files} LFS + {hfPublished.uploaded_inline_files} inline files + Sovereign provenance card). Commit: <span className="sk-wrap">{hfPublished.commit_url}</span></Callout>
        :<>
          <label className="sk-field">Target Hugging Face repository (your own namespace)<input className="sk-input" value={targetRepo} disabled={busy||hfWorking} placeholder="your-username/model-mirror" autoComplete="off" spellCheck={false} onChange={event=>{reviewSeq.current+=1;setTargetRepo(event.target.value);setHfReview(null);setHfAccepted(false);setHfJob(null);}}/></label>
          <label className="sk-check"><input type="checkbox" checked={isPrivate} disabled={busy||hfWorking} onChange={event=>{reviewSeq.current+=1;setIsPrivate(event.target.checked);setHfReview(null);setHfAccepted(false);setHfJob(null);}}/> <span>Create as a private Hugging Face repository</span></label>
          <div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||hfWorking||!targetRepo.trim()} onClick={()=>void reviewHf()}>{hfWorking&&!hfReview?'Checking archive & licence…':'Review mirror & licence'}</button></div>
          {hfReview&&<div className="sk-card">
            <Row k="Detected licence">{hfReview.licence??'Not detected'}</Row>
            <Row k="Files to mirror">{hfReview.file_count} files ({bytes(hfReview.total_bytes)}) + Sovereign provenance card</Row>
            {hfReview.warnings.map(warning=><Callout tone="warn" key={warning}>{warning}</Callout>)}
            <Details summary="Preview SOVEREIGN_PROVENANCE.md"><pre className="sk-public-descriptor">{hfReview.provenance_preview}</pre></Details>
            <label className="sk-field">Hugging Face write token (optional if your Settings token has write scope)<input className="sk-input" type="password" value={writeToken} placeholder="hf_…" autoComplete="off" spellCheck={false} onChange={event=>setWriteToken(event.target.value)}/></label>
            <Consent checked={hfAccepted} onChange={setHfAccepted}>I reviewed the licence and provenance card, understand this publishes under my own Hugging Face account, and want to mirror this copy alongside decentralized preservation.</Consent>
            <div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy||hfWorking||!hfAccepted} onClick={()=>void publishHf()}>{hfWorking?'Starting mirror upload…':'Publish mirror to Hugging Face'}</button></div>
          </div>}
        </>}
    </Step>
  </>;
}
