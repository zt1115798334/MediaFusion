const API="/api/v1";
let offset=0,type="",busy=false,timer=null;
const $=s=>document.querySelector(s);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function req(url,opt={}){const r=await fetch(url,{headers:{"Content-Type":"application/json"},...opt});if(!r.ok){let d={};try{d=await r.json()}catch{}throw Error(d.detail||r.statusText)}return r.status===204?null:r.json()}
function toast(s){const e=$("#toast");e.textContent=s;e.classList.add("show");setTimeout(()=>e.classList.remove("show"),2800)}
function card(m){const p=m.poster_path?'<img loading="lazy" src="'+esc(m.poster_path)+'" alt="'+esc(m.title)+'" onerror="this.remove()">':'<div class="poster-placeholder">'+esc((m.title||"M")[0])+'</div>';const status=m.enrichment_status==="review"?"待确认":m.enrichment_status==="failed"?"刮削失败":m.enrichment_status==="matched"?"已完善":m.enrichment_status==="rejected"?"已排除":"";return '<article class="media-card" data-id="'+m.id+'"><div class="poster">'+p+'<span class="type-chip">'+(m.media_type==="tv"?"剧集":"电影")+'</span>'+(status?'<span class="metadata-chip">'+status+'</span>':"")+'</div><div class="card-title">'+esc(m.title)+'</div><div class="card-meta">'+esc(m.year||"年份未知")+'</div></article>'}
async function load(reset=false){if(busy)return;busy=true;if(reset){offset=0;$("#media-grid").innerHTML=""}try{const p=new URLSearchParams({limit:"60",offset:String(offset)});if(type)p.set("media_type",type);const q=$("#search-input").value.trim();if(q)p.set("q",q);const rows=await req(API+"/media?"+p);if(reset&&!rows.length)$("#media-grid").innerHTML='<div class="empty-state">暂无影视条目。请先添加资源站并执行采集。</div>';else $("#media-grid").insertAdjacentHTML("beforeend",rows.map(card).join(""));offset+=rows.length;$("#load-more").hidden=rows.length<60}catch(e){$("#media-grid").innerHTML='<div class="empty-state">加载失败：'+esc(e.message)+'</div>'}finally{busy=false}}
async function loadAutomation(){try{const s=await req(API+"/automation");$("#automation-enabled").checked=s.enabled;$("#automation-interval").value=String(s.interval_minutes);$("#automation-pages").value=String(s.pages_per_source);$("#automation-status").textContent="状态："+({idle:"未运行",running:"正在运行",success:"上次成功",partial:"部分任务失败",failed:"执行失败"}[s.last_status]||s.last_status);$("#automation-next").textContent=s.next_run_at?"下次执行："+new Date(s.next_run_at).toLocaleString("zh-CN"):"下次执行：未安排";$("#automation-last").textContent=s.last_run_at?"上次执行："+new Date(s.last_run_at).toLocaleString("zh-CN")+(s.last_error?" · "+s.last_error:""):"上次执行：暂无记录"}catch(e){$("#automation-status").textContent="读取自动任务失败："+e.message}}
async function loadAutomationRuns(){try{const rows=await req(API+"/automation/runs?limit=20");$("#automation-runs").innerHTML=rows.length?rows.map(r=>{const summary=r.summary||{},collection=summary.collection||{},enrichment=summary.enrichment||{},status=({running:"运行中",success:"成功",partial:"部分失败",failed:"失败"}[r.status]||r.status),trigger=r.trigger==="manual"?"手动执行":"定时执行",errors=[...(summary.source_errors||[]).map(x=>x.source+"： "+x.error),...(summary.enrichment_errors||[]).map(x=>x.title+"： "+x.error),r.error].filter(Boolean);return '<article class="automation-run"><div class="run-main"><div><strong>#'+r.id+' · '+trigger+'</strong><span class="run-status '+esc(r.status)+'">'+status+'</span><small>'+new Date(r.started_at).toLocaleString("zh-CN")+(r.duration_seconds!=null?" · "+r.duration_seconds+" 秒":"")+'</small></div><div class="run-metrics"><span>新增 '+(collection.created||0)+'</span><span>关联 '+(collection.linked||0)+'</span><span>刮削 '+(enrichment.processed||0)+'</span><span>匹配 '+(enrichment.matched||0)+'</span></div></div>'+(summary.source_attempts?.length?'<p class="run-retry">资源站重试：'+summary.source_attempts.map(x=>esc(x.source)+' '+x.attempts+' 次').join('、')+'</p>':"")+(errors.length?'<details class="run-errors"><summary>查看错误详情（'+errors.length+'）</summary><ul>'+errors.map(x=>'<li>'+esc(x)+'</li>').join("")+'</ul></details>':"")+'</article>'}).join(""):'<p class="history-empty">暂无执行记录。启用自动任务或手动执行一次后，这里会显示历史。</p>'}catch(e){$("#automation-runs").innerHTML='<p class="history-empty">读取任务记录失败：'+esc(e.message)+'</p>'}}
async function artworkCache(){try{const s=await req(API+"/artwork/cache");const used=(s.bytes/1024/1024).toFixed(1);const cap=(s.max_bytes/1024/1024/1024).toFixed(1);$("#artwork-cache-stats").textContent=s.files+" 张图片 · "+used+" MB / "+cap+" GB · 使用率 "+s.usage_percent+"%"}catch(e){$("#artwork-cache-stats").textContent="缓存统计读取失败："+e.message}}
async function stats(){try{const s=await req(API+"/stats");$("#total-media").textContent=s.media.toLocaleString("zh-CN");$("#enrichment-stats").innerHTML=[["待处理",s.enrichment_pending],["待确认",s.enrichment_review],["已完善",s.enrichment_matched],["失败可重试",s.enrichment_failed],["已排除",s.enrichment_rejected]].map(([label,value])=>'<div class="enrichment-stat"><strong>'+value+'</strong><span>'+label+'</span></div>').join("")}catch{$("#total-media").textContent="0"}}
function parseList(value){try{return JSON.parse(value||"[]").join("、")}catch{return value||"暂无"}}
async function loadSeasons(mediaId){
  const host=$("#season-browser");
  if(!host)return;
  try{
    const seasons=await req(API+"/media/"+mediaId+"/seasons");
    if(!seasons.length){
      host.innerHTML='<p class="season-empty">暂无季信息。请先在刮削中心完成 TMDB 匹配。</p>';
      return;
    }
    host.innerHTML='<div class="season-toolbar"><label>选择季 <select id="season-select">'+seasons.map(s=>'<option value="'+s.season_number+'">'+esc(s.name)+' · '+s.episode_count+' 集</option>').join("")+'</select></label><button class="ghost-button" id="refresh-season">拉取本季分集</button></div><div id="episode-list" class="episode-list"><p class="season-empty">选择季后拉取分集资料。</p></div>';
  }catch(e){host.innerHTML='<p class="season-empty">读取季信息失败：'+esc(e.message)+'</p>'}
}
async function loadEpisodes(mediaId,seasonNumber){
  const list=$("#episode-list");
  if(!list)return;
  list.innerHTML='<p class="season-empty">正在读取分集…</p>';
  try{
    let episodes=await req(API+"/media/"+mediaId+"/seasons/"+seasonNumber+"/episodes");
    if(!episodes.length){
      const result=await req(API+"/media/"+mediaId+"/seasons/"+seasonNumber+"/refresh",{method:"POST"});
      episodes=await req(API+"/media/"+mediaId+"/seasons/"+seasonNumber+"/episodes");
      toast("已更新 "+result.episodes+" 集资料");
    }
    list.innerHTML=episodes.length?episodes.map(ep=>'<article class="episode-row">'+(ep.still_path?'<img src="'+esc(ep.still_path)+'" alt="" loading="lazy">':'<div class="episode-placeholder">'+String(ep.episode_number).padStart(2,"0")+'</div>')+'<div class="episode-copy"><strong>'+String(ep.episode_number).padStart(2,"0")+'. '+esc(ep.name)+'</strong><span>'+esc(ep.air_date||"播出日期未知")+(ep.runtime?" · "+ep.runtime+" 分钟":"")+'</span><p>'+esc(ep.overview||"暂无简介")+'</p></div>'+(ep.vote_average?'<b class="episode-rating">'+ep.vote_average.toFixed(1)+'</b>':"")+'</article>').join(""):'<p class="season-empty">该季暂无分集资料。</p>';
  }catch(e){list.innerHTML='<p class="season-empty">拉取分集失败：'+esc(e.message)+'</p>'}
}
async function detail(id){
  try{
    const m=await req(API+"/media/"+id);
    const links=(m.sources||[]).map(s=>'<a class="play-link" href="'+esc(s.detail_url||s.play_url||"#")+'" target="_blank" rel="noopener"><span>'+esc(s.source?.name||"资源站")+' · '+esc(s.source_title)+'</span><b>打开来源 ↗</b></a>').join("");
    const poster=m.poster_path?'<img class="detail-poster" src="'+esc(m.poster_path)+'" alt="" onerror="this.style.visibility=\'hidden\'">':'<div class="detail-poster detail-placeholder">'+esc((m.title||"M")[0])+'</div>';
    const backdrop=m.backdrop_path?'<div class="detail-backdrop" style="background-image:linear-gradient(90deg,#131925 0%,#131925aa 60%,transparent),url(\''+esc(m.backdrop_path)+'\')"></div>':'';
    const status=m.enrichment_status==="review"?"等待人工确认":m.enrichment_status==="failed"?"上次刮削失败":m.enrichment_status==="rejected"?"已排除候选":m.tmdb_id?"TMDB 已匹配 · "+m.tmdb_id:"尚未刮削";
    const seasons=m.media_type==="tv"?'<section class="season-browser" id="season-browser" data-media-id="'+m.id+'"><h3>剧集与分集</h3><p class="season-empty">正在读取季信息…</p></section>':'';
    $("#detail-content").innerHTML=backdrop+'<div class="detail-layout">'+poster+'<div class="detail-copy"><p class="eyebrow">'+(m.media_type==="tv"?"SERIES":"FEATURE FILM")+' · '+esc(m.year||"年份未知")+'</p><h2>'+esc(m.title)+'</h2>'+(m.tagline?'<p class="tagline">'+esc(m.tagline)+'</p>':'')+'<p>'+esc(m.overview||"暂无剧情简介。")+'</p><div class="metadata-grid">'+[["导演",m.director],["主演",parseList(m.cast)],["类型",parseList(m.genres)],["国家/地区",parseList(m.production_countries)],["片长",m.runtime?m.runtime+" 分钟":""],["TMDB 评分",m.vote_average?m.vote_average.toFixed(1)+" / 10 · "+(m.vote_count||0)+" 票":""]].filter(x=>x[1]).map(x=>'<div><small>'+x[0]+'</small><span>'+esc(x[1])+'</span></div>').join("")+'</div><div class="detail-tools"><span class="tmdb-state">'+esc(status)+'</span><button class="primary-button" data-enrich="'+m.id+'" '+(m.tmdb_id?"disabled":"")+'>'+(m.tmdb_id?"已完成刮削":"TMDB 刮削")+'</button></div><div class="source-links">'+(links||"<p>暂无关联播放源。</p>")+'</div></div></div>'+seasons;
    $("#detail-modal").hidden=false;
    if(m.media_type==="tv")await loadSeasons(m.id);
  }catch(e){toast(e.message)}
}
async function loadTVBoxConfigs(){const host=$("#tvbox-config-list");if(!host)return;try{const rows=await req(API+"/sources/tvbox-configs");host.innerHTML=rows.length?rows.map(c=>'<article class="tvbox-config-card"><div class="tvbox-config-head"><div><strong>'+esc(c.config_name||"TVBox 配置")+'</strong><small>'+esc(c.config_url)+'</small><small>当前站点 '+c.sites.filter(x=>x.present!==false).length+' 个 · 可采集 '+c.sites.filter(x=>x.present!==false&&x.supported).length+' 个'+(c.sites.some(x=>x.present===false)?' · 已移除 '+c.sites.filter(x=>x.present===false).length+' 个':'')+'</small><small>同步状态：'+esc(c.last_sync_status||"idle")+(c.last_sync_at?' · '+new Date(c.last_sync_at).toLocaleString("zh-CN"):"")+(c.last_sync_error?' · '+esc(c.last_sync_error):"")+'</small><small>'+(c.next_sync_at?'下次同步：'+new Date(c.next_sync_at).toLocaleString("zh-CN"):'定时同步未安排')+'</small></div><button class="ghost-button" data-tvbox-sync="'+c.id+'">立即同步</button></div><div class="tvbox-config-controls"><label><input type="checkbox" data-tvbox-enabled '+(c.sync_enabled?'checked':'')+'> 自动同步</label><label>同步间隔<select data-tvbox-interval><option value="60" '+(c.sync_interval_minutes===60?'selected':'')+'>每小时</option><option value="180" '+(c.sync_interval_minutes===180?'selected':'')+'>每 3 小时</option><option value="360" '+(c.sync_interval_minutes===360?'selected':'')+'>每 6 小时</option><option value="720" '+(c.sync_interval_minutes===720?'selected':'')+'>每 12 小时</option><option value="1440" '+(c.sync_interval_minutes===1440?'selected':'')+'>每天</option></select></label><button class="ghost-button" data-tvbox-save="'+c.id+'">保存同步设置</button></div></article>').join(""):'<p class="history-empty">尚未导入 TVBox 配置。</p>'}catch(e){host.textContent="读取配置失败："+e.message}}
async function sources(){try{const [rows,healthRows]=await Promise.all([req(API+"/sources"),req(API+"/sources/health")]);const health=new Map(healthRows.map(h=>[h.source_id,h]));const labels={unknown:"尚未检测",healthy:"运行正常",degraded:"不稳定",down:"自动暂停"};$("#source-list").innerHTML=rows.length?rows.map(s=>{const h=health.get(s.id)||{};const paused=h.auto_paused;const last=h.last_success_at?"最近成功："+new Date(h.last_success_at).toLocaleString("zh-CN"):"尚无成功记录";const latency=h.last_response_seconds!=null?" · 响应 "+h.last_response_seconds+"s":"";return '<div class="source-row"><div class="source-icon">源</div><div class="source-info"><strong>'+esc(s.name)+' <span class="source-health '+esc(h.health_status||"unknown")+'">'+(labels[h.health_status]||"未知")+'</span></strong><small>'+esc(s.base_url)+'</small><small class="source-health-meta">'+last+latency+' · 连续失败 '+(h.consecutive_failures||0)+' 次</small>'+(h.last_error?'<small class="source-health-error">'+esc(h.last_error)+'</small>':"")+'</div><div class="source-actions">'+(paused?'<button class="ghost-button" data-reset-health="'+s.id+'">恢复检测</button>':'<button class="ghost-button" data-collect="'+s.id+'">开始采集</button>')+'<button class="ghost-button" data-delete="'+s.id+'">删除</button></div></div>'}).join(""):'<div class="empty-state">还没有资源站，点击右上角添加。</div>'}catch(e){$("#source-list").textContent=e.message}}
async function review(){try{const rows=await req(API+"/enrichment/review");$("#review-list").innerHTML=rows.length?rows.map(c=>'<article class="review-card"><div class="review-original"><small>本地条目</small><strong>'+esc(c.media_title)+'</strong><span>'+esc(c.media_year||"年份未知")+'</span></div><div class="review-arrow">→</div><div class="review-candidate">'+(c.poster_path?'<img src="'+esc(c.poster_path)+'" alt="" loading="lazy">':'<div class="candidate-placeholder">M</div>')+'<div><strong>'+esc(c.title)+'</strong><span>'+esc(c.year||"年份未知")+' · TMDB '+c.tmdb_id+'</span><p>'+esc(c.overview||"暂无简介")+'</p></div></div><div class="review-actions"><button class="primary-button" data-accept="'+c.id+'">确认匹配</button><button class="ghost-button" data-reject="'+c.id+'">不匹配</button></div></article>').join(""):'<div class="empty-state">没有待确认项目。模糊匹配不会自动写入资料库。</div>'}catch(e){$("#review-list").innerHTML='<div class="empty-state">读取失败：'+esc(e.message)+'</div>'}}
function view(v){$("#library-view").hidden=v!=="library";$("#sources-view").hidden=v!=="sources";$("#enrichment-view").hidden=v!=="enrichment";document.querySelectorAll(".nav").forEach(b=>b.classList.toggle("active",b.dataset.view===v));if(v==="sources"){sources();loadTVBoxConfigs()}if(v==="enrichment"){stats();review();artworkCache();loadAutomation();loadAutomationRuns()}}
document.querySelectorAll(".nav").forEach(b=>b.onclick=()=>view(b.dataset.view));
document.querySelectorAll(".filter").forEach(b=>b.onclick=()=>{document.querySelectorAll(".filter").forEach(x=>x.classList.remove("active"));b.classList.add("active");type=b.dataset.type;load(true)});
$("#search-input").oninput=()=>{clearTimeout(timer);timer=setTimeout(()=>load(true),300)};
$("#search-input").onkeydown=e=>{if(e.key==="Enter")load(true)};
$("#load-more").onclick=()=>load();
$("#media-grid").onclick=e=>{const c=e.target.closest("[data-id]");if(c)detail(c.dataset.id)};
$("#detail-content").addEventListener("change",e=>{
  if(e.target.id!=="season-select")return;
  const mediaId=$("#season-browser")?.dataset.mediaId;
  if(mediaId)loadEpisodes(mediaId,e.target.value);
});
$("#detail-content").addEventListener("click",e=>{
  if(e.target.id!=="refresh-season")return;
  const mediaId=$("#season-browser")?.dataset.mediaId;
  const seasonNumber=$("#season-select")?.value;
  if(mediaId&&seasonNumber)loadEpisodes(mediaId,seasonNumber);
});
$("#detail-content").addEventListener("click",async e=>{
  const b=e.target.closest("[data-enrich]");
  if(!b)return;
  b.disabled=true;b.textContent="正在匹配…";
  try{
    const r=await req(API+"/media/"+b.dataset.enrich+"/enrich",{method:"POST"});
    toast(r.message);await detail(b.dataset.enrich);load(true);stats();review();
  }catch(x){toast("刮削失败："+x.message)}
  finally{b.disabled=false}
});
$("#bulk-enrich").onclick=async()=>{const b=$("#bulk-enrich");b.disabled=true;b.textContent="正在批量刮削…";try{const r=await req(API+"/enrichment/bulk?limit=20",{method:"POST"});toast("处理 "+r.processed+" 部：匹配 "+r.matched+"，待确认 "+r.review+"，失败 "+r.failed+"；剩余 "+r.remaining);await stats();await review();await load(true)}catch(e){toast("批量刮削失败："+e.message)}finally{b.disabled=false;b.textContent="批量刮削 20 部"}};
$("#refresh-review").onclick=review;
$("#cleanup-artwork").onclick=async()=>{const b=$("#cleanup-artwork");if(!confirm("将删除超过设定天数未使用的图片，并在超出容量时优先删除最久未使用的图片。不会删除影视资料或资源站。继续？"))return;b.disabled=true;b.textContent="正在清理…";try{const r=await req(API+"/artwork/cache/cleanup",{method:"POST"});toast("清理完成：删除 "+r.removed_files+" 张，释放 "+(r.removed_bytes/1024/1024).toFixed(1)+" MB");await artworkCache()}catch(e){toast("缓存清理失败："+e.message)}finally{b.disabled=false;b.textContent="清理过期及超额缓存"}};
$("#review-list").onclick=async e=>{const accept=e.target.closest("[data-accept]"),reject=e.target.closest("[data-reject]");if(accept){if(!confirm("确认将这个 TMDB 条目关联到本地影视记录？"))return;accept.disabled=true;accept.textContent="正在确认…";try{const r=await req(API+"/enrichment/candidates/"+accept.dataset.accept+"/accept",{method:"POST"});toast(r.message);await review();await stats();await load(true)}catch(x){toast(x.message);accept.disabled=false;accept.textContent="确认匹配"}}if(reject){reject.disabled=true;try{await req(API+"/enrichment/candidates/"+reject.dataset.reject+"/reject",{method:"POST"});toast("已排除该候选");await review();await stats()}catch(x){toast(x.message);reject.disabled=false}}};
$("#add-source").onclick=()=>$("#source-modal").hidden=false;
$("#source-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.currentTarget);try{await req(API+"/sources",{method:"POST",body:JSON.stringify({name:f.get("name"),base_url:f.get("base_url"),enabled:true})});$("#source-modal").hidden=true;e.currentTarget.reset();sources();toast("资源站已添加")}catch(x){$("#form-error").textContent=x.message}};
$("#source-list").onclick=async e=>{const c=e.target.closest("[data-collect]"),d=e.target.closest("[data-delete]"),r=e.target.closest("[data-reset-health]");if(r){r.disabled=true;try{await req(API+"/sources/"+r.dataset.resetHealth+"/health/reset",{method:"POST"});await sources();toast("已恢复该资源站检测")}catch(x){toast(x.message)}return}if(c){c.disabled=true;c.textContent="采集中…";try{const r=await req(API+"/sources/"+c.dataset.collect+"/collect?pages=3",{method:"POST"});toast("采集完成：新增 "+r.created+" 部，关联 "+r.linked+" 条");stats();sources()}catch(x){toast("采集失败："+x.message);sources()}finally{if(c.isConnected){c.disabled=false;c.textContent="开始采集"}}}if(d&&confirm("确定删除这个资源站？")){try{await req(API+"/sources/"+d.dataset.delete,{method:"DELETE"});sources();toast("已删除")}catch(x){toast(x.message)}}};
document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest(".modal").hidden=true);
document.onkeydown=e=>{if(e.key==="Escape")document.querySelectorAll(".modal").forEach(m=>m.hidden=true)};
load(true);stats();

