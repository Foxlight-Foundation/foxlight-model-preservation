import type {ReactNode} from 'react';
import {Help} from './ui';

export type ExtraSource='hub'|'pirate'|'openface';

/** Keep online choices editable while saved-only search pauses their use. */
export function SourceToggles({hub,pirate,openface,openfaceSource='https://openface.co',busy,onChange,offline,onOffline,onSearchOnline,linkName,openFaceLink,children}:{
  hub:boolean;pirate:boolean;openface?:boolean;openfaceSource?:string;busy:boolean;
  onChange:(source:ExtraSource,on:boolean)=>void;offline:boolean;onOffline:(value:boolean)=>void;onSearchOnline?:()=>void;linkName?:string|null;openFaceLink?:boolean;children:ReactNode;
}) {
  const sites=[hub&&'huggingface.co',pirate&&'pirateface.co',openface&&openfaceSource].filter(Boolean).join(', ');
  let summary='Your search stays on this device.';
  if(openFaceLink&&openface&&!offline){
    summary='Only OpenFace checks this model. The link stays on this device.';
  }else if(linkName!==undefined){
    summary='This link stays on this device.';
    if(linkName&&sites&&!offline){
      summary=onSearchOnline
        ?`This link stays on this device. You can search for “${linkName}” on ${sites}.`
        :`Only “${linkName}” goes to ${sites}.`;
    }
  }else if(sites&&onSearchOnline){
    summary=offline?'Online search is paused. This path stays on this device.':`This looks like a local path. Only “Search online” sends it to ${sites}.`;
  }else if(sites){
    summary=offline?`Online search is paused. Uncheck to send your search to ${sites}.`:`Your search also goes to ${sites}.`;
  }
  return <div className="sk-find-sources">
    <div className="sk-find-options">
      <div className="sk-source-toggles" role="group" aria-label="Also search">
        <span className="sk-meta">Also search</span>
        <span className="sk-source-toggle"><label className="sk-switch"><input type="checkbox" role="switch" aria-checked={hub} checked={hub} disabled={busy} onChange={event=>onChange('hub',event.target.checked)}/><span>Hugging Face</span></label>
          <Help label="About Hugging Face search">Find any public model on Hugging Face, not only the listings saved on this device. Your search words go to huggingface.co. Sovereign still pins each model to one exact version and checks every file before keeping it.</Help></span>
        <span className="sk-source-toggle"><label className="sk-switch"><input type="checkbox" role="switch" aria-checked={pirate} checked={pirate} disabled={busy} onChange={event=>onChange('pirate',event.target.checked)}/><span>Pirate Face</span></label>
          <Help label="About Pirate Face search">Community torrents of Hugging Face models, including models Hugging Face has removed. Your search words go to pirateface.co. Sovereign checks every file against its fingerprint before keeping it.</Help></span>
        {openface!==undefined&&<span className="sk-source-toggle"><label className="sk-switch"><input type="checkbox" role="switch" aria-checked={openface} checked={openface} disabled={busy} onChange={event=>onChange('openface',event.target.checked)}/><span>OpenFace</span></label><Help label="About OpenFace search">Your search words go to {openfaceSource}. Search and metadata review do not enable downloads, peer connections, sharing or reporting.</Help></span>}
      </div>
      {children}
    </div>
    <div className="sk-search-scope">
      <span className="sk-source-toggle">
        <label className="sk-check"><input type="checkbox" checked={offline} disabled={offline&&busy} aria-describedby="sovereign-search-meta" onChange={event=>onOffline(event.target.checked)}/> Search saved listings only</label>
        <Help label="About saved listings">Search the lists already on this device, including saved Sovereign{openface!==undefined?' and OpenFace':''} results. This pauses online searches and mirror updates in Find. Your source choices stay the same.</Help>
      </span>
      <p id="sovereign-search-meta" className="sk-hint sk-wrap" role="status">{summary}</p>
      {sites&&onSearchOnline&&!offline&&<button className="sk-btn sk-outline" aria-describedby="sovereign-search-meta" disabled={busy} onClick={onSearchOnline}>Search online</button>}
    </div>
  </div>;
}
