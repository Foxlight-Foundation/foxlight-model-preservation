import {signatureSummary,type SignatureRequirements} from './signature-requirements';
import {useEffect,useState} from 'react';
import {api} from './client';
import {allSources,changeSource,type SourceKey,type Sources} from './browse-sources';
import {Callout,CopyButton,Details,Icon,Mono,Sheet,Step} from './ui';

interface RecoveryInfo extends SignatureRequirements {name:string;manifest_id:string;keys:string[];revoked_keys:string[]}

/** Disclosure before enabling external searches and public receive routes. */
export function SourceIntro({busy,managed=false,choose}:{busy:boolean;managed?:boolean;choose:(sources:Sources)=>void}){
  const [draft,setDraft]=useState<Sources|null>(null);
  function option(key:SourceKey,label:string,available=true){
    if(!draft)return null;
    return <label className="sk-check"><input type="checkbox" disabled={busy||!available} checked={draft[key]}
      onChange={event=>setDraft(changeSource(draft,key,event.target.checked))}/>{label}</label>;
  }
  return <article className="sk-card">
    <Icon name="search" size={24}/><h3>{draft?'Choose sources':'Find more models'}</h3>
    {draft?<p>Uncheck anything you don’t want. You can change these choices later.</p>
      :<p>Search Sovereign and send search words to Hugging Face, OpenFace and Pirate Face.</p>}
    {draft&&<div className="sk-list">
      <strong>Send search words to</strong>
      {option('hub-consent','Hugging Face')}
      {option('openface-source','OpenFace')}
      {option('pirate-face-consent','Pirate Face')}
      <strong>Downloads</strong>
      {option('sovereign-swarm','Sovereign peer downloads')}
      {option('openface-swarm','OpenFace peer downloads')}
      {option('pirate-face-swarm','Pirate Face downloads')}
      <strong>Find more peers</strong>
      {option('openface-tracker','OpenFace tracker',draft['openface-source']&&draft['openface-swarm'])}
      {option('pirate-face-tracker','Pirate Face tracker',draft['pirate-face-swarm'])}
    </div>}
    <p>Find refreshes Foxlight’s catalog when it’s over a day old. Your search words stay out of that request.</p>
    <p>Public peers can see {managed?'the Library computer’s':'your'} IP address. When downloading, OpenFace and Pirate Face trackers can see that address, the model and transfer progress.</p>
    <p className="sk-hint">Sharing stays off. {managed?'This changes Find for everyone using this store.':'Change sources anytime in Settings.'}</p>
    <div className="sk-actions">{draft?<><button className="sk-btn sk-solid" disabled={busy} onClick={()=>choose(draft)}>Save choices</button>
      <button className="sk-btn" disabled={busy} onClick={()=>setDraft(null)}>Back</button></>:<>
      <button className="sk-btn sk-solid" disabled={busy} onClick={()=>choose(allSources)}>Use all sources</button>
      <button className="sk-btn" disabled={busy} onClick={()=>setDraft(allSources)}>Choose sources</button></>}</div>
  </article>;
}

export function NewcomerChoices({busy,onBrowse,onRecover,onReceive,choose}:{choose?:(sources:Sources)=>void;busy:boolean;onBrowse:()=>void;onRecover:()=>void;onReceive:()=>void}) {
  return <section className="sk-start" aria-label="Start with Sovereign">
    <div className="sk-start-intro"><h2>What would you like to do?</h2><p>Keep a complete model, including its companion files and original documents. No account or Skulk needed.</p></div>
    <div className="sk-start-options">
      {choose?<SourceIntro busy={busy} choose={choose}/>: <article className="sk-card"><Icon name="search" size={24}/><h3>Find something useful</h3><p>Browse descriptions for writing, images, voice and more. Choose a model before any model files download.</p><button className="sk-btn sk-solid" disabled={busy} onClick={onBrowse}>Browse public models</button><p className="sk-hint">No account or source-file setup. This contacts Foxlight for signed listings only.</p></article>}
      <article className="sk-card"><Icon name="restore" size={24}/><h3>Recover a saved model</h3><p>Have a .foxkit file? Open it to review the model, companions and sender’s verification key. You can recover offline.</p><button className="sk-btn sk-outline" disabled={busy} onClick={onRecover}>Open a recovery kit</button></article>
      <article className="sk-card"><Icon name="send" size={24}/><h3>Receive from someone</h3><p>Have a .foxhandoff sharing file? Review the sender and connection before downloading. Opening it starts no connection.</p><button className="sk-btn sk-outline" disabled={busy} onClick={onReceive}>Open a sharing file</button></article>
    </div>
    <p className="sk-hint">Sovereign keeps and restores model files. To run a model, you’ll also need a compatible model application. Receiving never turns on sharing.</p>
  </section>;
}

