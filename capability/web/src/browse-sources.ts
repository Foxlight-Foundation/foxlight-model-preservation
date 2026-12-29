import {api} from './client';

// Keep grants in dependency order. Skulk 2.6 accepts each of these controls.
export const allSources={
  'hub-consent':true,
  'openface-source':true,
  'pirate-face-consent':true,
  'sovereign-swarm':true,
  'openface-swarm':true,
  'pirate-face-swarm':true,
  'openface-tracker':true,
  'pirate-face-tracker':true,
};
export type Sources=typeof allSources;
export type SourceKey=keyof Sources;

/** Keep tracker choices consistent with the host's download requirements. */
export function changeSource(current:Sources,key:SourceKey,enabled:boolean):Sources{
  const next={...current,[key]:enabled};
  if(!next['openface-source']||!next['openface-swarm'])next['openface-tracker']=false;
  if(!next['pirate-face-swarm'])next['pirate-face-tracker']=false;
  return next;
}

/** Claim the one-time choice before writing individual settings on a shared store. */
export async function saveSources(sources:Sources){
  const all=Object.values(sources).every(Boolean);
  await api('desktop-browse-sources',{choice:all?'all':'custom'});
  if(all)return;
  // Custom starts with only Hugging Face on. Never enable a declined route, even briefly.
  for(const [action,enabled] of Object.entries(sources)){
    if(enabled!==(action==='hub-consent'))await api('desktop-'+action,{enabled});
  }
}
