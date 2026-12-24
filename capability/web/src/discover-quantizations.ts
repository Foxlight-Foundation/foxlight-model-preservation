import {useEffect,useRef,useState} from 'react';
import {api} from './client';

type Provider='hub'|'pirate-face';
export interface Options {upstream_coding?:string;draft_only?:boolean;adapter?:boolean;base_model?:string|null;repository:string;revision:string;variants:string[];infohash?:string}
interface Work {priority:number;read:()=>Promise<void>}
const queue=new Set<Work>();
let active=0;
function pump(){
  while(active<2&&queue.size){
    const next=[...queue].sort((a,b)=>a.priority-b.priority)[0];
    queue.delete(next);
    active++;
    void next.read().finally(()=>{active--;pump();});
  }
}

// Only public metadata lives in memory. Never reuse a different provider's
// result. Unversioned search hits need a short-lived pointer to a pinned entry.
const cache=new Map<string,{until:number;data:Options}>();
const latest=new Map<string,string>();
function remember(source:string,data:Options){
  const key=JSON.stringify([source,data.revision]);
  cache.set(key,{until:Date.now()+300000,data});
  latest.set(source,key);
  while(cache.size>96)cache.delete(cache.keys().next().value!);
  while(latest.size>96)latest.delete(latest.keys().next().value!);
}

/** Check visible results and one nearby row. No metadata leaves the local
 * client until a matching source has returned this repository in this search. */
export function useQuantizations(repository:string,provider?:Provider,revision?:string|null,paused=false){
  const ref=useRef<HTMLElement>(null);
  const source=JSON.stringify([provider,repository]);
  const key=JSON.stringify([source,revision??null]);
  const [result,setResult]=useState<{key:string;options?:Options}|null>(null);
  useEffect(()=>{
    const card=ref.current;
    if(paused||!provider||!card||!repository||!window.IntersectionObserver)return;
    const cached=cache.get(revision?key:latest.get(source)??'');
    if(cached&&cached.until>Date.now()){setResult({key,options:cached.data});return;}
    const controller=new AbortController();
    let timer:number|undefined,started=false,live=true;
    const job:Work={priority:1,async read(){
      started=true;
      observer.disconnect();
      const timeout=window.setTimeout(()=>controller.abort(),5000);
      try{
        const value=await api<Options>('desktop-'+provider+'-review',{repository,discovery:true},controller.signal);
        if(!live||value.repository!==repository||!value.revision||(revision&&revision!==value.revision)||
          !Array.isArray(value.variants)||!value.variants.every(path=>typeof path==='string'))return;
        remember(source,value);
        setResult({key,options:value});
        return;
      }catch{
        // Older owners, rate limits and offline failures leave manual review available.
      }finally{
        clearTimeout(timeout);
        if(live)setResult(old=>old?.key===key?old:{key});
      }
    }};
    const observer=new IntersectionObserver(([entry])=>{
      if(!live||started)return;
      clearTimeout(timer);
      queue.delete(job);
      if(!entry.isIntersecting)return;
      const top=entry.boundingClientRect.top;
      job.priority=top<window.innerHeight?0:1;
      timer=window.setTimeout(()=>{queue.add(job);pump();},job.priority?280:120);
    },{rootMargin:'0px 0px 320px 0px'});
    observer.observe(card);
    return()=>{
      live=false;clearTimeout(timer);queue.delete(job);
      observer.disconnect();controller.abort();
    };
  },[key,provider,repository,revision,source,paused]);
  const current=result?.key===key?result:null;
  return {ref,checking:!paused&&!!provider&&!!window.IntersectionObserver&&!current,options:current?.options};
}
