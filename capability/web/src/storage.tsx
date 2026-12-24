import {useEffect,useRef,useState} from 'react';
import {DriveSetup,type LibraryHost} from './library-host';
import {api,bytes,errorText,type Location} from './client';
import {Callout,Consent,Details,Empty,Icon,Mono,Pill,Row,Sheet,Step} from './ui';

interface FolderReview {review_id:string;label:string;creates_folder:boolean;free_bytes:number;expires_at:number}

interface FindSummary {library?:{available?:boolean};copy_count?:number;copies:unknown[]}

/** Find can use the built-in Library without enrolling a Preserve archive. */
function BuiltInStorage({host,offline}:{host:string|null;offline:boolean}) {
  const [summary,setSummary]=useState<{available:boolean;count:number}|null>(null);
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    const controller=new AbortController();
    let timer:number|undefined;
    async function read(){
      try{
        const value=await api<FindSummary>('desktop-find-page',{offset:0},controller.signal);
        if(controller.signal.aborted)return;
        if(typeof value.library?.available!=='boolean')throw new Error('missing_library_status');
        setSummary({available:value.library.available,count:value.copy_count??value.copies.length});
        setFailed(false);
      }catch{if(!controller.signal.aborted)setFailed(true);}
      if(!controller.signal.aborted)timer=window.setTimeout(read,5000);
    }
    void read();
    return ()=>{controller.abort();window.clearTimeout(timer);};
  },[]);
  const unknown=offline||failed;
  return <article className="sk-card sk-location" data-default="true" aria-label="Built-in storage">
    <div className="sk-job-head">
      <span className="sk-job-kind"><Icon name="device"/></span>
      <div className="sk-model-title"><h2>Built-in storage</h2><p className="sk-meta">New copies from Find go here.</p></div>
      {unknown?<Pill tone="muted">Status unknown</Pill>:!summary?<Pill tone="muted">Checking…</Pill>
        :summary.available?<Pill tone="ok">Connected</Pill>:<Pill tone="bad">Unavailable</Pill>}
    </div>
    <div className="sk-summary">
      <Row k="Computer">{host||'Library computer'}</Row>
      {!unknown&&summary&&<Row k="Saved from Find">{summary.count} {summary.count===1?'model':'models'}</Row>}
    </div>
    {(unknown||summary?.available===false)&&<Callout tone="warn">Sovereign can’t confirm access to your Library. Check the connection to {host||'the host computer'}.</Callout>}
  </article>;
}

