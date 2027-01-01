import {signatureSummary,type SignatureRequirements} from './signature-requirements';
import {FindTools} from './find-tools';
import {sameSelection,Saves,SearchProgress,useReadingPosition,type Receipt,type SaveJob} from './find-session';
import {distinct,useContinuation} from './continuation';
import {selectedPrecision} from './quantization';
import {ManagedUseSheet} from './managed-use';
import {saveSources,type Sources} from './browse-sources';
import {AdapterNote,adapterFiles,needsAdapterCheck,reviewPaths,useAdapterIndex} from './adapters';
import {FindLibrary,existingSelection,useOpenedCopy,type LibraryTarget} from './find-library';
import {TermsAcceptance,acceptedTerms,termsPending,type TermsReview} from './terms';
import {useCallback,useEffect,useRef,useState,type ReactNode} from 'react';
import {SovereignBrand} from './brand';
import {api,requestId,bytes,desktopUploadStatus,errorText,sendRest,type Location,type Upload} from './client';
import {SovereignSharing} from './sovereign-sharing';
import {SovereignBackups} from './sovereign-backups';
import {LibraryLocationSummary,type LibraryState,libraryError} from './library-location';
import {PeerChoices,SovereignSettings} from './sovereign-settings';
import {SovereignSources} from './sovereign-sources';
import {JourneyGuide,NewcomerChoices,RecoveryGuide,SourceIntro} from './sovereign-guide';
import {WorkingSpaceReview,insufficientWorkingSpace} from './space-review';
import {CatalogModels,type CatalogListing} from './catalog-models';
import {NetworkFind,type NetworkPage} from './network-find';
import {openFaceError} from './openface-find';
import {DirectOpenFace,parseOpenFaceLink} from './openface-link';
import {rediscoverHeld} from './held-find';
import {DirectFind,type DirectMatch,findSearchInput} from './direct-find';
import {AdoptLocalSheet} from './adopt-local';
import {BridgeMirrorSection,RuntimeHandoffSheet} from './phase2-bridge';
import {CollectionPlannerSheet,PortableDriveSheet} from './phase3-mission';
import {RemoveCopy} from './remove-copy';
import {DownloadProgress} from './download-progress';
import {StageRings,type SaveStage} from './stage-rings';
import {SourceToggles} from './source-toggles';
import {ModelInformation,PurposeFilter,type ModelDetails} from './model-info';
import {Callout,Consent,CopyButton,Details,Empty,Help,Icon,Label,Loading,Monogram,Mono,PageBanner,Pill,Progress,Row,Sheet,SheetHost,Step,initials,useSheetOpen,useTheme} from './ui';
import {NoticesLink} from './notices';
import {KeepAvailableAsk,type KeepAsk} from './keep-available-ask';

type Area='find'|'library'|'activity'|'settings'|'sharing';
interface Capture {saved_selection?:{openface?:string;files?:string;catalog_id?:string;card_id?:string};details?:ModelDetails;copy_id:string;manifest_id:string;name:string;size_bytes:number;member_count:number}

function SavedModelActions({copy,onFind,onUse,adapter,busy}:{copy:Capture;adapter:boolean;busy:boolean;onFind:(name:string)=>void;onUse:()=>void}){
  const details=copy.details;
  const name=[adapter?null:details?.base_model,details?.repository].find(value=>
    value&&/^(?:[a-z0-9][a-z0-9_.-]*\/)?[a-z0-9][a-z0-9_.-]{0,199}$/i.test(value))?.split('/').at(-1)?.replace(/[-_.](?:bf16|fp16|fp32|fp8|[248]bit)$/i,'');
  const base=details?.base_model;
  return <div className="sk-saved-primary">
    {adapter&&base&&<button className="sk-btn sk-solid" onClick={()=>onFind(base)}>Find base model</button>}
    {!adapter&&!details?.draft_only&&<button className="sk-btn sk-solid" disabled={busy} onClick={onUse}><Icon name="restore"/>Use this model</button>}
    {name&&<button className="sk-btn sk-outline" onClick={()=>onFind(name)}>Find other versions</button>}
  </div>;
}

interface JobSources {openface_files?:number;origin_files:number;mirror_files:number;swarm_files?:number;sovereign_files?:number;pirateface_files?:number;local_files?:number;mirrors:string[]}
interface LocalJob {can_resume?:boolean;sources?:JobSources|null;temporary_sharing_files?:boolean;sharing?:{running:boolean;http_port:number|null;handoff_ready:boolean};job_id:string;kind:string;state:string;stage?:string;name:string;error_code:string|null;output:string|null;copy_id:string|null;receipt?:Record<string,unknown>|null;bytes_received?:number;bytes_reused?:number;bytes_total?:number|null;bytes_done?:number|null;stages?:SaveStage[]|null}
interface LocalPage {openface_links?:boolean;skulk_start?:boolean;openface_swarm?:boolean;openface_tracker?:boolean;pirate_face_tracker?:boolean;source_choice_pending?:boolean;openface_discovery?:boolean;openface_search?:boolean;openface_source?:string;openface_source_error?:boolean;keep_available_ask?:boolean;library?:LibraryState;pirate_face_search?:boolean;pirate_face_swarm?:boolean;sovereign_swarm?:boolean;hub_search?:boolean;hub_token?:string|null;copy_count?:number;copies_next_offset?:number|null;next_offset?:number|null;active_count?:number;uploads?:{upload_id:string;size_bytes:number;offset:number;complete:boolean}[];host_kind:'sovereign';copies:Capture[];jobs:LocalJob[]}
interface Results {matching_total?:number;ready_total?:number;catalog_id:string|null;results:CatalogListing[];total:number;next_offset:number|null;anchor_sha256?:string}
// New results are sorted back into the list. Keep the control in place and
// offer a jump to the first new card, even when it ranked above this page.
function FindPager({network,registry,loading,load,registryFailed}:{network?:NetworkPage;registry:Results|null;loading:boolean;registryFailed:boolean;load:()=>void}){
  const pager=useRef<HTMLDivElement>(null);
  const before=useRef<{counts:Map<string,number>;versions:number}|null>(null);
  const [notice,setNotice]=useState<{text:string;first?:string;updated?:boolean}|null>(null);
  const [paging,setPaging]=useState(false);
  const busy=loading||Boolean(network?.loading);
  const versions=(network?.versions??0)+(registry?.results.length??0);
  const canLoad=registry?.next_offset!=null||Boolean(network?.load);
  function cards(){
    return Array.from(pager.current?.parentElement?.querySelectorAll<HTMLElement>('article[data-find-id]')??[])
      // Related models follow the pager. Collapsed details may still have layout boxes.
      .filter(card=>Boolean(card.compareDocumentPosition(pager.current!)&Node.DOCUMENT_POSITION_FOLLOWING));
  }
  function more(){
    if(busy||before.current)return;
    before.current={counts:new Map(cards().map(card=>[card.dataset.findId!,Number(card.dataset.findCount)])),versions};
    setPaging(true);setNotice(null);
    if(registry?.next_offset!=null)load();
    network?.load?.();
  }
  useEffect(()=>{
    if(busy||!before.current)return;
    const previous=before.current;
    before.current=null;setPaging(false);
    const current=cards();
    const added=current.filter(card=>!previous.counts.has(card.dataset.findId!));
    const updated=current.filter(card=>Number(card.dataset.findCount)>(previous.counts.get(card.dataset.findId!)??Infinity));
    const first=added[0]??updated[0];
    const messages:string[]=[];
    if(added.length)messages.push(added.length===1?'Added 1 model.':`Added ${added.length} models.`);
    if(updated.length)messages.push(updated.length===1?'Updated 1 existing model.':`Updated ${updated.length} existing models.`);
    if(registryFailed||network?.failed)messages.push('Couldn’t load more models. Try again.');
    else if(!first&&versions>previous.versions)messages.push('Additional listings matched existing or related models.');
    else if(!first&&canLoad)messages.push('No new models in this batch.');
    if(!canLoad&&!registryFailed&&!network?.failed)messages.push('You’ve reached the end of the results.');
    setNotice({text:messages.join(' '),first:first?.dataset.findId,updated:!added.length});
  },[busy,versions,network?.failed,registryFailed,canLoad]);
  function jump(){
    const card=cards().find(item=>item.dataset.findId===notice?.first);
    if(!card)return;
    const heading=card.querySelector<HTMLElement>('h2,h3')??card;
    heading.tabIndex=-1;
    heading.focus({preventScroll:true});
    card.scrollIntoView({block:'center'});
  }
  return <div className="sk-pager sk-find-pager" ref={pager}>
    {notice&&<span className="sk-hint" role="status">{notice.text}</span>}
    {notice?.first&&<button className="sk-btn sk-quiet" onClick={jump}>{notice.updated?'Show updated models':'Show new models'}</button>}
    {paging&&busy?<Loading label="Loading more models…"/>:
      canLoad&&<button className="sk-btn sk-outline" disabled={busy} onClick={more}>More models</button>}
  </div>;
}
interface CopyResults {results:Capture[];total:number;stored_total:number;next_offset:number|null}
/** Read the first `pages` batches of a paged search, in order, as one list.
 *  A model that shifted into the next batch between reads is listed once, and
 *  if the listings themselves were replaced partway (`source` changed), the
 *  read starts over so every card belongs to the catalog its review will use. */
async function throughPages<R,T extends {results:R[];next_offset:number|null}>(read:(offset:number)=>Promise<T>,pages:number,key:(item:R)=>string,source:(value:T)=>unknown=()=>null,previous?:T):Promise<T>{
  for(let attempt=0;;attempt++){
    // Append from the last cursor on a deliberate More request. A changed
    // catalog still forces a full restart, as do background refreshes.
    const append=attempt===0&&previous!=null;
    let value=append?previous:await read(0);const first=source(value),results=[...value.results],seen=new Set(results.map(key));let mixed=false;
    for(let page=append?pages-1:1;page<pages&&value.next_offset!=null;page++){value=await read(value.next_offset);if(source(value)!==first){mixed=true;break;}for(const item of value.results)if(!seen.has(key(item))){seen.add(key(item));results.push(item);}}
    if(!mixed)return {...value,results};
    if(attempt>=2)throw new Error('catalog_changed');
  }
}
interface Review extends Partial<SignatureRequirements> {alternate_bytes?:number;selection?:Record<string,unknown>;adapter?:boolean;selectedPrecision?:string;location_id?:string;origin?:string;origin_only?:boolean;archiveRequest?:Record<string,unknown>;peer_sources?:('sovereign'|'pirateface'|'openface')[];required_free_bytes?:number;free_bytes?:number;destination_label?:string;destination_path?:string;same_filesystem?:boolean;file_count?:number;projector_included?:boolean;details?:ModelDetails;revoked_keys?:string[];plan_id:string;kind:string;name:string;manifest_id?:string;card_id?:string;terms?:TermsReview;size_bytes:number;member_count?:number;members?:string[];keys?:string[];historical?:boolean;expires_at:number}
/** Who a reviewed save comes from: community mirrors, or computers sharing it over BitTorrent. */
const keptFrom=(details:{mirrors?:string[];computers?:number}|undefined):string=>{
  if(details?.mirrors?.length)return `community mirrors (${details.mirrors.join(', ')})`;
  const computers=details?.computers??0;
  return computers>0?`${computers} ${computers===1?'computer':'computers'} sharing it over BitTorrent`:'community mirrors (unnamed)';
};
/** Where a finished save's files came from, in plain words. */
const savedFrom=(sources:JobSources):string=>{
  if(sources.local_files&&!sources.origin_files&&!sources.mirror_files&&!sources.swarm_files)return 'Added from local folder';
  const hosts=sources.mirrors.length?` (${sources.mirrors.join(', ')})`:'';
  const swarm=sources.swarm_files??0;
  const parts=[
    sources.origin_files>0&&'Hugging Face',
    sources.mirror_files>0&&`community mirrors${hosts}`,
    (sources.sovereign_files??0)>0&&'Sovereign peers',
    (sources.openface_files??0)>0&&'OpenFace peers',
    (sources.pirateface_files??0)>0&&'Pirate Face peers',
    swarm>(sources.sovereign_files??0)+(sources.openface_files??0)+(sources.pirateface_files??0)&&'community swarm',
  ].filter((item):item is string=>Boolean(item));
  if(parts.length===0)return 'From Hugging Face';
  if(parts.length===1)return `From ${parts[0]}`;
  const total=sources.origin_files+sources.mirror_files+swarm;
  const fallback=sources.mirror_files+swarm;
  return `From ${parts.join(' and ')}: ${fallback} of ${total} files`;
};
const running=(job:LocalJob)=>['queued','running'].includes(job.state);
/** Clicking Keep a copy is the confirmation; only an imported kit or an old selection needs its own. */
const needsConfirmation=(review:Review)=>review.kind==='kit_import'||(review.kind==='receive'&&Boolean(review.historical));
const kinds:Record<string,string>={catalog_refresh:'Update public model listings',source_refresh:'Update source listings',source_metadata:'Get signed model details',source_receive:'Keep a copy from a source',receive:'Keep a copy',kit_export:'Save recovery kit',backup:'Back up recovery kit',publish:'Prepare public copy',share:'Share public model',restore:'Restore files',kit_import:'Import recovery kit',portable_export:'Save to USB / Offline Drive',car_export:'Export IPFS CAR v1',hf_mirror:'Mirror to Hugging Face'};
const stages:Record<string,string>={starting:'Getting ready…',inventory:'Finding the files included in this copy…',checking:'Checking the files and signatures…',copying:'Saving the verified files…',resuming:'Checking the part downloaded earlier…',downloading:'Downloading the selected files…',mirroring:'Getting a file from community mirrors…',verifying:'Checking every downloaded file…',publishing:'Finishing the saved copy…',complete:'Finishing the saved copy…'};

