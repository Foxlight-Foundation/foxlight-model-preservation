import {LibraryNote,OtherVersions,useFindLibrary} from './find-library';
import {useSave} from './find-session';
import {useEffect,useRef,useState} from 'react';
import {api} from './client';
import {HubFiles} from './hub-find';
import {PirateFiles} from './pirate-find';
import {Callout,Details,Icon,Mono,Monogram,initials} from './ui';

const REPO=/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;
const RESERVED_HF_SECTIONS=new Set(['datasets','spaces','collections','docs','settings','organizations','blog','posts','papers','tasks','pricing','enterprise']);

export interface ResolvedInput {
  kind:'huggingface'|'pirateface'|'magnet'|'torrent_file'|'ipfs'|'bucket'|'mirror'|'manifest_id'|'local_folder'|'local_file';
  normalized:string;
  display_name:string;
  repository?:string;
  revision?:string;
  file_path?:string;
  manifest_id?:string;
  already_saved?:boolean;
  matching_copy_id?:string;
  matching_copy_name?:string;
  infohash?:string;
  infohash_v2?:string;
  trackers?:string[];
  web_seeds?:string[];
  cid?:string;
  subpath?:string;
  scheme?:string;
  bucket?:string;
  prefix?:string;
  url?:string;
  local_path?:string;
  exists?:boolean;
}

