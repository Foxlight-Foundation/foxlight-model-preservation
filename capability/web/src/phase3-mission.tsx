import {useEffect,useRef,useState} from 'react';
import {api,bytes,errorText} from './client';
import {Callout,CopyButton,Icon,Mono,Pill,Row,Sheet,Step} from './ui';

interface CopySummary {copy_id:string;manifest_id:string;name:string;size_bytes:number}
interface CopyPage {results:CopySummary[];next_offset:number|null}

interface PortableExportResult {destination:string;label:string;model_count:number;total_files:number;total_bytes:number;manifest_path:string;verifier_script:string;verifier_command?:string}
interface CollectionCandidate {manifest_id:string;name:string;total_bytes:number;format:string;licence:string|null;tags:string[];rationale:string;copies_seen:number}
interface CollectionPlanResult {collection_id:string;title:string;curator:string;strategy:string;budget_bytes:number;planned_bytes:number;remaining_budget_bytes:number;selected:CollectionCandidate[];already_saved:{manifest_id:string;name:string;total_bytes:number}[];skipped:{manifest_id:string;name:string;total_bytes:number;reason:string}[];trust_note:string}

const quoteShellPath=(value:string)=>`"${value.replace(/\\/g,'\\\\').replace(/"/g,'\\"')}"`;

const missionError=(code:string,explainError?:(code:string)=>string)=>({
  portable_destination_exists:'That destination folder already exists. Choose a new folder name or leave it blank.',
  portable_verification_failed:'Offline verification failed on the exported files. Nothing partial was kept.',
  portable_drive_unavailable:'That drive folder could not be opened.',
  portable_manifest_missing:'That folder does not contain a PORTABLE_MANIFEST.json file.',
  portable_manifest_invalid:'That PORTABLE_MANIFEST.json file is malformed or unsupported.',
  collection_metadata_too_large:'That signed collection exceeds Sovereign’s metadata limit.',
  collection_invalid:'That collection or trust profile JSON could not be verified. Check the pasted JSON and curator key.',
} as Record<string,string>)[code]??(explainError?explainError(code):errorText(code));