const localError=(code:string)=>code.startsWith('openface_')?openFaceError(code):code.startsWith('library_')?libraryError(code):({copy_lookup_failed:'Couldn’t check your Library for an existing copy. No download started. Try again.',source_save_failed:'Some source choices may not have been saved. Check your search and download settings before continuing.',portable_destination_exists:'That destination folder already exists. Choose a new folder name or leave it blank.',portable_verification_failed:'Offline verification failed on the exported files. Nothing partial was kept.',portable_drive_unavailable:'The portable drive or folder is unavailable. Reconnect it and try again.',car_output_exists:'That CAR output file already exists. Choose another path.',car_verification_failed:'The exported CAR archive failed readback verification and was removed.',hf_mirror_confirmation_required:'Confirm the licence and responsibility review before publishing to Hugging Face.',hf_mirror_unavailable:'Hugging Face could not be reached. Check your connection and try again.',hf_mirror_repo_create_failed:'Hugging Face rejected creating that repository. Check the namespace and token write permissions.',hf_mirror_visibility_mismatch:'That Hugging Face repository already exists with a different public or private setting than you selected.',hf_mirror_upload_failed:'Uploading model files to Hugging Face LFS failed. Try again or check token write permissions.',hf_mirror_commit_failed:'Committing the mirrored files to Hugging Face failed. Your local Sovereign copy is unchanged.',copy_busy_try_again:'This model is being exported, backed up, restored or shared right now. Wait for that to finish, or stop it in Activity, then remove it.',pirate_face_search_not_enabled:'Turn on Pirate Face search first.',pirate_face_swarm_not_enabled:'Turn on swarm downloads to keep a model from the Pirate Face swarm.',pirate_face_not_listed:'Pirate Face no longer lists a torrent for this model.',pirate_face_use_hub:'Hugging Face still has this model. Choose its files from Hugging Face.',pirate_face_unavailable:'Pirate Face couldn’t be reached. Try again in a moment.',pirate_face_rate_limited:'Pirate Face is asking for fewer requests. Try again in a minute.',pirate_face_response_invalid:'Pirate Face sent something Sovereign couldn’t read. Nothing was kept.',pirate_face_response_too_large:'Pirate Face sent more than expected. Nothing was kept.',pirate_face_torrent_invalid:'This model’s torrent can’t be used safely. Nothing was kept.',pirate_face_torrent_differs:'The torrent Pirate Face sent isn’t the one it lists. Nothing was kept.',pirate_face_revision_unknown:'Pirate Face doesn’t say which exact version this torrent holds, so it can’t be kept by version.',pirate_face_hashes_missing:'Pirate Face has no recorded fingerprints for this model’s files, so they can’t be checked.',swarm_unavailable:'No one could send this file. Try again later when more people may be sharing it.',swarm_file_mismatch:'A file from the swarm didn’t match its fingerprint and wasn’t kept.',swarm_file_unknown:'One of the selected files isn’t in this torrent. Review the files again.',swarm_deadline_exceeded:'Downloading from the swarm took too long and was stopped.',held_origin_acknowledgement_required:'Confirm that you want to keep this copy even though its origin couldn’t be confirmed.',held_copy_unavailable:'No community mirror could provide this copy right now. Try again later.',held_manifest_unsupported:'This community copy uses a format this version of Sovereign can’t read yet.',update_check_unavailable:'GitHub Releases couldn’t be reached. Check your connection and try again.',held_copy_needs_swarm:'Only computers sharing it over BitTorrent keep this copy. In Settings, turn on Sovereign peer downloads (Swarm downloads on earlier versions).',held_copy_origin_unknown:'This copy doesn’t say where it came from, so Sovereign can’t keep it safely.',held_manifest_mismatch:'A mirror returned a different copy than it listed. Nothing was saved.',hub_token_invalid:'Hugging Face didn’t accept this token. Check that you copied the whole token and that it hasn’t been revoked.',hub_keychain_unavailable:'This computer’s keychain didn’t accept the token. Nothing was saved; downloads continue without a token.',hub_access_required:'Hugging Face asks for an account and permission to download this model. Add your Hugging Face token in Settings, under Search sources and privacy, if you’ve been given access.',hub_rate_limited:'Hugging Face is limiting requests right now. Wait a minute and try again, or add a Hugging Face token in Settings, under Search sources and privacy.',hub_unavailable:'Hugging Face couldn’t be reached. Check your connection and try again.',hub_search_not_enabled:'Turn on Also search: Hugging Face in Find first.',hub_not_found:'That model or version wasn’t found on Hugging Face. Check the address and try again.',hub_repository_invalid:'That doesn’t look like a Hugging Face model address. Use owner/model or paste a huggingface.co link.',hub_revision_invalid:'That Hugging Face version identifier isn’t valid.',hub_revision_mismatch:'Hugging Face changed that model while Sovereign was checking it. Review it again.',hub_file_unknown:'One of the selected files isn’t listed for that version on Hugging Face. Review the files again.',hub_file_changed:'A file on Hugging Face changed during the download, so nothing was kept. Try again.',hub_metadata_invalid:'Hugging Face sent model details Sovereign couldn’t read. Nothing was kept.',hub_metadata_too_large:'That model’s file list on Hugging Face is too large to review here.',hub_small_files_too_large:'That model’s companion files are larger than Sovereign allows in one review.',hub_selection_empty:'Select at least one file before keeping a copy.',origin_unavailable:'Hugging Face and community mirrors couldn’t finish this download. Sovereign kept your progress. Try saving the same version again.',plan_changed:'This review is no longer current. Close it and review again.',sovereign_copy_unavailable:'That saved copy is no longer available in this Library.',job_unavailable:'That Activity entry is no longer available.',public_copy_unavailable:'That public copy is no longer available.',sharing_not_ready:'Public sharing isn’t ready for this copy yet. Review it again.',source_update_failed:'That source couldn’t be updated. Your last accepted listings are kept.',community_relay_invalid:'One of the Nostr relay addresses isn’t valid.',terms_acceptance_required:'Accept the model’s licence terms before keeping a copy.',adopt_folder_unavailable:'That folder can’t be read. Check the path and permissions, then try again.',adopt_folder_inside_sovereign:'Choose a folder outside Sovereign’s own data folder.',adopt_too_many_files:'That folder contains too many files to scan at once. Choose a folder that holds one model.',adopt_file_missing:'One of the selected files was moved or removed from that folder. Choose and review the folder again.',reveal_unavailable:'Sovereign couldn’t open this folder automatically. Copy its path to open it yourself.',sharing_address_required:'Sovereign could not choose an address. In Sharing, review this model again and enter this computer’s reachable IPv4 address under Address for recipients.',sovereign_owner_closing:'Sovereign is closing safely. Let it finish before reopening your Library.',safe_temporary_cleanup_unavailable:'Temporary-file cleanup is not supported safely on this platform. Your saved models are kept.',backup_destination_changed:'The original backup folder changed or disconnected. Reconnect the drive and review again. Your Library copy is kept.',backup_destination_unavailable:'The backup drive or folder is unavailable. Reconnect it and review again. Your Library copy is kept.',insufficient_space:'There isn’t enough space in your Library. Free up space there or choose a smaller model, then review again.',selected_kit_envelope_changed:'The original signed wrapper changed after review. Choose and review the kit again. Nothing was imported.',sovereign_capture_trust_missing:'Capture key custody needs repair. Your existing models and recovery kits were kept.',complete_signed_file_map_required:'This listing does not yet have verification details for every required file, so Sovereign cannot safely download it. Ask the publisher for a complete recovery kit or choose another ready selection.',complete_signed_companion_map_required:'This model lists a required companion file that is missing from its verified download selection, or whose size does not match. Sovereign will not save an incomplete copy. Ask the publisher for a complete recovery kit or choose another ready selection.',companion_adapter_required:'This model needs additional files that Sovereign cannot yet download together. Ask the publisher for a complete recovery kit or choose another ready selection. Its listing stays available here.',sovereign_storage_changed:'The original storage changed. Reconnect it and reopen Sovereign.',sovereign_job_capacity_reached:'The local work queue is full. Wait for active work to finish.',sovereign_library_capacity_reached:'This preview’s Library index is full. Existing copies, recovery kits and restores remain available.',kit_upload_in_use:'This transfer is needed by an active import. Wait for it to finish or stop it before removing the transfer.',remove_unused_kit_uploads:'Remove an unused recovery-kit transfer in Activity to make room. Original files and saved copies are kept.',owner_restarted:'Sovereign closed before this finished. Your saved copies are safe.',sovereign_operation_unavailable:'This control is not available in this host.',catalog_changed:'The public listings were updated while loading. Try again.',unsupported_pmf_profile:'This archive uses a format this version of Sovereign can’t read. Keep the kit: standalone PMF tools can still recover every captured file and document.',unsupported_model_card:'This version of Sovereign can’t read the model’s card. Keep the kit; standalone tools can still recover its captured files.',host_restart_before_publication:'Sovereign closed before this finished. Review it again to try again.',host_unavailable:'Sovereign on this computer isn’t responding. If you quit it, start it again; it opens a new window. Your saved models are kept.'} as Record<string,string>)[code]??errorText(code);

