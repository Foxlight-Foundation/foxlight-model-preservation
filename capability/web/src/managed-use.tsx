import {causes,PlacementNotice} from './placement-failure';
import {useEffect,useRef,useState} from 'react';
import {api,bytes} from './client';
import {Callout,Row,Sheet} from './ui';

interface Receipt {copy_id:string;manifest_id:string;name:string;size_bytes:number}
interface Review {review_id:string;requires_owner_approval:boolean;model_id:string;already_ready?:boolean}
type Progress={state:'starting'|'ready'|'failed';reason?:unknown};
type State='checking'|'review'|'submitting'|'starting'|'ready'|'failed';
const messages:Record<string,string>={
  needs_vllm_gpu:'This copy needs a GPU that can run vLLM with CUDA or ROCm. No connected computer offers that right now.',
  no_compatible_worker:'None of the connected computers can run this version right now.',
  direct_operator_required:'Open Sovereign directly from Skulk to use this copy.',
  library_not_local:'Skulk can’t reach your Library. Check that its computer is online and running the latest Skulk.',
  library_host_changed:'Your Library changed. Open the model again to check this copy.',
  library_host_unreachable:'Your Library computer is offline. Reconnect it and try again.',
  model_store_host_unreachable:'Skulk can’t reach the Model Store. Reconnect its computer, then check whether the model started.',
  library_unavailable:'Reconnect your Library drive and check your storage location.',
  copy_unavailable:'Skulk couldn’t verify this saved copy for use. Open its verification details in Library.',
  placement_conflict:'Skulk couldn’t match this copy safely. Check the Model Store connection and any existing installation.',
  placement_update_required:'Update Skulk to use saved copies directly from this Library.',
  selection_changed:'This copy or its location changed. Reopen it in your Library.',
  review_expired:'This review expired. Check the copy again.',
  failed:'Skulk couldn’t start this copy. Check the failed placement in the Skulk dashboard for details.',
  unreachable:'Skulk can’t reach your Library. Reconnect its computer, then check whether the model started.',
  unknown:'Skulk hasn’t confirmed the start. Check its status before you try again.',
};

// These codes may come from another Skulk version. Never render remote text.
function failureReason(result:Progress){
  return result.state==='failed'&&typeof result.reason==='string'&&Object.hasOwn(causes,result.reason)?result.reason:'failed';
}

function startFailure(code:string){
  if(code==='library_host_unreachable')return 'unreachable';
  return Object.hasOwn(messages,code)?code:'unknown';
}

