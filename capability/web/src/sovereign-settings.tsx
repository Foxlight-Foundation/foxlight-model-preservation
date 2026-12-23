import {useEffect,useState,type ReactNode} from 'react';
import {api,bytes} from './client';
import {rediscoverHeld} from './held-find';
import {HubToken} from './hub-find';
import {OpenFaceSourceSetting} from './openface-find';
import {LibraryLocation,type LibraryState} from './library-location';
import {Callout,Icon,Mono,Pill,Row} from './ui';

export interface SoftwareInfo {channel:string;label:string;tag?:string|null;core_version?:string;library_version?:string|null;update_command?:string|null}
export interface SettingsPage {skulk_access?:boolean;skulk_start?:boolean;openface_swarm?:boolean;openface_tracker?:boolean;pirate_face_tracker?:boolean;openface_discovery?:boolean;openface_search?:boolean;openface_source?:string;openface_source_error?:boolean;library?:LibraryState;software?:SoftwareInfo;hub_search?:boolean;hub_token?:string|null;pirate_face_search?:boolean;pirate_face_swarm?:boolean;sovereign_swarm?:boolean}

interface UpdateCheckResult {
  installed:SoftwareInfo;
  status:'up_to_date'|'update_available'|'unknown';
  latest?:{tag:string;label:string;release_url:string;published_at?:string|null;asset?:{name:string;url:string;size_bytes?:number|null;sha256?:string|null}|null}|null;
}

interface StartAtSignInState {supported:boolean;enabled:boolean;requiresApproval?:boolean}
interface StartAtSignInBridge {postMessage:(body:Record<string,unknown>)=>Promise<StartAtSignInState>}

function startAtSignInBridge():StartAtSignInBridge|undefined {
  return (window as unknown as {webkit?:{messageHandlers?:{startAtSignIn?:StartAtSignInBridge}}}).webkit?.messageHandlers?.startAtSignIn;
}

/** One choice with its plain explanation, current state and a single switch. */
function Choice({title,on,label,busy,children,explainError,onChange}:{title:string;on:boolean;label?:string;busy:boolean;children:ReactNode;explainError:(code:string)=>string;onChange:(next:boolean)=>Promise<void>}) {
  const [working,setWorking]=useState(false),[error,setError]=useState('');
  async function change(next:boolean){setWorking(true);setError('');try{await onChange(next);}catch(err){setError(err instanceof Error?err.message:'host_unavailable');}finally{setWorking(false);}}
  return <article className="sk-card sk-setting" aria-label={title}>
    <div className="sk-model-head"><div className="sk-model-title"><h3>{title}</h3></div><label className="sk-switch"><input type="checkbox" role="switch" aria-label={title} aria-checked={on} checked={on} disabled={busy||working} onChange={event=>void change(event.target.checked)}/><span>{label??(on?'On':'Off')}</span></label></div>
    {children}
    {error&&<Callout tone="bad" role="alert">Your choice wasn’t saved. {explainError(error)}</Callout>}
  </article>;
}

/** Optional per-user login-item toggle provided only by native Mac, Windows and Linux apps. */
function StartAtSignInSetting({busy,explainError}:{busy:boolean;explainError:(code:string)=>string}) {
  const [state,setState]=useState<StartAtSignInState|null>(null);
  useEffect(()=>{
    const bridge=startAtSignInBridge();
    if(!bridge)return;
    let active=true;
    const refresh=()=>bridge.postMessage({}).then(result=>{if(active&&result&&result.supported)setState(result);}).catch(()=>{});
    void refresh();
    const onFocus=()=>{if(document.visibilityState!=='hidden')void refresh();};
    window.addEventListener('focus',onFocus);
    document.addEventListener('visibilitychange',onFocus);
    return()=>{active=false;window.removeEventListener('focus',onFocus);document.removeEventListener('visibilitychange',onFocus);};
  },[]);
  if(!state?.supported)return null;
  async function toggle(next:boolean){
    const bridge=startAtSignInBridge();
    if(!bridge)throw new Error('host_unavailable');
    const updated=await bridge.postMessage({enabled:next});
    if(updated&&updated.supported)setState(updated);
  }
  const explainNative=(code:string)=>/^[a-z0-9_]+$/.test(code)?explainError(code):code;
  const pending=Boolean(state.requiresApproval&&!state.enabled);
  return <Choice title="Start Sovereign when I sign in" on={Boolean(state.enabled||state.requiresApproval)} label={pending?'Pending approval':undefined} busy={busy} explainError={explainNative} onChange={toggle}>
    <p>Opens Sovereign quietly in your menu bar or system tray when you sign in, so any sharing you turned on resumes without reopening the window. Turning this on starts no download or sharing by itself.</p>
    {state.requiresApproval&&<Callout tone="info">Allow Sovereign under System Settings → General → Login Items to finish turning this on, or turn this off to cancel.</Callout>}
  </Choice>;
}

