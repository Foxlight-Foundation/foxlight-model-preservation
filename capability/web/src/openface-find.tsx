import {useFindLibrary} from './find-library';
import {useEffect,useRef,useState} from 'react';
import {api,requestId,bytes} from './client';
import {Callout,Details,Mono,Pill} from './ui';

export interface OpenFaceResult {supports_indexed_save?:boolean;selection_id:string;repository:string;revision:string;subset:string;part_index:number;part_total:number;size_bytes:number;reported_full_copies:number|null;reported_partial_copies:number|null;observed_at:string}
interface Witness {fingerprint:string;label:string;label_bound:boolean;signed_at:string|null;enrolled:boolean}
export interface Review extends OpenFaceResult {include_prefixes:string[];file_count:number;files:{path:string;size_bytes:number;sha256:string}[];files_next_offset:number|null;entry_sha256:string;metainfo_sha256:string;infohash_v1:string;infohash_v2:string;cached:boolean;witness_verification:{status:string;valid_key_count:number;enrolled_key_count:number;witnesses:Witness[]}}

/** Translate bounded discovery failures without exposing raw supplier errors. */
export function openFaceError(code:string):string{
  const messages:Record<string,string>={
    openface_response_invalid:'Some results couldn’t be displayed. Try searching again.',
    openface_source_changed:'The OpenFace catalog changed. Search again to see its current listings.',
    openface_source_invalid:'Review the HTTPS catalog address in Settings and save it again.',
    openface_search_not_enabled:'Turn on OpenFace search first, or search saved listings only.',
    openface_busy_try_again:'An earlier metadata request is stopping. Try again in a moment.',
    openface_cancelled:'The metadata request stopped.',
    openface_deadline_exceeded:'The metadata request took too long and was stopped.',
    openface_metadata_budget_exceeded:'This request exceeded its metadata allowance and was stopped.',
    openface_link_ambiguous:'Several versions are saved. Search by model name to choose one.',
    openface_not_cached:'Those exact records are no longer in the metadata cache. Search online and review them again.',
    openface_cache_invalid:'Saved OpenFace metadata could not be checked. Clear it in Settings and review fresh records.',
    openface_cache_storage_unavailable:'There is not enough available space to retain this metadata.',
    openface_not_listed:'This catalog no longer lists that selection.',
    openface_rate_limited:'The catalog is limiting requests. Try again later.',
    openface_unavailable:'The catalog could not be reached.',
    openface_metadata_too_large:'The catalog sent metadata beyond the supported size limit.',
    openface_selection_differs:'The catalog now lists a different version or archive. Search again and review the new selection.',
    openface_witness_invalid:'A witness signature did not match. This metadata was refused.',
    openface_witness_threshold_not_met:'The selected metadata-witness policy was not satisfied.',
    openface_witness_profile_invalid:'This witness record uses an unsupported or invalid metadata profile.',
  };
  return messages[code]??'The OpenFace listing couldn’t be checked. Try again.';
}

