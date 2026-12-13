import {useEffect, useRef, useState} from 'react';
import {createPortal} from 'react-dom';
import {api, bytes, errorText} from './client';
import {openFaceError, type OpenFaceResult} from './openface-find';
import {Callout, Details, Mono, Pill, Sheet, type Tone} from './ui';

interface Model {manifest:string; repository:string; revision:string}
interface Models {models:Model[]; next_offset:number|null; openface_search:boolean; openface_source:string}
interface Scope {subset:string; part_index:number; part_total:number}
interface Coverage {held_files:number; archive_files:number}
interface Choice extends Model, Scope, Coverage {
  binding_id:string; source:string; selection_id:string;
  status:'sharing'|'checking'|'paused'|'error';
}
export interface OpenFaceState {available:boolean; choices:Choice[]}
interface FilePage {
  files:{path:string;size_bytes:number}[]; next_offset:number|null;
}
interface Review extends Coverage, FilePage {
  plan_id:string; manifest:string; source:string; selection:Scope & {repository:string; revision:string};
  already_shared:boolean; size_bytes:number; consent_expires:number;
  daily_upload_bytes:number|null; monthly_upload_bytes:number|null;
}
interface Matches {results:OpenFaceResult[]; next_offset:number|null}

const labels:Record<Choice['status'],[string,Tone]>={
  sharing:['Sharing','live'], checking:['Checking','info'], paused:['Paused','muted'], error:['Check failed','bad'],
};
function scope(item:Scope){
  return item.part_total ? 'Part '+item.part_index+' of '+item.part_total : item.subset;
}
function coverage(item:Coverage){
  return item.held_files===item.archive_files ? item.held_files+(item.held_files===1?' file':' files')
    : item.held_files+' of '+item.archive_files+' files';
}
function limits(review:Review){
  return [review.daily_upload_bytes && bytes(review.daily_upload_bytes)+' a day',
          review.monthly_upload_bytes && bytes(review.monthly_upload_bytes)+' a month'].filter(Boolean).join(' and ') || 'No daily or monthly limit';
}
function explain(error:unknown){
  const code=error instanceof Error ? error.message : 'host_unavailable';
  const messages:Record<string,string>={
    openface_source_changed:'Your catalog changed. Close this review and check the model again.',
    openface_sharing_plan_changed:'Sharing changed. Close this review and check the model again.',
    openface_sharing_copy_unavailable:'This copy is no longer shared. Check your backups in Sharing.',
    openface_sharing_copy_unreadable:'Reconnect the drive with this model and try again.',
    openface_sharing_not_enabled:'Wait for sharing to start, then try again.',
    openface_sharing_no_held_files:'None of your files match this listing.',
    openface_sharing_revision_differs:'This listing is for a different version.',
    openface_sharing_file_differs:'The files differ from this listing. Choose another copy.',
    openface_sharing_metadata_limit:'There’s no room for another OpenFace listing in this mirror.',
    openface_sharing_disk_full:'Free some space on your Library drive, then try again.',
    community_consent_required:'Turn on sharing for your backups first.',
    sharing_busy_try_again:'Sharing is still changing. Try again in a moment.',
    openface_not_cached:'This listing isn’t saved. Turn on Search OpenFace in Settings to check online.',
  };
  return messages[code] ?? (code.startsWith('openface_') ? openFaceError(code) : errorText(code));
}

const endpoint='desktop-community-openface-';

