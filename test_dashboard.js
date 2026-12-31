"use strict";
const vm=require("node:vm"),fs=require("node:fs"),assert=require("node:assert/strict");
class Elem{
  constructor(){this.children=[];this.value="";this.textContent="";this.disabled=false;this.handlers={};}
  append(...xs){this.children.push(...xs);}
  replaceChildren(...xs){this.children=xs;if(xs[0]?.value!==undefined)this.value=xs[0].value;}
  addEventListener(name,fn){this.handlers[name]=fn;}
  trigger(name){this.handlers[name]({preventDefault(){}});}
}
class Option extends Elem{constructor(text,value){super();this.textContent=text;this.value=value;}}
const nodes=Object.fromEntries(["status","devices","count","page","health","next","prev","refresh","rooms","kinds","scenes","backend","login","token","logout"].map(x=>[x,new Elem()]));
let fail=false, requests=[];
const report={total:3,next_offset:2,devices:[{device:{id:"lamp",kind:"light",name:"Demo lamp",room:"Study"},state:"off",attributes:{switch_channel_states:{"2:1":true,"3:1":null,"<script>":false,"4:1":"true"},filter_life_percent:19,filter_used_hours:400,purifier_mode_code:2,purifier_fan_level_code:1},simulated:true}],page_status:{reported:1,unavailable:0,unknown:0}};
let deferred;
async function fetch(url,opts){
  assert.equal(url,"/mcp");assert.equal(opts.credentials,"omit");
  const {params}=JSON.parse(opts.body),{name,arguments:args}=params;
  assert.ok(["get_gateway_info","list_rooms","list_scenes","get_home_snapshot"].includes(name));
  requests.push({name,args});
  if(fail)return {ok:false};
  const x=name==="get_gateway_info"?{backend:"demo",simulated:true,version:"0.8.0",authorization_path:{schema_version:1,status:"simulation_only"}}:
    name==="list_rooms"?{rooms:[{room:"Study",devices:12}]}:name==="list_scenes"?{scenes:[]}:
    args.offset===2?{...report,next_offset:null}:report;
  if(deferred&&name==="get_home_snapshot")await deferred.promise;
  return {ok:true,json:async()=>({result:{content:[{text:JSON.stringify(x)}]}})};
}
const context=vm.createContext({document:{getElementById:id=>nodes[id],createElement:()=>new Elem()},Option,fetch,Date,console});
vm.runInContext(fs.readFileSync("web/app.js","utf8"),context);
const flush=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  nodes.token.value="not-a-real-token";nodes.login.trigger("submit");await flush();
  assert.match(nodes.backend.textContent,/0\.8\.0 · 模拟/);assert.equal(nodes.count.textContent,"3");
  assert.equal(nodes.devices.children.length,1);assert.match(nodes.health.textContent,/已报告 1/);
  const card=nodes.devices.children[0];
  assert.ok(card.children.some(e=>e.textContent.includes("关闭 · 模拟")));
  assert.ok(card.children.some(e=>e.textContent==="🔌 通道 2:1 · 开启"));
  assert.ok(card.children.some(e=>e.textContent==="🔌 通道 3:1 · 未知"));
  assert.ok(!card.children.some(e=>e.textContent.includes("<script>")||e.textContent.includes("通道 4:1")));
  assert.ok(card.children.some(e=>e.textContent==="🧽 滤芯剩余（%）：19"));
  assert.ok(card.children.some(e=>e.textContent==="⏱️ 滤芯已用（小时）：400"));
  assert.ok(card.children.some(e=>e.textContent==="🧭 模式原始码：2"));
  assert.ok(card.children.some(e=>e.textContent==="🌬️ 风档原始码：1"));

  nodes.next.trigger("click");await flush();assert.deepEqual(requests.at(-1).args,{offset:2,limit:10});
  assert.equal(nodes.next.disabled,true);assert.equal(nodes.prev.disabled,false);
  nodes.prev.trigger("click");await flush();assert.equal(requests.at(-1).args.offset,0);
  nodes.rooms.value="Study";nodes.kinds.value="light";nodes.kinds.trigger("change");await flush();
  assert.deepEqual(requests.at(-1).args,{offset:0,limit:10,room:"Study",kind:"light"});
  fail=true;nodes.refresh.trigger("click");await flush();assert.equal(nodes.devices.children.length,0);assert.match(nodes.status.textContent,/清除旧设备状态/);
  fail=false;let release;deferred={promise:new Promise(r=>{release=r;})};
  nodes.refresh.trigger("click");await flush();nodes.logout.trigger("click");release();await flush();
  assert.equal(nodes.devices.children.length,0);assert.equal(nodes.health.textContent,"未读取");assert.equal(nodes.refresh.disabled,true);
  console.log("Dashboard contract: PASS (filter, paging, failed refresh, logout during request)");
})().catch(e=>{console.error(e);process.exitCode=1;});
