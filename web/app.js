"use strict";
const $ = id => document.getElementById(id);
let token = "", nextOffset = null, nonce = 0, currentOffset = 0, busy = false, epoch = 0;
const icons={light:"💡",fan:"🌀",climate:"❄️",sensor:"🌡️",binary_sensor:"📟",vacuum:"🤖",cover:"🪟",humidifier:"💧",media_player:"🎵"};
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
    const offline=["unknown","unavailable","offline"].includes(state);
    card.append(element("span",state+(item.simulated?" · 模拟":""),"badge"+(offline?" offline":"")));
    const attrs=item.attributes||{};
    for(const [k,v] of Object.entries(attrs).slice(0,8)){
      if(typeof v==="number"||typeof v==="boolean"||(typeof v==="string"&&v.length<80))card.append(element("p",k+"："+v,"metrics"));
    }
    host.append(card);
  }
  if(!host.children.length)host.append(element("p","暂无匹配的已授权设备"));
  $("count").textContent=String(data.total??0);
  $("page").textContent=data.total?String(offset+1)+"–"+Math.min(offset+10,data.total):"—";
  nextOffset=data.next_offset;
  $("next").disabled=nextOffset===null||nextOffset===undefined;
}
function lock(on){busy=on;$("refresh").disabled=on||!token;$("rooms").disabled=on||!token;$("next").disabled=on||!token||nextOffset==null;}
async function update(offset=0,initial=false){
  if(busy||!token)return;
  const start=epoch; lock(true);note("正在读取已授权设备…");
  try{
    if(initial){
      const rooms=await call("list_rooms");if(start!==epoch)return;
      $("rooms").replaceChildren(new Option("全部房间",""));
      for(const r of rooms.rooms||[]) $("rooms").append(new Option(r.room+" ("+r.devices+")",r.room));
      const scenes=await call("list_scenes");if(start!==epoch)return;
      $("scenes").replaceChildren();
      for(const scene of scenes.scenes||[])$("scenes").append(element("li",scene.name+" · "+scene.action_count+" 项"));
      if(!$("scenes").children.length)$("scenes").append(element("li","暂无已授权场景"));
    }
    const room=$("rooms").value, args={offset,limit:10};
    if(room)args.room=room;
    const data=await call("get_home_snapshot",args);if(start!==epoch)return;
    currentOffset=offset;render(data,offset);note("已更新 · "+new Date().toLocaleTimeString()+" · 仅按需查询");
  }catch(err){if(start===epoch)note(err.message||"读取失败");}
  finally{if(start===epoch)lock(false);}
}
$("login").addEventListener("submit",e=>{e.preventDefault();epoch++;busy=false;token=$("token").value;$("token").value="";$("logout").disabled=false;update(0,true);});
$("refresh").addEventListener("click",()=>update(currentOffset));
$("rooms").addEventListener("change",()=>update(0));
$("next").addEventListener("click",()=>{if(nextOffset!==null)update(nextOffset);});
$("logout").addEventListener("click",()=>{epoch++;token="";busy=false;nextOffset=null;$("devices").replaceChildren();$("scenes").replaceChildren();$("rooms").replaceChildren(new Option("全部房间",""));$("count").textContent="—";$("page").textContent="—";$("logout").disabled=true;lock(false);note("已清空本页令牌和设备数据。");});