/** Approval lives in the owner. Polling and opening this list never contact a catalog. */
export function OpenFaceSharing({state,canAdd,refresh,onDialogChange}:{
  state:OpenFaceState; canAdd:boolean; refresh:()=>Promise<void>; onDialogChange:(open:boolean)=>void;
}){
  const [open,setOpen]=useState(false), [stopping,setStopping]=useState(''), [error,setError]=useState('');
  const [notice,setNotice]=useState('');
  useEffect(()=>{onDialogChange(open);return()=>onDialogChange(false);},[open,onDialogChange]);
  const choices=state.choices;
  async function stop(item?:Choice){
    setStopping(item?.binding_id??'all');setError('');setNotice('');
    try{
      await api(endpoint+(item?'stop':'stop-all'),item?{binding_id:item.binding_id}:{});
      setNotice('Stopped sharing '+(item?item.repository:'all models')+' on OpenFace. Your files and other sharing choices are unchanged.');
    }catch{
      setError('Couldn’t confirm the stop. Check this list and try again.');
    }finally{
      await refresh();
      setStopping('');
    }
  }
  return <section aria-label="OpenFace sharing" className="sk-openface">
    <div className="sk-list-row">
      <h3>OpenFace</h3>
      {canAdd&&<button className="sk-btn sk-outline" disabled={!!stopping} onClick={()=>{setError('');setNotice('');setOpen(true);}}>Add a model</button>}
    </div>
    {error&&<Callout tone="bad" role="alert">{error}</Callout>}
    {notice&&<p role="status">{notice}</p>}
    {!choices.length&&!notice&&<p className="sk-hint">{canAdd?'Choose a shared backup to offer on OpenFace too.':'OpenFace is off. Turn on backup sharing first, then choose a model.'}</p>}
    {choices.length>0&&<>
      <ul className="sk-list">{choices.map(item=>{
        const [label,tone]=labels[item.status];
        const name=[item.repository,scope(item)].filter(Boolean).join(' · ');
        return <li key={item.binding_id} className="sk-list-row">
          <div className="sk-wrap">
            <strong>{name}</strong>
            <div className="sk-meta">{coverage(item)}{choices.some(other=>other!==item&&other.repository===item.repository)&&' · '+item.revision.slice(0,8)}</div>
            {item.status==='error'&&<p className="sk-hint">Stop this share and check the model again.</p>}
          </div>
          <div className="sk-actions">
            <Pill tone={tone}>{label}</Pill>
            <button className="sk-btn sk-outline" disabled={!!stopping} aria-label={'Stop sharing '+name+' on OpenFace'} onClick={()=>void stop(item)}>{stopping===item.binding_id?'Stopping…':'Stop'}</button>
          </div>
          <SharedFiles item={item}/>
        </li>;
      })}</ul>
      {choices.length>1&&<button className="sk-btn sk-outline" disabled={!!stopping} onClick={()=>void stop()}>{stopping==='all'?'Stopping…':'Stop all on OpenFace'}</button>}
      <p className="sk-hint">Stop keeps your files. Other networks can still share them.</p>
    </>}
    {open&&createPortal(<ChooseModel close={()=>setOpen(false)} refresh={refresh}/>,document.body)}
  </section>;
}

function FileList({files}:Pick<FilePage,'files'>){
  return <ul className="sk-list">{files.map(file=><li className="sk-list-row" key={file.path}>{file.path} · {bytes(file.size_bytes)}</li>)}</ul>;
}

/** The retained binding remains inspectable when search is off or its cache is empty. */
function SharedFiles({item}:{item:Choice}){
  const [page,setPage]=useState<FilePage|null>(null), [busy,setBusy]=useState(false), [failed,setFailed]=useState(false);
  async function load(){
    if(busy||page?.next_offset===null)return;
    setBusy(true);setFailed(false);
    try{
      const more=await api<FilePage>(endpoint+'files',{binding_id:item.binding_id,offset:page?.next_offset??0});
      setPage({...more,files:[...(page?.files??[]),...more.files]});
    }catch{setFailed(true);}
    finally{setBusy(false);}
  }
  return <details className="sk-details sk-wrap" onToggle={event=>{if(event.currentTarget.open&&!page)void load();}}>
    <summary>Files and details</summary>
    <div className="sk-details-body">
      {page&&<FileList files={page.files}/>}
      {busy&&<span role="status">Checking files…</span>}
      {failed&&<span role="alert">Couldn’t read the files. You can still choose Stop.</span>}
      {!busy&&(failed||page?.next_offset!=null)&&<button className="sk-btn sk-outline" onClick={()=>void load()}>{failed?'Try again':'More files'}</button>}
      <p>{item.source}</p>
      <Mono value={item.revision} label="model revision"/>
      <Mono value={item.manifest} label="saved copy"/>
      <Mono value={item.selection_id} label="OpenFace listing"/>
    </div>
  </details>;
}

