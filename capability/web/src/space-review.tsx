import {bytes} from './client';
import {Callout,Row} from './ui';

interface WorkingSpace {required_free_bytes?:number;free_bytes?:number|null}

/** The host observes the reserve; the worker independently enforces it again. */
export function insufficientWorkingSpace(value:WorkingSpace):boolean {
  return value.required_free_bytes!=null&&value.free_bytes!=null&&value.free_bytes<value.required_free_bytes;
}

/** Explain temporary storage equally for registry and independent-source copies. */
export function WorkingSpaceReview({value,destination,blocked}:{value:WorkingSpace;destination?:string;blocked?:string}) {
  if(blocked)return <Callout tone="warn">{blocked} No download has started.</Callout>;
  if(value.required_free_bytes==null&&!destination)return null;
  return <>
    {destination&&<Row k="Save to">{destination}</Row>}
    {value.required_free_bytes!=null&&<>
      <Row k="Free space needed while saving">{bytes(value.required_free_bytes)}</Row>
      <Row k="Free space in this Library">{value.free_bytes==null?'Unknown':bytes(value.free_bytes)}</Row>
      {insufficientWorkingSpace(value)
        ?<Callout tone="warn">There isn’t enough space in this Library. Free up space here or choose a smaller model, then review again. No download has started.</Callout>
        :<p className="sk-hint">The download and the saved copy use the same Library space. You only need room for one copy and a little extra while saving.</p>}
    </>}
  </>;
}
