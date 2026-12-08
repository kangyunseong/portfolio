import {conditionsError,initialConditions,type Conditions} from './conditions';

const key='movehouse.applied-search.v1';
/** Only explicitly applied conditions are restored within this browser tab. */
export function saveAppliedSearch(conditions:Conditions){
 if(conditionsError(conditions))return;
 try{sessionStorage.setItem(key,JSON.stringify({version:1,conditions}));}catch{/* The current page remains usable if browser storage is unavailable. */}
}
export function clearAppliedSearch(){
 try{sessionStorage.removeItem(key);}catch{/* Reset still works for the current page. */}
}
export function readAppliedSearch():Conditions|null{
 try{
  const saved=JSON.parse(sessionStorage.getItem(key)??'null'),c=saved?.conditions;
  if(saved?.version!==1||!c||!['region','type','depositMin','depositMax','rentMin','rentMax'].every(k=>typeof c[k]==='string'))return null;
  if(!['wheelchair','crutch','none'].includes(c.mobility))return null;
  if(c.types!==undefined&&(!Array.isArray(c.types)||c.types.length>8||c.types.some((t:unknown)=>typeof t!=='string')))return null;
  if(c.priority!==undefined&&!['balanced','indoor','transit','budget'].includes(c.priority))return null;
  if(c.transit!==undefined&&!['either','bus','station'].includes(c.transit))return null;
  if(c.maxTransitMinutes!==undefined&&(typeof c.maxTransitMinutes!=='string'||c.maxTransitMinutes!==''&&(!/^\d+$/.test(c.maxTransitMinutes)||Number(c.maxTransitMinutes)<1||Number(c.maxTransitMinutes)>120)))return null;
  if(['wheelchairWidth','wheelchairLength','wheelchairClearance'].some(k=>c[k]!==undefined&&typeof c[k]!=='string'))return null;
  const result:Conditions={...initialConditions(false),...c,requiredTargets:['kitchen','bathroom','bed','desk'],maxThresholdCm:'2',maxSlopePct:'5'};
  return conditionsError(result)?null:result;
 }catch{return null;}
}
