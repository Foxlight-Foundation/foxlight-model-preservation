import {createContext,useContext,useEffect,useMemo,useState,type ReactNode} from 'react';
import {api} from './client';
import type {ModelDetails} from './model-info';

export interface CopyTarget {copy_id:string;manifest_id:string}
interface SavedCopy extends CopyTarget {
  details?:ModelDetails;
  saved_selection?:{openface?:string;files?:string;catalog_id?:string;card_id?:string};
}
type Copies=Map<string,SavedCopy>;
interface Index {manifests:Copies;openface:Copies;files:Copies;cards:Copies;repositories:Map<string,string>}
const empty=():Index=>({manifests:new Map(),openface:new Map(),files:new Map(),cards:new Map(),repositories:new Map()});
interface LibraryIndex extends Index {
  open:(target:CopyTarget)=>void;
  findVersions:(repository:string)=>void;
}
const LibraryContext=createContext<LibraryIndex|null>(null);

export function useFindLibrary(){
  const library=useContext(LibraryContext);
  if(!library)throw new Error('Find requires a local Library');
  return library;
}

// A portable archive may carry a source label such as "huggingface" in
// its format field. Show file formats here without implying a supplier.
const formats=new Map([
  ['gguf','GGUF'],['mlx','MLX'],['safetensors','Safetensors'],['onnx','ONNX'],['ggml','GGML'],
]);

function indexCopies(copies:SavedCopy[]):Index {
  const index=empty();
  for(const copy of copies){
    const {manifest_id,details}=copy;
    // Keep the same first receipt as the exact ID resolver, even after a second import.
    if(manifest_id&&copy.copy_id&&!index.manifests.has(manifest_id))index.manifests.set(manifest_id,copy);
    const selection=copy.saved_selection;
    if(selection?.openface&&!index.openface.has(selection.openface))index.openface.set(selection.openface,copy);
    if(selection?.files&&!index.files.has(selection.files))index.files.set(selection.files,copy);
    if(selection?.catalog_id&&selection.card_id){
      const key=JSON.stringify([selection.catalog_id,selection.card_id]);
      if(!index.cards.has(key))index.cards.set(key,copy);
    }
    const repository=details?.repository;
    if(!repository)continue;
    const format=formats.get(details.format?.trim().toLowerCase()??'');
    const quantization=details.quantization?.trim();
    const version=[format,quantization&&!/^(unknown|none|n\/a)$/i.test(quantization)?quantization:null].filter(Boolean).join(' · ');
    const prior=index.repositories.get(repository);
    // Don't arbitrarily pick one format when several are saved.
    index.repositories.set(repository,prior===undefined||prior===version?version:'');
  }
  return index;
}

/** Read bounded local metadata once per Library change, independently of Find queries.
 * The home page includes only the first few records, without repository details. */
export function FindLibrary({copies,count,latest,available,open,findVersions,children}:{
  copies:SavedCopy[];count:number;latest?:string|null;available?:boolean;open:LibraryIndex['open'];findVersions:LibraryIndex['findVersions'];children:ReactNode
}){
  const key=JSON.stringify([count,latest,available,copies.map(item=>item.copy_id)]);
  const [saved,setSaved]=useState<{key:string;index:Index}|null>(null);
  useEffect(()=>{
    setSaved(null);
    if(!count)return;
    let active=true;
    async function load(){
      const all:SavedCopy[]=[];
      let offset=0;
      while(active&&offset<count){
        const page=await api<{results:SavedCopy[];next_offset:number|null;stored_total:number}>('desktop-copy-search',{query:'',purpose:'',offset});
        if(!active||page.stored_total!==count)return;
        all.push(...page.results);
        if(page.next_offset===null)break;
        if(page.next_offset<=offset)return;
        offset=page.next_offset;
      }
      if(active&&all.length===count)setSaved({key,index:indexCopies(all)});
    }
    // Missing optional metadata must never prevent searching or saving.
    void load().catch(()=>{});
    return()=>{active=false;};
  },[key,count]);
  const index=saved?.key===key?saved.index:indexCopies(copies);
  return <LibraryContext.Provider value={{...index,open,findVersions}}>{children}</LibraryContext.Provider>;
}

// Match hub_recipe's sorted Unicode paths and compact identity JSON. A
// torrent rescue is distinct from an authenticated Hugging Face selection.
function fileKey(repository:string,revision:string,paths:Iterable<string>){
  const files=Array.from(paths).sort((a,b)=>{
    // Python orders Unicode scalars, while JS compares UTF-16 code units.
    for(let i=0;i<Math.min(a.length,b.length);i++){
      const diff=a.codePointAt(i)!-b.codePointAt(i)!;
      if(diff)return diff;
    }
    return a.length-b.length;
  });
  return JSON.stringify({files,repository,revision});
}