/** Independent Library: useful preset discovery and private portable custody. */
function openFaceSummary(review:Review){
  const details=review.details as {origin_check?:string;subset?:string;part_total?:number;part_index?:number};
  const scope=review.alternate_bytes?'Selected files from OpenFace':details?.part_total?`Part ${details.part_index} of ${details.part_total}`:details?.subset||'OpenFace archive';
  return `${scope}. ${details?.origin_check==='matches'?'These files match the exact version on Hugging Face. Sovereign will try it first.':'Hugging Face couldn’t confirm this version. Sovereign will check every file against the OpenFace record.'}`;
}
const needsOriginAck=(review:{origin?:string;details?:unknown}|null)=>Boolean(review&&(review.origin==='mirror'||review.origin==='openface'||review.origin==='pirateface')&&(review.details as {origin_check?:string}|undefined)?.origin_check!=='matches');
type ManagedArea='find'|'library'|'activity';
interface ManagedView {settingUp:boolean;unconfigured:boolean;onSetup:()=>void;computer?:string|null;area:ManagedArea;defaultId:string|null;location?:Location;emptyActivity:ReactNode;emptyLibrary:ReactNode;navigate:(next:ManagedArea)=>void}
const hasRunningJobs=(page:LocalPage)=>page.jobs.some(running);
function readLibrary(offset:number,managed:boolean){
  return managed?api<LocalPage>('desktop-find-page',{offset}):api<LocalPage>(`library?offset=${offset}`);
}
export function Sovereign({managed}:{managed?:ManagedView}) {
  const embedded=Boolean(managed);
  const downloadAddress=embedded?'your Library computer’s internet address':'your internet address';
  const peerAddress=embedded?'your Library computer’s address':'this computer’s address';
  const computeTarget=embedded?'your cluster':'this computer';
  const [localArea,setArea]=useState<Area>('find'),[page,setPage]=useState<LocalPage|null>(null),[results,setResults]=useState<(Results&{scope:string})|null>(null);
  const area=managed?.area??localArea;
  const [copyHead,setCopyResults]=useState<(CopyResults&{scope:string})|null>(null),[copyPages,setCopyPages]=useState(1);
  const copyReads=useRef(0);
  const [target,setTarget]=useState<LibraryTarget|null>(null);
  const latestCopy=page?.jobs.find(job=>job.copy_id)?.copy_id;
  const libraryKey=JSON.stringify([page?.copy_count,latestCopy,page?.library?.available,page?.copies.map(copy=>copy.copy_id)]);
  const opened=useOpenedCopy<Capture>(target,libraryKey);
  const focusOpened=useCallback((article:HTMLElement|null)=>{
    if(!article)return;
    article.focus({preventScroll:true});
    article.querySelector('h2')?.scrollIntoView({block:'center'});
  },[]);
  // How many batches are on screen. Each read fetches all of them from the
  // start, so a removed or added model never leaves a stale or missing card.
  const [loadingMoreCopies,setLoadingMoreCopies]=useState(false),[loadingMore,setLoadingMore]=useState(false);
  const shownPages=useRef(1),shownCopyPages=useRef(1);
  const [purpose,setPurpose]=useState(''),[libraryQuery,setLibraryQuery]=useState(''),[libraryPurpose,setLibraryPurpose]=useState('');
  const [readyOnly,setReadyOnly]=useState(true),[listingRevision,setListingRevision]=useState(0);
  const [query,setQuery]=useState(''),[pages,setPages]=useState(1),[review,setReview]=useState<Review|null>(null),[confirmed,setConfirmed]=useState(false),[pendingKit,setPendingKit]=useState<string|null>(null),[activityPages,setActivityPages]=useState(1),[loadingMoreActivity,setLoadingMoreActivity]=useState(false);
  const [error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[uploading,setUploading]=useState<number|null>(null);
  const [theme,toggleTheme]=useTheme();
  const [networkOffline,setNetworkOffline]=useState(false);
  const [approvedSearch,setApprovedSearch]=useState<string|null>(null);
  // An unconfirmed mirror copy needs an explicit acknowledgement for its exact plan.
  const [originAckFor,setOriginAckFor]=useState<string|null>(null);
  const [sharingCopy,setSharingCopy]=useState<Capture|null>(null);
  const [sharingChoice,setSharingChoice]=useState<Capture|null>(null),[guideCopy,setGuideCopy]=useState<string|null>(null),[journeyOpen,setJourneyOpen]=useState(false);
  const kitInput=useRef<HTMLInputElement>(null);
  const [backupCopy,setBackupCopy]=useState<Capture|null>(null);
  const [handoffCopy,setHandoffCopy]=useState<Capture|null>(null);
  const [portableOpen,setPortableOpen]=useState(false);
  const [collectionsOpen,setCollectionsOpen]=useState(false);
  const [adoptOpen,setAdoptOpen]=useState(false),[adoptPath,setAdoptPath]=useState('');
  const [impact,setImpact]=useState<{saved_copies:number;saved_bytes:number;sharing_copies:number;rare_saved_copies:number;uploaded_today_bytes:number;uploaded_this_month_bytes:number;sharing_running:boolean;scope_note:string;by_copy:Record<string,{tier:string;label:string;copies_seen:number;sharing_locally:boolean}>}|null>(null);
  const [keepAsk,setKeepAsk]=useState<KeepAsk|null>(null);
  // Terms acceptance belongs to one exact plan, so a new review starts unaccepted.
  const [termsFor,setTermsFor]=useState<string|null>(null);
  const [sourceOpen,setSourceOpen]=useState(false),[referenceJob,setReferenceJob]=useState<string|null>(null);
  const closeReference=useCallback(()=>setReferenceJob(null),[]);
  useEffect(()=>{if(!embedded)document.title='Sovereign · Model Library';},[embedded]);
  const live=useRef(true),reads=useRef(0),searches=useRef(0),epoch=useRef(0);
  const checking=useRef<AbortController|null>(null);
  const interruptedKeep=useRef<Record<string,unknown>|null>(null);
  const [preflight,setPreflight]=useState<{error?:string}|null>(null);
  function dismissPreflight(){
    interruptedKeep.current=null;
    if(checking.current){checking.current.abort();checking.current=null;setBusy(false);}
    setPreflight(null);
  }
  useEffect(()=>()=>checking.current?.abort(),[]);
  const pending=useRef<{plan:string;operation:string}|null>(null),booted=useRef(false);
  const refresh=useCallback(async()=>{const read=++reads.current;try{
    // Activity shows its first `activityPages` batches as one list, newest first.
    let value=await readLibrary(0,embedded);const jobs=[...value.jobs],seen=new Set(jobs.map(job=>job.job_id));
    for(let batch=1;batch<activityPages&&value.next_offset!=null;batch++){const older=await readLibrary(value.next_offset,embedded);for(const job of older.jobs)if(!seen.has(job.job_id)){seen.add(job.job_id);jobs.push(job);}value={...value,next_offset:older.next_offset??null};}
    value={...value,jobs};
    if(live.current&&read===reads.current){setPage(value);setLoadingMoreActivity(false);
      // Reachable again: a lost-connection notice no longer applies.
      setError(current=>current==='host_unavailable'?'':current);if(!booted.current){booted.current=true;if(!embedded&&epoch.current===0&&(value.copy_count??value.copies.length)>0)setArea('library');}}}catch(err){if(live.current){setLoadingMoreActivity(false);setError(err instanceof Error?err.message:'host_unavailable');}}},[activityPages,embedded]);
  useEffect(()=>{live.current=true;void refresh();const timer=setInterval(()=>void refresh(),2000);return()=>{live.current=false;reads.current++;clearInterval(timer);};},[refresh]);
  useEffect(()=>()=>{searches.current++;epoch.current++;},[]);
  const catalogSource=page?.openface_source??'https://openface.co';
  const directLink=page?.openface_links===true?parseOpenFaceLink(query,catalogSource):null;
  const input=findSearchInput(query);
  const libraryScope=JSON.stringify([managed?.defaultId,page?.library?.path]);
  // Initial setup can interrupt an exact file selection. Invalidate searches
  // on a later Library switch, while keeping that first selection intact.
  const previousLibrary=useRef<string|null>(null);
  const [libraryVersion,setLibraryVersion]=useState(0);
  useEffect(()=>{
    if(!page||managed?.unconfigured||managed?.settingUp||interruptedKeep.current){
      previousLibrary.current=null;
      return;
    }
    if(previousLibrary.current!==null&&previousLibrary.current!==libraryScope){
      setLibraryVersion(v=>v+1);
      setApprovedSearch(null);
      setQuery('');setPages(1);setReview(null);
    }
    previousLibrary.current=libraryScope;
  },[!!page,managed?.unconfigured,managed?.settingUp,libraryScope]);
  const [receipts,setReceipts]=useState<(Receipt&{scope:string;job:LocalJob;completedAt?:string})[]>([]);
  const [focusJob,setFocusJob]=useState('');
  const [network,setNetwork]=useState({busy:false,found:false});
  const [failedPage,setFailedPage]=useState<string|null>(null);
  const [registryBusy,setRegistryBusy]=useState(false);
  const [halt,setHalt]=useState<string|null>(null);
  const [repeat,setRepeat]=useState(0);
  const [stopNotice,setStopNotice]=useState(false);
  const searchKey=JSON.stringify([query,networkOffline,purpose,readyOnly,approvedSearch,libraryScope,
    page?.hub_search,page?.pirate_face_search,page?.openface_search,catalogSource]);
  const stopped=halt===searchKey;
  useEffect(()=>{setHalt(null);setStopNotice(false);},[searchKey]);
  useEffect(()=>{
    if(!stopNotice)return;
    const timer=setTimeout(()=>setStopNotice(false),2400);
    return()=>clearTimeout(timer);
  },[stopNotice]);
  const reading=useReadingPosition(area,searchKey);
  const visitedFind=useRef(false);
  useEffect(()=>{
    if(area!=='activity')visitedFind.current=area==='find';
  },[area]);
  const showFind=area==='find'||(area==='activity'&&visitedFind.current);
  const registryQuery=directLink||(embedded&&(!showFind||input.kind!=='words'))?null:query;
  const registryScope=JSON.stringify([registryQuery,purpose,readyOnly,libraryVersion]);
  const currentRegistry=results?.scope===registryScope?results:null;
  const version=page?.jobs.map(job=>job.job_id+job.state).join('|');
  const catalogRevision=page?.jobs.find(job=>job.kind==='catalog_refresh'&&job.state==='succeeded')?.job_id;
  useEffect(()=>{let active=true;const sequence=++searches.current;if(registryQuery===null||stopped){setRegistryBusy(false);setLoadingMore(false);return;}
    setRegistryBusy(true);
    const abort=new AbortController();
    const timer=setTimeout(()=>{void throughPages(offset=>api<Results>('desktop-search',{query:registryQuery,offset,purpose,ready_only:readyOnly},abort.signal),pages,(card:CatalogListing)=>card.card_id,value=>value.catalog_id,loadingMore&&pages===shownPages.current+1&&currentRegistry?.catalog_id?currentRegistry:undefined).then(value=>{if(active&&live.current&&sequence===searches.current){shownPages.current=pages;setResults({...value,scope:registryScope});setLoadingMore(false);}}).catch(err=>{if(active&&live.current&&sequence===searches.current){setLoadingMore(false);setPages(shownPages.current);if(loadingMore&&currentRegistry)setFailedPage(registryScope);else setError(err instanceof Error?err.message:'host_unavailable');} }).finally(()=>{if(active&&sequence===searches.current)setRegistryBusy(false);});},180);
    return()=>{active=false;abort.abort();clearTimeout(timer);};
  },[registryQuery,registryScope,pages,purpose,readyOnly,listingRevision,catalogRevision,stopped,repeat]);
  const copyScope=JSON.stringify([libraryQuery,libraryPurpose]);
  const copyResults=copyHead?.scope===copyScope?copyHead:null;
  useEffect(()=>{if(area!=='library'||target)return;let active=true;const sequence=++copyReads.current;const timer=setTimeout(()=>{void throughPages(offset=>api<CopyResults>('desktop-copy-search',{query:libraryQuery,purpose:libraryPurpose,offset}),copyPages,(copy:Capture)=>copy.copy_id).then(value=>{if(active&&live.current&&sequence===copyReads.current){shownCopyPages.current=copyPages;setCopyResults({...value,scope:copyScope});setLoadingMoreCopies(false);}}).catch(err=>{if(active&&live.current&&sequence===copyReads.current){setLoadingMoreCopies(false);setCopyPages(shownCopyPages.current);}if(active&&live.current&&sequence===copyReads.current)setError(err instanceof Error?err.message:'host_unavailable');});},180);return()=>{active=false;clearTimeout(timer);};},[area,libraryQuery,libraryPurpose,copyPages,version,page?.copy_count,target]);
  useEffect(()=>{if(embedded||(area!=='library'&&area!=='sharing'))return;let active=true;void api<typeof impact>('desktop-impact-read',{}).then(value=>{if(active&&live.current)setImpact(value);}).catch(()=>undefined);return()=>{active=false;};},[area,version,page?.copy_count]);
  function openCopy(copy:LibraryTarget){
    navigate('library');
    setTarget('activityReceipt' in copy?copy:{copy_id:copy.copy_id,manifest_id:copy.manifest_id});
    setLibraryQuery('');setLibraryPurpose('');setCopyPages(1);
    setCopyResults(null);setLoadingMoreCopies(false);shownCopyPages.current=1;
  }
  function findVersions(repository:string){
    setApprovedSearch(null);setPages(1);setQuery(repository);
    const search=document.getElementById('sovereign-search');
    search?.focus();search?.scrollIntoView({block:'center'});
  }
  function navigate(next:Area){
    if(managed&&(next==='find'||next==='library'||next==='activity'))managed.navigate(next);
    resetView(next);
  }
  // Also clear a pending review if navigation came from Skulk's header.
  useEffect(()=>{if(managed&&localArea!==area)resetView(area);},[area,localArea,embedded]);
  function resetView(next:Area){if(next!=='activity')setFocusJob('');dismissPreflight();setTarget(null);epoch.current++;if(next!=='activity'&&next!=='find')setApprovedSearch(null);setSourceOpen(false);setBackupCopy(null);setHandoffCopy(null);setPortableOpen(false);setCollectionsOpen(false);setSharingCopy(null);setReferenceJob(null);setSharingChoice(null);setGuideCopy(null);setJourneyOpen(false);setAdoptOpen(false);setAdoptPath('');setActivityPages(1);setKeepAsk(null);setArea(next);setReview(null);setConfirmed(false);pending.current=null;setError('');}
  async function effect(work:()=>Promise<void>):Promise<boolean>{setBusy(true);setError('');try{await work();return true;}catch(err){if(live.current)setError(err instanceof Error?err.message:'host_unavailable');return false;}finally{if(live.current)setBusy(false);}}
  const separatePeers=typeof page?.sovereign_swarm==='boolean';
  function allowPeerDownloads(provider:'sovereign'|'pirateface'|'openface'){
    return effect(async()=>{
      const action=provider==='openface'?'desktop-openface-swarm':separatePeers&&provider==='sovereign'?'desktop-sovereign-swarm':'desktop-pirate-face-swarm';
      await api(action,{enabled:true});
      if(!separatePeers||provider==='sovereign')rediscoverHeld();
      await refresh();
    });
  }
  // Preserve the exact receive request for one fresh review. Never re-run a
  // search, choose a new default, reuse an approval or start a download.
  const settingUp=managed?.settingUp;
  useEffect(()=>{
    if(settingUp!==false||!interruptedKeep.current)return;
    const selection=interruptedKeep.current;
    interruptedKeep.current=null;
    if(!managed?.location?.reachable){
      setPreflight({error:'storage_review_changed'});
      return;
    }
    void plan(selection,true);
  },[settingUp]);
  async function plan(body:Record<string,unknown>,resuming=false):Promise<boolean>{
    const current=epoch.current;
    async function read(signal?:AbortSignal){
      if(resuming){
        // A remote Library may be ready even when the source handoff failed.
        // Respect its choices before reusing any exact source selections.
        const fresh=await api<LocalPage>('desktop-find-page',{offset:0},signal);
        if(!live.current||current!==epoch.current||signal?.aborted)return;
        if(fresh.source_choice_pending){
          setPage(fresh);
          setNotice('Your Library is ready. Choose your sources again before keeping this copy.');
          return;
        }
      }
      const value=await api<Review & {files?:unknown;swarm?:{infohash?:string};repository?:string;revision?:string}>('desktop-plan',body,signal);
      if(!live.current||current!==epoch.current||signal?.aborted)return;
      // Use the owner's pinned review, including Pirate Face's torrent identity.
      const files=reviewPaths(value.files,body.files);
      const selection=value.kind==='receive'?{...body,...(value.alternate_bytes?{indexed_model:true}:{}),files,repository:value.repository??body.repository,
        revision:value.revision??body.revision,infohash:value.swarm?.infohash}:undefined;
      if(selection){
        const prior=saves.find(item=>sameSelection(item.selection,selection));
        if(prior){viewSave(prior.job);return;}
      }
      if(selection&&(page?.copy_count??page?.copies.length)){
        const saved=await existingSelection(selection,signal);
        if(!live.current||current!==epoch.current||signal?.aborted)return;
        if(saved){openCopy(saved);setNotice('You already have this copy.');return;}
      }
      pending.current={plan:value.plan_id,operation:requestId()};
      const selected=managed&&value.kind==='receive'
        ?value.details?.quantization||selectedPrecision(body.files):undefined;
      setReview({...value,selection,adapter:Array.isArray(files)&&adapterFiles(files),selectedPrecision:selected,...(value.origin==='openface'?{archiveRequest:body}:{})});
      setConfirmed(false);
    }
    // Folder import already owns a review sheet and handles errors inline.
    if(body.kind==='receive'&&body.origin==='local'&&adoptOpen){
      await read();
      return true;
    }
    if(body.kind!=='receive'||review)return effect(()=>read());
    if(checking.current)return false;
    if(managed?.unconfigured&&area==='find'&&!resuming){
      interruptedKeep.current=body;
      managed.onSetup();
      return false;
    }
    const controller=new AbortController();
    checking.current=controller;
    setBusy(true);setError('');setNotice('');
    const timer=window.setTimeout(()=>{if(checking.current===controller)setPreflight({});},250);
    try{
      await read(controller.signal);
      if(checking.current!==controller)return false;
      setPreflight(null);
      return true;
    }catch(err){
      if(checking.current===controller){
        if(managed&&area==='find'&&!resuming&&err instanceof Error&&err.message==='library_not_configured'){
          interruptedKeep.current=body;
          setPreflight(null);
          managed.onSetup();
        }
        else setPreflight({error:err instanceof Error&&err.message||'host_unavailable'});
      }
      return false;
    }finally{
      window.clearTimeout(timer);
      if(checking.current===controller){checking.current=null;setBusy(false);}
    }
  }
  async function reviewBackup(copyId:string,destinationId:string){const current=epoch.current;const value=await api<Review>('desktop-plan',{kind:'backup',copy_id:copyId,destination_id:destinationId});if(live.current&&current===epoch.current){setReview(value);setConfirmed(false);pending.current={plan:value.plan_id,operation:requestId()};}}
  // Older Library hosts can only download to their internal drive. Never silently
  // substitute it for the folder shown in Storage, even when it has enough room.
  const saving=review?.kind==='receive';
  const storageBlock=!saving||!managed?undefined:
    managed.defaultId&&managed.defaultId!=='device'&&!review.location_id
      ?'This version of Skulk can only download to its internal drive. Update Skulk on your Library computer to save to your selected folder.'
    :review.location_id&&review.location_id!==(managed.defaultId??'device')
      ?'Your Library location changed. Close this review and choose Keep a copy again.'
    :managed.defaultId&&managed.defaultId!=='device'&&!managed.location?.reachable
      ?'Your Library folder is unavailable. Reconnect it or choose another folder in Storage, then review again.'
    :undefined;
  const destination=!saving||storageBlock?undefined:managed
    ?managed.location?.label||managed.computer||'Built-in storage'
    :page?.library?.path||'This device';
  async function start(){if(!review||storageBlock||insufficientWorkingSpace(review)||(needsConfirmation(review)&&!confirmed)||termsPending(review.terms,termsFor===review.plan_id)||(needsOriginAck(review)&&originAckFor!==review.plan_id))return;const selected=review,current=epoch.current;if(pending.current?.plan!==selected.plan_id)pending.current={plan:selected.plan_id,operation:requestId()};const operation=pending.current.operation;await effect(async()=>{
      if(selected.selection){
        const prior=saves.find(item=>sameSelection(item.selection,selected.selection!));
        if(prior){viewSave(prior.job);return;}
        const saved=await existingSelection(selected.selection);
        if(!live.current||current!==epoch.current||pending.current?.operation!==operation)return;
        if(saved){openCopy(saved);setNotice('You already have this copy.');return;}
      }
      const started=await api<LocalJob>('desktop-start',{plan_id:selected.plan_id,operation_id:operation,confirmed:true,...acceptedTerms(selected.terms,termsFor===selected.plan_id),...(needsOriginAck(selected)?{accept_unconfirmed_origin:true}:{})});if(live.current&&current===epoch.current){
        if(started?.job_id&&selected.selection){
          const selection=selected.selection;
          setReceipts(old=>[...old,{scope:libraryScope,selection,job:started}]);
          setFocusJob(started.job_id);
        }
        navigate('activity');setNotice(selected.kind==='receive'
        ?(embedded&&managed?.defaultId&&managed.defaultId!=='device'
          ?'Saving to your Library folder “'+destination+'”. You can close this page.'
          :'Saving your copy to '+(destination||'your Sovereign Library')+'. '+(embedded?'You can close this page.':'Keep Sovereign running until the download finishes.'))
        :'Your job is saved. You can close this window while the application keeps working.');}await refresh();});}
  async function saveKit(copy:Capture){await effect(async()=>{const planned=await api<Review>('desktop-plan',{kind:'kit_export',copy_id:copy.copy_id});const job=await api<LocalJob>('desktop-start',{plan_id:planned.plan_id,operation_id:requestId(),confirmed:true});setPendingKit(job.job_id);navigate('activity');setNotice('Preparing your complete recovery kit. Choose where to save it when it is ready.');await refresh();});}
  useEffect(()=>{if(!pendingKit)return;let active=true;const selected=pendingKit;function observe(job:LocalJob){if(!active)return;if(job.job_id!==selected||job.kind!=='kit_export'){setPendingKit(null);setError('invalid_job_identity');return;}if(job.state==='succeeded'){setPendingKit(null);setNotice('Your recovery kit is ready. If the save window did not open, use Download recovery kit in Activity.');const anchor=document.createElement('a');anchor.href=new URL(`api/desktop-kit/${selected}`,new URL('.',location.href)).href;anchor.download='Sovereign-recovery.foxkit';anchor.click();}else if(['failed','cancelled','interrupted'].includes(job.state)){setPendingKit(null);setNotice('Recovery kit preparation stopped. Check Activity for details. Your saved model is kept.');}}const job=page?.jobs.find(item=>item.job_id===selected);if(job)observe(job);else void api<LocalJob>('desktop-job-read',{job_id:selected}).then(observe).catch(err=>{if(active)setError(err instanceof Error?err.message:'host_unavailable');});return()=>{active=false;};},[pendingKit,page]);
  function chooseSources(sources:Sources){
    void effect(async()=>{
      try{await saveSources(sources);}
      catch{
        await refresh();
        throw new Error('source_save_failed');
      }
      await refresh();
      if(sources['sovereign-swarm'])rediscoverHeld();
      if(!embedded){
        checkedCatalog.current=true;
        await api('desktop-refresh',{});
        setListingRevision(current=>current+1);
        await refresh();
      }
    });
  }
  async function update(){await effect(async()=>{await api('desktop-refresh',{});setListingRevision(current=>current+1);await refresh();});}
  async function upload(file:File){navigate('activity');const current=epoch.current;await effect(async()=>{setUploading(0);try{const item=await sendRest(await api<Upload>('desktop-upload-create',{size_bytes:file.size}),file,desktopUploadStatus,next=>{if(live.current)setUploading(next.offset/file.size*100);});const result=await api<Review>('desktop-plan',{kind:'kit_import',upload_id:item.upload_id});if(live.current&&current===epoch.current){setReview(result);setConfirmed(false);pending.current={plan:result.plan_id,operation:requestId()};}}finally{if(live.current)setUploading(null);}});}
  const activityTail=useContinuation<LocalPage>(
    JSON.stringify([area,page?.jobs.map(j=>j.job_id),page?.next_offset]),
    embedded&&area==='activity'?page?.next_offset:null,
    (offset,signal)=>api<LocalPage>('desktop-find-page',{offset},signal),'activity',hasRunningJobs);
  const jobs=distinct([...(page?.jobs??[]),...activityTail.pages.flatMap(batch=>batch.jobs)],j=>j.job_id);
  const receiptsHere=receipts.filter(item=>item.scope===libraryScope);
  // A start receipt can precede the first Activity update, or fall outside
  // its current page. Keep that exact operation visible until it catches up.
  const missing=receiptsHere.filter(item=>running(item.job)&&!jobs.some(job=>job.job_id===item.job.job_id));
  for(const item of missing)jobs.push(item.job);
  useEffect(()=>{
    if(!missing.length)return;
    const abort=new AbortController();
    for(const {job} of missing){
      void api<LocalJob>('desktop-job-read',{job_id:job.job_id},abort.signal).then(value=>{
        if(abort.signal.aborted||value.job_id!==job.job_id)return;
        setReceipts(old=>old.flatMap(item=>item.job.job_id!==job.job_id?[item]:
          running(value)?[{...item,job:value}]:[]));
      }).catch(()=>{}); // A failed observation doesn't prove that a save stopped.
    }
    return ()=>abort.abort();
  },[page,libraryScope]);
  const saves=receiptsHere.map(item=>({...item,job:jobs.find(job=>job.job_id===item.job.job_id)??item.job}))
    .filter(({job})=>['running','queued','succeeded'].includes(job.state));
  useEffect(()=>{
    setReceipts(old=>{
      const next=old.flatMap(item=>{
        if(item.scope!==libraryScope)return [];
        if(item.completedAt)return item.completedAt===libraryKey?[item]:[];
        const job=jobs.find(job=>job.job_id===item.job.job_id);
        if(!job||running(job))return [item];
        return job.state==='succeeded'&&job.copy_id?[{...item,job,completedAt:libraryKey}]:[];
      });
      return next.length===old.length&&next.every((item,i)=>item===old[i])?old:next;
    });
  },[libraryScope,libraryKey,page]);
  function viewSave(job:SaveJob){
    if(job.state==='succeeded'&&job.copy_id){openCopy({activityReceipt:job.copy_id});return;}
    setFocusJob(job.job_id);navigate('activity');
  }
  if(area==='activity'&&focusJob)jobs.sort((a,b)=>Number(b.job_id===focusJob)-Number(a.job_id===focusJob));
  const active=jobs.filter(running),copies=page?.copies??[];
  // Asked once, on the newest finished save, while sharing is off.
  const askJob=page?.keep_available_ask?jobs.find(job=>['receive','source_receive','kit_import'].includes(job.kind)&&job.state==='succeeded'&&job.copy_id):undefined;
  function answerKeepAsk(job:LocalJob|null){void effect(async()=>{await api('desktop-community-asked',{});if(job?.copy_id){navigate('sharing');setKeepAsk({copy_id:job.copy_id,name:job.name});}await refresh();});}
  function activityCopy(job:LocalJob){
    const receipt=job.copy_id;
    if(job.state!=='succeeded'||!receipt)return null;
    if(job.kind!=='receive')return <button className="sk-btn sk-outline" onClick={()=>navigate('library')}>Open Library</button>;
    return <button className="sk-btn sk-outline" onClick={()=>openCopy({activityReceipt:receipt})}>Open in Library</button>;
  }
  const browse=embedded||Boolean(results?.catalog_id);
  const refreshingCatalog=active.some(job=>job.kind==='catalog_refresh');
  const checkedCatalog=useRef(false);
  useEffect(()=>{
    if(area!=='find'){checkedCatalog.current=false;return;}
    if(checkedCatalog.current||!browse||page?.source_choice_pending!==false||networkOffline)return;
    checkedCatalog.current=true;
    if(refreshingCatalog)return;
    // The Library owns the clock and shares one job across windows. Keep the
    // saved results usable even if the host is offline or predates this option.
    void api<{started?:boolean}>('desktop-refresh',{if_stale:true}).then(result=>{
      if(live.current&&result.started!==false)void refresh();
    }).catch(()=>undefined);
  },[area,browse,page?.source_choice_pending,networkOffline,refreshingCatalog,refresh]);
  // Find chooses between first launch and Browse only once the saved listings
  // answer (or fail), so a reload never flashes the first-launch screen.
  const settled=(embedded&&page!==null)||results!==null||Boolean(error);
  const hasIncompleteMatches=readyOnly&&(currentRegistry?.matching_total??0)>0;
  // Permission applies only to this exact input and set of destinations.
  const searchScope=input.kind!=='words'?JSON.stringify([query,page?.hub_search,page?.pirate_face_search,page?.openface_discovery,page?.openface_search,page?.openface_source]):null;
  const privateSearch=searchScope!==null&&searchScope!==approvedSearch;
  function renderResults(network:ReactNode,remaining:CatalogListing[],grouped?:DirectMatch,related?:ReactNode,networkPage?:NetworkPage){
    const count=remaining.length===currentRegistry?.results.length?currentRegistry.total:remaining.length;
    const registryEmpty=currentRegistry?.results.length===0;
    const showEmptyHelp=registryEmpty&&(!query.trim()||hasIncompleteMatches);
    return <>
      {!networkOffline&&<DirectFind stopped={stopped} grouped={grouped} query={query} hubEnabled={Boolean(page?.hub_search)} pirateEnabled={Boolean(page?.pirate_face_search)} swarm={Boolean(page?.pirate_face_swarm)} busy={busy} explainError={localError} onEnableHub={()=>effect(async()=>{await api('desktop-hub-consent',{enabled:true});await refresh();})} onEnablePirate={()=>effect(async()=>{await api('desktop-pirate-face-consent',{enabled:true});await refresh();})} onSwarm={()=>allowPeerDownloads('pirateface')} onPlan={plan} onAdoptPath={embedded?undefined:path=>{setAdoptPath(path);setAdoptOpen(true);}}/>}
      {query.trim()?network:null}
      {(remaining.length>0||showEmptyHelp)&&<h2 className="sk-section-title">From Foxlight’s registry <span className="sk-meta">· {count} {count===1?'listing':'listings'}</span></h2>}
      {remaining.length>0&&<CatalogModels catalog={currentRegistry?.catalog_id} models={remaining} busy={busy} explainError={localError} onReview={model=>void plan({kind:'receive',catalog_id:currentRegistry?.catalog_id,card_id:model.card_id})}/>}
      {registryEmpty&&!showEmptyHelp&&<p className="sk-hint">No matches in Foxlight’s registry.</p>}
      {showEmptyHelp&&<Empty icon="search" title={hasIncompleteMatches?'No complete registry listings':'No matching registry listings'}>{hasIncompleteMatches?<><p>These matching listings do not yet identify every file needed to save and check the complete model. Open a complete sharing file or recovery kit, or inspect what is missing.</p><button className="sk-btn sk-outline" onClick={()=>{setPages(1);setReadyOnly(false);}}>Show listings Sovereign can’t save yet</button></>:<>Try a model name or an everyday use such as writing, images or voice. You can also choose All model types.</>}</Empty>}
      {!query.trim()?network:null}
      <FindPager key={JSON.stringify([registryScope,networkPage?.scope])} network={networkPage}
        registry={currentRegistry} registryFailed={failedPage===registryScope} loading={loadingMore} load={()=>{setFailedPage(null);setLoadingMore(true);setPages(shownPages.current+1);}}/>
      {related}
    </>;
  }
  const networkVisible=!directLink&&input.terms!==null&&!(embedded&&privateSearch&&input.kind==='path');
  const networkResults=embedded&&privateSearch&&input.kind==='path'?null:input.terms===null?renderResults(null,currentRegistry?.results??[]):
    <NetworkFind key={libraryVersion} stopped={stopped} onProgress={setNetwork} onRepeat={()=>{setHalt(null);setStopNotice(false);setRepeat(n=>n+1);}} plainQuery={input.kind==='words'} catalog={currentRegistry?.catalog_id} listings={currentRegistry?.results??[]} renderResults={renderResults} openfacePeers={page?.openface_swarm} onOpenFacePeers={()=>allowPeerDownloads('openface')} query={privateSearch&&input.kind==='path'?query:input.terms} hub={Boolean(page?.hub_search)} pirate={Boolean(page?.pirate_face_search)} openface={Boolean(page?.openface_search)} supportsOpenFace={page?.openface_discovery===true} source={page?.openface_source??'https://openface.co'} offline={networkOffline||privateSearch} swarm={page?.sovereign_swarm??Boolean(page?.pirate_face_swarm)} pirateSwarm={Boolean(page?.pirate_face_swarm)} separatePeers={separatePeers} busy={busy} onSovereignPeers={()=>allowPeerDownloads('sovereign')} onPiratePeers={()=>allowPeerDownloads('pirateface')} onPlan={plan} explainError={localError}/>;
  const activeCount=page?.active_count??active.length;
  const copyTail=useContinuation<CopyResults>(
    JSON.stringify([area,copyScope,target,copyResults?.stored_total,copyResults?.results.map(c=>c.copy_id),copyResults?.next_offset]),
    embedded&&area==='library'&&!target?copyResults?.next_offset:null,
    (offset,signal)=>api<CopyResults>('desktop-copy-search',{query:libraryQuery,purpose:libraryPurpose,offset},signal),'saved models');
  const visibleCopies=target?(opened?.copy?[opened.copy]:[]):distinct([
    ...(copyResults?.results??(libraryQuery||libraryPurpose?[]:copies)),...copyTail.pages.flatMap(batch=>batch.results)
  ],copy=>copy.copy_id);
  const adapters=useAdapterIndex(libraryKey,embedded&&area==='library'&&visibleCopies.some(needsAdapterCheck));
  const totalCopies=copyResults?.stored_total??page?.copy_count??copies.length;
  // Only offer first-run setup after the managed Library confirms it is empty.
  const emptyManagedLibrary=page?.library?.available===false
    ?<Callout tone="bad" role="alert">Sovereign can’t reach your Library. Reconnect the drive or check the folder in Storage.</Callout>
    :page&&!error&&!(page.copy_count??page.copies.length)?managed?.emptyLibrary:null;
  const messages=<>{error&&<Callout tone="bad" role="alert">{localError(error)}</Callout>}{notice&&<div className="sk-banner" data-tone="ok" role="status"><span>{notice}</span><button className="sk-icon-btn" aria-label="Dismiss message" onClick={()=>setNotice('')}><Icon name="close"/></button></div>}</> ;
  const content=<>
    <MainRegion embedded={embedded} inert={Boolean(review)||sourceOpen||Boolean(sharingChoice)||Boolean(handoffCopy)||portableOpen||collectionsOpen||Boolean(guideCopy)||journeyOpen||adoptOpen}><PageBanner/>
      {showFind&&<div hidden={area!=='find'} ref={reading}><Saves.Provider value={{items:saves,view:viewSave}}><FindLibrary copies={copies} count={page?.copy_count??copies.length} open={openCopy} findVersions={findVersions} latest={latestCopy} available={page?.library?.available}><section><div className="sk-hero"><h1><span>Find a model.</span> <span>Keep your own copy.</span></h1><p>Recover it even if its original host disappears.</p>{<div className="sk-page-actions">
          {browse&&<FindTools
            receive={embedded?undefined:()=>document.querySelector<HTMLInputElement>('#sovereign-sharing-file')?.click()}
            collections={embedded?undefined:()=>setCollectionsOpen(true)}
            refresh={page?.source_choice_pending||networkOffline?undefined:()=>void update()}
            refreshDisabled={busy||refreshingCatalog}/>}
          {browse&&!page?.source_choice_pending&&!directLink&&<SearchProgress
            searching={!!query.trim()&&!stopped&&(registryBusy||(networkVisible&&network.busy))}
            matches={!!currentRegistry?.results.length||(networkVisible&&network.found)}
            stopped={stopped&&stopNotice} stop={()=>{setHalt(searchKey);setStopNotice(true);}}/>}</div>}</div>
        {refreshingCatalog&&<div className="sk-inline-loading" role="status"><span className="sk-spinner" aria-hidden="true"/><span>{browse?'Updating model listings…':'Getting model listings from Foxlight’s registry…'}</span></div>}
        {!settled?<Loading size="page"/>:browse&&page?.source_choice_pending?<SourceIntro managed={embedded} busy={busy} choose={chooseSources}/>:!browse?<><NewcomerChoices choose={page?.source_choice_pending?chooseSources:undefined} busy={busy||refreshingCatalog} onBrowse={()=>void update()} onRecover={()=>kitInput.current?.click()} onReceive={()=>document.querySelector<HTMLInputElement>('#sovereign-sharing-file')?.click()}/></>:<>
          <div className="sk-model-toolbar">
            <div className="sk-search">
              <label className="sk-sr" htmlFor="sovereign-search">Search models</label>
              <Icon name="search"/>
              <input id="sovereign-search" className="sk-input" type="search" placeholder={networkOffline?'Search saved listings':'Search or paste a link'} maxLength={500} aria-describedby="sovereign-search-meta" value={query} onChange={event=>{setPages(1);setApprovedSearch(null);setQuery(event.target.value);}}/>
              <Help label="What can I search for?">Search by name or use, like writing or images. {networkOffline?'Turn off saved-only search to open links and paths.':'Paste an OpenFace model link to check its version when OpenFace is on. Only the model name and archive part go to that catalog. You can also paste a Hugging Face or Pirate Face link, owner/model, magnet link, CID or file path. Recognized file paths stay on this device unless you choose Search online.'}</Help>
            </div>
            <PurposeFilter id="find-purpose" value={purpose} onChange={value=>{setPages(1);setPurpose(value);}}/>
          </div>
          <SourceToggles hub={Boolean(page?.hub_search)} pirate={Boolean(page?.pirate_face_search)} openface={page?.openface_discovery===true?Boolean(page?.openface_search):undefined} openfaceSource={page?.openface_source}
            busy={busy} offline={networkOffline} onOffline={value=>{setApprovedSearch(null);setNetworkOffline(value);}}
            openFaceLink={Boolean(directLink)} linkName={directLink?null:input.kind==='link'?input.terms:undefined}
            onSearchOnline={!directLink&&privateSearch&&input.terms!==null?()=>setApprovedSearch(searchScope):undefined}
            onChange={(source,on)=>void effect(async()=>{setApprovedSearch(null);await api(source==='hub'?'desktop-hub-consent':source==='openface'?'desktop-openface-source':'desktop-pirate-face-consent',{enabled:on});await refresh();})}>
            <span className="sk-source-toggle"><label className="sk-switch"><input type="checkbox" role="switch" aria-checked={!readyOnly} checked={!readyOnly} onChange={event=>{setPages(1);setReadyOnly(!event.target.checked);}}/><span>Also show listings Sovereign can’t save yet</span></label><Help label="About listings Sovereign can’t save yet">This filter applies to registry listings Sovereign can save completely: the signed listing names every file the model needs, including companions. Some listings don’t yet, so they’re hidden unless you ask to see them. Saving still checks freshness, storage and connections.</Help></span>
          </SourceToggles>
          {directLink?<DirectOpenFace key={JSON.stringify([query,catalogSource,page?.openface_search,networkOffline])}
            link={directLink} source={catalogSource} enabled={page?.openface_search===true}
            offline={networkOffline} busy={busy} onPlan={plan}/>:<>
          {networkResults}</>}</>}
        {embedded&&page&&!page.source_choice_pending&&<Details summary="Peer downloads"><PeerChoices page={page} busy={busy} explainError={localError} onChange={refresh}/></Details>}
        {!embedded&&browse&&<p className="sk-hint sk-pad">Search sources, your Hugging Face token and privacy choices are in <button className="sk-btn sk-quiet" onClick={()=>navigate('settings')}><Icon name="settings"/>Settings</button>.</p>}{!embedded&&<SovereignSources version={version} referenceJob={referenceJob} onReferenceClosed={closeReference} onDialogChange={setSourceOpen} onStarted={()=>{navigate('activity');void refresh();}}/>}</section></FindLibrary></Saves.Provider></div>}
      {area==='find'?null:area==='library'?embedded&&!target&&!totalCopies?emptyManagedLibrary:<section className={embedded?'sk-managed-saved':undefined}><div className="sk-page-head"><div><h1>Your Library</h1><p>{target&&opened?.copy&&totalCopies>1?`Showing 1 of ${totalCopies} saved models`:totalCopies===0?'Your saved models, their required companion files and the documents that came with them.':`${totalCopies} saved ${totalCopies===1?'model':'models'} · ${embedded?'search stays in your cluster':'search stays on this device'}`}</p></div>{!embedded&&<div className="sk-page-actions">{totalCopies>0&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>setPortableOpen(true)}><Icon name="storage"/>Save to USB / Offline Drive</button>}<button className="sk-btn sk-outline" disabled={busy} onClick={()=>{setAdoptPath('');setAdoptOpen(true);}}><Icon name="folder"/>Add from folder</button></div>}{target?<button className="sk-btn sk-outline" onClick={()=>navigate('library')}>Show all saved models</button>:totalCopies>0&&<div className="sk-model-toolbar sk-library-toolbar"><label className="sk-field" htmlFor="library-search"><span className="sk-sr">Search your saved models</span><input id="library-search" className="sk-input" type="search" placeholder="Search your models" maxLength={500} value={libraryQuery} onChange={event=>{setCopyPages(1);setLibraryQuery(event.target.value);}}/></label><PurposeFilter id="library-purpose" value={libraryPurpose} onChange={value=>{setCopyPages(1);setLibraryPurpose(value);}}/></div>}</div>
        {embedded
          ?page?.library?.available===false
            ?<Callout tone="bad" role="alert">Sovereign can’t reach your Library. Reconnect the drive or check the folder in Storage.</Callout>
            :<p className="sk-hint sk-pad">These copies are in your Sovereign Library.</p>
          :<LibraryLocationSummary library={page?.library} onSettings={()=>navigate('settings')}/>}
        {target&&!opened?<Loading label="Opening your saved copy…"/>
          :target&&!opened?.copy?<Callout tone="warn" role="alert">{opened?.failed?'Couldn’t open this copy. Check your Library drive and try again.':'This copy is no longer in your Library.'}</Callout>
          :totalCopies===0?<Empty icon="library" title="Keep a model you care about" action={<div className="sk-actions"><button className="sk-btn sk-solid" onClick={()=>navigate('find')}>Find a model</button><button className="sk-btn sk-outline" disabled={busy} onClick={()=>{setAdoptPath('');setAdoptOpen(true);}}>Add from folder</button></div>}>Save a model from Find, add one you already downloaded on this computer, or open a recovery kit. You can recover a saved copy even when its original host is gone.</Empty>:<>
          {!target&&impact&&impact.saved_copies>0&&<p className="sk-library-guide" aria-label="Local preservation impact"><span><strong>{bytes(impact.saved_bytes)}</strong> safeguarded · <strong>{impact.rare_saved_copies}</strong> rare {impact.rare_saved_copies===1?'copy':'copies'} kept · {impact.sharing_running?<><strong>{bytes(impact.uploaded_this_month_bytes)}</strong> shared this month</>:<>Receive-only mode</>}</span><Help label="About local impact counts" title="How this is measured">{impact.scope_note}</Help></p>}
          {!embedded&&!target&&<p className="sk-library-guide"><span><strong>Keep it safe:</strong> save a recovery kit to another drive. <strong>Use it elsewhere:</strong> restore its files for a compatible model app.</span><Help label="About recovery kits and restored files" title="What is a recovery kit?">A recovery kit is one portable file containing this complete saved copy, its companions, original cards and signed evidence. Restore files creates a new folder; it does not install or run the model.</Help></p>}
          {(libraryQuery||libraryPurpose)&&<p className="sk-hint sk-pad">{copyResults?.total??visibleCopies.length} of {totalCopies} saved {totalCopies===1?'model':'models'} match</p>}
          <div className="sk-cards">{visibleCopies.map(copy=>{
            const adapter=Boolean(copy.details?.adapter_kind||adapters.ids?.has(copy.copy_id));
            const checking=embedded&&needsAdapterCheck(copy)&&!adapters.ids;
            const copyScarcity=impact?.by_copy?.[copy.copy_id];return <article className="sk-card sk-saved" key={copy.copy_id} ref={target?focusOpened:undefined} tabIndex={target?-1:undefined} aria-label={target?copy.name:undefined}><div className="sk-model-head"><Monogram text={initials(copy.name)}/><div className="sk-model-title"><h2>{copy.name}</h2><p className="sk-meta">{bytes(copy.size_bytes)} saved · {copy.member_count} saved {copy.member_count===1?'part':'parts'} <Help label="About saved components">The main model and its required companions are kept together. Their original files, model cards, licenses and provenance documents remain in the saved archive.</Help></p></div>{copyScarcity&&<span className="sk-tag" title="Observed across checked sources on this device">{copyScarcity.label}</span>}</div>{adapter&&<AdapterNote name={copy.name} kind={copy.details?.adapter_kind} base={copy.details?.base_model}/>}
              <ModelInformation adapter={adapter} details={copy.details}/>
              {copy.details?.multiple_weight_layouts&&<p className="sk-meta">This copy includes two sets of model files. Skulk needs to identify one complete set before it can start the model.</p>}
            {checking&&(adapters.failed?<div className="sk-actions"><span>Couldn’t check whether this copy needs a base model.</span><button className="sk-btn sk-outline" onClick={adapters.retry}>Try again</button></div>:<p className="sk-hint" role="status">Checking saved files…</p>)}
            {!checking&&<div className="sk-actions">
              <SavedModelActions adapter={adapter} copy={copy} busy={!embedded&&busy} onUse={()=>setHandoffCopy(copy)} onFind={name=>{navigate('find');findVersions(name);}}/>
              {!embedded&&<>
                <button className="sk-btn sk-outline" disabled={busy} onClick={()=>setBackupCopy(copy)}><Icon name="storage"/>Back up</button>
                <button className="sk-btn sk-outline" disabled={busy} onClick={()=>setSharingChoice(copy)}><Icon name="share"/>Share</button>
                <button className="sk-btn sk-outline" disabled={busy} onClick={()=>void saveKit(copy)}><Icon name="download"/>Save recovery kit</button>
                <button className="sk-btn sk-outline" disabled={busy} onClick={()=>void plan({kind:'restore',copy_id:copy.copy_id})}><Icon name="restore"/>Restore files</button>
              </>}
            </div>}
            {!embedded&&<div className="sk-actions"><button className="sk-btn sk-quiet" onClick={()=>setGuideCopy(copy.copy_id)}>Recovery instructions</button><RemoveCopy copy={copy} busy={busy} explainError={localError} onRemoved={refresh}/></div>}<Details summary="Verification details"><p>This fingerprint identifies the exact saved archive. Saving or restoring checks its contents again. Its signature does not grant registry approval or permission to run model code.</p><Mono value={copy.manifest_id} label="manifest identity"/></Details>
          </article>;})}</div>
          {embedded?copyTail.sentinel:<div className="sk-pager">{loadingMoreCopies?<Loading label="Loading more saved models…"/>:copyResults?.next_offset!=null&&<button className="sk-btn sk-outline" onClick={()=>{setLoadingMoreCopies(true);setCopyPages(shownCopyPages.current+1);}}>More saved models</button>}</div>}
          {!target&&copyResults&&!copyResults.next_offset&&visibleCopies.length===0&&<Empty icon="search" title="No saved models match">Try a different search or choose All model types. Your saved copies are still in Library.</Empty>}
        </>}
        </section>
      :area==='sharing'?<SovereignSharing copy={null} version={version} ask={keepAsk} onAsked={()=>setKeepAsk(null)} onClose={()=>setSharingCopy(null)} onStarted={()=>{navigate('activity');void refresh();}} onDialogChange={setSourceOpen}/>
      :area==='settings'?<SovereignSettings page={page??undefined} busy={busy} theme={theme} registryFingerprint={results?.anchor_sha256} explainError={localError} onToggleTheme={toggleTheme} onSharing={()=>navigate('sharing')} onChange={refresh} backups={<SovereignBackups copy={null} embedded onClose={()=>{epoch.current++;setBackupCopy(null);}} onPlan={reviewBackup} onDialogChange={setSourceOpen}/>}/>
      :managed&&!jobs.length?(page&&!error?managed.emptyActivity:null):<section><div className="sk-page-head"><div>{embedded?<h2>Downloads from Find</h2>:<h1>Activity</h1>}<p>{embedded?'Downloads continue while Skulk is running.':'You can leave this page while downloads run. If you quit Sovereign, downloads stop until you choose to continue.'}</p></div>{!embedded&&jobs.some(job=>!running(job))&&<ClearFinished busy={busy} onClear={()=>effect(async()=>{await api('desktop-activity-remove',{finished:true});await refresh();})}/>}</div>{jobs.length===0?<Empty icon="activity" title="No jobs yet">Start by finding a model or opening a recovery kit.</Empty>:<ul className="sk-list">{jobs.map(job=><li className="sk-card sk-job" data-live={running(job)?'true':undefined} key={job.job_id}><div className="sk-job-head"><div className="sk-model-title"><h2>{job.name}</h2>{job.name!==(kinds[job.kind]??job.kind)&&<p className="sk-meta">{kinds[job.kind]??job.kind}</p>}</div><Pill tone={running(job)?'live':job.state==='succeeded'?'ok':job.state==='failed'?'bad':'muted'}>{({queued:'Waiting',running:'Working',succeeded:'Done',failed:'Could not finish',cancelled:'Stopped',interrupted:'Interrupted'} as Record<string,string>)[job.state]??job.state}</Pill></div>{running(job)&&job.stages?<><StageRings stages={job.stages} phase={job.stage}/><button className="sk-btn sk-quiet" disabled={busy} onClick={()=>void effect(async()=>{await api('desktop-cancel',{job_id:job.job_id});await refresh();})}>Stop</button></>:running(job)&&<><p className="sk-stage" role="status">{job.state==='queued'?'Waiting for earlier work to finish…':job.kind==='share'?(job.sharing?.handoff_ready?'Sharing this public copy…':'Preparing the mirror and its sharing file…'):stages[job.stage??'']??'Working on this copy…'}</p><Progress label={kinds[job.kind]??'Working'}/><DownloadProgress received={job.bytes_received??0} reused={job.bytes_reused??0} kept={job.bytes_done} total={job.bytes_total}/><button className="sk-btn sk-quiet" disabled={busy} onClick={()=>void effect(async()=>{await api('desktop-cancel',{job_id:job.job_id});await refresh();})}>Stop</button></>}{job.state==='succeeded'&&job.sources&&<p className="sk-meta">{savedFrom(job.sources)}</p>}{askJob?.job_id===job.job_id&&job.copy_id&&<KeepAvailableAsk copyId={job.copy_id} busy={busy} onReview={()=>answerKeepAsk(job)} onNotNow={()=>answerKeepAsk(null)}/>}{job.state==='cancelled'&&job.error_code==='cancelled'&&<p>Stopped at your request. Your saved copies and completed backups are kept.</p>}{job.can_resume&&job.error_code==='origin_unavailable'?<Callout tone="warn">Hugging Face and community mirrors couldn’t finish this download. Resume to check the files you have and get the rest.</Callout>:job.can_resume&&job.error_code==='owner_restarted'?<p>Sovereign closed during this download. Resume to check what’s here and get the rest.</p>:job.error_code&&job.error_code!=='cancelled'&&<Callout tone="warn">{localError(job.error_code)}</Callout>}{job.state==='succeeded'&&job.kind==='source_metadata'&&<button className="sk-btn sk-solid" onClick={()=>{navigate('find');setReferenceJob(job.job_id);}}>Review signed model</button>}{job.state==='succeeded'&&job.kind==='kit_export'&&<a className="sk-btn sk-solid" href={new URL(`api/desktop-kit/${job.job_id}`,new URL('.',location.href)).href} download>Download recovery kit</a>}{job.kind==='share'&&running(job)&&job.sharing?.running&&<><p>HTTP listener active on this device. External reachability is not established.</p>{job.sharing.handoff_ready&&<a className="sk-btn sk-solid" href={new URL(`api/desktop-handoff/${job.job_id}`,new URL('.',location.href)).href} download>Save sharing file for recipient</a>}</>}{job.kind==='publish'&&job.temporary_sharing_files&&<><p>Temporary publication files remain from this attempt. Removing them keeps your Library and retained public mirrors.</p><button className="sk-btn sk-quiet" disabled={busy} onClick={()=>void effect(async()=>{await api('desktop-sharing-work-remove',{job_id:job.job_id});await refresh();})}>Remove temporary sharing files</button></>}{job.state==='succeeded'&&job.kind==='publish'&&<button className="sk-btn sk-solid" onClick={()=>navigate('sharing')}>Open Sharing</button>}{job.state==='succeeded'&&job.kind==='backup'&&<><p>Your complete recovery kit was saved and read back successfully. Older backups were kept. You can open this kit on a fresh device.</p><button className="sk-btn sk-outline" onClick={()=>void effect(async()=>{await api('desktop-reveal',{job_id:job.job_id});})}>Open backup folder</button></>}{job.state==='succeeded'&&job.kind==='restore'&&<><p>All captured files and documents were restored (copy-on-write when on the same drive). No runtime was installed or started.</p><div className="sk-actions"><button className="sk-btn sk-outline" onClick={()=>void effect(async()=>{await api('desktop-reveal',{job_id:job.job_id});})}>Open restored folder</button>{job.output&&<CopyButton value={job.output} label="restored folder path"/>}</div>{job.output&&<Details summary="Use with your model app"><p>Point your model runner at the restored files inside <code>{job.output}/members/</code>:</p><p className="sk-hint"><strong>llama.cpp / LM Studio:</strong> open or load any <code>.gguf</code> file inside <code>{job.output}/members/</code>.</p><p className="sk-hint"><strong>Ollama:</strong> create a <code>Modelfile</code> containing <code>FROM {job.output}/members/&lt;part&gt;/&lt;file&gt;.gguf</code> and run <code>ollama create my-model -f Modelfile</code>.</p></Details>}</>}{job.state==='succeeded'&&job.kind==='portable_export'&&<><p>Verified offline USB folder exported ({typeof job.receipt?.total_files==='number'?`${job.receipt.total_files} files`:'all files'} checked by SHA-256).</p><div className="sk-actions"><button className="sk-btn sk-outline" onClick={()=>void effect(async()=>{await api('desktop-reveal',{job_id:job.job_id});})}>Open portable folder</button>{job.output&&<CopyButton value={job.output} label="portable folder path"/>}</div>{typeof job.receipt?.verifier_command==='string'&&<Mono value={job.receipt.verifier_command} label="offline verification command"/>}</>}{job.state==='succeeded'&&job.kind==='car_export'&&<><p>Deterministic IPFS CAR v1 archive verified{typeof job.receipt?.block_count==='number'&&typeof job.receipt?.car_bytes==='number'?` (${job.receipt.block_count} blocks, ${bytes(job.receipt.car_bytes)})`:''}.</p>{typeof job.receipt?.root_cid==='string'&&<Mono value={job.receipt.root_cid} label="IPFS root CIDv1"/>}<div className="sk-actions"><button className="sk-btn sk-outline" onClick={()=>void effect(async()=>{await api('desktop-reveal',{job_id:job.job_id});})}>Open CAR folder</button>{typeof job.receipt?.ipfs_uri==='string'&&<CopyButton value={job.receipt.ipfs_uri} label="IPFS URI"/>}{job.output&&<CopyButton value={job.output} label="CAR file path"/>}</div></>}{job.state==='succeeded'&&job.kind==='hf_mirror'&&<><p>Published preserved mirror{typeof job.receipt?.target_repository==='string'?<> to <strong>{job.receipt.target_repository}</strong></>:''} with Sovereign provenance.</p>{job.output&&<><Mono value={job.output} label="Hugging Face mirror commit"/><div className="sk-actions"><CopyButton value={job.output} label="commit URL"/></div></>}</>}{!running(job)&&<div className="sk-actions">{job.can_resume&&<button className="sk-btn sk-outline" disabled={busy} onClick={()=>void plan({resume_job_id:job.job_id})}><Icon name="download"/>Resume download</button>}{activityCopy(job)}{!embedded&&<button className="sk-btn sk-quiet" disabled={busy} title={job.kind==='kit_export'?'Also deletes the recovery kit file Sovereign kept for this download':undefined} onClick={()=>void effect(async()=>{await api('desktop-activity-remove',{job_ids:[job.job_id]});await refresh();})}>Remove from Activity</button>}</div>}</li>)}</ul>}</section>}
      {area==='activity'&&<>{embedded?activityTail.sentinel:<div className="sk-pager">{loadingMoreActivity?<Loading label="Loading more activity…"/>:page?.next_offset!=null&&<button className="sk-btn sk-outline" onClick={()=>{setLoadingMoreActivity(true);setActivityPages(current=>current+1);}}>More activity</button>}</div>}{Boolean(page?.uploads?.length)&&<section aria-label="File transfers"><Label as="h2">File transfers</Label><p className="sk-hint">These are this application’s input copies. Removing a transfer keeps your original file, saved models and completed kits. Active imports keep their required transfer.</p><div className="sk-cards">{page?.uploads?.map(item=><article className="sk-card" key={item.upload_id}><h3>File transfer {item.upload_id.slice(0,8)}</h3><p className="sk-meta">{bytes(item.offset)} of {bytes(item.size_bytes)} · {item.complete?'read completely':'incomplete'}</p><button className="sk-btn sk-outline" disabled={busy} onClick={()=>void effect(async()=>{await api('desktop-upload-remove',{upload_id:item.upload_id});await refresh();})}>Remove transfer</button></article>)}</div></section>}</>}
      {uploading!==null&&<div className="sk-transfer" role="status"><p>Reading your recovery kit · {Math.floor(uploading)}%</p><Progress label="Importing recovery kit" value={uploading} max={100}/></div>}
      {!embedded&&<footer className="sk-footer"><span><Icon name="lock" size={14}/>Private storage on this device.</span><span>Sharing is opt-in. Skulk is optional.</span><NoticesLink/></footer>}
    </MainRegion>
    {sharingCopy&&<SovereignSharing copy={sharingCopy} version={version} onClose={()=>setSharingCopy(null)} onStarted={()=>{navigate('activity');void refresh();}} onDialogChange={setSourceOpen}/>}
    {backupCopy&&<SovereignBackups copy={backupCopy} onClose={()=>{epoch.current++;setBackupCopy(null);}} onPlan={reviewBackup} onDialogChange={setSourceOpen}/>}
    {embedded&&handoffCopy&&<ManagedUseSheet key={handoffCopy.copy_id+handoffCopy.manifest_id} copy={handoffCopy} onClose={()=>setHandoffCopy(null)}/>}
    {!embedded&&handoffCopy&&<RuntimeHandoffSheet key={handoffCopy.copy_id} copy={handoffCopy} busy={busy} explainError={localError} onClose={()=>setHandoffCopy(null)}/>}
    {portableOpen&&<PortableDriveSheet copies={copies} busy={busy} explainError={localError} onClose={()=>setPortableOpen(false)} onJobStarted={()=>{void refresh();}} onOpenActivity={()=>{setPortableOpen(false);navigate('activity');}}/>}
    {collectionsOpen&&<CollectionPlannerSheet busy={busy} explainError={localError} onClose={()=>setCollectionsOpen(false)} onPlanMirror={manifest=>plan({kind:'receive',origin:'mirror',manifest})}/>}
    {adoptOpen&&<AdoptLocalSheet initialPath={adoptPath} busy={busy} explainError={localError} onClose={()=>{setAdoptOpen(false);setAdoptPath('');}} onPlan={plan}/>}
    {journeyOpen&&<JourneyGuide onClose={()=>setJourneyOpen(false)}/>}
    {guideCopy&&<RecoveryGuide copyId={guideCopy} onClose={()=>setGuideCopy(null)}/>}
    {sharingChoice&&<Sheet kicker="Share a saved model" title={sharingChoice.name} back="Close sharing choices" onClose={()=>setSharingChoice(null)}>
      <Step n={1} title="Keep available for everyone"><p>Turn on one-switch sharing so this computer helps keep open-licence backups available over Sovereign and Pirate Face, with no extra disk space. Turn it off anytime.</p><div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>{const chosen=sharingChoice;setSharingChoice(null);navigate('sharing');setKeepAsk({copy_id:chosen.copy_id,name:chosen.name});}}>Help keep models available</button></div></Step>
      <Step n={2} title="Send a complete recovery kit"><p>Save one .foxkit file, then send it using your own drive or file-transfer service. The recipient can recover without keeping your computer online, without Skulk and without the original registry.</p><Callout tone="warn">The kit is not encrypted and keeps all captured metadata, which may include private details. Review the original capture and send it only to people you choose. No public mirror is started.</Callout><div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy} onClick={()=>void saveKit(sharingChoice)}>Save kit to send</button><button className="sk-btn sk-outline" onClick={()=>{setGuideCopy(sharingChoice.copy_id);setSharingChoice(null);}}>Recipient instructions</button></div></Step>
      <BridgeMirrorSection copy={sharingChoice} busy={busy} explainError={localError} onJobStarted={()=>{void refresh();}} onOpenActivity={()=>{setSharingChoice(null);navigate('activity');}}/>
      <Details summary="More ways to share · one-hour direct link">
        <Step n={3} title="Help others download from this computer"><p>Prepare a separate public copy, review redistribution terms, then choose whether to start a one-hour HTTP mirror. Your computer must stay awake and reachable. Direct sharing is not anonymous.</p><button className="sk-btn sk-outline" onClick={()=>{setSharingCopy(sharingChoice);setSharingChoice(null);}}>Review public mirror</button></Step>
      </Details>
    </Sheet>}
    {preflight&&!settingUp&&<Sheet kicker="Review before saving" title="Keep a copy" back="Close review" onClose={dismissPreflight}
      footer={<button className="sk-btn sk-outline" onClick={dismissPreflight}>Close</button>}>
      {preflight.error?<Callout role="alert" tone="warn">
        {preflight.error==='copy_lookup_failed'?localError(preflight.error):preflight.error==='storage_review_changed'?'Sovereign couldn’t confirm the Library location. Check Storage and try keeping this copy again.':
          preflight.error==='library_not_configured'?'Your Library isn’t ready yet. Check Storage and try keeping this copy again.':
          preflight.error==='hub_file_changed'||preflight.error==='hub_file_unknown'?'The files don’t match this listing. Refresh Find or try another version.':
          preflight.error==='complete_signed_file_map_required'?'This listing is missing file details. Try another version.':
          preflight.error==='host_unavailable'||preflight.error==='invalid_control'?'Sovereign couldn’t check this copy. Check your connection and try again.':
          localError(preflight.error).includes('Check Activity')?'Sovereign couldn’t verify this copy. Try again or choose another version.':localError(preflight.error)}
      </Callout>:<Loading label="Checking files and storage…"/>}
      <p className="sk-hint">No download has started.</p>
    </Sheet>}
    {review&&<Sheet kicker={review.kind==='receive'?'Review before saving':'Private recovery'}  title={kinds[review.kind]??review.kind} subtitle={`${review.name} · ${bytes(review.size_bytes)}`} back="Back" onClose={()=>{epoch.current++;setReview(null);setConfirmed(false);}} footer={<><span className="sk-foot-note">{review.expires_at*1000<=Date.now()?'This review expired. Close and review again.':`${bytes(review.size_bytes)} · ${storageBlock?'download unavailable':review.kind==='backup'?'private at your selected folder':saving&&(managed?.location&&managed.defaultId!=='device'||!managed&&page?.library?.path)?'private in your Library':embedded?'private in your Library':'private on this device'}`}</span><button className="sk-btn sk-solid" disabled={busy||(needsConfirmation(review)&&!confirmed)||termsPending(review.terms,termsFor===review.plan_id)||(needsOriginAck(review)&&originAckFor!==review.plan_id)||(review.kind==='kit_import'&&!review.threshold)||Boolean(storageBlock)||insufficientWorkingSpace(review)||review.expires_at*1000<=Date.now()} onClick={()=>void start()}>{busy?'Starting…':review.kind==='receive'?(typeof page?.openface_swarm==='boolean'?'Start download':'Keep a copy'):review.kind==='kit_import'?'Import verified copy':review.kind==='restore'?'Restore files':review.kind==='backup'?'Save verified backup':'Create recovery kit'}</button></>}>
      <Step n={1} title={review.name}>{review.adapter&&<AdapterNote name={review.name} base={review.details?.base_model}/>}{review.details&&<ModelInformation adapter={review.adapter} details={review.details}/>}{review.selectedPrecision&&<Row k="Quantization">{review.selectedPrecision}</Row>}<Row k={review.kind==='receive'?'Download size':'Size'}>{bytes(review.size_bytes)}</Row>{review.alternate_bytes&&review.archiveRequest&&<p>Sovereign will keep one complete set of weights, saving {bytes(review.alternate_bytes)}. <button type="button" className="sk-link" disabled={busy} onClick={()=>void plan({...review.archiveRequest,prefer_indexed:false})}>Review full archive</button></p>}{Array.isArray(review.selection?.files)&&review.selection.files.includes('consolidated.safetensors')&&review.selection.files.includes('model.safetensors.index.json')&&<p>This download includes both the single file and the split files. Keeping both can take twice the space.</p>}<WorkingSpaceReview value={review} destination={destination} blocked={storageBlock}/>{review.file_count!=null&&<Row k="Files">{review.file_count}</Row>}{review.projector_included&&<Row k="Image companion">Included with this copy · needed for picture inputs</Row>}{review.members&&<ul className="sk-members">{review.members.map((member,index)=><li key={index}><Icon name="check" size={14}/><span>{member}</span></li>)}</ul>}{review.member_count&&<Row k="Model and companion components">{review.member_count}</Row>}{review.card_id&&<Details summary="Verification details"><p>This fingerprint identifies the exact signed listing. Sovereign checks the files against it automatically. It doesn’t rate the model or tell you whether it runs on {computeTarget}.</p><Mono value={review.card_id} label="original signed card"/></Details>}{review.manifest_id&&(review.kind==='backup'?<Details summary="Verification details"><Mono value={review.manifest_id} label="exact archive"/></Details>:<Mono value={review.manifest_id} label="exact archive"/>)}</Step>
      {review.kind==='backup'&&<Step n={2} title="Backup destination"><Row k="Folder name">{review.destination_label}</Row><p className="sk-mono">{review.destination_path}</p>{review.same_filesystem&&<Callout tone="warn">This is on your Library’s filesystem. Choose another drive for protection against losing this device.</Callout>}<p>A complete kit is read back and checked before the backup succeeds. Disconnected or replaced folders stop the job. No older kit is overwritten or deleted.</p></Step>}
      <Step n={review.kind==='backup'?3:2} title={review.kind==='kit_import'?'Who made it is not proven':review.kind==='receive'?'File checks and privacy':'Provenance and privacy'}>{review.kind==='receive'?<><p>{review.origin==='mirror'?`This copy is listed by ${keptFrom(review.details as {mirrors?:string[];computers?:number}|undefined)}. ${({matches:'Its files match Hugging Face at the version it names.',differs:'Its files differ from what Hugging Face has at the version it names, so it may have been changed or re-uploaded.',unconfirmed:'Hugging Face couldn’t confirm where it came from, so it matches only the copy the mirrors keep.'} as Record<string,string>)[(review.details as {origin_check?:string}|undefined)?.origin_check??'unconfirmed']} Sovereign checks every file against its fingerprint and keeps it under your own key. It doesn’t check whether the model runs on ${computeTarget}.`:review.origin==='openface'?openFaceSummary(review):review.origin==='pirateface'?`This copy comes from the Pirate Face swarm. Hugging Face no longer has this model, so nothing independent can confirm where it came from. Sovereign checks every file against the fingerprint Pirate Face recorded from Hugging Face and keeps it under your own key. Peers in the swarm can see ${peerAddress}. Sovereign only downloads from them.`:review.origin==='local'?'This copy comes from a folder on this computer. Sovereign hashes every selected file, keeps your original folder untouched, and stores a verified copy under your own key. Nothing is uploaded unless you turned on sharing.':review.origin==='hub'?`This copy is pinned to one exact version. Sovereign will try Hugging Face first and check each file. Keeping a copy doesn’t guarantee it will run on ${computeTarget}.`:`Foxlight’s registry signed this listing. Sovereign checks every downloaded file against it and keeps the model’s original documents with your copy. It doesn’t check whether the model runs on ${computeTarget}.`}</p>{!!review.peer_sources?.length&&review.origin!=='pirateface'&&<p>If needed, Sovereign can ask {review.peer_sources.map(name=>name==='sovereign'?'Sovereign peers':name==='openface'?'OpenFace peers':'Pirate Face peers').join(' and ')} for the same files. Peers can see {peerAddress}. Every file must still match the fingerprints you reviewed.</p>}{review.archiveRequest&&needsOriginAck(review)&&page?.openface_swarm===false&&<Callout>
        <p>OpenFace peer downloads are off. Sovereign can still try community mirrors. Allowing peers gives you another way to get this copy and shows them {downloadAddress}.</p>
        <button className="sk-btn sk-outline" disabled={busy} onClick={async()=>{const request=review.archiveRequest,current=epoch.current;if(request&&await allowPeerDownloads('openface')&&epoch.current===current)await plan(request);}}>Allow OpenFace peers and review again</button>
      </Callout>}{needsOriginAck(review)&&<Consent checked={originAckFor===review.plan_id} onChange={value=>setOriginAckFor(value?review.plan_id:null)}>I understand Sovereign couldn’t confirm where this copy came from, and I want to keep it anyway.</Consent>}<p>The site hosting the files can see {downloadAddress} and which files you download. {review.origin_only?'Only Hugging Face will be used for this restricted model.':typeof page?.openface_swarm==='boolean'?'If a download slows down or stops, Sovereign can try a matching copy from another source.':'If it can’t provide a file, Sovereign asks community mirrors for the same verified file instead.'} Downloading doesn’t turn on sharing.</p>{review.historical&&<Callout tone="warn">The saved registry evidence is historical. It does not establish current publication or later revocation status. Continue only if you accept this exact historical selection.</Callout>}</>:review.kind==='kit_import'?<><Callout tone="warn">A kit can verify itself without proving who created it. Before accepting it, ask the person or publisher who sent it to confirm the exact archive, verification keys and signature requirements through a channel you already trust. A matching key does not grant registry approval or permission to run code.</Callout>{review.threshold&&review.minimum_signatures?<p>{signatureSummary({threshold:review.threshold,minimum_signatures:review.minimum_signatures})}</p>:<Row k="Required capture signatures">{review.threshold??'unavailable'}</Row>}{review.keys?.map(key=><Mono key={key} value={key} revoked={review.revoked_keys?.includes(key)} label={review.revoked_keys?.includes(key)?'revoked capture key':'capture verification key'}/>)}</>:<p>Every captured file is verified again. Cards, companions, unknown properties and signed source documents stay with the copy. Restoring writes a new folder; it does not execute a model or replace an installation.</p>}</Step>
      {review.terms&&<Step n={3} title="Licence terms"><TermsAcceptance terms={review.terms} accepted={termsFor===review.plan_id} onChange={value=>setTermsFor(value?review.plan_id:null)}/></Step>}
      {needsConfirmation(review)&&<Step n={review.terms?4:3} title="Your choice"><Consent checked={confirmed} onChange={setConfirmed}>{review.kind==='kit_import'?(review.minimum_signatures?'I checked and accept the active keys and signature requirements for this exact capture.':'I checked and accept these keys for this exact capture.'):'I accept this exact historical selection for private preservation.'}</Consent></Step>}
    </Sheet>}
  </>;
  if(embedded)return <SheetHost banner={messages}>{content}</SheetHost>;
  return <SheetHost banner={messages}><div className="sk-app">
    <a className="sk-skip" href="#sovereign-main">Skip to content</a>
    <header className="sk-header"><div className="sk-header-inner"><span className="sk-brand"><SovereignBrand theme={theme}/></span><nav className="sk-nav" aria-label="Sovereign areas">{(['find','library','sharing','activity','settings'] as Area[]).map(item=><button key={item} className="sk-nav-item" aria-current={area===item?'page':undefined} aria-describedby={item==='activity'&&activeCount>0?'sovereign-activity-count':undefined} onClick={()=>navigate(item)}><Icon name={item==='find'?'search':item==='library'?'library':item==='settings'?'settings':item==='sharing'?'share':'activity'}/><span>{item==='find'?'Find':item==='library'?'Library':item==='settings'?'Settings':item==='sharing'?'Sharing':'Activity'}</span>{item==='activity'&&activeCount>0&&<span className="sk-count" aria-hidden="true">{activeCount}</span>}</button>)}</nav>{activeCount>0&&<span id="sovereign-activity-count" className="sk-sr">{activeCount} {activeCount===1?'job':'jobs'} in progress</span>}<div className="sk-header-actions">{area==="find"&&!browse?/* First launch: the Recover card offers this; its button uses this same input. */<input ref={kitInput} className="sk-sr" aria-label="Open recovery kit" type="file" accept=".foxkit,.kit,application/octet-stream" disabled={busy} onChange={event=>{const file=event.target.files?.[0];if(file)void upload(file);event.target.value='';}}/>:<label className="sk-btn sk-quiet" title="Open recovery kit"><Icon name="restore"/><span className="sk-wide-only">Open recovery kit</span><span className="sk-narrow-only" aria-hidden="true">Recovery kit</span><input ref={kitInput} className="sk-sr" aria-label="Open recovery kit" type="file" accept=".foxkit,.kit,application/octet-stream" disabled={busy} onChange={event=>{const file=event.target.files?.[0];if(file)void upload(file);event.target.value='';}}/></label>}<button className="sk-icon-btn" aria-label="Getting started" title="Getting started" onClick={()=>setJourneyOpen(true)}><Icon name="info"/></button><button className="sk-icon-btn" aria-label="Change theme" onClick={toggleTheme}><Icon name={theme==='night'?'sun':'moon'}/></button></div></div></header>
    {content}
  </div></SheetHost>;
}


/** Wraps <main> inside SheetHost so any open sheet makes the page behind it inert. */
function MainRegion({embedded,inert,children}:{embedded:boolean;inert:boolean;children:ReactNode}){
  const sheetOpen=useSheetOpen();
  if(embedded)return <div inert={inert||sheetOpen}>{children}</div>;
  return <main id="sovereign-main" className="sk-main" inert={inert||sheetOpen}>{children}</main>;
}

/** Clears every finished entry from Activity after a second, confirming click. */
function ClearFinished({busy,onClear}:{busy:boolean;onClear:()=>Promise<unknown>}) {
  const [asking,setAsking]=useState(false);
  useEffect(()=>{if(!asking)return;const timer=setTimeout(()=>setAsking(false),6000);return()=>clearTimeout(timer);},[asking]);
  return asking?<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>{setAsking(false);void onClear();}}>Clear all finished entries</button><button className="sk-btn sk-quiet" onClick={()=>setAsking(false)}>Keep them</button></div>
    :<button className="sk-btn sk-outline" disabled={busy} onClick={()=>setAsking(true)}>Clear finished</button>;
}