/** Save one or more verified Library copies into a self-contained offline USB / external drive kit. */
export function PortableDriveSheet({copies,busy,explainError,onClose}:{copies:CopySummary[];busy:boolean;explainError?:(code:string)=>string;onClose:()=>void}) {
  const [allCopies,setAllCopies]=useState<CopySummary[]>(copies);
  const [loadingCopies,setLoadingCopies]=useState(false);
  const [selected,setSelected]=useState<Set<string>>(()=>new Set(copies.map(c=>c.copy_id)));
  const selectionTouched=useRef(false);
  const [label,setLabel]=useState('Sovereign Portable Offline Library');
  const [destination,setDestination]=useState('');
  const [working,setWorking]=useState(false),[error,setError]=useState(''),[result,setResult]=useState<PortableExportResult|null>(null);

  useEffect(()=>{
    let live=true;
    async function loadAll(){
      setLoadingCopies(true);
      try{
        const collected:CopySummary[]=[];
        const seen=new Set<string>();
        let offset:number|null=0;
        for(let page=0;page<50&&offset!==null;page++){
          const batch:CopyPage=await api<CopyPage>('desktop-copy-search',{query:'',purpose:'',offset});
          for(const item of batch.results){
            if(!seen.has(item.copy_id)){seen.add(item.copy_id);collected.push(item);}
          }
          offset=batch.next_offset;
        }
        if(!live||collected.length===0)return;
        setAllCopies(collected);
        if(!selectionTouched.current){
          setSelected(new Set(collected.map(item=>item.copy_id)));
        }
      }catch{
        /* Keep initial dashboard preview copies if pagination is unavailable. */
      }finally{
        if(live)setLoadingCopies(false);
      }
    }
    void loadAll();
    return()=>{live=false;};
  },[]);

  const toggle=(id:string)=>{selectionTouched.current=true;setSelected(current=>{const next=new Set(current);if(next.has(id))next.delete(id);else next.add(id);return next;});};
  const totalBytes=allCopies.filter(c=>selected.has(c.copy_id)).reduce((sum,c)=>sum+c.size_bytes,0);

  async function runExport(){
    if(selected.size===0)return;
    setWorking(true);setError('');
    try{
      const res=await api<PortableExportResult>('desktop-portable-drive-export',{
        copy_ids:[...selected],
        label:label.trim()||'Sovereign Portable Offline Library',
        ...(destination.trim()?{destination:destination.trim()}:{}),
      });
      setResult(res);
    }catch(err){setError(err instanceof Error?err.message:'host_unavailable');}
    finally{setWorking(false);}
  }

  return <Sheet kicker="Offline portability" title="Save to USB / Offline Drive" back="Close portable drive export" onClose={onClose} footer={!result?<button className="sk-btn sk-solid" disabled={busy||working||selected.size===0} onClick={()=>void runExport()}>{working?'Exporting & verifying…':`Export ${selected.size} ${selected.size===1?'model':'models'} · ${bytes(totalBytes)}`}</button>:<button className="sk-btn sk-solid" onClick={onClose}>Done</button>}>
    {error&&<Callout tone="bad" role="alert">{missionError(error,explainError)}</Callout>}
    {!result?<>
      <Step n={1} title="Select verified models to carry offline">
        <p>Sovereign verifies every byte and writes a self-contained portable folder with <code>SHA256SUMS</code>, plain-English instructions (Skulk, Ollama, llama.cpp, LM Studio, MLX), and a zero-dependency <code>verify_offline.py</code> script that checks every file offline without requiring Sovereign to be installed.</p>
        {loadingCopies&&<p className="sk-meta">Loading full Library list…</p>}
        <ul className="sk-list">{allCopies.map(copy=><li className="sk-list-row" key={copy.copy_id}><label className="sk-check"><input type="checkbox" checked={selected.has(copy.copy_id)} disabled={working||busy} onChange={()=>toggle(copy.copy_id)}/> <span><strong>{copy.name}</strong></span></label><span className="sk-meta">{bytes(copy.size_bytes)}</span></li>)}</ul>
      </Step>
      <Step n={2} title="Drive folder & label">
        <label className="sk-field">Kit label<input className="sk-input" value={label} maxLength={120} onChange={event=>setLabel(event.target.value)}/></label>
        <label className="sk-field">Destination folder on USB or external drive (optional)<input className="sk-input" value={destination} placeholder="/Volumes/MY-USB/sovereign-offline" autoComplete="off" spellCheck={false} onChange={event=>setDestination(event.target.value)}/></label>
        <Callout tone="warn">Portable drive folders are unencrypted so they can be verified and used offline with standard tools. Use OS disk encryption (FileVault, LUKS, BitLocker) if you need physical drive confidentiality.</Callout>
      </Step>
    </>:<>
      <Callout tone="ok">Exported and verified {result.model_count} {result.model_count===1?'model':'models'} ({result.total_files} files, {bytes(result.total_bytes)}).</Callout>
      <Row k="Portable folder"><span className="sk-wrap">{result.destination}</span></Row>
      <div className="sk-actions"><CopyButton value={result.destination} label="portable folder path"/></div>
      <Mono value={result.verifier_command??`python3 ${quoteShellPath(result.verifier_script)}`} label="offline verification command"/>
    </>}
  </Sheet>;
}