/** A review can only refer to this receipt. Only a deliberate click can place it. */
function ManagedUseSheet({copy,open,onStart,onClose,onDismiss}:{
  copy:Receipt;open:boolean;onStart:()=>void;onClose:()=>void;onDismiss:()=>void;
}){
  const [state,setState]=useState<State>('checking');
  const [review,setReview]=useState<Review>();
  const [reason,setReason]=useState('');
  const [attempt,setAttempt]=useState(0);
  const wasOpen=useRef(open);
  useEffect(()=>{
    // A background success describes the earlier start. Reopening the copy
    // must check whether that exact instance is still ready.
    const reopened=open&&!wasOpen.current;
    wasOpen.current=open;
    if(reopened&&state==='ready'){
      setReview(undefined);setState('checking');setAttempt(n=>n+1);
    }
  },[open,state]);
  useEffect(()=>{
    const abort=new AbortController();
    api<Review>('managed-use-review',{copy_id:copy.copy_id,manifest_id:copy.manifest_id},abort.signal).then(value=>{
      if(abort.signal.aborted)return;
      if(!/^[a-f0-9]{64}$/.test(value.review_id)||typeof value.requires_owner_approval!=='boolean'||typeof value.model_id!=='string')throw new Error('copy_unavailable');
      setReview(value);setState(value.already_ready===true?'ready':'review');
    }).catch((error:unknown)=>{
      if(!abort.signal.aborted){setReason(error instanceof Error?error.message:'');setState('failed');}
    });
    return ()=>abort.abort();
  },[copy.copy_id,copy.manifest_id,attempt]);

  useEffect(()=>{
    if(state!=='starting'||!review)return;
    const abort=new AbortController();
    const id=review.review_id;
    let timer:number;
    async function observe(){
      try{
        const result=await api<Progress>('managed-use-status',{review_id:id},abort.signal);
        if(abort.signal.aborted)return;
        if(result.state==='starting'){timer=window.setTimeout(observe,2000);return;}
        if(result.state==='ready'){setState('ready');return;}
        setReason(failureReason(result));setState('failed');
      }catch(error){
        if(!abort.signal.aborted){setReason(error instanceof Error?startFailure(error.message):'unknown');setState('failed');}
      }
    }
    timer=window.setTimeout(observe,1200);
    return ()=>{abort.abort();clearTimeout(timer);};
  },[state,review]);

  async function start(){
    if(!review||state!=='review')return;
    onStart();setState('submitting');
    try{
      const result=await api<Progress>('managed-use-place',{review_id:review.review_id,approve_owner_copy:review.requires_owner_approval});
      if(result.state==='ready'||result.state==='starting'){setState(result.state);return;}
      setReason(failureReason(result));setState('failed');
    }catch(error){
      const code=error instanceof Error?error.message:'';
      setReason(startFailure(code));setState('failed');
    }
  }
  const checkStatus=Boolean(review)&&['unknown','unreachable','model_store_host_unreachable'].includes(reason);
  const owner=review?.requires_owner_approval;
  const error=Object.hasOwn(causes,reason)?causes[reason]:Object.hasOwn(messages,reason)?messages[reason]:'Skulk couldn’t check this copy. Check your connection and try again.';
  const pending=state==='starting'||state==='submitting';
  function close(){
    if(!pending&&state!=='failed')onDismiss();
    onClose();
  }
  if(!open&&state==='checking')return null;
  if(!open)return <PlacementNotice name={copy.name} pending={pending} ready={state==='ready'} message={error} dismiss={onDismiss}/>;
  return <Sheet title={copy.name} kicker="Use in Skulk" back="Close model review" onClose={close}
    footer={<>
      {state==='review'&&<button className="sk-btn sk-solid" onClick={()=>void start()}>{owner?'Approve and start':'Use in Skulk'}</button>}
      {state==='failed'&&<button className="sk-btn sk-outline" onClick={()=>{
        if(checkStatus){setState('starting');return;}
        onDismiss();setReview(undefined);setState('checking');setAttempt(n=>n+1);
      }}>{checkStatus?'Check status':'Check again'}</button>}
      {state!=='review'&&<button className="sk-btn sk-solid" onClick={close}>{state==='ready'?'Done':'Close'}</button>}
    </>}>
    <Row k="Saved copy">{bytes(copy.size_bytes)} · Sovereign Library</Row>
    <div role="status">
      {state==='checking'&&<p>Checking this copy with Skulk…</p>}
      {state==='review'&&<>
        {owner&&<p>Your Library signed this copy. Approving adds it to your cluster as a custom model.</p>}
        {review?.model_id.startsWith('sovereign/')&&<Row k="Name in Skulk"><span className="sk-wrap">{review.model_id}</span></Row>}
        <p>Skulk will use your saved files. It may need space for a local copy.</p>
      </>}
      {state==='submitting'&&<p>Checking your saved files…</p>}
      {state==='starting'&&<p>Starting in Skulk… You can close this review and follow progress in Sovereign.</p>}
      {state==='ready'&&<Callout tone="ok">Ready in Skulk.</Callout>}
      {state==='failed'&&<Callout tone="warn">{error}</Callout>}
    </div>
  </Sheet>;
}

function receiptKey(copy:Receipt){return copy.copy_id+copy.manifest_id;}

/** Keep each submitted review mounted while its dialog is closed. Only status is polled. */
export function ManagedUses({active,onClose}:{active:Receipt|null;onClose:()=>void}){
  const [watching,setWatching]=useState<Receipt[]>([]);
  const current=active&&receiptKey(active);
  const receipts=active&&!watching.some(item=>receiptKey(item)===current)?[...watching,active]:watching;
  return receipts.map(copy=>{
    const key=receiptKey(copy);
    return <ManagedUseSheet key={key} copy={copy} open={key===current} onClose={onClose}
      onStart={()=>setWatching(previous=>previous.some(item=>receiptKey(item)===key)?previous:[...previous,copy])}
      onDismiss={()=>setWatching(previous=>previous.filter(item=>receiptKey(item)!==key))}/>;
  });
}
