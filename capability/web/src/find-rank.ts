import type {ReactNode} from 'react';
import type {CatalogListing} from './catalog-models';
import type {HeldModel} from './held-find';
import {modelPurposes,purposes} from './model-info';

// See search_rank.py. Providers without a local match reason supply a repository.
const order=['exact','prefix','contains','family','details','component'] as const;
export type MatchKind=typeof order[number];
export interface RankedCard {
  match:MatchKind;
  name:string;
  size:number;
  available:boolean;
  card:ReactNode;
}

export function compareCards(a:RankedCard,b:RankedCard){
  return order.indexOf(a.match)-order.indexOf(b.match) ||
    Number(b.available)-Number(a.available) || a.size-b.size || a.name.localeCompare(b.name);
}
export function bestMatch(matches:MatchKind[]):MatchKind{
  return order.find(kind=>matches.includes(kind))??'details';
}
function includesWords(value:string,query:string){
  const folded=value.toLowerCase();
  return query.toLowerCase().split(/\s+/).every(word=>folded.includes(word));
}
export function nameMatch(repository:string,query:string):MatchKind|undefined{
  const name=repository.split('/').at(-1)!.toLowerCase(),words=query.toLowerCase().replace(/\s+/g,' ');
  if(name===words||repository.toLowerCase()===words)return 'exact';
  if(name.startsWith(words))return 'prefix';
  if(includesWords(name,words))return 'contains';
}

export function heldMatch(row:HeldModel,query:string):MatchKind{
  if(row.search_match)return row.search_match;
  const title=row.name.split(/\(| \+ /,1)[0].trim();
  const direct=nameMatch(row.origin_repository||title,query);
  if(direct)return direct;
  if(includesWords(title,query))return 'family';
  return includesWords(row.name,query)&&title!==row.name?'component':'details';
}

/** Older stores match the entire internal record. Require a visible reason there. */
export function catalogMatch(row:CatalogListing,query:string):MatchKind|undefined{
  if(row.search_match)return row.search_match;
  const info=row.details;
  const direct=nameMatch(info?.repository||row.name,query);
  if(direct)return direct;
  const identity=[row.name,row.publisher,info?.repository,row.selection,info?.base_model].join(' ');
  if(includesWords(identity,query))return 'family';
  const text=[identity,row.format,row.quantization,row.file_label,...row.workloads,info?.description,
    info?.license,...(info?.languages??[]),...(info?.capabilities??[]),...(info?.input_modalities??[]),
    ...(info?.output_modalities??[]),...modelPurposes(info,row.workloads).map(id=>purposes[id]?.words)].join(' ');
  if(!row.selection||!info?.repository||includesWords(text,query))return 'details';
}