/** Explicit, on-demand release check; never contacts GitHub automatically on startup. */
function UpdatesSetting({software,busy,explainError}:{software?:SoftwareInfo;busy:boolean;explainError:(code:string)=>string}) {
  const [checking,setChecking]=useState(false),[error,setError]=useState(''),[result,setResult]=useState<UpdateCheckResult|null>(null);
  async function check(){
    setChecking(true);setError('');
    try{setResult(await api<UpdateCheckResult>('desktop-update-check',{}));}
    catch(err){setError(err instanceof Error?err.message:'update_check_unavailable');}
    finally{setChecking(false);}
  }
  const current=result?.installed??software;
  const latest=result?.latest;
  const published=latest?.published_at?new Date(latest.published_at).toLocaleDateString():null;
  const pillTone=result?.status==='update_available'?'info':result?.status==='unknown'?'muted':'ok';
  const pillText=result?.status==='update_available'?'Update available':result?.status==='unknown'?'Latest published':'Up to date';
  return <article className="sk-card sk-setting" aria-label="Software updates">
    <div className="sk-model-head">
      <div className="sk-model-title">
        <h3>{current?.label??'Sovereign'}</h3>
        {current?.core_version&&<p className="sk-hint">Core {current.core_version}{current.library_version?` · Library ${current.library_version}`:''}</p>}
      </div>
      {result&&<Pill tone={pillTone}>{pillText}</Pill>}
    </div>
    <p>Contacts GitHub Releases (api.github.com) only when you click Check for updates. Nothing is downloaded automatically.</p>
    <div className="sk-actions">
      <button className="sk-btn sk-outline" disabled={busy||checking} onClick={()=>void check()}>{checking?'Checking…':'Check for updates'}</button>
      {latest&&<a className="sk-btn sk-outline" href={latest.release_url} target="_blank" rel="noopener noreferrer">{result?.status==='update_available'?`Open ${latest.label}`:'View release'}</a>}
      {result?.status==='update_available'&&latest?.asset?.url&&<a className="sk-btn sk-solid" href={latest.asset.url} target="_blank" rel="noopener noreferrer">Download {latest.asset.name}{latest.asset.size_bytes?` · ${bytes(latest.asset.size_bytes)}`:''}</a>}
    </div>
    {result?.status==='update_available'&&latest&&<div className="sk-pad">
      <p><strong>{latest.label}</strong> ({latest.tag}){published?` · published ${published}`:''}.</p>
      {latest.asset?.sha256&&<Row k={`${latest.asset.name} SHA-256`}><Mono value={latest.asset.sha256} label={`${latest.asset.name} SHA-256`}/></Row>}
      {current?.update_command&&<Row k="Update via terminal"><Mono value={current.update_command} label="package manager update command"/></Row>}
    </div>}
    {result?.status==='unknown'&&latest&&<p className="sk-hint">Latest published release is {latest.label} ({latest.tag}). This copy isn’t from a tagged desktop build, so compare versions on the release page.</p>}
    {result?.status==='up_to_date'&&<p className="sk-hint">You have the latest published release for this channel.</p>}
    {error&&<Callout tone="bad" role="alert">Could not check for updates. {explainError(error)}</Callout>}
  </article>;
}

