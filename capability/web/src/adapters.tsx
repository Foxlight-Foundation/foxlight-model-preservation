import {useEffect,useState} from 'react';
import {api} from './client';
import type {ModelDetails} from './model-info';

interface Saved {member_count:number;copy_id:string;name:string;details?:ModelDetails}
export function needsAdapterCheck(copy:Saved){
  return !copy.details?.draft_only&&!copy.details?.adapter_kind&&copy.member_count===1&&(
    (copy.details?.metadata_source==='portable-archive'&&!['gguf','mlx'].includes(copy.details.format?.toLowerCase()??''))||
    adapterHint(copy.name,copy.details?.library));
}
interface Matches {results:Saved[];next_offset:number|null}

/** The Hub plan maps paths to checksums. Archive plans use repository,
 * revision, path, size and object ID rows. Only inspect complete lists. */
export function reviewPaths(files:unknown,requested:unknown):string[]|undefined{
  if(files&&typeof files==='object'&&!Array.isArray(files))return Object.keys(files);
  if(Array.isArray(files)&&files.length&&files.every(row=>Array.isArray(row)&&typeof row[2]==='string')){
    return files.map(row=>row[2] as string);
  }
  if(Array.isArray(requested)&&requested.every(path=>typeof path==='string'))return requested;
}

export function adapterFiles(paths:Iterable<string>){
  const files=Array.from(paths,path=>path.toLowerCase());
  return files.includes('adapter_config.json')&&
    files.some(path=>/^adapter_model\.(safetensors|bin)$/.test(path))&&
    !files.some(path=>path==='config.json'||/\.gguf$/.test(path)||
      (!path.startsWith('adapter_model.')&&/\.(safetensors|bin)$/.test(path)));
}

// Names can suggest an adapter before the file list arrives. Never disable
// a model action based on its name or an unverified publisher tag alone.
export function adapterHint(name:string,library?:string|null){
  return library?.toLowerCase()==='peft'||/(?:^|[-_./ ])(?:[q]?lora|adapter)(?:$|[-_. ])/i.test(name.split('/').at(-1)??'');
}

export function AdapterNote({base,name,kind,hint=false}:{base?:string|null;name:string;kind?:string;hint?:boolean}){
  const lora=kind==='lora'||(!kind&&/(?:^|[-_./ ])q?lora(?:$|[-_. ])/i.test(name));
  const label=lora?'LoRA adapter':'Adapter';
  return <p className="sk-hint sk-wrap"><strong>{hint?'Possible adapter':label}</strong>
    {hint?' · Check the files before saving. Adapters need a base model.':
      <> · This copy needs {base?<strong>{base}</strong>:'a separate base model'} and can’t run on its own. Skulk can’t apply adapters yet.</>}
  </p>;
}

// Older managed hosts expose signed file paths through local Library search,
// even though their copy summaries omit the adapter kind. No remote lookup.
async function matching(query:string,signal:AbortSignal){
  const ids=new Set<string>();
  let offset=0;
  while(!signal.aborted){
    const page:Matches=await api<Matches>('desktop-copy-search',{query,purpose:'',offset},signal);
    for(const row of page.results)ids.add(row.copy_id);
    if(page.next_offset===null)break;
    if(!(page.next_offset>offset))throw new Error('invalid_cursor');
    offset=page.next_offset;
  }
  return ids;
}

export function useAdapterIndex(key:string,enabled:boolean){
  const [attempt,retry]=useState(0);
  const [result,setResult]=useState<{key:string;ids?:Set<string>}>();
  useEffect(()=>{
    if(!enabled)return;
    const controller=new AbortController();
    const signal=controller.signal;
    async function lookup(){
      // Limit every query to adapters so even a large GGUF collection
      // doesn't need to be paged through to check one adapter.
      const config='"path":"adapter_config.json" ';
      const weights=await Promise.all(['safetensors','bin'].map(ext=>
        matching(config+'"path":"adapter_model.'+ext+'"',signal)));
      const ids=new Set(weights.flatMap(group=>[...group]));
      if(ids.size&&!signal.aborted){
        // Some repositories bundle a complete model with the adapter.
        const full=await Promise.all(['"path":"config.json"','.gguf"','"path":"model.safetensors"',
          '"path":"pytorch_model.bin"','"path":"model-00001-','"path":"pytorch_model-00001-']
          .map(term=>matching(config+term,signal)));
        for(const group of full)for(const id of group)ids.delete(id);
      }
      if(!signal.aborted)setResult({key,ids});
    }
    void lookup().catch(()=>{if(!signal.aborted)setResult({key});});
    return ()=>controller.abort();
  },[key,enabled,attempt]);
  const current=enabled&&result?.key===key?result:undefined;
  return {ids:current?.ids,failed:!!current&&!current.ids,
    retry:()=>{setResult(undefined);retry(n=>n+1);}};
}
