/** Public requirements from the desktop host. The host verifies the signatures. */
export interface SignatureRequirements {
  threshold:number;
  minimum_signatures?:Record<string,number>;
}

/** Algorithms have disjoint key IDs, so their minimum counts add up. */
export function signatureSummary({threshold,minimum_signatures}:SignatureRequirements):string {
  const minima=Object.entries(minimum_signatures??{});
  const count=Math.max(threshold,minima.reduce((sum,[,n])=>sum+n,0));
  const required=minima.map(([algorithm,n])=>{
    const name=algorithm==='ed25519'?'Ed25519':algorithm.toUpperCase();
    return `${n} ${name} ${n===1?'key':'keys'}`;
  });
  return `At least ${count} distinct ${count===1?'key':'keys'} must sign${required.length?', including '+required.join(' and '):''}.`;
}

/** Only independently checked, eligible fingerprints can enable review. */
export function canReviewKeys(policy:SignatureRequirements & {keys:string[];revoked_keys:string[]},checked:string[]):boolean {
  const selected=[...new Set(checked)].filter(key=>policy.keys.includes(key)&&!policy.revoked_keys.includes(key));
  return selected.length>=policy.threshold&&Object.entries(policy.minimum_signatures??{}).every(
    ([algorithm,count])=>selected.filter(key=>key.startsWith(algorithm+':')).length>=count
  );
}