/** Every setting in one place: storage, search sources and privacy, sharing and appearance. */
export function SovereignSettings({page,busy,theme,registryFingerprint,backups,explainError,onToggleTheme,onSharing,onChange}:{page:SettingsPage|undefined;busy:boolean;theme:string;registryFingerprint?:string|null;backups:ReactNode;explainError:(code:string)=>string;onToggleTheme:()=>void;onSharing:()=>void;onChange:()=>Promise<void>}) {
  async function set(action:string,enabled:boolean){
    await api(action,{enabled});
    await onChange();
  }
  return <section aria-label="Settings">
    <div className="sk-page-head"><div><h1>Settings</h1><p>Where Sovereign keeps your models, where it looks for them and what it shares. Nothing here starts a download or sharing by itself.</p></div></div>

    <h2 className="sk-section-title" id="settings-storage">Storage</h2>
    <LibraryLocation library={page?.library} busy={busy} onChange={onChange}/>
    {backups}

    <h2 className="sk-section-title" id="settings-sources">Search sources and privacy</h2>
    <p className="sk-hint sk-pad">When you open Find, Sovereign refreshes listings older than 24 hours from registry.foxlight.ai. Searching that catalog stays on this device. Downloads contact the model’s host and its public CDNs, which can see your address and the files requested. Finding models community mirrors keep reads their signed lists; those mirrors can see your address, and your search words stay on this device.</p>
    <div className="sk-cards">
      <Choice title="Search Hugging Face" on={Boolean(page?.hub_search)} busy={busy} explainError={explainError} onChange={next=>set('desktop-hub-consent',next)}>
        <p>Find any public model on Hugging Face, not only saved listings. Find sends your search words to huggingface.co and checks file options for nearby results there.</p>
      </Choice>
      <article className="sk-card sk-setting" aria-label="Hugging Face access token"><div className="sk-model-head"><div className="sk-model-title"><h3>Hugging Face access token</h3></div><Pill tone={page?.hub_token?'ok':'muted'}>{page?.hub_token?'Added':'None'}</Pill></div><HubToken user={page?.hub_token??null} busy={busy} explainError={explainError} onChange={onChange}/></article>
      <Choice title="Search Pirate Face" on={Boolean(page?.pirate_face_search)} busy={busy} explainError={explainError} onChange={next=>set('desktop-pirate-face-consent',next)}>
        <p>Find community torrents of Hugging Face models, including models Hugging Face has removed. Find sends your search words to pirateface.co and checks file options for nearby results there.</p>
      </Choice>
      {page?.openface_discovery===true&&<OpenFaceSourceSetting source={page.openface_source??'https://openface.co'} enabled={Boolean(page.openface_search)} invalid={Boolean(page.openface_source_error)} busy={busy} onChange={onChange} explainError={explainError}/>}
      <PeerChoices page={page} busy={busy} explainError={explainError} onChange={onChange}/>
    </div>
    <p className="sk-hint sk-pad">Saving or restoring a model never runs it or grants permission to execute repository code, and receiving never starts sharing.</p>
    {registryFingerprint&&<Row k="Foxlight registry root fingerprint"><Mono value={registryFingerprint} label="registry root fingerprint"/></Row>}

    {typeof page?.skulk_start==='boolean'&&<>
      <h2 className="sk-section-title">Skulk</h2>
      <Choice title="Start Skulk when I use a model" on={page.skulk_start} busy={busy} explainError={explainError} onChange={next=>set('desktop-skulk-permission',next)}>
        <p>When you choose Use this model, Sovereign can start Skulk and join your configured cluster. Turning this off makes Sovereign ask next time. It won’t stop a running Skulk.</p>
      </Choice>
    </>}

    <h2 className="sk-section-title" id="settings-sharing">Sharing</h2>
    <div className="sk-cards">
      <article className="sk-card"><p><strong>Help keep models available</strong>, its licences, upload limits, public address and cloud storage live together under Sharing.</p><div className="sk-actions"><button className="sk-btn sk-outline" onClick={onSharing}><Icon name="share"/>Open sharing settings</button></div></article>
      {page?.skulk_access&&<article className="sk-card sk-setting"><h3>Skulk Library access</h3>
        <p>Disconnect to stop Skulk reading your Library. Models already running will keep running.</p>
        <DisconnectLibrary onChange={onChange} busy={busy}/></article>}
      <StartAtSignInSetting busy={busy} explainError={explainError}/>
    </div>

    <h2 className="sk-section-title" id="settings-updates">Updates</h2>
    <UpdatesSetting software={page?.software} busy={busy} explainError={explainError}/>

    <h2 className="sk-section-title" id="settings-appearance">Appearance</h2>
    <article className="sk-card sk-setting" aria-label="Theme"><div className="sk-model-head"><div className="sk-model-title"><h3>Theme</h3></div><Pill tone="muted">{theme==='night'?'Dark':'Light'}</Pill></div><div className="sk-actions"><button className="sk-btn sk-outline" onClick={onToggleTheme}><Icon name={theme==='night'?'sun':'moon'}/>{theme==='night'?'Use the light theme':'Use the dark theme'}</button></div></article>
  </section>;
}


