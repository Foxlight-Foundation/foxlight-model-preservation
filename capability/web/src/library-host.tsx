import {useEffect,useRef,useState} from 'react';
import {SovereignBrand} from './brand';
import {api,bytes,errorText} from './client';
import {Callout,Icon,useTheme} from './ui';

export interface Computer {
  install_id:string;name:string;online:boolean;can_hold:boolean;can_pick:boolean;
  reason:'unsupported_system'|'offline'|'update_required'|null;
}
export interface LibraryHost {
  state:'unconfigured'|'ready'|'unreachable'|'conflict';
  revision:number;name:string|null;install_id:string|null;computers:Computer[];
  other_libraries:{install_id:string;name:string}[];
  storage_access:'local'|'manual'|'read';can_choose:boolean;
}
export interface Drive {
  drive_id:string;name:string;kind:'internal'|'external'|'network';free_bytes:number;total_bytes:number;
  can_hold:boolean;reason:'read_only'|'unsupported_format'|'not_private'|'no_permission'|null;
}
export interface Review {
  review_id:string;install_id:string;computer:string;drive:string;folder:string;
  free_bytes:number;creates_folder:boolean;expires_at:number;
}
export function needsHost(code:string){
  return ['library_not_configured','library_host_changed','library_host_unreachable','library_host_conflict'].includes(code);
}
function failureCode(e:unknown){return e instanceof Error?e.message:'host_unavailable';}
const kinds={external:'External drive',internal:'Internal drive',network:'Network drive'};
const reasons={no_permission:'Access denied',read_only:'Read only',not_private:'Private folders unavailable',unsupported_format:'Unsupported format'};
function unavailable(d:Drive){
  if(d.reason)return reasons[d.reason];
  if(d.free_bytes===0)return 'Full';
  return d.can_hold?'':'Unavailable';
}

export interface SetupActions {
  drives:(id:string,signal:AbortSignal)=>Promise<Drive[]>;
  review:(id:string,drive?:string)=>Promise<Review|null>;
  create:(review:Review,revision:number)=>Promise<void>;
}
const controls:SetupActions={
  async drives(install_id,signal){
    const reply=await api<{drives:Drive[]}>('library-drives',{install_id},signal);
    return reply.drives;
  },
  review:(install_id,drive_id)=>drive_id
    ?api<Review>('library-review',{install_id,drive_id})
    :api<Review|{cancelled:true}>('library-choose',{install_id}).then(v=>'cancelled' in v?null:v),
  async create({install_id,review_id},expected_revision){
    await api('library-create',{install_id,review_id,expected_revision});
  },
};

function ComputerDrives({computer,selected,choose,busy,actions}:{computer:Computer;selected?:string;choose:(d?:Drive)=>void;busy:boolean;actions:SetupActions}){
  const [drives,setDrives]=useState<Drive[]|null>(null);
  const [failed,setFailed]=useState(false);
  const {install_id,online,can_hold,name,can_pick,reason}=computer;
  useEffect(()=>{
    if(!online||!can_hold)return;
    const controller=new AbortController();
    void actions.drives(install_id,controller.signal).then(items=>{
      if(!controller.signal.aborted)setDrives(items);
    }).catch(()=>{if(!controller.signal.aborted)setFailed(true);});
    return()=>controller.abort();
  },[actions,install_id,online,can_hold]);
  const note=!online?'Offline':!can_hold?(reason==='update_required'?'Update Skulk to use this computer':'Can use this Library, but can’t store it here'):
    failed?'Couldn’t load drives. Refresh to try again.':!drives?'Checking drives…':!drives.length?'No drives available':'';
  return <section className="sk-card sk-computer" aria-label={name}>
    <div className="sk-computer-heading"><Icon name="device" size={18}/><h2>{name}</h2>
      {can_pick&&online&&can_hold&&<button type="button" className="sk-btn sk-quiet sk-sm" disabled={busy} onClick={()=>choose()}><Icon name="folder"/>Choose a folder</button>}
    </div>
    {note?<p className="sk-hint">{note}</p>:drives?.map(d=>{
      const why=unavailable(d);
      return <button type="button" key={d.drive_id} disabled={busy||!!why} aria-pressed={selected===d.drive_id}
        className="sk-drive" onClick={()=>choose(d)}>
        <span className="sk-drive-check">{selected===d.drive_id&&<Icon name="check" size={14}/>}</span>
        <span className="sk-drive-name">{d.name}<span className="sk-meta">{kinds[d.kind]}</span></span>
        <span className="sk-drive-free">{why||bytes(d.free_bytes)+' free'}</span>
      </button>;
    })}
  </section>;
}

