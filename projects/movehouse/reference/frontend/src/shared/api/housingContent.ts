import {apiRequest,apiSession} from '../../pages/housing/housing-api';
import {API_BASE_URL} from './http';
import type {RegistrationDraft,LocalImage} from '../../features/registration/model/registration';
import type {DemoHousing} from '../types/demo-flow';
import type {Plan} from '../../features/activity-demo/ActivityDemo';
export const serverHousingEnabled=()=>import.meta.env.VITE_LEGACY_ACTIVITY!=='true';
export const isHousingId=(id:string)=>/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(id);
export type Attachment={id:string;kind:'photo'|'floorplan';filename:string;content_type:string;sha256:string;size_bytes:number};
export type AnalysisJob={analysis_id:string;plan_id:string;status:'ready'|'running'|'failed'|'needs_review';message:string;plan:Plan|null};
export type Content={revision:number;data:{detail_address?:string|null;additional_information?:string|null;building_elevator_presence?:boolean|null;photo_ids:string[];floorplan_file_id:string|null;nearby_location?:RegistrationDraft['nearby_location'];registration?:Partial<RegistrationDraft>&{broker_snapshot?:unknown};access_evidence?:unknown[];location?:unknown}};
export type Bundle={housing:unknown;content:Content|null;attachments:Attachment[];analysis:AnalysisJob|null};
export const attachmentUrl=(id:string,fileId:string)=>API_BASE_URL+'/api/housing/'+encodeURIComponent(id)+'/attachments/'+encodeURIComponent(fileId);
export const loadHousingBundle=(id:string,signal?:AbortSignal):Promise<Bundle>=>apiRequest('/api/housing/'+encodeURIComponent(id)+'/bundle',{signal});
export function contentDraft(base:RegistrationDraft,bundle:Bundle):RegistrationDraft{
 const data=bundle.content?.data;
 const image=(id:string):LocalImage=>({id,name:bundle.attachments.find(a=>a.id===id)?.filename??'첨부',url:attachmentUrl(base.id,id),server_id:id});
 return {...base,...data?.registration,content_revision:bundle.content?.revision??0,analysis_status:bundle.analysis?.status??null,
  detail_address:data?.detail_address??'',additional:data?.additional_information??'',nearby_location:data?.nearby_location??null,
  elevator:data?.building_elevator_presence==null?'':data.building_elevator_presence?'yes':'no',
  photos:data?.photo_ids.map(image)??[],floorplan:data?.floorplan_file_id?image(data.floorplan_file_id):null};
}
export async function hydrateHousing(housing:DemoHousing,signal?:AbortSignal):Promise<DemoHousing>{
 if(!serverHousingEnabled())return housing;
 const bundle=await loadHousingBundle(housing.housing_id,signal),data=bundle.content?.data;
 return {...housing,description:data?.additional_information??'',photos:(data?.photo_ids??[]).map((id,i)=>({asset_id:id,url:attachmentUrl(housing.housing_id,id),sort_order:i,is_cover:i===0})),
 floorplan_image_url:data?.floorplan_file_id?attachmentUrl(housing.housing_id,data.floorplan_file_id):null,
 floorplan_content_type:bundle.attachments.find(a=>a.id===data?.floorplan_file_id)?.content_type??null,
 has_floorplan:bundle.analysis?.status==='ready',activity_plan_id:bundle.analysis?.status==='ready'?housing.housing_id:undefined,
 registration_info:data?.registration,legacy_plan_id:(data?.registration?.broker_snapshot as {id?:string}|undefined)?.id,content_revision:bundle.content?.revision??0,nearby_location:data?.nearby_location??null,
 accessibility:{...housing.accessibility,building_elevator:data?.building_elevator_presence==null?null:{elevator_presence:data.building_elevator_presence,stop_floors:null,evidence:[]}}};
}
async function upload(id:string,asset:LocalImage,kind:'photo'|'floorplan',attachments:Attachment[]):Promise<string>{
 if(asset.server_id&&attachments.some(a=>a.id===asset.server_id&&a.kind===kind))return asset.server_id;
 let blob=asset.blob;
 if(!blob&&asset.url){
  const url=new URL(asset.url,window.location.origin);
  if(url.origin!==window.location.origin)throw new Error('외부 사진은 파일로 첨부해주세요.');
  const response=await fetch(url,{headers:apiSession.headers()});if(!response.ok)throw new Error('기존 첨부를 읽지 못했어요. 원본은 유지돼요.');blob=await response.blob();
 }
 if(!blob)throw new Error('첨부 원본을 찾지 못했어요. 파일을 다시 선택해주세요.');
 if(blob.size>(kind==='floorplan'?20:10)*1024*1024)throw new Error('사진은 10MB, 평면도는 20MB 이하로 올려주세요.');
 const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await blob.arrayBuffer())),b=>b.toString(16).padStart(2,'0')).join('');
 const old=attachments.find(a=>a.kind===kind&&a.sha256===hash);if(old)return old.id;
 const mime=blob.type||(/\.png$/i.test(asset.name)?'image/png':/\.webp$/i.test(asset.name)?'image/webp':/\.pdf$/i.test(asset.name)?'application/pdf':'image/jpeg');
 const item:Attachment=await apiRequest('/api/housing/'+id+'/attachments?'+new URLSearchParams({kind,filename:asset.name}),{method:'POST',body:blob,headers:{'Content-Type':mime}});
 attachments.push(item);return item.id;
}
export async function saveHousingContent(draft:RegistrationDraft,housing?:unknown):Promise<RegistrationDraft>{
 const bundle=await loadHousingBundle(draft.id),revision=bundle.content?.revision??0;
 if(draft.content_revision!==undefined&&draft.content_revision!==revision)throw new Error('다른 기기에서 수정한 내용이 있어요. 새로 불러온 뒤 수정해주세요.');
 const attachments=[...bundle.attachments],photo_ids:string[]=[];
 for(const photo of draft.photos)photo_ids.push(await upload(draft.id,photo,'photo',attachments));
 const floorplan_file_id=draft.floorplan?await upload(draft.id,draft.floorplan,'floorplan',attachments):null;
 const fields=['elevator','corridor_width','entrance_door_width_cm','threshold_presence','threshold_height_cm','entrance_ramp_presence','entrance_steps_presence','additional_ai'] as const;
 const registration={...bundle.content?.data.registration};for(const field of fields)Object.assign(registration,{[field]:draft[field]??null});
 registration.elevator=draft.elevator;registration.entrance_door_width_cm=draft.entrance_door_width_cm??'';registration.threshold_height_cm=draft.threshold_height_cm??'';
 // Read protected thumbnails before the atomic save, so a private draft can be previewed immediately.
 if(!draft.is_published){
  for(const [asset,fid] of [...draft.photos.map((a,i)=>[a,photo_ids[i]] as const),...(draft.floorplan&&floorplan_file_id?[[draft.floorplan,floorplan_file_id] as const]:[])]){
   if(!asset.blob){const response=await fetch(attachmentUrl(draft.id,fid),{headers:apiSession.headers()});if(!response.ok)throw new Error('첨부를 확인하지 못했어요. 다시 저장해주세요.');asset.blob=await response.blob();}
  }
 }
 const content:Content=await apiRequest('/api/housing/'+draft.id+(housing?'/registration':'/content'),{method:'PUT',body:JSON.stringify({...(housing?{housing}:{}),expected_revision:revision,data:{...bundle.content?.data,detail_address:draft.detail_address||null,additional_information:draft.additional||null,building_elevator_presence:draft.elevator===''?null:draft.elevator==='yes',nearby_location:draft.nearby_location??null,photo_ids,floorplan_file_id,registration}})});
 const saved=contentDraft(draft,{...bundle,content,attachments,analysis:floorplan_file_id===bundle.content?.data.floorplan_file_id?bundle.analysis:null});
 if(!draft.is_published){saved.photos.forEach((asset,i)=>{asset.blob=draft.photos[i].blob;});if(saved.floorplan&&draft.floorplan)saved.floorplan.blob=draft.floorplan.blob;}
 return saved;
}
export const startHousingAnalysis=(id:string,requestId:string):Promise<AnalysisJob>=>apiRequest('/api/housing/'+id+'/floorplan-analysis',{method:'POST',body:JSON.stringify({request_id:requestId})});
export const readHousingAnalysis=(id:string,signal?:AbortSignal):Promise<AnalysisJob>=>apiRequest('/api/housing/'+id+'/floorplan-analysis',{signal});