$("#automation-save").onclick=async()=>{const b=$("#automation-save");b.disabled=true;try{await req(API+"/automation",{method:"PUT",body:JSON.stringify({enabled:$("#automation-enabled").checked,interval_minutes:Number($("#automation-interval").value),pages_per_source:Number($("#automation-pages").value)})});toast("自动任务设置已保存");await loadAutomation()}catch(e){toast("保存失败："+e.message)}finally{b.disabled=false}};
$("#automation-run").onclick=async()=>{const b=$("#automation-run");b.disabled=true;b.textContent="正在执行…";try{const r=await req(API+"/automation/run",{method:"POST"});toast("执行完成：采集新增 "+r.collection.created+" 部，刮削 "+r.enrichment.processed+" 部"+(r.source_errors.length?"，失败源 "+r.source_errors.length+" 个":""));await loadAutomation();await loadAutomationRuns();await stats();await load(true);await review()}catch(e){toast("执行失败："+e.message)}finally{b.disabled=false;b.textContent="立即执行一次"}};
\n$("#refresh-automation-runs").onclick=loadAutomationRuns;\n

$("#tvbox-preview").onclick=async()=>{
  const button=$("#tvbox-preview"),url=$("#tvbox-config-url").value.trim(),host=$("#tvbox-preview-result");
  if(!url){toast("请先填写 TVBox 配置地址");return}
  button.disabled=true;button.textContent="正在解析…";host.innerHTML="<p>正在读取配置并识别资源站…</p>";
  try{
    const result=await req(API+"/sources/tvbox-config/preview",{method:"POST",body:JSON.stringify({config_url:url})});
    const sites=result.sites||[];
    host.innerHTML='<div class="tvbox-summary">共发现 '+result.site_count+' 个站点 · 可直接采集 '+result.supported_count+' 个 · 暂不支持 '+result.unsupported_count+' 个</div>'+
      (sites.length?'<div class="tvbox-site-list">'+sites.map(s=>'<div class="tvbox-site-wrap"><label class="tvbox-site '+(s.supported?'':'unsupported')+'"><input type="checkbox" value="'+esc(s.key)+'" '+(s.supported?'checked':'disabled')+'><span><strong>'+esc(s.name)+'</strong><small>'+esc(s.api||"未提供 API")+'</small><small>'+esc(s.reason)+'</small></span><em>'+(s.supported?'可采集':'暂不支持')+'</em></label>'+'</div>').join("")+'</div>':'<p>配置中没有站点。</p>')+
      (result.supported_count?'<button id="tvbox-import-confirm" class="primary-button" type="button">导入选中的 '+result.supported_count+' 个可采集站点</button>':'<p class="error">当前配置没有可直接采集的标准 CMS JSON API。需要客户端 Spider 或脚本运行时的站点暂不支持。</p>');
    $("#tvbox-import-confirm")?.addEventListener("click",async()=>{
      const importButton=$("#tvbox-import-confirm"),keys=[...host.querySelectorAll('input[type="checkbox"]:checked')].map(x=>x.value);
      if(!keys.length){toast("请至少选择一个站点");return}
      importButton.disabled=true;importButton.textContent="正在导入…";
      try{
        const imported=await req(API+"/sources/tvbox-config/import",{method:"POST",body:JSON.stringify({config_url:url,site_keys:keys})});
        const execution=imported.execution||{};
        if(execution.status==="busy"){
          toast("配置已导入，但已有任务运行；本次采集未启动，请稍后手动执行");
          importButton.textContent="已导入，等待采集";
        }else{
          const collection=execution.collection||{},enrichment=execution.enrichment||{};
          toast("导入并采集完成：新增 "+(collection.created||0)+" 部，关联 "+(collection.linked||0)+" 条；TMDB 处理 "+(enrichment.processed||0)+" 部");
        }
        await sources();await loadTVBoxConfigs();await stats();await load(true);await review();
        if(execution.status!=="busy")importButton.textContent="导入并采集完成";
      }catch(e){toast("导入失败："+e.message);importButton.disabled=false;importButton.textContent="重新导入"}
    });
  }catch(e){host.innerHTML='<p class="error">解析失败：'+esc(e.message)+'</p>'}
  finally{button.disabled=false;button.textContent="重新解析"}
};

$("#tvbox-config-list")?.addEventListener("click",async e=>{const sync=e.target.closest("[data-tvbox-sync]"),save=e.target.closest("[data-tvbox-save]");if(sync){sync.disabled=true;sync.textContent="同步中…";try{const r=await req(API+"/sources/tvbox-configs/"+sync.dataset.tvboxSync+"/sync",{method:"POST"});const c=r.execution?.collection||{};toast("配置同步完成：新增站点 "+r.created.length+" 个，目录新增 "+(c.created||0)+" 部");await loadTVBoxConfigs();await sources();await stats();await load(true);await review()}catch(x){toast("同步失败："+x.message);await loadTVBoxConfigs()}return}if(save){const card=save.closest(".tvbox-config-card");save.disabled=true;try{await req(API+"/sources/tvbox-configs/"+save.dataset.tvboxSave+"/sync-settings",{method:"PUT",body:JSON.stringify({enabled:card.querySelector("[data-tvbox-enabled]").checked,interval_minutes:Number(card.querySelector("[data-tvbox-interval]").value)})});toast("配置同步设置已保存");await loadTVBoxConfigs()}catch(x){toast(x.message)}finally{save.disabled=false}}});