/** Only a reviewed, explicit choice creates a Library. Refresh never commits. */
export function DriveSetup({host,actions=controls,done,retry,fromFind,onBrowse}:{host:LibraryHost;onBrowse?:()=>void;actions?:SetupActions;done:()=>void;retry:()=>void;fromFind?:string}){
  const adding=host.state==='ready';
  const [selection,setSelection]=useState<{id:string;drive?:string}>();
  const [review,setReview]=useState<Review>();
  const [checking,setChecking]=useState(false);
  const [creating,setCreating]=useState(false);
  const [error,setError]=useState('');
  const sequence=useRef(0);
  useEffect(()=>()=>{sequence.current++;},[]);
  async function choose(computer:Computer,drive?:Drive){
    const current=++sequence.current;
    setSelection({id:computer.install_id,drive:drive?.drive_id});
    setError('');setReview(undefined);setChecking(true);
    try{
      const result=await actions.review(computer.install_id,drive?.drive_id);
      if(current!==sequence.current)return;
      if(!result){setSelection(undefined);return;}
      if(result.install_id!==computer.install_id)throw new Error('storage_review_changed');
      setReview(result);
    }catch(e){if(current===sequence.current)setError(failureCode(e));}
    finally{if(current===sequence.current)setChecking(false);}
  }
  async function create(){
    if(!review||creating||checking)return;
    const current=++sequence.current;
    setCreating(true);setError('');
    try{
      await actions.create(review,host.revision);
      if(current===sequence.current)done();
    }catch(e){
      if(current===sequence.current){
        setReview(undefined);setSelection(undefined);setError(failureCode(e));setCreating(false);
      }
    }
  }
  const available=host.computers.some(c=>c.online&&c.can_hold);
  return <section className="sk-library-setup" aria-labelledby="choose-computer">
    <div className="sk-page-head"><div>
      <h1 id="choose-computer">{adding?'Where should new copies go?':'Where should your Library live?'}</h1>
      <p>{adding?'Your existing copies stay where they are.':fromFind?'Choose where to keep '+fromFind+'.':'Choose a drive. Your models will be available across your cluster.'}</p>
    </div><button type="button" className="sk-btn sk-outline sk-sm" onClick={retry} disabled={creating}><Icon name="refresh"/>Refresh</button></div>
    <div className="sk-drives-layout">
      <div className="sk-computers">
        {!available&&<Callout tone="warn">Connect a Mac or Linux computer running Skulk, then refresh.</Callout>}
        {host.computers.map(c=><ComputerDrives key={c.install_id} computer={c}
          selected={selection?.id===c.install_id?selection.drive:undefined}
          actions={actions} busy={creating||(checking&&!selection?.drive)} choose={d=>void choose(c,d)}/>)}
      </div>
      <aside className="sk-card sk-drive-summary" aria-label="Library location">
        <h2><Icon name="folder" size={18}/>Your Library</h2>
        <div role="status">
          {review?<><strong>{review.computer} · {review.drive}</strong>
            <p>{review.folder}</p><p className="sk-meta">{bytes(review.free_bytes)} free</p></>
            :<p>{checking?'Checking this location…':'Select a drive to continue.'}</p>}
        </div>
        {error&&<Callout tone="bad" role="alert">{errorText(error)}</Callout>}
        <button type="button" className="sk-btn sk-solid" disabled={!review||creating||checking} onClick={()=>void create()}>
          {adding?(creating?'Saving…':'Use for new copies'):(creating?'Creating Library…':'Create Library')}
        </button>
        {onBrowse&&<button type="button" className="sk-btn sk-quiet" onClick={onBrowse} disabled={creating||checking}>Browse models first</button>}
        {!adding&&<p className="sk-hint"><Icon name="lock" size={14}/>Sharing stays off until you turn it on.</p>}
      </aside>
    </div>
  </section>;
}

/** Distinguish a missing first choice from an unavailable or conflicting owner. */
export function LibrarySetup({failure,retry,onBrowse}:{failure:string;onBrowse?:()=>void;retry:()=>void}){
  const [theme,toggle]=useTheme();
  const [host,setHost]=useState<LibraryHost|null>(null);
  const [error,setError]=useState('');
  const [attempt,setAttempt]=useState(0);
  function refreshDrives(){setHost(null);setError('');setAttempt(i=>i+1);}
  useEffect(()=>{
    const controller=new AbortController();
    void api<LibraryHost>('library-host',undefined,controller.signal).then(result=>{
      if(!controller.signal.aborted){if(attempt&&result.state==='ready')retry();else setHost(result);}
    }).catch(e=>{if(!controller.signal.aborted)setError(failureCode(e));});
    return()=>controller.abort();
  },[attempt]);
  const choosing=host?.state==='unconfigured'&&host.can_choose&&failure==='library_not_configured';
  const conflict=host?.state==='conflict';
  const offline=host?.state==='unreachable';
  const direct=host?.state==='unconfigured'&&!host.can_choose;
  return <div className="sk-app">
    <header className="sk-header"><div className="sk-header-inner">
      <span className="sk-brand"><SovereignBrand theme={theme}/><span className="sk-product">via Skulk</span></span>
      <div className="sk-header-actions sk-library-theme"><button type="button" className="sk-icon-btn" aria-label={theme==='night'?'Switch to Noon theme':'Switch to Night theme'} onClick={toggle}><Icon name={theme==='night'?'sun':'moon'} size={18}/></button></div>
    </div></header>
    <main className="sk-main">
      {!host&&!error?<p role="status">Checking your Library…</p>:choosing?
        <DriveSetup host={host} onBrowse={onBrowse} done={retry} retry={refreshDrives}/>
        :<div className="sk-empty" role="alert"><h2>{conflict?'More than one Library found':offline?'Your Library is offline':direct?'Open Sovereign directly':'Check your Library connection'}</h2>
          <p>{conflict?'Two or more computers have a Library. No location has been changed. Check which Library to use before continuing.':
            offline?'Make sure Skulk is running on '+(host?.name||'your Library computer')+' and connected to this cluster. Your copies stay where they are.':
            direct?'Open Sovereign from your Skulk dashboard to choose a computer.':errorText(error||failure)}</p>
          <button className="sk-btn sk-solid" onClick={retry}>Try again</button>
         </div>}
    </main>
  </div>;
}
