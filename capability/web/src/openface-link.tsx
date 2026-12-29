import {useSave} from './find-session';
import {useEffect,useRef,useState} from 'react';
import {api,requestId,bytes} from './client';
import {LibraryNote,OtherVersions,useFindLibrary} from './find-library';
import {OpenFaceReview,openFaceError,type Review} from './openface-find';
import {Callout,Details,Monogram,initials} from './ui';

interface ModelLink {repository:string;subset:string;revision?:string;confirm:boolean}
type Link=ModelLink|{error:string};
const invalid={error:'Paste a complete OpenFace model link.'};

/** Parse locally. The owner receives only validated model fields, never the URL. */
export function parseOpenFaceLink(raw:string,source:string):Link|null {
  const text=raw.trim();
  if(!/^https?:\/\//i.test(text))return null;
  let url:URL,base:URL;
  try{url=new URL(text);base=new URL(source);}catch{return null;}
  const official=url.hostname==='openface.co'||url.hostname==='www.openface.co';
  if(!official&&url.origin!==base.origin)return null;
  if(url.protocol!=='https:'||url.username||url.password||/[\s\\]/.test(text)||
    /\/(?:\.|%2e){1,2}(?:[/?#]|$)/i.test(text))return invalid;
  const root=base.pathname.replace(/\/+$/,'');
  if((url.origin!==base.origin&&!(official&&base.origin==='https://openface.co'&&!url.port))||
    !(url.pathname===root||url.pathname.startsWith(root+'/'))){
    return {error:'This link uses a different OpenFace catalog. Check your catalog in Settings.'};
  }
  const path=url.pathname.slice(root.length).replace(/\/$/,'');
  const params=url.searchParams;
  // OpenFace's Share button uses ?repo=model%2Fowner%2Fname&subset=…
  const repo=params.get('repo');
  if(repo?.startsWith('dataset/')||/^\/(?:api\/v1\/repos\/)?datasets?\//.test(path))
    return {error:'This is a dataset. Paste a model link instead.'};
  if(repo!==null&&(path||!repo.startsWith('model/')))return invalid;
  const repository=repo!==null?repo.slice(6):path.replace(/^\/(?:(?:api\/v1\/repos\/)?models?\/)?/,'');
  if(!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/.test(repository)||repository.includes('..'))return invalid;
  const subset=params.get('subset')??'';
  if(subset&&!/^[A-Za-z0-9_](?:[A-Za-z0-9._-]{0,78}[A-Za-z0-9_])?$/.test(subset))return invalid;
  const revisions=[...params.getAll('revision'),...params.getAll('rev')];
  const revision=revisions[0]?.toLowerCase();
  if(params.getAll('repo').length>1||params.getAll('subset').length>1||revisions.length>1||
    (revision!==undefined&&!/^[a-f0-9]{40}$/.test(revision)))return invalid;
  // Do not silently discard an unsupported version or file selector.
  const extras=[...params.keys()].filter(k=>!['repo','subset','revision','rev'].includes(k));
  if(extras.some(key=>/^(?:repo|subset|revision|rev|ref|sha|commit|version|infohash.*|part.*|file.*|hash)$/i.test(key)))return invalid;
  return {repository,subset,revision,confirm:Boolean(url.hash||extras.length)};
}

/** One exact result, scoped to the current input and configured catalog by its React key. */
export function DirectOpenFace({link,source,enabled,offline,busy,onPlan}:{
  link:Link;source:string;enabled:boolean;offline:boolean;busy:boolean;
  onPlan:(body:Record<string,unknown>)=>Promise<boolean>;
}){
  const library=useFindLibrary();
  const card=useRef<HTMLElement>(null);
  const [attempt,setAttempt]=useState(0);
  const [review,setReview]=useState<Review|null>(null);
  const [error,setError]=useState('');
  const {repository,subset,revision,confirm}='error' in link?{}:link;
  const check=offline||(enabled&&(!confirm||attempt>0));
  useEffect(()=>{
    if(!repository||!check)return;
    let active=true;
    const request_id=requestId();
    const timer=setTimeout(()=>{
      void api<Review>('desktop-openface-link',{repository,subset,revision,expected_source:source,offline,request_id})
        .then(value=>{
          if(!active)return;
          if(value.repository!==repository||value.subset!==subset||(revision&&value.revision!==revision)||
            !/^[a-f0-9]{40}$/.test(value.revision)||!/^[a-f0-9]{64}$/.test(value.selection_id)){
            setError('openface_selection_differs');return;
          }
          setReview(value);
        })
        .catch(err=>{if(active)setError(err instanceof Error?err.message:'openface_unavailable');});
    },350);
    return()=>{active=false;clearTimeout(timer);void api('desktop-openface-cancel',{request_id}).catch(()=>{});};
  },[repository,subset,revision,source,offline,check,attempt]);
  useEffect(()=>{
    // Keep keyboard focus in Find. Bring the action above the mobile navigation.
    if(!review||!card.current||document.activeElement?.id!=='sovereign-search')return;
    const bottom=document.querySelector('.sk-nav')?.getBoundingClientRect();
    const limit=bottom&&bottom.top>window.innerHeight/2?bottom.top:window.innerHeight;
    if(card.current.getBoundingClientRect().bottom>limit)card.current.scrollIntoView({block:'center'});
  },[review]);
  const saving=useSave(input=>!!review&&review.selection_id===input.selection_id&&input.expected_source===source);
  if('error' in link)return <Callout tone="warn">{link.error}</Callout>;
  const saved=review&&library.openface.get(review.selection_id);
  const retry=()=>{setError('');setAttempt(value=>value+1);};
  return <section className="sk-hub" aria-label="OpenFace model link">
    <h2 className="sk-section-title">From OpenFace</h2>
    <div className="sk-cards"><article ref={card} className="sk-card sk-result" aria-label={link.repository}>
      <div className="sk-model-head"><Monogram text={initials(link.repository.split('/')[1])}/>
        <div className="sk-model-title"><h3>{link.repository.split('/')[1]}</h3>
          <p className="sk-meta sk-wrap">{link.repository}</p>
          {review&&<LibraryNote repository={link.repository} selected={Boolean(saved)}/>}
        </div>
      </div>
      {!check?enabled?<button className="sk-btn sk-outline" disabled={busy} onClick={retry}>Check on OpenFace</button>
        :<p>Turn on OpenFace above to check this model.</p>
        :error?<><Callout tone="warn" role="alert">{openFaceError(error)}</Callout>
          {!offline&&<button className="sk-btn sk-outline" onClick={retry} disabled={busy}>Try again</button>}
          <OtherVersions repository={link.repository}/></>
        :!review?<p role="status">Checking this version…</p>
        :<>
          <p className="sk-meta sk-wrap">{offline?'Saved listing · ':''}Version {review.revision.slice(0,12)} · {bytes(review.size_bytes)}</p>
          {review.subset&&<p className="sk-wrap">{review.part_total?'Part '+review.part_index+' of '+review.part_total+' only':review.subset}</p>}
          <div className="sk-actions">{saving?saving:saved?<button className="sk-btn sk-solid" disabled={busy} onClick={()=>library.open(saved)}>Open in Library</button>
            :offline?<p>Turn off “Search saved listings only” to keep a copy.</p>
            :<button className="sk-btn sk-solid" disabled={busy} onClick={()=>void onPlan({kind:'receive',origin:'openface',selection_id:review.selection_id,expected_source:source})}>Keep a copy</button>}</div>
          <Details summary="Versions and files">
            <OtherVersions repository={link.repository}/>
            <OpenFaceReview row={review} initial={review} offline={offline} canSave={!offline} busy={busy} explainError={openFaceError}/>
          </Details>
        </>}
    </article></div>
  </section>;
}
