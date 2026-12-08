// New December 2026 showcase UI; the original React integration is in reference/.
const id = '00000000-0000-4000-8000-000000000002';
const $ = (name) => document.getElementById(name);
let bundle, rotation = 0;
const desk = () => ({id:'desk',label:'책상',x:350,y:250,width:60,depth:40,rotation});
function draw() {
  const ctx=$('plan').getContext('2d');
  ctx.clearRect(0,0,500,600);ctx.fillStyle='white';ctx.fillRect(0,0,500,600);
  ctx.strokeStyle='#222';ctx.lineWidth=3;ctx.strokeRect(2,2,496,596);
  ctx.fillStyle='#999';ctx.fillRect(0,400,40,100);
  ctx.fillStyle='#111';ctx.font='16px sans-serif';ctx.fillText('주방',60,455);ctx.fillText('현관',235,40);
  ctx.save();ctx.translate(350,250);ctx.rotate(rotation*Math.PI/180);ctx.fillStyle='#ddd';ctx.fillRect(-30,-20,60,40);ctx.strokeRect(-30,-20,60,40);ctx.restore();ctx.fillStyle='#111';ctx.fillText('책상',330,310);
}
async function api(path,options={}) {
  const response=await fetch(path,options);
  const data=await response.json();
  $('trace').textContent=JSON.stringify({request:{method:options.method||'GET',path},status:response.status,response:data},null,2);
  return {response,data};
}
function busy(value) { for(const name of ['load','rotate','evaluate','conflict']) $(name).disabled=value||(!bundle&&name!=='load'); }
async function run(task) {
  busy(true);
  try { await task(); } catch(error) { $('status').textContent='확인하지 못했다: '+error.message; }
  finally { busy(false); }
}
$('load').onclick=()=>run(async()=>{
  const result=await api(`/api/housing/${id}/bundle`);
  if(!result.response.ok)throw Error('초기 데이터를 준비했는지 확인해 주세요.');
  bundle=result.data;$('revision').textContent=bundle.content.revision;
  $('status').textContent='매물·첨부·저장 공간을 같은 서버에서 조회했다.';draw();
});
$('rotate').onclick=()=>{rotation=(rotation+90)%360;$('rotation').textContent=rotation+'°';draw();};
$('evaluate').onclick=()=>run(async()=>{
  const result=await api(`/api/housing/${id}/activity/evaluate`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({plan_id:id,analysis_id:bundle.analysis.analysis_id,targets:['kitchen'],furniture:[desk()]})});
  if(!result.response.ok)throw Error(result.data.message||'계산 요청 실패');
  $('status').textContent='저장된 합성 공간으로 계산했다. 외부 AI 호출은 없다.';
  $('results').replaceChildren();
  for(const item of result.data.results){const el=document.createElement('div');el.className='result';el.textContent=`${item.label}: ${item.status} — ${item.reason||''}`;$('results').append(el);}
});
$('conflict').onclick=()=>run(async()=>{
  const login=await api('/api/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:'demo@example.com',password:'demo-only-password-123'})});
  if(!login.response.ok)throw Error('합성 시연 계정 로그인 실패');
  const before=await api(`/api/housing/${id}/bundle`);
  const rejected=await api(`/api/housing/${id}/registration`,{method:'PUT',headers:{'Content-Type':'application/json',Authorization:'Bearer '+login.data.access_token},body:JSON.stringify({expected_revision:0,housing:{title:'이 제목은 저장되면 안 된다'},data:{}})});
  const after=await api(`/api/housing/${id}/bundle`);
  const kept=before.data.housing.title===after.data.housing.title;
  $('conflict-result').textContent=`응답 ${rejected.response.status} · 기존 제목 ${kept?'유지':'변경됨'}`;
  $('trace').textContent=JSON.stringify({request:'PUT /registration, expected_revision=0',status:rejected.response.status,error:rejected.data,title_before:before.data.housing.title,title_after:after.data.housing.title},null,2);
});
draw();