/** Verify a decentralized signed collection and plan which models fit inside a user's disk budget. */
export function CollectionPlannerSheet({busy,explainError,onClose,onPlanMirror}:{busy:boolean;explainError?:(code:string)=>string;onClose:()=>void;onPlanMirror:(manifestId:string)=>Promise<boolean>}) {
  const [envelopeJson,setEnvelopeJson]=useState('');
  const [trustJson,setTrustJson]=useState('');
  const [budgetGb,setBudgetGb]=useState('20');
  const [strategy,setStrategy]=useState<'rarest_first'|'compact_first'|'listed_order'>('rarest_first');
  const [working,setWorking]=useState(false),[error,setError]=useState(''),[plan,setPlan]=useState<CollectionPlanResult|null>(null);
  const planSeq=useRef(0);

  async function runPlan(){
    const gb=Number.parseFloat(budgetGb);
    if(!Number.isFinite(gb)||gb<=0){setError('invalid_control');return;}
    const seq=++planSeq.current;
    setWorking(true);setError('');
    try{
      const res=await api<CollectionPlanResult>('desktop-collection-plan',{
        envelope_json:envelopeJson.trim(),
        trust_json:trustJson.trim(),
        budget_bytes:Math.floor(gb*1024**3),
        strategy,
      });
      if(seq!==planSeq.current)return;
      setPlan(res);
    }catch(err){if(seq===planSeq.current)setError(err instanceof Error?err.message:'host_unavailable');}
    finally{if(seq===planSeq.current)setWorking(false);}
  }

  return <Sheet kicker="Decentralized curation" title="Signed collections & budget planner" back="Close signed collections" onClose={onClose} footer={<button className="sk-btn sk-solid" disabled={busy||working||!envelopeJson.trim()||!trustJson.trim()} onClick={()=>void runPlan()}>{working?'Verifying collection…':'Verify & plan within budget'}</button>}>
    {error&&<Callout tone="bad" role="alert">{missionError(error,explainError)}</Callout>}
    <Step n={1} title="Verify a signed collection">
      <p>Paste any DSSE-signed collection document alongside the curator’s independent trust profile. Collections only curate candidates: every model still verifies against its exact manifest ID before saving.</p>
      <label className="sk-field">Signed collection JSON<textarea className="sk-input" rows={4} value={envelopeJson} disabled={busy||working} placeholder='{"payloadType":"application/vnd.foxlight.model-preservation.collection.v1+json",...}' onChange={event=>{planSeq.current+=1;setEnvelopeJson(event.target.value);setPlan(null);}}/></label>
      <label className="sk-field">Independent curator trust profile JSON<textarea className="sk-input" rows={4} value={trustJson} disabled={busy||working} placeholder='{"schema_version":"foxlight.model-preservation.trust.v1",...}' onChange={event=>{planSeq.current+=1;setTrustJson(event.target.value);setPlan(null);}}/></label>
    </Step>
    <Step n={2} title="Set your disk budget & priority">
      <label className="sk-field">Disk budget (GiB)<input className="sk-input" type="number" min="0.5" step="0.5" value={budgetGb} disabled={busy||working} onChange={event=>{planSeq.current+=1;setBudgetGb(event.target.value);setPlan(null);}}/></label>
      <label className="sk-field">Priority rule<select className="sk-input" value={strategy} disabled={busy||working} onChange={event=>{planSeq.current+=1;setStrategy(event.target.value as 'rarest_first'|'compact_first'|'listed_order');setPlan(null);}}><option value="rarest_first">Prioritize rarest copies seen</option><option value="compact_first">Compact models first (most models in budget)</option><option value="listed_order">Curator’s listed order</option></select></label>
    </Step>
    {plan&&<Step n={3} title={`${plan.title} · ${bytes(plan.planned_bytes)} of ${bytes(plan.budget_bytes)}`}>
      <p className="sk-meta">Curated by {plan.curator} · {plan.selected.length} selected · {plan.already_saved.length} already in Library · {plan.skipped.length} skipped</p>
      <p className="sk-hint">{plan.trust_note}</p>
      {plan.selected.length===0?<p className="sk-hint">No additional models fit inside this budget (or everything in this collection is already safeguarded in your Library).</p>
        :<ul className="sk-list">{plan.selected.map(item=><li className="sk-list-row" key={item.manifest_id}>
          <div>
            <strong>{item.name}</strong>
            <p className="sk-meta">{item.format.toUpperCase()} · {bytes(item.total_bytes)} · {item.copies_seen} {item.copies_seen===1?'copy':'copies'} seen</p>
            {item.rationale&&<p className="sk-hint">{item.rationale}</p>}
          </div>
          <div className="sk-actions">
            {item.copies_seen<=2&&<Pill tone="live">Rare</Pill>}
            <button className="sk-btn sk-solid" disabled={busy} onClick={()=>{void onPlanMirror(item.manifest_id).then(ok=>{if(ok)onClose();});}}><Icon name="download"/>Keep a copy</button>
          </div>
        </li>)}</ul>}
    </Step>}
  </Sheet>;
}