/** A reusable plain-language path; no step grants trust or starts work. */
export function JourneyGuide({onClose}:{onClose:()=>void}) {
  return <Sheet kicker="Getting started" title="Your model, kept safe" back="Close getting started" onClose={onClose}>
    <Step n={1} title="Find a model"><p>In Find, search for what you want to do, such as writing or images. Pick a version your model app can open: each one says which apps it’s for.</p></Step>
    <Step n={2} title="Keep a copy"><p>Choose Keep a copy, check the size and licence, then confirm. Activity shows the download. When it’s done, the model is in your Library, and you can search it offline.</p></Step>
    <Step n={3} title="Keep it safe somewhere else"><p>In Library, Save recovery kit puts the whole model into one file (a .foxkit). Keep it on another drive, or use Back up to save it to a folder you choose. A copy on the same computer won’t help if you lose it.</p></Step>
    <Step n={4} title="Share it if you want to"><p>You can send someone a recovery kit yourself, or help others download the model from this computer. Nothing is shared unless you choose it.</p></Step>
    <Step n={5} title="Recover it on another computer"><p>Install Sovereign and open the recovery kit. Check with the person who sent it that its verification key matches, then import it. In Library, Restore files puts the model’s files in a new folder for your model app.</p><p>Sovereign doesn’t run models. It keeps and restores their files.</p></Step>
  </Sheet>;
}

/** Exact public verification information retained with a saved copy; never private keys. */
export function RecoveryGuide({copyId,onClose}:{copyId:string;onClose:()=>void}) {
  const [info,setInfo]=useState<RecoveryInfo|null>(null),[failed,setFailed]=useState(false);
  useEffect(()=>{let active=true;void api<RecoveryInfo>('desktop-copy-recovery-info',{copy_id:copyId}).then(value=>{if(active)setInfo(value);}).catch(()=>{if(active)setFailed(true);});return()=>{active=false;};},[copyId]);
  const instructions=info?[
    'Sovereign recovery instructions',info.name,
    'Install Sovereign from https://github.com/Foxlight-Foundation/foxlight-model-preservation',
    'Open recovery kit, review this exact archive and compare the full verification keys and signature requirements through a separately trusted channel.',
    `Exact archive: ${info.manifest_id}`,info.minimum_signatures?signatureSummary(info):`Required capture signatures: ${info.threshold}`,
    ...info.keys.map(key=>`${info.revoked_keys.includes(key)?'Revoked key (do not accept)':'Capture verification key'}: ${key}`),
    'These are public key identifiers, not private signing keys. They do not establish the sender’s identity by themselves.',
    'After explicit acceptance and import, open Library and choose Restore files. No original Core, registry or Skulk is required.',
    'The kit contains the complete captured model, companions, original cards and signed evidence. Restoring does not install a runtime or run model code.',
    'Keep the kit on another drive. It is not encrypted and may contain private capture details. This guide contains no model files.',
  ].join('\n\n'):'';
  return <Sheet kicker="Keep separately from your kit" title="Recovery instructions" back="Close recovery instructions" onClose={onClose}>
    {failed?<Callout tone="bad" role="alert">The saved copy’s instructions could not be read. Close this view and try again. Your files are kept; no verification keys were accepted.</Callout>:!info?<p role="status">Reading this saved copy’s verification information…</p>:<>
      <h3>{info.name}</h3><p>Save these instructions separately. A recipient must confirm the verification keys and signature requirements with you through an existing trusted conversation, rather than trusting a key merely because it arrived with the kit.</p>
      <div className="sk-actions"><CopyButton value={instructions} label="recovery instructions"/><span>Copy recovery instructions to paste into your own note or message.</span></div>
      <Details summary="Instructions to save or send"><label className="sk-field">Select and copy these instructions<textarea className="sk-input" aria-label="Recovery instructions to save or send" readOnly rows={10} value={instructions}/></label><p>You can select and copy this text even when the app cannot access your clipboard.</p></Details>
      <Step n={1} title="Open the complete kit"><p>On the recipient’s computer, install Sovereign and choose Open recovery kit. Opening it does not accept its sender or start networking.</p></Step>
      <Step n={2} title="Compare the exact copy and keys"><Details summary="Full verification information"><Mono value={info.manifest_id} label="exact archive"/>{info.minimum_signatures?<p>{signatureSummary(info)}</p>:<p>{info.threshold} capture {info.threshold===1?'signature is':'signatures are'} required.</p>}{info.keys.map(key=><Mono key={key} value={key} revoked={info.revoked_keys.includes(key)} label={info.revoked_keys.includes(key)?'revoked capture key':'capture verification key'}/>)}</Details><p>These identifiers are safe to share. They contain no private signing key. Matching them does not establish registry approval, model quality or permission to execute code.</p></Step>
      <Step n={3} title="Import, then restore"><p>After independently checking the keys and accepting this exact capture, import it. In Library, choose Restore files and open the completed folder from Activity. The model, companions and original provenance stay together without Skulk or the original registry.</p></Step>
      <Callout tone="warn">A kit is not encrypted and may contain private capture information. Send it only after reviewing what you are sharing. These instructions contain no model files and cannot recover a model without its kit.</Callout>
    </>}
  </Sheet>;
}
