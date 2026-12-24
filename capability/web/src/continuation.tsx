import {useEffect,useRef,useState} from 'react';

interface Slice {next_offset?:number|null}
interface Tail<T> {key:string;pages:T[];failed:boolean}

/** The first batch remains live. Only append while this list is near the viewport. */
export function useContinuation<T extends Slice>(
  key:string, first:number|null|undefined, read:(offset:number,signal:AbortSignal)=>Promise<T>,
  label:string, needsRefresh?:(page:T)=>boolean,
){
  const [tail,setTail]=useState<Tail<T>>({key,pages:[],failed:false});
  const edge=useRef<HTMLDivElement>(null);
  const latest=useRef(read);
  latest.current=read;
  const pages=tail.key===key?tail.pages:[];
  const failed=tail.key===key&&tail.failed;
  const offset=first!=null&&pages.length?pages.at(-1)?.next_offset:first;
  const [loading,setLoading]=useState(false);
  useEffect(()=>{
    if(tail.key!==key)setTail({key,pages:[],failed:false});
  },[key,tail.key]);
  useEffect(()=>{
    setLoading(false);
    const element=edge.current;
    if(!element||failed||offset==null)return;
    const cursor=offset;
    const controller=new AbortController();
    let requested=false;
    const observer=new IntersectionObserver(entries=>{
      if(requested||controller.signal.aborted||!entries.some(item=>item.isIntersecting))return;
      requested=true;
      observer.disconnect();
      setLoading(true);
      void latest.current(cursor,controller.signal).then(value=>{
        if(controller.signal.aborted)return;
        if(value.next_offset!=null&&value.next_offset<=cursor)throw new Error('invalid_cursor');
        setTail(current=>current.key===key?{key,pages:[...current.pages,value],failed:false}:current);
      }).catch(()=>{
        if(!controller.signal.aborted)setTail(current=>current.key===key?{...current,failed:true}:current);
      });
    },{rootMargin:'0px 0px 450px'});
    observer.observe(element);
    return ()=>{controller.abort();observer.disconnect();};
  },[key,offset,failed]);
  // Keep loaded jobs live even if the first page's IDs and cursor never change.
  // Only read batches with active jobs. Never prefetch the rest of the history.
  useEffect(()=>{
    if(first==null||tail.key!==key||!needsRefresh||!tail.pages.some(needsRefresh))return;
    const controller=new AbortController();
    const {signal}=controller;
    const loaded=tail.pages;
    async function refresh(){
      const updated=await Promise.all(loaded.map(async(batch,index)=>{
        const cursor=index===0?first:loaded[index-1].next_offset;
        if(cursor==null||!needsRefresh?.(batch))return batch;
        try{
          const value=await latest.current(cursor,signal);
          // Keep the original cursor chain until the head changes.
          return {...value,next_offset:batch.next_offset};
        }catch{return batch;} // Retain the current card and retry on the next tick.
      }));
      if(!signal.aborted)setTail(current=>current.key===key&&current.pages===loaded?
        {...current,pages:updated}:current);
    }
    const timer=setTimeout(()=>void refresh(),2000);
    return ()=>{clearTimeout(timer);controller.abort();};
  },[key,first,tail.key,tail.pages,needsRefresh]);
  const sentinel=offset==null?null:failed?
    <div className="sk-pager" role="alert">Couldn’t load more {label}.
      <button className="sk-btn sk-outline" onClick={()=>setTail(current=>({...current,failed:false}))}>Try again</button>
    </div>:
    <div ref={edge} role="status" style={{minHeight:1}}>{loading&&'Loading more '+label+'…'}</div>;
  return {pages,sentinel};
}

/** Keep the first occurrence when a moving cursor repeats a boundary item. */
export function distinct<T>(rows:T[],id:(row:T)=>string){
  const seen=new Set<string>();
  return rows.filter(row=>{
    const key=id(row);
    if(seen.has(key))return false;
    seen.add(key);
    return true;
  });
}
