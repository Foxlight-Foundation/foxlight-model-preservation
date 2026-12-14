import {createContext,useContext,useEffect,useState,type ReactNode} from 'react';
import {api} from './client';
import type {ModelDetails} from './model-info';

interface SavedCopy {copy_id:string;manifest_id:string;details?:ModelDetails}
interface Index {manifests:Set<string>;repositories:Map<string,string>}
const empty=():Index=>({manifests:new Set(),repositories:new Map()});
const LibraryContext=createContext<Index>(empty());

// A portable archive may carry a source label such as "huggingface" in
// its format field. Show file formats here without implying a supplier.
const formats=new Map([
  ['gguf','GGUF'],['mlx','MLX'],['safetensors','Safetensors'],['onnx','ONNX'],['ggml','GGML'],
]);

function indexCopies(copies:SavedCopy[]):Index {
  const index=empty();
  for(const {manifest_id,details} of copies){
    if(manifest_id)index.manifests.add(manifest_id);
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
export function FindLibrary({copies,count,latest,available,children}:{
  copies:SavedCopy[];count:number;latest?:string|null;available?:boolean;children:ReactNode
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
  return <LibraryContext.Provider value={saved?.key===key?saved.index:indexCopies(copies)}>{children}</LibraryContext.Provider>;
}

/** Only a manifest identifies an exact copy. A repository can have many versions. */
export function LibraryNote({repository,manifests=[],mixed=false}:{
  repository?:string|null;manifests?:string[];mixed?:boolean
}){
  const saved=useContext(LibraryContext);
  const matched=manifests.some(id=>saved.manifests.has(id));
  const version=repository?saved.repositories.get(repository):undefined;
  if(!matched&&version===undefined)return null;
  const exact=matched&&!mixed&&manifests.length===1;
  return <p className="sk-meta sk-wrap"><span className="sk-signed">{exact?'In your Library':'A version is in your Library'}</span>{!exact&&version&&<> · {version}</>}</p>;
}
