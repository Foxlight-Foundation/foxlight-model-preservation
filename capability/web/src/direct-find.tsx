import {useEffect,useState} from 'react';
import {HubFiles} from './hub-find';
import {PirateFiles} from './pirate-find';
import {Monogram,initials} from './ui';

const REPO=/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;
const RESERVED_HF_SECTIONS=new Set(['datasets','spaces','collections','docs','settings','organizations','blog','posts','papers','tasks','pricing','enterprise']);

/** Parse a pasted Hugging Face URL, Pirate Face URL, or exact owner/model identifier. */
export function parseDirectRepository(raw:string):string|null {
  const text=raw.trim();
  if(!text||/\s/.test(text))return null;
  if(REPO.test(text)&&!text.includes('..'))return text;
  try{
    const url=new URL(text);
    const host=url.hostname.toLowerCase().replace(/^www\./,'');
    if(host==='huggingface.co'||host==='hf.co'||host==='pirateface.co'){
      const parts=url.pathname.split('/').filter(Boolean);
      const first=(parts[0]??'').toLowerCase();
      if(RESERVED_HF_SECTIONS.has(first))return null;
      const start=first==='models'||first==='model'?1:0;
      if(parts.length>=start+2){
        const candidate=`${parts[start]}/${parts[start+1]}`;
        if(REPO.test(candidate)&&!candidate.includes('..'))return candidate;
      }
    }
  }catch{return null;}
  return null;
}

/** Direct card when someone pastes a Hugging Face link or owner/model into Find. */
export function DirectFind({query,hubEnabled,pirateEnabled,swarm,busy,explainError,onEnableHub,onEnablePirate,onSwarm,onPlan}:{query:string;hubEnabled:boolean;pirateEnabled:boolean;swarm:boolean;busy:boolean;explainError:(code:string)=>string;onEnableHub:()=>Promise<boolean>;onEnablePirate:()=>Promise<boolean>;onSwarm:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>}) {
  const repository=parseDirectRepository(query);
  const [mode,setMode]=useState<null|'hub'|'pirate'>(null);
  useEffect(()=>{setMode(null);},[repository]);
  if(!repository)return null;
  const [owner,name]=repository.split('/',2);
  async function openHub(){if(!hubEnabled&&!(await onEnableHub()))return;setMode('hub');}
  async function openPirate(){if(!pirateEnabled&&!(await onEnablePirate()))return;setMode('pirate');}
  return <section className="sk-hub" aria-label="Direct model link">
    <h2 className="sk-section-title">Direct model</h2>
    <div className="sk-cards"><article className="sk-card sk-result" aria-label={`Direct ${repository}`}>
      <div className="sk-model-head"><Monogram text={initials(name)}/><div className="sk-model-title"><h3>{name}</h3><p className="sk-meta">{owner} · {repository}</p></div><span className="sk-tag">Direct link</span></div>
      {mode==='hub'?<HubFiles repository={repository} busy={busy} pirateFace={pirateEnabled} explainError={explainError} onClose={()=>setMode(null)} onPlan={onPlan} onCheckPirate={()=>void openPirate()}/>
        :mode==='pirate'?<PirateFiles result={{repository,revision:null}} swarm={swarm} busy={busy} explainError={explainError} onSwarm={onSwarm} onClose={()=>setMode(null)} onPlan={onPlan}/>
        :<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>void openHub()}>Choose files on Hugging Face</button><button className="sk-btn sk-outline" disabled={busy} onClick={()=>void openPirate()}>Check Pirate Face</button></div>}
    </article></div>
  </section>;
}