/** A peer permission can always be withdrawn on the surface that requested it. */
export function PeerChoices({page,busy,explainError,onChange}:{page:SettingsPage|undefined;busy:boolean;explainError:(code:string)=>string;onChange:()=>Promise<void>}){
  const separatePeers=typeof page?.sovereign_swarm==='boolean';
  async function set(action:string,enabled:boolean){
    await api(action,{enabled});
    if(enabled&&action===(separatePeers?'desktop-sovereign-swarm':'desktop-pirate-face-swarm'))rediscoverHeld();
    await onChange();
  }
  return <>
      {typeof page?.openface_swarm==='boolean'&&<Choice title="OpenFace peer downloads" on={page.openface_swarm} busy={busy} explainError={explainError} onChange={next=>set('desktop-openface-swarm',next)}>
        <p>Let Sovereign download matching files from OpenFace peers. Public peers can see this computer’s address. This doesn’t turn on sharing.</p>
      </Choice>}
      {typeof page?.openface_tracker==='boolean'&&(page.openface_tracker||(page.openface_swarm&&page.openface_search&&page.openface_source==='https://openface.co'))&&
        <Choice title="Ask OpenFace for more peers" on={page.openface_tracker} busy={busy} explainError={explainError} onChange={next=>set('desktop-openface-tracker',next)}>
          <p>OpenFace’s tracker can help find a copy. It sees the downloading computer’s IP address, which model you want and transfer progress. This doesn’t turn on sharing.</p>
        </Choice>}
      {separatePeers&&<Choice title="Sovereign peer downloads" on={Boolean(page?.sovereign_swarm)} busy={busy} explainError={explainError} onChange={next=>set('desktop-sovereign-swarm',next)}>
        <p>Find copies listed by computers on Sovereign and download matching files from them. Looking for listings and downloading files both show this computer’s address to public BitTorrent peers. This never turns on sharing.</p>
      </Choice>}
      <Choice title={separatePeers?'Pirate Face downloads':'Swarm downloads'} on={Boolean(page?.pirate_face_swarm)} busy={busy} explainError={explainError} onChange={next=>set('desktop-pirate-face-swarm',next)}>
        <p>Download from Pirate Face peers or its file server. They can see the downloading computer’s IP address and which model you want. This doesn’t turn on sharing.</p>
      </Choice>
      {typeof page?.pirate_face_tracker==='boolean'&&(page.pirate_face_swarm||page.pirate_face_tracker)&&
        <Choice title="Ask Pirate Face for more peers" on={page.pirate_face_tracker} busy={busy} explainError={explainError} onChange={next=>set('desktop-pirate-face-tracker',next)}>
          <p>Pirate Face’s tracker can help find a copy. It sees the downloading computer’s IP address, which model you want and transfer progress. This doesn’t turn on sharing.</p>
        </Choice>}
  </>;
}

function DisconnectLibrary({onChange,busy}:{onChange:()=>Promise<void>;busy:boolean}){
  const [failed,setFailed]=useState(false),[saving,setSaving]=useState(false);
  async function disconnect(){
    setSaving(true);setFailed(false);
    try{await api('desktop-skulk-access',{enabled:false});await onChange();}
    catch{setFailed(true);}finally{setSaving(false);}
  }
  return <>{failed&&<Callout tone="bad" role="alert">Couldn’t confirm the change. Try again.</Callout>}
    <button className="sk-btn sk-outline" disabled={busy||saving} onClick={()=>void disconnect()}>Disconnect Skulk</button></>;
}
