import {createContext,useContext,useLayoutEffect,useRef} from 'react';
import {Icon} from './ui';

export function SearchProgress({searching,matches,stopped,stop}:{searching:boolean;matches:boolean;stopped:boolean;stop:()=>void}){
  return <span className="sk-search-slot">
    <span role="status" aria-atomic="true" className="sk-sr">{searching?(matches?'Still finding...':'Finding matches...'):stopped?'Search stopped.':''}</span>
    {searching?<span className="sk-pill sk-search-progress" data-tone="live">
      <span className="sk-spinner" aria-hidden="true"/>
      <span aria-hidden="true">{matches?'Still finding...':'Finding matches...'}</span>
      <button type="button" aria-label="Stop search" onClick={stop}><Icon name="close"/></button>
    </span>:stopped?<span className="sk-hint" aria-hidden="true">Search stopped.</span>:null}
  </span>;
}

// Measure layout before the entrance animation's six-pixel translation.
function layoutTop(card:HTMLElement){
  const transform=getComputedStyle(card).transform;
  return card.getBoundingClientRect().top-(transform==='none'?0:new DOMMatrixReadOnly(transform).m42);
}

// Capture the card nearest the reading edge before the DOM is hidden. The
// absolute offset alone is insufficient when another result has arrived above it.
export function useReadingPosition(area:string,scope:string){
  const region=useRef<HTMLDivElement>(null);
  const last=useRef<{scope:string;top:number;card?:HTMLElement;offset?:number}|undefined>(undefined);
  useLayoutEffect(()=>{
    if(area!=='find'){
      if(area==='activity')window.scrollTo(0,0);
      else last.current=undefined;
      return;
    }
    const saved=last.current;
    last.current=undefined;
    if(saved?.scope===scope){
      const card=saved.card;
      window.scrollTo(0,card?.isConnected?window.scrollY+layoutTop(card)-(saved.offset??0):saved.top);
    }
    const node=region.current;
    function remember(){
      if(!node||node.hidden)return;
      const edge=document.querySelector('header')?.getBoundingClientRect().bottom??0;
      const card=Array.from(node?.querySelectorAll<HTMLElement>('[data-find-id]')??[]).find(row=>{
        const rect=row.getBoundingClientRect();
        return rect.bottom>edge&&rect.top<window.innerHeight;
      });
      last.current={scope,top:window.scrollY,card,offset:card?layoutTop(card):undefined};
    }
    document.addEventListener('click',remember,true);
    return ()=>document.removeEventListener('click',remember,true);
  },[area,scope]);
  return region;
}

// Names and repository IDs alone never identify a saved version.
export function sameSelection(a:Record<string,unknown>,b:Record<string,unknown>){
  if(a.origin!==b.origin)return false;
  if(a.card_id)return a.card_id===b.card_id&&a.catalog_id===b.catalog_id;
  if(a.manifest)return a.manifest===b.manifest;
  if(a.selection_id)return a.selection_id===b.selection_id&&a.expected_source===b.expected_source&&!!a.indexed_model===!!b.indexed_model;
  if(!a.repository||!a.revision||a.repository!==b.repository||a.revision!==b.revision||a.infohash!==b.infohash)return false;
  return Array.isArray(a.files)&&Array.isArray(b.files)&&a.files.length>0&&
    JSON.stringify([...a.files].sort())===JSON.stringify([...b.files].sort());
}

export type SaveJob={job_id:string;state:string;copy_id:string|null;stages?:import("./stage-rings").SaveStage[]|null;stage?:string;bytes_received?:number;bytes_total?:number|null};
export type Receipt={selection:Record<string,unknown>;job:SaveJob};
export const Saves=createContext<{items:Receipt[];view:(job:SaveJob)=>void}>({items:[],view:()=>{}});

export function useSave(matches:(selection:Record<string,unknown>)=>boolean){
  const {items,view}=useContext(Saves);
  const job=items.find(item=>matches(item.selection))?.job;
  if(!job)return null;
  const done=job.state==='succeeded'&&job.copy_id;
  const current=job.stages?.find(stage=>stage.state==='active');
  const stage=current?.name??job.stage;
  const label=stage==='download'?'Downloading':stage==='sign'?'Checking and signing':stage==='store'?'Storing':
    stage==='verify'||stage==='check'?'Checking':'Saving';
  const total=current?current.total:stage==='download'?job.bytes_total:null;
  const count=current?.done??job.bytes_received;
  const percent=total&&count!=null?Math.min(100,Math.floor(100*count/total)):null;
  return <div className="sk-actions">
    {!done&&<span className="sk-meta">{job.state==='queued'?'Waiting':percent!=null?label+' · '+percent+'%':label+'…'}</span>}
    <button className="sk-btn sk-solid" onClick={()=>view(job)}>{done?'Open in Library':'View in Activity'}</button>
  </div>;
}