/** Parse a pasted Hugging Face URL, Pirate Face URL, or exact owner/model identifier. */
export function parseDirectRepository(raw:string):string|null {
  const text=raw.trim();
  if(!text||/\s/.test(text))return null;
  if(REPO.test(text)&&!text.includes('..'))return text;
  try{
    const url=new URL(text);
    if(!['https:','http:'].includes(url.protocol)||url.username||url.password||url.port)return null;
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

/** Decide before scheduling online searches, even if the local resolver is slow or unavailable. */
export function looksLikeLocalPath(raw:string):boolean {
  const text=raw.trim();
  if(/^(?:[\\/]|~[\\/]|\.\.?[\\/]|[A-Za-z]:[\\/]|file:)/i.test(text))return true;
  if(/^(?:[a-z][a-z0-9+.-]*:\/\/|magnet:|pirateface:|sovereign:|pmf:)/i.test(text))return false;
  // A filename alone is a search term. A relative path such as models/model.gguf
  // has a directory as well as the suffix. Keep plain owner/model names searchable.
  return text.includes('\\')||/^[^/]+\/[^/]+\//.test(text)||
    /\/[^/]*\.(torrent|gguf|safetensors|bin|onnx|pt|pth|pmf|tar|zip)$/i.test(text);
}

// Keep this check in sync with require_search_terms in the owner. Run it on
// the full input before provider truncation, including links inside text.
const LINK=/\/\/|\b(?:https?|magnet|ipfs|s3|gs|r2|file|pirateface|sovereign|pmf|data|mailto):|^\/ipfs\/|(?:^|\s)[^\s/]+\.[a-z]{2,}(?::\d+)?(?:\/\S*)?[?#]/i;

function linkSearchName(text:string):string|null {
  // An OpenFace model page can suggest a name, never a download identity.
  const page=/^https:\/\/(?:www\.)?openface\.co\/(?:models?\/)?([^/?#]+\/[^/?#]+)\/?(?:[?#].*)?$/i.exec(text);
  if(page)return REPO.test(page[1])&&!page[1].includes('..')?page[1]:null;
  if(!/^https?:\/\//i.test(text)||text.includes('\\')||text.includes('/../'))return null;
  return parseDirectRepository(text);
}

/** Only known model links can offer a separate, name-only online search. */
export function findSearchInput(raw:string){
  const text=raw.trim();
  // A local file URI uses path consent. Only the path may be sent online.
  const filePath=/^file:\/\/(\/[^/?#][^?#]*)$/i.exec(text)?.[1];
  if(filePath&&!LINK.test(filePath))return {kind:'path',terms:filePath} as const;
  if(LINK.test(text))return {kind:'link',terms:linkSearchName(text)} as const;
  return {kind:looksLikeLocalPath(text)?'path':'words',terms:raw} as const;
}

function looksResolvable(raw:string):boolean {
  const text=raw.trim();
  if(!text||text.length>2048)return false;
  if(/^[0-9a-fA-F]{64}$/.test(text))return true;
  if(/^(magnet:\?|ipfs:\/\/|\/ipfs\/|s3:\/\/|r2:\/\/|gs:\/\/|https?:\/\/|pirateface:|sha256:|sovereign:manifest:|pmf:|\/|~\/|\.\.?\/|[A-Za-z]:[\\/])/i.test(text))return true;
  if(/[\\/][^\\/]*\.(torrent|gguf|safetensors|pmf)$/i.test(text))return true;
  if(parseDirectRepository(text)!==null)return true;
  return /^[^/\s]+\/[^/\s]+@[^\s]+$/.test(text);
}

const KIND_LABELS:Record<ResolvedInput['kind'],string>={
  huggingface:'Hugging Face link',
  pirateface:'Pirate Face link',
  magnet:'BitTorrent magnet',
  torrent_file:'Torrent file',
  ipfs:'IPFS reference',
  bucket:'Cloud bucket',
  mirror:'Mirror link',
  manifest_id:'Exact manifest ID',
  local_folder:'Local model folder',
  local_file:'Local model file',
};

export interface DirectMatch {hub:boolean;pirate:boolean}

/** Universal "paste anything" card when someone pastes a link, magnet, CID, manifest ID, or path into Find. */
export function DirectFind({stopped,grouped,query,hubEnabled,pirateEnabled,swarm,busy,explainError,onEnableHub,onEnablePirate,onSwarm,onPlan,onAdoptPath}:{stopped?:boolean;grouped?:DirectMatch;query:string;hubEnabled:boolean;pirateEnabled:boolean;swarm:boolean;busy:boolean;explainError:(code:string)=>string;onEnableHub:()=>Promise<boolean>;onEnablePirate:()=>Promise<boolean>;onSwarm:()=>Promise<boolean>;onPlan:(body:Record<string,unknown>)=>Promise<boolean>;onAdoptPath?:(path:string)=>void}) {
  const library=useFindLibrary();
  const trimmed=query.trim();
  const quickRepo=parseDirectRepository(trimmed);
  const [resolved,setResolved]=useState<{query:string;value:ResolvedInput}|null>(null);
  const [mode,setMode]=useState<null|'hub'|'pirate'>(null);
  const seq=useRef(0);

  useEffect(()=>{
    if(stopped)return;
    setMode(null);
    if(!looksResolvable(trimmed)){setResolved(null);return;}
    const id=++seq.current,controller=new AbortController();
    const timer=setTimeout(()=>{
      void api<ResolvedInput>('desktop-resolve-input',{query:trimmed},controller.signal)
        .then(value=>{if(seq.current===id)setResolved({query:trimmed,value});})
        .catch(()=>{if(seq.current===id)setResolved(null);});
    },quickRepo?60:180);
    return()=>{controller.abort();clearTimeout(timer);seq.current++;};
  },[trimmed,quickRepo,stopped]);

  const matchedResolved=resolved?.query===trimmed?resolved.value:null;
  const effective:ResolvedInput|null=matchedResolved??(quickRepo?{
    kind:'huggingface',
    normalized:quickRepo,
    display_name:quickRepo.split('/',2)[1]??quickRepo,
    repository:quickRepo,
  }:null);

  const saving=useSave(input=>!!effective?.manifest_id&&input.manifest===effective.manifest_id);
  if(!effective)return null;

  if((effective.kind==='huggingface'||effective.kind==='pirateface')&&effective.repository){
    const repository=effective.repository;
    const [owner,name]=repository.split('/',2);
    // hub.snapshot only accepts an exact 40-hex commit hash; named branches
    // like "main" resolve to the repository's current default revision.
    const pinnedRevision=effective.revision&&/^[0-9a-f]{40}$/i.test(effective.revision)?effective.revision.toLowerCase():null;
    async function openHub(){if(!hubEnabled&&!(await onEnableHub()))return;setMode('hub');}
    async function openPirate(){if(!pirateEnabled&&!(await onEnablePirate()))return;setMode('pirate');}
    // A late network response must never dismiss a file picker already in use.
    if(grouped&&!mode&&trimmed===repository&&!effective.revision&&!effective.file_path){
      if(grouped.hub&&grouped.pirate)return null;
      return <Details summary={'Check '+(grouped.hub?'Pirate Face':grouped.pirate?'Hugging Face':'other sources')+' directly'}>
        <div className="sk-actions">
          {!grouped.hub&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>void openHub()}>Choose files on Hugging Face</button>}
          {!grouped.pirate&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>void openPirate()}>Check Pirate Face</button>}
        </div>
      </Details>;
    }
    return <section className="sk-hub" aria-label="Direct model link">
      <h2 className="sk-section-title">Direct model</h2>
      <div className="sk-cards"><article className="sk-card sk-result" aria-label={`Direct ${repository}`}>
        <div className="sk-model-head"><Monogram text={initials(name)}/><div className="sk-model-title"><h3>{name}</h3><p className="sk-meta">{owner} · {repository}{effective.revision?` · @${effective.revision.slice(0,12)}`:''}</p></div><span className="sk-tag">{KIND_LABELS[effective.kind]}</span></div>
        <LibraryNote repository={repository}/>
        {mode==='hub'?<HubFiles repository={repository} revision={pinnedRevision} busy={busy} pirateFace={pirateEnabled} explainError={explainError} onClose={()=>setMode(null)} onPlan={onPlan} onCheckPirate={()=>void openPirate()}/>
          :mode==='pirate'?<PirateFiles result={{repository,revision:pinnedRevision}} swarm={swarm} busy={busy} explainError={explainError} onSwarm={onSwarm} onClose={()=>setMode(null)} onPlan={onPlan}/>
          :<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>void openHub()}>Choose files on Hugging Face</button><button className="sk-btn sk-outline" disabled={busy} onClick={()=>void openPirate()}>Check Pirate Face</button></div>}
      </article></div>
    </section>;
  }

  if(effective.kind==='manifest_id'&&effective.manifest_id){
    const manifest=effective.manifest_id;
    const saved=library.manifests.get(manifest);
    const copyId=saved?.copy_id??(effective.already_saved?effective.matching_copy_id:null);
    return <section className="sk-hub" aria-label="Direct manifest identity">
      <h2 className="sk-section-title">Exact archive identity</h2>
      <div className="sk-cards"><article className="sk-card sk-result" aria-label={`Manifest ${manifest.slice(0,12)}`}>
        <div className="sk-model-head"><Monogram text="ID"/><div className="sk-model-title"><h3>{effective.matching_copy_name??effective.display_name}</h3><p className="sk-meta">{copyId?'Already safeguarded in your Library':'Look up this exact verified copy across community mirrors'}</p></div><span className="sk-tag">{KIND_LABELS.manifest_id}</span></div>
        <Mono value={manifest} label="manifest identity"/>
        <div className="sk-actions">
          {saving?saving:copyId?<button className="sk-btn sk-solid" disabled={busy} onClick={()=>library.open({copy_id:copyId,manifest_id:manifest})}>Open in Library</button>
            :<button className="sk-btn sk-solid" disabled={busy} onClick={()=>void onPlan({kind:'receive',origin:'mirror',manifest})}><Icon name="download"/>Fetch from community mirrors</button>}
        </div>
        {copyId&&<Details summary="Versions and files"><OtherVersions repository={saved?.details?.repository}/></Details>}
      </article></div>
    </section>;
  }

  if((effective.kind==='local_folder'||effective.kind==='local_file')&&effective.local_path){
    const localPath=effective.local_path;
    return <section className="sk-hub" aria-label="Local model path">
      <h2 className="sk-section-title">Local path on this computer</h2>
      <div className="sk-cards"><article className="sk-card sk-result" aria-label={effective.display_name}>
        <div className="sk-model-head"><Monogram text={initials(effective.display_name)}/><div className="sk-model-title"><h3>{effective.display_name}</h3><p className="sk-meta">{localPath}</p></div><span className="sk-tag">{KIND_LABELS[effective.kind]}</span></div>
        {effective.exists===false?<Callout tone="warn">That path was not found as a regular folder or file on this computer. Check the path and try again.</Callout>
          :<div className="sk-actions">{onAdoptPath&&<button className="sk-btn sk-solid" disabled={busy} onClick={()=>onAdoptPath(localPath)}><Icon name="folder"/>Inspect &amp; add without re-downloading</button>}</div>}
      </article></div>
    </section>;
  }

  return <section className="sk-hub" aria-label="Recognized model reference">
    <h2 className="sk-section-title">Recognized reference</h2>
    <div className="sk-cards"><article className="sk-card sk-result" aria-label={effective.display_name}>
      <div className="sk-model-head"><Monogram text={initials(effective.display_name)}/><div className="sk-model-title"><h3>{effective.display_name}</h3><p className="sk-meta">{effective.normalized}</p></div><span className="sk-tag">{KIND_LABELS[effective.kind]}</span></div>
      {effective.infohash&&<Mono value={effective.infohash} label="BitTorrent v1 infohash"/>}
      {effective.infohash_v2&&<Mono value={effective.infohash_v2} label="BitTorrent v2 infohash"/>}
      {effective.cid&&<Mono value={effective.cid} label="IPFS CID"/>}
      <p className="sk-hint">
        {effective.kind==='magnet'||effective.kind==='torrent_file'
          ?'Sovereign requires exact file SHA-256 verification before keeping torrent weights. Search by model name or paste a Pirate Face or Hugging Face link to save with verified hashes.'
          :effective.kind==='ipfs'
            ?'IPFS reference parsed and verified as a valid CID. Direct IPFS fetch and CAR bridge support are next on the roadmap; use a signed peer source or sharing file in the meantime.'
            :effective.kind==='bucket'
              ?'Cloud bucket reference recognized. Configure community bucket storage in Sharing, or open a signed sharing file / mirror card for this bucket.'
              :'Community mirror URL recognized. Open a signed sharing file or follow a signed source to verify this mirror before downloading weights.'}
      </p>
    </article></div>
  </section>;
}