/** Operator-only storage setup; paths are never saved in browser state or copy controls. */
export function Storage({placement,host,canEdit,manualOnly,integrated,offline,startAdding=false,locations,defaultId,busy,onDevice,onChange}:{placement?:LibraryHost|null;host:string|null;canEdit:boolean;manualOnly:boolean;integrated:boolean;offline:boolean;startAdding?:boolean;locations:Location[];defaultId:string|null;busy:boolean;onDevice:()=>void;onChange:()=>Promise<void>}) {
  const [attempt,setAttempt]=useState(0);
  const driveList=placement?.state==='ready'&&placement.install_id;
  const builtIn=integrated&&!locations.length&&!defaultId;
  const [adding,setAdding]=useState(startAdding),[path,setPath]=useState(''),[label,setLabel]=useState('My backup');
  const [review,setReview]=useState<FolderReview|null>(null),[accepted,setAccepted]=useState(false);
  const [manual,setManual]=useState(false),[choosing,setChoosing]=useState(false);
  const [pending,setPending]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const sequence=useRef(0),mounted=useRef(true);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;sequence.current++;};},[]);
  function reset(){sequence.current++;setReview(null);setAccepted(false);setError('');}
  async function pickFolder(){
    const current=++sequence.current;
    setChoosing(true);setError('');
    try{
      const result=await api<{path:string|null}>('folder-choose',{});
      if(!mounted.current||current!==sequence.current||!result.path)return;
      setReview(null);setAccepted(false);setPath(result.path);setManual(false);
    }catch(error){
      if(!mounted.current||current!==sequence.current)return;
      const code=error instanceof Error?error.message:'host_unavailable';
      setError(code);
      if(code!=='folder_picker_busy')setManual(true);
    }finally{
      if(mounted.current&&current===sequence.current)setChoosing(false);
    }
  }
  async function requestReview(){const current=++sequence.current;setPending(true);setError('');setReview(null);setAccepted(false);try{const result=await api<FolderReview>('folder-review',{path,label});if(mounted.current&&current===sequence.current)setReview(result);}catch(error){if(mounted.current&&current===sequence.current)setError(error instanceof Error?error.message:'host_unavailable');}finally{if(mounted.current)setPending(false);}}
  async function confirm(){if(!review||!accepted)return;const current=sequence.current;setPending(true);setError('');try{await api('folder-setup',{review_id:review.review_id,confirmed:true});await onChange();if(mounted.current&&current===sequence.current){reset();setAdding(false);setPath('');setManual(false);setChoosing(false);setNotice('Storage is ready for new copies. Your existing copies stay where they are.');}}catch(error){if(mounted.current&&current===sequence.current){setError(error instanceof Error?error.message:'host_unavailable');setAccepted(false);}}finally{if(mounted.current)setPending(false);}}
  async function choose(locationId:string){setPending(true);setError('');try{await api('storage-default',{location_id:locationId});await onChange();}catch(error){if(mounted.current)setError(error instanceof Error?error.message:'host_unavailable');}finally{if(mounted.current)setPending(false);}}
  // Never reuse a folder review after a host or access change.
  useEffect(()=>{
    sequence.current++;
    setLabel('My backup');setError('');setNotice('');setReview(null);setAccepted(false);setPath('');setManual(false);setChoosing(false);setPending(false);
    if(!canEdit)setAdding(false);
  },[host,canEdit,manualOnly]);
  const alert=error&&<Callout tone="bad" role="alert">{errorText(error)}</Callout>;
  const close=()=>{reset();setAdding(false);setPath('');setManual(false);setChoosing(false);};
  if(canEdit&&adding&&driveList)return <>
    <button type="button" className="sk-btn sk-quiet" onClick={close}>Back to storage</button>
    <DriveSetup key={JSON.stringify([placement.install_id,placement.revision,attempt])}
      host={{...placement,computers:placement.computers.filter(c=>c.install_id===placement.install_id)}}
      retry={()=>setAttempt(a=>a+1)}
      done={()=>{close();void onChange();setNotice('Storage is ready for new copies. Your existing copies stay where they are.');}}/>
  </>;
  return <>
    <section className="sk-storage" aria-labelledby="storage-title" inert={adding&&canEdit}>
      <div className="sk-page-head"><div><h1 id="storage-title">Storage &amp; keys</h1><p>{!canEdit?<>To change storage, open Sovereign in a browser on <strong>{host||'the Library computer'}</strong>.</>:builtIn?'Choose where to save new copies and back up installed models.':'Choose where Sovereign saves models from Preserve and Find.'}</p></div>
        {canEdit&&<div className="sk-page-actions"><button className="sk-btn sk-outline" disabled={busy||pending} onClick={()=>{reset();setAdding(true);setNotice('');}}><Icon name="plus"/>{driveList?'Add storage':'Add folder or NAS'}</button>{!driveList&&!locations.some(location=>location.location_id==='device')&&<button className="sk-btn sk-quiet" disabled={busy||pending} onClick={onDevice}><Icon name="device"/>{builtIn?'Set up Preserve here':'Use built-in storage'}</button>}</div>}</div>
      {!adding&&alert}
      {notice&&<Callout tone="ok" role="status">{notice}</Callout>}
      {!integrated&&locations.length===0&&<Empty icon="storage" title="No storage yet">Set up storage before preserving an installed model. Restoring a recovery kit needs no storage setup.</Empty>}
      {integrated&&defaultId&&!locations.some(location=>location.location_id===defaultId)&&<Callout tone="warn" role="alert">Your selected storage is unavailable. Check the drive or folder on {host||'the host computer'}.</Callout>}
      <div className="sk-cards sk-grid">
        {builtIn&&<BuiltInStorage host={host} offline={offline}/>}
        {locations.map(location=>{const chosen=defaultId===location.location_id;return <article className="sk-card sk-location" data-default={chosen?'true':undefined} key={location.location_id} aria-label={location.label}>
        <div className="sk-job-head"><span className="sk-job-kind"><Icon name={location.location_id==='device'?'device':'folder'}/></span><div className="sk-model-title"><h2>{location.label}</h2><p className="sk-meta">{chosen?'Sovereign Library · New copies go here':'Existing copies stay here'}</p></div>{location.reachable?<Pill tone="ok">connected</Pill>:<Pill tone="bad">unavailable</Pill>}</div>
        <div className="sk-summary">{host&&<Row k="Computer">{host}</Row>}<Row k="Free on this drive">{!location.reachable||location.free_bytes==null?'Unavailable':<span className="sk-num">{bytes(location.free_bytes)}</span>}</Row><Row k="Status">{location.reachable?'Connected':'Unavailable or still checking'}</Row></div>
        <Details summary="Capture identity"><Mono value={location.publisher_key_id} label="capture fingerprint"/><p>The private key stays on Core. Public publishing uses a separate identity. Keep an independent record of this fingerprint for recovery.</p></Details>
        {canEdit&&!chosen&&<div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||pending||!location.reachable} onClick={()=>void choose(location.location_id)}>Use for new copies</button></div>}
      </article>;})}</div>
    </section>
    {canEdit&&adding&&<Sheet kicker="Storage" title="Add folder or NAS" back="Back to storage" onClose={close}
      footer={review?<><span className="sk-foot-note">Setup copies no models and starts no sharing.</span><button className="sk-btn sk-solid" disabled={busy||pending||choosing||!accepted||review.expires_at*1000<=Date.now()} onClick={()=>void confirm()}>Use this storage</button></>:<><span className="sk-foot-note">Nothing is created until you confirm.</span><button className="sk-btn sk-solid" disabled={busy||pending||choosing||!path.trim()||!label.trim()} onClick={()=>void requestReview()}>{pending?'Reviewing…':'Review storage'}</button></>}>
      <Step n={1} title="Choose a folder">
        <p>Choose a drive or folder {host&&<>on <strong>{host}</strong> </>}for new copies. {(manual||manualOnly)?'Enter the full path of the folder to use.':<>Sovereign will use a folder called <strong>Sovereign Library</strong> there.</>}</p>
        {!manualOnly&&<div className="sk-actions">
          <button className="sk-btn sk-outline" disabled={busy||pending||choosing} onClick={()=>void pickFolder()}><Icon name="folder"/>{choosing?'Choosing…':path?'Choose another folder':'Choose folder'}</button>
          {!manual&&<button className="sk-link" disabled={busy||pending||choosing} onClick={()=>setManual(true)}>{path?'Edit path':'Enter path manually'}</button>}
        </div>}
        {manualOnly||manual?<label className="sk-field"><span>Folder path</span><input className="sk-input sk-mono-input" value={path} disabled={choosing} autoComplete="off" spellCheck={false} onChange={event=>{reset();setPath(event.target.value);}} placeholder="/Volumes/Models/Sovereign Library"/></label>
          :path&&!review&&<p className="sk-wrap" role="status">{path}</p>}
        <label className="sk-field"><span>Storage name</span><input className="sk-input" disabled={choosing} value={label} maxLength={80} autoComplete="off" onChange={event=>{reset();setLabel(event.target.value);}}/></label>
        {(manualOnly||manual)&&<p className="sk-fine">Use an empty private folder or a new folder inside a connected drive. Mount a network share before choosing it.</p>}
      </Step>
      {review&&<Step n={2} title="Review and confirm">
        <div className="sk-summary"><Row k="Name">{review.label}</Row><Row k="Folder"><code className="sk-key">{path}</code></Row><Row k="Free on this drive"><span className="sk-num">{bytes(review.free_bytes)}</span></Row><Row k="Setup">{review.creates_folder?'Creates one private folder':'Uses the reviewed private folder'}</Row></div>
        <Callout tone="warn">Private copies aren’t encrypted by this feature. Protect access and encryption on the storage you choose. Only public verification keys go with the archive.</Callout>
        <p>Existing copies stay where they are. Keep their drives connected to use them.</p>
        <Consent checked={accepted} onChange={setAccepted}>Use this folder for private model copies and new saves from Preserve and Find.</Consent>
      </Step>}
      {alert}
    </Sheet>}
  </>;
}