async function fileId(key:string,torrent:string){
  const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(key));
  const hex=Array.from(new Uint8Array(hash),byte=>byte.toString(16).padStart(2,'0')).join('');
  return (torrent?torrent+':':'')+'hub:'+hex;
}

export async function defaultSaved(files:Copies,review:{repository:string;revision:string;default_files:string[]},torrent=''){
  if(!files.size)return false;
  const key=fileKey(review.repository,review.revision,review.default_files);
  return fileId(key,torrent).then(id=>files.has(id),()=>false);
}

/** Match only after a review pins the exact files. Never send the Library to a source. */
export function useSavedFiles(review:{repository:string;revision?:string|null}|null,selected:Set<string>,torrent=''){
  const {files,open}=useFindLibrary();
  const key=useMemo(()=>files.size&&review?.revision&&selected.size
    ?fileKey(review.repository,review.revision,selected):null,[files.size,review,selected]);
  const [result,setResult]=useState<{key:string;torrent:string;id?:string}|null>(null);
  useEffect(()=>{
    if(!key)return;
    let active=true;
    void fileId(key,torrent).then(id=>{if(active)setResult({key,torrent,id});},
      ()=>{if(active)setResult({key,torrent});});
    return()=>{active=false;};
  },[key,torrent]);
  const current=result?.key===key&&result.torrent===torrent?result:null;
  const copy=current?.id?files.get(current.id):undefined;
  return {checking:Boolean(key&&!current),openSaved:copy?()=>open(copy):undefined};
}

/** A repository alone never identifies a particular copy. */
export function LibraryNote({repository,manifests=[],mixed=false,selected=false}:{
  repository?:string|null;manifests?:string[];mixed?:boolean;selected?:boolean
}){
  const saved=useFindLibrary();
  const matched=selected||manifests.some(id=>saved.manifests.has(id));
  const version=repository?saved.repositories.get(repository):undefined;
  if(!matched&&version===undefined)return null;
  const exact=matched&&!mixed;
  return <p className="sk-meta sk-wrap"><span className="sk-signed">{exact?'In your Library':'A version is in your Library'}</span>{!exact&&version&&<> · {version}</>}</p>;
}

// Activity has the unique operation receipt even when the copy is off the
// first page. Find additionally pins the manifest it showed in the result.
export type LibraryTarget=CopyTarget|{activityReceipt:string};

/** Recheck the receipt and the archive together. A new import of the same
 * archive must not replace a removed receipt while a result is on screen. */
export function useOpenedCopy<T extends CopyTarget>(target:LibraryTarget|null,libraryKey:string){
  const [result,setResult]=useState<{target:LibraryTarget;key:string;copy?:T;failed?:boolean}|null>(null);
  useEffect(()=>{
    if(!target)return;
    let active=true;
    async function find(wanted:LibraryTarget){
      let offset=0;
      while(active){
        const page=await api<{results:T[];next_offset:number|null;stored_total:number}>('desktop-copy-search',{query:'',purpose:'',offset});
        if(!active)return;
        const copy=page.results.find(row=>'activityReceipt' in wanted
          ?row.copy_id===wanted.activityReceipt
          :row.copy_id===wanted.copy_id&&row.manifest_id===wanted.manifest_id);
        if(copy||page.next_offset===null){
          setResult({target:wanted,key:libraryKey,copy});
          return;
        }
        if(page.next_offset<=offset||page.next_offset>=page.stored_total)throw new Error('invalid_copy_page');
        offset=page.next_offset;
      }
    }
    void find(target).catch(()=>{if(active)setResult({target,key:libraryKey,failed:true});});
    return()=>{active=false;};
  },[target,libraryKey]);
  return result?.target===target&&result.key===libraryKey?result:null;
}

/** An exact ID may be the only result. Searching for related releases is
 * a separate, explicit action and keeps the user's current source switches. */
export function OtherVersions({repository}:{repository?:string|null}){
  const {findVersions}=useFindLibrary();
  return repository&&/^[A-Za-z0-9][A-Za-z0-9_.-]*\/[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(repository)&&repository.length<=200
    ?<button className="sk-btn sk-outline" onClick={()=>findVersions(repository)}>Search for other versions of {repository}</button>
    :<p className="sk-hint">Search by model name to find other versions.</p>;
}
