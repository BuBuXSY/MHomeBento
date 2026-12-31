"use strict";
const $ = id => document.getElementById(id);
let token = "", nextOffset = null, nonce = 0, currentOffset = 0, busy = false, epoch = 0, previousOffsets = [];
const labels={light:"灯具",fan:"风扇/净化器",climate:"空调",sensor:"传感器",binary_sensor:"二元传感器",vacuum:"扫地机",cover:"窗帘",humidifier:"加湿器",media_player:"媒体设备",switch:"开关/插座"};
const icons={light:"💡",fan:"🌀",climate:"❄️",sensor:"🌡️",binary_sensor:"📟",vacuum:"🤖",cover:"🪟",humidifier:"💧",media_player:"🎵",switch:"🔌"};
function note(message){$("status").textContent=message;}
function element(tag, text, klass){const e=document.createElement(tag);if(text!==undefined)e.textContent=String(text);if(klass)e.className=klass;return e;}
async function call(name,args={}){
  const auth=token;
  if(!auth)throw new Error("请先输入只读令牌");
  // Same-origin only; no URL token, external requests, cookies or persistent browser storage.
  const response=await fetch("/mcp",{method:"POST",headers:{"Authorization":"Bearer "+auth,"Content-Type":"application/json","Accept":"application/json, text/event-stream"},body:JSON.stringify({jsonrpc:"2.0",id:++nonce,method:"tools/call",params:{name,arguments:args}}),cache:"no-store",credentials:"omit",redirect:"error"});
  if(!response.ok)throw new Error("连接或授权失败，请核对令牌、Host 与 Origin 配置");
  const data=await response.json();
  if(data.result?.isError || !data.result?.content?.[0]?.text)throw new Error("设备状态暂不可用");
  return JSON.parse(data.result.content[0].text);
}
function render(data,offset){
  const host=$("devices");host.replaceChildren();
  for(const item of data.devices||[]){
    const d=item.device||{},card=element("article");
    card.append(element("h3",(icons[d.kind]||"📦")+" "+(d.name||d.id||"未命名")));
    card.append(element("p",d.room||"未分配","room"));
    const state=item.state ?? "unknown";
    const stateLabels={on:"🟢 开启",off:"⚪ 关闭",unknown:"🟡 未知",unavailable:"🟠 不可用",offline:"🟠 离线",measurement:"📊 测量回执"};
    const offline=["unknown","unavailable","offline"].includes(state);
    const display=Object.hasOwn(stateLabels,state)?stateLabels[state]:String(state);
    card.append(element("span",display+(item.simulated?" · 模拟":""),"badge"+(offline?" offline":state==="measurement"?" measurement":"")));
    const attrs=item.attributes||{};
    const channels=attrs.switch_channel_states;
    // Render only exact, typed channel receipts; never infer the overall power state.
    if(channels && typeof channels==="object" && !Array.isArray(channels)){
      for(const [key,value] of Object.entries(channels).slice(0,8)){
        if(!/^\d{1,3}:\d{1,3}$/.test(key)||!(typeof value==="boolean"||value===null))continue;
        card.append(element("p","🔌 通道 "+key+" · "+(value===true?"开启":value===false?"关闭":"未知"),"metrics"));
      }
    }
    const purifierLabels={purifier_fan_level_code:"🌬️ 风档原始码",purifier_mode_code:"🧭 模式原始码",filter_life_percent:"🧽 滤芯剩余（%）",filter_used_hours:"⏱️ 滤芯已用（小时）"};
    for(const [k,v] of Object.entries(attrs).slice(0,8)){
      if(Object.hasOwn(purifierLabels,k)){
        if(typeof v==="number"&&Number.isFinite(v)&&
          (k==="filter_life_percent"?v>=0&&v<=100:k==="filter_used_hours"?v>=0&&v<=1000000:Number.isInteger(v)))
          card.append(element("p",purifierLabels[k]+"："+v,"metrics"));
        continue;
      }
      if(typeof v==="number"||typeof v==="boolean"||(typeof v==="string"&&v.length<80))card.append(element("p",k+"："+v,"metrics"));
    }
    host.append(card);
  }
  if(!host.children.length)host.append(element("p","暂无匹配的已授权设备"));
  const health=data.page_status||{};
  $("health").textContent="已报告 "+(health.reported??0)+" · 不可用 "+(health.unavailable??0)+" · 未知 "+(health.unknown??0);
  $("count").textContent=String(data.total??0);
  $("page").textContent=data.total?String(offset+1)+"–"+Math.min(offset+(data.devices||[]).length,data.total):"—";
  nextOffset=data.next_offset;
  $("next").disabled=nextOffset===null||nextOffset===undefined;
}
function lock(on){busy=on;$("refresh").disabled=on||!token;$("rooms").disabled=on||!token;$("kinds").disabled=on||!token;$("next").disabled=on||!token||nextOffset==null;$("prev").disabled=on||!token||previousOffsets.length===0;}
function clearPage(){nextOffset=null;currentOffset=0;previousOffsets=[];$("devices").replaceChildren();$("count").textContent="—";$("page").textContent="—";$("health").textContent="未读取";}
function clearSession(){clearPage();$("scenes").replaceChildren();$("rooms").replaceChildren(new Option("全部房间",""));$("kinds").replaceChildren(new Option("全部类型",""));$("backend").textContent="只读";}
async function update(offset=0,initial=false,nav="reset"){
  if(busy||!token)return;
  const start=epoch; lock(true);note("正在读取已授权设备…");
  try{
    if(initial){
      const info=await call("get_gateway_info");if(start!==epoch)return;
      // Even if a control token was entered, this UI never issues control calls.
      const routeLabels={awaiting_official_authorization:"待官方授权",provider_read_only:"社区只读",simulation_only:"模拟",no_visible_enrollment:"无登记设备",gateway_writes_disabled:"写入未启用",credential_read_only:"当前凭证只读",no_visible_operation_grants:"无操作许可",live_device_preflight_required:"仍需实机预检"};
      const path=info.authorization_path;
      const route=path?.schema_version===1&&typeof path.status==="string"&&Object.hasOwn(routeLabels,path.status)?routeLabels[path.status]:"";
      $("backend").textContent=(info.simulated?"模拟":info.backend)+" · "+info.version+(route?" · "+route:"");
      $("kinds").replaceChildren(new Option("全部类型",""));
      for(const [key,icon] of Object.entries(icons))$("kinds").append(new Option(icon+" "+labels[key],key));
      const rooms=await call("list_rooms");if(start!==epoch)return;
      $("rooms").replaceChildren(new Option("全部房间",""));
      for(const r of rooms.rooms||[]) $("rooms").append(new Option(r.room+" ("+r.devices+")",r.room));
      const scenes=await call("list_scenes");if(start!==epoch)return;
      $("scenes").replaceChildren();
      for(const scene of scenes.scenes||[])$("scenes").append(element("li",scene.name+" · "+scene.action_count+" 项"));
      if(!$("scenes").children.length)$("scenes").append(element("li","暂无已授权场景"));
    }
    const room=$("rooms").value, kind=$("kinds").value, args={offset,limit:10};
    if(room)args.room=room;
    if(kind)args.kind=kind;
    const data=await call("get_home_snapshot",args);if(start!==epoch)return;
    if(nav==="next")previousOffsets.push(currentOffset);else if(nav==="previous")previousOffsets.pop();else if(nav!=="refresh")previousOffsets=[];
    currentOffset=offset;render(data,offset);note("已更新 · "+new Date().toLocaleTimeString()+" · 仅按需查询");
  }catch(err){if(start===epoch){clearPage();note((err.message||"读取失败")+" · 已清除旧设备状态");}}
  finally{if(start===epoch)lock(false);}
}
$("login").addEventListener("submit",e=>{e.preventDefault();epoch++;busy=false;clearSession();token=$("token").value;$("token").value="";$("logout").disabled=false;update(0,true);});
$("refresh").addEventListener("click",()=>update(currentOffset,false,"refresh"));
$("rooms").addEventListener("change",()=>update(0));
$("kinds").addEventListener("change",()=>update(0));
$("prev").addEventListener("click",()=>{if(previousOffsets.length)update(previousOffsets[previousOffsets.length-1],false,"previous");});
$("next").addEventListener("click",()=>{if(nextOffset!==null)update(nextOffset,false,"next");});
$("logout").addEventListener("click",()=>{epoch++;token="";busy=false;clearSession();$("logout").disabled=true;lock(false);note("已清空本页令牌和设备数据。");});
