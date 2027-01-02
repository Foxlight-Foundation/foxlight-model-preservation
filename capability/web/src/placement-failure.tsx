import {useEffect,useRef} from 'react';
import {Callout} from './ui';

/** Shared, allowlisted explanations. Never render an engine log or an unrecognized code. */
export const causes:Record<string,string>={
  unsupported_projector:'This version of llama.cpp can’t read the model’s vision projector. Update Skulk on the computer loading the model, or choose a compatible model.',
  unsupported_architecture:'This version of llama.cpp doesn’t support the model’s architecture. Update Skulk on the computer loading the model, or choose a compatible model.',
  insufficient_memory:'llama.cpp ran out of memory loading this model. Free memory or try a smaller model or context window.',
  engine_start_timeout:'llama.cpp took too long to start. Check the engine log on the computer loading the model.',
  engine_start_failed:'llama.cpp stopped while loading this model. Check its engine log on the computer loading the model.',
  placement_failed:'Skulk couldn’t place this model. Check the connected computers, compatible engines and available memory in Skulk.',
  node_unavailable:'The computer loading this model went offline. Reconnect it or choose another computer in Skulk.',
  runner_crashed:'The model runner stopped before it was ready. Check the failed placement and engine log in Skulk.',
  runner_unresponsive:'The model runner stopped responding. Check the serving computer in Skulk before trying again.',
  runner_wedged:'The GPU stopped responding. Check the serving computer in Skulk before trying again.',
  engine_install_failed:'Skulk couldn’t install the required engine. Check the engine update and disk space on the serving computer.',
  download_failed:'Skulk couldn’t stage the model files. Check the Library connection and free space on the serving computer.',
  model_trust_rejected:'Skulk blocked the model under its trust settings. Review the model’s code requirements in Skulk.',
};

/** Return guidance for a validated category or an older host with no detail. */
export function placementFailure(reason:unknown):string{
  return typeof reason==='string'&&Object.hasOwn(causes,reason)
    ?causes[reason]:'Skulk couldn’t start this copy. Check disk space and memory on the computer loading it. Look for the failed placement in the Skulk dashboard.';
}

/** Put the result in the Library's scroll area, clear of sticky navigation. */
export function PlacementNotice({name,pending,ready,message,dismiss}:{
  name:string;pending:boolean;ready:boolean;message:string;dismiss:()=>void;
}){
  const notice=useRef<HTMLDivElement>(null);
  useEffect(()=>{
    if(!pending&&!ready&&!notice.current?.closest('[inert]')){
      notice.current?.scrollIntoView({block:'center'});
    }
  },[pending,ready]);
  return <div ref={notice} className="sk-placement-notice">
    <Callout tone={pending?'info':ready?'ok':'warn'} role={pending||ready?'status':'alert'}>
      <strong className="sk-wrap">{name}</strong>
      <p>{pending?'Starting in Skulk…':ready?'Started in Skulk.':message}</p>
      {!pending&&<button className="sk-btn sk-quiet" onClick={dismiss}>Dismiss</button>}
    </Callout>
  </div>;
}