/** Each search is a deliberate request for one public repository. */
function ChooseModel({close,refresh}:{close:()=>void;refresh:()=>Promise<void>}){
  const [models,setModels]=useState<Models|null>(null), [model,setModel]=useState<Model|null>(null);
  const [matches,setMatches]=useState<Matches|null>(null);
  const [selection,setSelection]=useState(''), [review,setReview]=useState<Review|null>(null);
  const [busy,setBusy]=useState(''), [error,setError]=useState('');
  const active=useRef(true), request=useRef('');
  useEffect(()=>{
    active.current=true;
    let live=true;
    void api<Models>(endpoint+'models',{}).then(value=>{if(live)setModels(value);})
      .catch(err=>{if(live)setError(explain(err));});
    return()=>{
      live=false;active.current=false;
      if(request.current)void api('desktop-openface-cancel',{request_id:request.current}).catch(()=>{});
    };
  },[]);
  async function work(label:string,run:()=>Promise<void>){
    setBusy(label);setError('');
    try{await run();}catch(err){if(active.current)setError(explain(err));}
    finally{request.current='';if(active.current)setBusy('');}
  }
  async function inspect(item:Model,id:string){
    request.current=crypto.randomUUID();
    await api('desktop-openface-review',{selection_id:id,offline:!models?.openface_search,expected_source:models?.openface_source,request_id:request.current});
    if(!active.current)return;
    request.current='';
    const plan=await api<Review>(endpoint+'review',{manifest:item.manifest,selection_id:id});
    setSelection(id);setReview(plan);
  }
  function search(item:Model,offset=0){
    setModel(item);setMatches(null);
    void work('Checking for matching files…',async()=>{
      request.current=crypto.randomUUID();
      const page=await api<Matches>('desktop-openface-search',{query:item.repository,offline:!models?.openface_search,expected_source:models?.openface_source,offset,request_id:request.current});
      if(!active.current)return;
      const exact=page.results.filter(row=>row.repository===item.repository&&row.revision===item.revision);
      if(exact.length===1&&page.next_offset===null)await inspect(item,exact[0].selection_id);
      else setMatches({...page,results:exact});
    });
  }
  function approve(plan:Review){
    void work('Starting…',async()=>{
      try{
        await api(endpoint+'approve',{manifest:plan.manifest,selection_id:selection,plan_id:plan.plan_id,public_peers:true});
        close();
      }finally{await refresh();}
    });
  }
  const alert=error&&<Callout tone="bad" role="alert">{error}</Callout>;
  const title=review?review.selection.repository:model?model.repository:'Choose a model';
  return <Sheet kicker="Share on OpenFace" title={title} back="Close OpenFace review" onClose={close}
    footer={review&&!review.already_shared?<button className="sk-btn sk-solid" disabled={!!busy||!!error} onClick={()=>approve(review)}>Share on OpenFace</button>:undefined}>
    {alert}
    {(busy||(!models&&!error))&&<p role="status">{busy||'Checking your backups…'}</p>}
    {review?<div className="sk-wrap sk-openface-review">
      {review.already_shared?<p>This copy is already in your OpenFace list.</p>:<>
        <p><strong>{[scope(review.selection),coverage(review),bytes(review.size_bytes)].filter(Boolean).join(' · ')}</strong></p>
        <p>These files will be public. People you share with can see your IP address and the model name.</p>
        <p>Sovereign checks your files first and skips any you don’t have.</p>
        <p><strong>Upload limits</strong> · {limits(review)} across all sharing</p>
        <p>Sharing resumes when you open Sovereign. It ends on {new Date(review.consent_expires*1000).toLocaleDateString()} or when you choose Stop.</p>
        <Details summary="Files and details">
          <FileList files={review.files}/>
          {review.next_offset!==null&&<button className="sk-btn sk-outline" disabled={!!busy} onClick={()=>void work('Checking files…',async()=>{
            const more=await api<Review>(endpoint+'review',{manifest:review.manifest,selection_id:selection,offset:review.next_offset});
            if(more.plan_id!==review.plan_id)throw new Error('openface_sharing_plan_changed');
            setReview({...more,files:[...review.files,...more.files]});
          })}>More files</button>}
          <p>{review.source}</p><Mono value={review.selection.revision} label="model revision"/>
          <Mono value={review.manifest} label="saved copy"/><Mono value={selection} label="OpenFace listing"/>
          <p>Sharing uses public BitTorrent. Sovereign sends no availability report to the catalog.</p>
        </Details>
      </>}
    </div>:model?<>
      {matches&&!busy&&<>
        {!matches.results.length&&!error&&<p>No matching version found{models?.openface_search?'':' in saved listings'}.</p>}
        {matches.results.map(item=><button key={item.selection_id} className="sk-btn sk-outline" onClick={()=>void work('Checking files…',()=>inspect(model,item.selection_id))}>{scope(item)||'Repository archive'} · {bytes(item.size_bytes)}</button>)}
        {matches.next_offset!==null&&<button className="sk-btn sk-quiet" onClick={()=>search(model,matches.next_offset!)}>Check more listings</button>}
      </>}
      {!busy&&<button className="sk-btn sk-quiet" onClick={()=>{setModel(null);setMatches(null);setError('');}}>Choose another model</button>}
    </>:models&&<>
      {!models.models.length?<p>No eligible models yet. Check your shared backups and try again.</p>:<>
        <p>Choose a model you already share. You’ll review the files before sharing on OpenFace.</p>
        <p className="sk-hint sk-wrap">{models.openface_search?'Checking sends the selected model’s name to '+models.openface_source+'.':'Checking saved listings only. Turn on Search OpenFace in Settings to check online.'}</p>
        <ul className="sk-list">{models.models.map(item=><li key={item.manifest+item.repository+item.revision} className="sk-list-row">
          <span className="sk-wrap"><strong>{item.repository}</strong>{models.models.some(other=>other!==item&&other.repository===item.repository)&&' · '+item.revision.slice(0,8)}</span>
          <button className="sk-btn sk-outline" disabled={!!busy} onClick={()=>search(item)}>Check for a match</button>
        </li>)}</ul>
        {models.next_offset!==null&&<button className="sk-btn sk-quiet" disabled={!!busy} onClick={()=>void work('Loading…',async()=>{
          const more=await api<Models>(endpoint+'models',{offset:models.next_offset});
          setModels({...more,models:[...models.models,...more.models]});
        })}>More models</button>}
      </>}
    </>}
  </Sheet>;
}