/** Review the exact observed selection; only subsequent file pages use cache. */
export function OpenFaceReview({row,offline,initial,onClose,explainError,canSave=false,onSave,busy}:{onSave?:()=>void;busy?:boolean;row:OpenFaceResult;offline:boolean;canSave?:boolean;initial?:Review;onClose?:()=>void;explainError:(code:string)=>string}){
  const library=useFindLibrary();
  const saved=library.openface.get(row.selection_id);
  const [review,setReview]=useState<Review|null>(initial??null),[offset,setOffset]=useState(0),[loading,setLoading]=useState(!initial),[error,setError]=useState('');
  const retained=useRef(Boolean(initial));
  useEffect(()=>{
    if(initial&&offset===0){setReview(initial);setLoading(false);setError('');return;}
    let live=true;const request_id=requestId();setLoading(true);setError('');
    void api<Review>('desktop-openface-review',{selection_id:row.selection_id,offline:offline||retained.current,files_offset:offset,request_id})
      .then(value=>{if(live){retained.current=true;setReview(value);}}).catch(err=>{if(live)setError(err instanceof Error?err.message:'openface_unavailable');})
      .finally(()=>{if(live)setLoading(false);});
    return()=>{live=false;void api('desktop-openface-cancel',{request_id}).catch(()=>{});};
  },[row.selection_id,offline,offset,initial]);
  return <div className="sk-file-review" aria-label="OpenFace metadata review">
    <h4>OpenFace version and files</h4>
    {loading&&<p role="status">Checking the listing…</p>}
    {error&&<Callout tone="bad" role="alert">{explainError(error)}</Callout>}
    {review&&!loading&&!error&&<>
      <p className="sk-meta sk-wrap">{review.part_total?'Part '+review.part_index+' of '+review.part_total:review.subset||'OpenFace archive'} · {review.file_count} {review.file_count===1?'file':'files'} · {bytes(review.size_bytes)}{review.cached?' · saved listing':''}</p>
      <Mono value={review.revision} label="exact revision"/>
      <Callout>
        {saved?'This selection is in your Library. This review hasn’t rechecked your files.'
          :offline?'You’re viewing a saved listing. The model files haven’t been checked.'
          :canSave?'The listing is consistent. Sovereign checks each file when you save it.'
          :'You can’t save this listing from OpenFace yet. The model files haven’t been checked.'}
      </Callout>
      <Details summary={`Files · ${offset+1}–${offset+review.files.length} of ${review.file_count}`}><ul className="sk-list">{review.files.map(file=><li className="sk-list-row" key={file.path}><span className="sk-wrap">{file.path}</span><span className="sk-meta">{bytes(file.size_bytes)}</span></li>)}</ul></Details>
      <div className="sk-actions">{offset>0&&<button className="sk-btn sk-quiet" onClick={()=>setOffset(Math.max(0,offset-100))}>Previous files</button>}{review.files_next_offset!==null&&<button className="sk-btn sk-outline" onClick={()=>setOffset(review.files_next_offset!)}>More files</button>}</div>
      <Details summary="Archive scope">
        {review.subset&&<p className="sk-wrap">{review.subset}</p>}
        <p>{review.part_total>0?'Only this part is included.':'This archive may not include the whole repository.'}</p>
        {review.include_prefixes?.length?<><p>Included folders and file prefixes</p><ul>{review.include_prefixes.map(prefix=><li className="sk-wrap" key={prefix}><code>{prefix}</code></li>)}</ul></>:<p>No path-prefix filter declared.</p>}
      </Details>
      <Details summary="Witness evidence">
        <p><Pill tone="muted">{review.witness_verification.status==='unsigned'?'No witness signatures':`${review.witness_verification.valid_key_count} witness ${review.witness_verification.valid_key_count===1?'key':'keys'} checked`}</Pill> {review.witness_verification.enrolled_key_count===0?'No witness key has been enrolled for this review.':'The selected metadata-witness policy passed.'} Witness signatures do not establish publisher identity or permission to run a model.</p>
        {review.witness_verification.witnesses.map((w,i)=><div key={`${w.fingerprint}-${i}`}><Mono value={w.fingerprint} label="witness key"/><p>{w.label_bound?w.label:'Legacy witness name and date are not signed.'}{w.signed_at&&` · ${w.signed_at}`}</p></div>)}
      </Details>
      <Details summary="Original record fingerprints"><p>The manifest and torrent describe the same files.</p><Mono value={review.entry_sha256} label="original catalog entry"/><Mono value={review.metainfo_sha256} label="original torrent document"/><Mono value={review.infohash_v1} label="torrent v1"/><Mono value={review.infohash_v2} label="torrent v2"/></Details>
      {!initial&&saved?<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={()=>library.open(saved)}>Open in Library</button></div>:onSave&&<div className="sk-actions"><button className="sk-btn sk-solid" disabled={busy} onClick={onSave}>Keep a copy</button></div>}
    </>}
    {onClose&&<button className="sk-btn sk-quiet" onClick={onClose}>Close review</button>}
  </div>;
}

/** Separate endpoint/search choice, retained metadata and model-transfer grants. */
export function OpenFaceSourceSetting({source,enabled,invalid,busy,onChange,explainError}:{source:string;enabled:boolean;invalid:boolean;busy:boolean;onChange:()=>Promise<void>;explainError:(code:string)=>string}){
  const [address,setAddress]=useState(source),[working,setWorking]=useState(false),[error,setError]=useState(''),[cleared,setCleared]=useState(false);
  useEffect(()=>{setAddress(source);},[source]);
  async function change(body:Record<string,unknown>,clear=false){setWorking(true);setError('');setCleared(false);try{await api(clear?'desktop-openface-cache-clear':'desktop-openface-source',body);setCleared(clear);await onChange();}catch(err){setError(err instanceof Error?err.message:'openface_source_invalid');}finally{setWorking(false);}}
  return <article className="sk-card sk-setting" aria-label="OpenFace search">
    <div className="sk-model-head"><h3>Search OpenFace</h3><label className="sk-switch"><input type="checkbox" role="switch" aria-label="Search OpenFace" checked={enabled} disabled={busy||working||invalid} onChange={event=>void change({enabled:event.target.checked})}/><span>{enabled?'On':'Off'}</span></label></div>
    <p>Your search words and metadata requests go to the catalog below. This does not enable model downloads, peer connections, sharing or availability reporting.</p>
    <label className="sk-field"><span>OpenFace catalog address</span><input className="sk-input" type="url" maxLength={2048} value={address} onChange={event=>setAddress(event.target.value)} disabled={busy||working}/></label>
    <div className="sk-actions"><button className="sk-btn sk-outline" disabled={busy||working} onClick={()=>void change({source:address,enabled:invalid?false:enabled})}>Save catalog address</button><button className="sk-btn sk-quiet" disabled={busy||working} onClick={()=>void change({},true)}>Clear saved OpenFace metadata</button></div>
    <p className="sk-hint">Saved metadata supports offline searching and review. Turning search off stops current requests and keeps these records until you clear them. Saved models are unaffected.</p>
    {cleared&&<p className="sk-hint" role="status">Saved OpenFace metadata cleared.</p>}
    {(invalid||error)&&<Callout tone="bad" role="alert">{explainError(error||'openface_source_invalid')}</Callout>}
  </article>;
}
