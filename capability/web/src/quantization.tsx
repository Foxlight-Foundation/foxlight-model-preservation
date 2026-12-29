import {createContext,useContext,useMemo,useState,type ReactNode} from 'react';
import {useSave} from './find-session';
import {bytes} from './client';
import {Select,type SelectOption} from './select';
import {useFindLibrary} from './find-library';
import type {CatalogListing,RegistryWeight} from './catalog-models';

function precision(stem:string){
  return stem.match(/(?:^|[.\/_-])((?:UD-)?(?:I?Q\d[\w-]*|BF16|F16|F32))$/i)?.[1];
}

/** Show the selected precision only when every main GGUF file agrees. */
export function selectedPrecision(files:unknown){
  if(!Array.isArray(files))return;
  const weights=files.filter((path):path is string=>typeof path==='string'&&/\.gguf$/i.test(path)&&!/mmproj/i.test(path.split('/').pop()!));
  const labels=weights.map(path=>precision(path.replace(/(?:-\d{5}-of-\d{5})?\.gguf$/i,'')));
  return labels.length&&labels.every(label=>label===labels[0])?labels[0]:undefined;
}

/** Keep the complete path as the value. Only shorten unambiguous GGUF labels. */
export function weightOptions(paths:string[]):SelectOption[]{
  const labels=paths.map(path=>{
    const stem=path.replace(/(?:-00001-of-\d{5})?\.gguf$/i,'');
    return precision(stem)??stem;
  });
  const unique=new Set(labels);
  return paths.map((value,i)=>({value,label:unique.size===paths.length?labels[i]:value}));
}

/** A choice never starts a download. The same action becomes Keep or Open. */
export function QuantizationAction({saving,options,value,onChange,busy,open,keep,summary,versions=false,initiallyOpen=false}:{
  saving?:ReactNode;options:SelectOption[];value:string;onChange:(key:string)=>void;busy:boolean;open?:()=>void;keep:()=>void;
  summary?:string;versions?:boolean;initiallyOpen?:boolean;
}){
  const selected=options.find(item=>item.value===value);
  const noun=versions?'version':'quantization';
  return <>
    <p className="sk-meta sk-wrap">{selected?summary??selected.label:options.length+' '+noun+'s available'}</p>
    <div className="sk-actions">
      {saving??(selected&&<button className="sk-btn sk-solid" disabled={busy||selected.disabled} onClick={open??keep}>{open?'Open in Library':'Keep a copy'}</button>)}
      {options.length>1&&<Select label={versions?'Version':'Quantization'} action={selected?'Change':'Choose '+(versions?'a version':noun)}
        value={value} initiallyOpen={initiallyOpen} options={options} disabled={busy} onChange={onChange}/>}
    </div>
  </>;
}

// A late network response may move a registry-only card into a combined
// result. Remember the exact signed ID across that move for this search only.
const Picks=createContext<Map<string,string>|null>(null);
export function RegistryPicks({scope,children}:{scope:string;children:ReactNode}){
  const picks=useMemo(()=>new Map<string,string>(),[scope]);
  return <Picks.Provider value={picks}>{children}</Picks.Provider>;
}

type Weight=RegistryWeight&Pick<CatalogListing,'format'|'file_label'|'download_support'>;
export function RegistryAction({models,catalog,busy,onReview}:{
  models:CatalogListing[];catalog?:string|null;busy:boolean;onReview:(model:RegistryWeight)=>void;
}){
  const library=useFindLibrary();
  const picks=useContext(Picks);
  const repo=models[0].details?.repository??models[0].card_id;
  const [picked,setPicked]=useState(()=>picks?.get(repo)??'');
  const saved=(item:Weight)=>catalog?library.cards.get(JSON.stringify([catalog,item.card_id])):undefined;
  const usable=(item:Weight)=>!item.download_support||item.download_support==='ready';
  // Keep all signed cards under Versions and files. Offer each format and
  // quantization once here, favoring the saved or fully described copy.
  const score=(item:Weight)=>item.card_id===picked?4:saved(item)?3:!usable(item)?0:item.complete_file_map?2:1;
  const choices=new Map<string,Weight>();
  function include(item:Weight){
    const quant=item.quantization?.trim().toUpperCase();
    const key=quant?JSON.stringify([item.format,quant]):item.card_id;
    const prior=choices.get(key);
    if(!prior||score(item)>score(prior))choices.set(key,item);
  }
  for(const item of models)include(item);
  for(const item of models)for(const other of item.quantization_choices??[])include({...other,format:item.format});
  const items=[...choices.values()].sort((a,b)=>(a.size_bytes??Infinity)-(b.size_bytes??Infinity));
  const matches=items.filter(saved);
  const selected=items.find(item=>item.card_id===picked)??(matches.length===1?matches[0]:items.length===1?items[0]:undefined);
  const copy=selected&&saved(selected);
  const versions=items.some(item=>!item.quantization||item.format!==items[0].format);
  const options=items.map(item=>({
    value:item.card_id,
    label:[versions?item.file_label||item.format.toUpperCase():null,versions&&item.file_label?null:item.quantization,
      item.size_bytes?bytes(item.size_bytes):null,saved(item)?'In your Library':null].filter(Boolean).join(' · '),
    disabled:!saved(item)&&!usable(item),
  }));
  const saving=useSave(input=>!!selected&&input.catalog_id===catalog&&input.card_id===selected.card_id);
  return <QuantizationAction saving={copy?null:saving} options={options} versions={versions} value={selected?.card_id??''}
    onChange={id=>{picks?.set(repo,id);setPicked(id);}}
    busy={busy} open={copy?()=>library.open(copy):undefined} keep={()=>{if(selected)onReview(selected);}}/>;
}
