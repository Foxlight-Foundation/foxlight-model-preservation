import {useEffect,useId,useRef,useState} from 'react';
import {Icon} from './ui';

const tools={
  receive:{icon:'receiveFile',label:'Open a sharing file',help:'Open a .foxhandoff file someone sent you. Review the model before downloading it.'},
  collections:{icon:'layers',label:'Signed collections',help:'Check who signed a list of models and see which ones fit in the space you choose.'},
  refresh:{icon:'refresh',label:'Refresh catalog',help:'Check the Foxlight registry for new and updated model listings.'},
} as const;
type Tool=keyof typeof tools;
type Actions=Partial<Record<Tool,()=>void>>;

/** Keep one explanation visible as the pointer moves between Find actions. */
export function FindTools({receive,collections,refresh,refreshDisabled}:Actions&{refreshDisabled:boolean}){
  const actions={receive,collections,refresh};
  const [tip,setTip]=useState<Tool|null>(null);
  const group=useRef<HTMLDivElement>(null);
  const [above,setAbove]=useState(false);
  const show=(key:Tool)=>{
    setAbove((group.current?.getBoundingClientRect().top??0)>=200);
    setTip(key);
  };
  const id=useId();
  const hold=useRef<ReturnType<typeof setTimeout>|null>(null);
  const held=useRef(false);
  const cancelHold=()=>{
    if(hold.current!==null)clearTimeout(hold.current);
    hold.current=null;
  };
  useEffect(()=>cancelHold,[]);
  useEffect(()=>{
    if(!tip)return;
    const close=()=>setTip(null);
    const outside=(event:PointerEvent)=>{if(!group.current?.contains(event.target as Node))close();};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();close();}};
    document.addEventListener('pointerdown',outside,true);
    document.addEventListener('keydown',escape);
    window.addEventListener('scroll',close);
    return ()=>{
      document.removeEventListener('pointerdown',outside,true);
      document.removeEventListener('keydown',escape);
      window.removeEventListener('scroll',close);
    };
  },[tip]);

  if(!receive&&!collections&&!refresh)return null;
  return <div ref={group} className="sk-find-tools" role="group" aria-label="Find tools"
    onPointerLeave={event=>{if(event.pointerType==='mouse')setTip(null);}}>
    {(Object.keys(tools) as Tool[]).map(key=>{
      const run=actions[key];
      if(!run)return null;
      const {label,icon}=tools[key];
      return <button type="button" key={key} className="sk-icon-btn" aria-label={label}
        aria-describedby={tip===key?id:undefined} disabled={key==='refresh'&&refreshDisabled}
        onPointerEnter={event=>{if(event.pointerType==='mouse')show(key);}}
        onFocus={event=>{if(event.currentTarget.matches(':focus-visible'))show(key);}}
        onBlur={()=>setTip(null)}
        onPointerDown={event=>{
          cancelHold();
          held.current=false;
          if(event.pointerType==='touch'||event.pointerType==='pen'){
            hold.current=setTimeout(()=>{held.current=true;show(key);},500);
          }
        }}
        onPointerUp={cancelHold} onPointerCancel={cancelHold}
        onContextMenu={event=>{if(held.current||hold.current)event.preventDefault();}}
        onClick={event=>{
          if(held.current&&event.detail>0){held.current=false;return;}
          setTip(null);
          run();
        }}>
        <Icon name={icon} size={18}/>
      </button>;
    })}
    {tip&&actions[tip]&&<span className="sk-help-tip" data-above={above} role="tooltip" id={id}>
      <span className="sk-help-title">{tools[tip].label}</span>
      <span>{tools[tip].help}</span>
    </span>}
  </div>;
}
