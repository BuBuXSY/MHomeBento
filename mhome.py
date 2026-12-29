#!/usr/bin/env python3
"""MHomeBento terminal: use the same authenticated Mi Home MCP gateway as AI clients."""
import argparse
import json
import sys
import unicodedata
from pathlib import Path
from mcp_client import LinkError, ReadLink
from mhomebento import VERSIONS, OPS, VERSION

OPERATIONS=sorted(set().union(*OPS.values()))
ICON={"light":"💡","fan":"🌀","climate":"❄️","sensor":"🌡️","binary_sensor":"📟","vacuum":"🤖","cover":"🪟","humidifier":"💧","air_purifier":"🌬️","media_player":"🎵"}
READ_COMMANDS={"home":"get_gateway_info","rooms":"list_rooms","devices":"find_devices",
               "state":"get_device_state","compat":"get_device_compatibility","scenes":"list_scenes",
               "auth":"get_connection_status","profile":"get_device_profile","room":"get_room_overview","history":"get_device_history","overview":"get_home_snapshot"}
def safe(value):
    """Untrusted names/states cannot emit terminal escape sequences or control lines."""
    return "".join(ch if unicodedata.category(ch) not in {"Cc","Cf","Cs"} else "�" for ch in str(value))[:180]

def pretty(command,data):
    if command=="home":
        if data.get("scope")=="awaiting_official_authorization":
            return "🏠 MHomeBento "+safe(data.get("version","?"))+"｜独立运行（无需 HA）\n🔌 MCP 已连接\n🔐 米家官方授权尚未接入；真实设备、房间、场景均未核实。"
        return "\n".join(["🏠 MHomeBento "+safe(data.get("version","?")),
            "🔗 "+safe(data.get("backend","?"))+" · "+safe(data.get("scope","?")),
            "🔒 "+safe(data.get("mode","?")),
            "📦 "+safe(data.get("devices",0))+" 台已登记设备 · "+safe(data.get("rooms",0))+" 个房间 · "+safe(data.get("scenes",0))+" 个固定场景",
            "ℹ️ 配置概要，不代表所有设备在线。"])
    if command=="rooms":
        lines=["🏡 已登记房间"]
        lines += ["  "+safe(r.get("room","?"))+" · "+safe(r.get("devices",0))+" 台" for r in data.get("rooms",[])]
    elif command=="devices":
        lines=["🎛️ 已登记设备（精确 ID）"]
        lines += ["  "+ICON.get(d.get("kind"),"📦")+" "+safe(d.get("name","?"))+"｜"+safe(d.get("room","?"))+"｜"+safe(d.get("id","?")) for d in data.get("devices",[])]
    elif command=="scenes":
        lines=["🎬 已登记固定场景"]
        lines += ["  "+safe(s.get("name","?"))+"｜"+safe(s.get("id","?"))+" · "+safe(s.get("action_count",0))+" 项" for s in data.get("scenes",[])]
    elif command=="state":
        lines=["📡 "+safe(data.get("device",{}).get("name","?"))+" · "+safe(data.get("state","unknown"))]
        lines += ["  "+safe(k)+": "+safe(v) for k,v in data.get("attributes",{}).items()]
        lines += ["ℹ️ 设备回执，不代表独立物理验证。"]
    elif command=="auth":
        if data.get("xiaomi_account_status")=="awaiting_official_authorization":
            return "🔐 MCP 凭证已通过｜独立模式\n⏳ 米家官方账号授权尚未接入；未连接真实设备，不提供家电控制。"
        lines=["🔐 MCP 凭证已通过｜"+safe(data.get("backend","?")),
               "📡 设备目录："+safe(data.get("directory_status","unknown")),
               "  已验证登记设备："+safe(data.get("enrolled_verified","—"))+" / "+safe(data.get("enrolled_total","—")),
               "ℹ️ 目录访问不等于账号授权或物理验证；社区后端需单独确认实际设备。"]
    elif command=="profile":
        lines=["🧩 "+safe(data.get("device",{}).get("name","?"))+" · "+safe(data.get("read_status","unknown")),
               "  "+safe(data.get("metadata_source","?"))]
        lines += ["  "+safe(k)+": "+safe(v) for k,v in data.get("metadata",{}).items()]
        lines += ["  检测能力："+safe(", ".join(data.get("detected_operations",{})) or "无")]
    elif command in {"room","overview"}:
        lines=["🏡 "+safe(data.get("room","全屋已登记设备"))+" · "+safe(data.get("total",0))+" 台已登记设备",
               "  当前页：已回执 "+safe(data.get("page_status",{}).get("reported",0))+" · 不可用 "+safe(data.get("page_status",{}).get("unavailable",0))+" · 未知 "+safe(data.get("page_status",{}).get("unknown",0))]
        lines += ["  "+ICON.get(x.get("device",{}).get("kind"),"📦")+" "+safe(x.get("device",{}).get("room","?"))+" / "+safe(x.get("device",{}).get("name","?"))+"｜"+safe(x.get("state","unknown"))+"｜"+safe(x.get("device",{}).get("id","?")) for x in data.get("devices",[])]
        if data.get("next_offset") is not None:lines.append("  下一页：--offset "+safe(data["next_offset"]))
    elif command=="history":
        lines=["📜 本次服务运行内的最近记录" if data.get("enabled") else "📜 历史记录未启用"]
        lines += ["  "+safe(x.get("received_at"))+"｜"+safe(x.get("event"))+"｜"+safe(x.get("status"))+" "+safe(x.get("operation",x.get("state","")))+" "+safe(x.get("value",""))+safe(x.get("unit","")) for x in data.get("events",[])]
        lines += ["ℹ️ 按需查询和命令尝试记录，非完整米家历史；重启清空。"]
    elif command=="compat":
        lines=["🧩 "+safe(data.get("device",{}).get("name","?"))+" · "+safe(data.get("read_status","unknown")),
               "  "+safe(data.get("backend_limit","")),
               "  检测能力："+safe(", ".join(data.get("detected_operations",{})) or "无已验证控制能力"),
               "  当前授权可验证操作："+safe(", ".join(data.get("currently_verified_operations",{})) or "无"),
               "ℹ️ 未知/不可用绝不等于关闭。"]
    else:raise LinkError("Unknown terminal command")
    if len(lines)==1:lines.append("  暂无记录")
    return "\n".join(lines)

def read_command(link,command,args):
    if command not in READ_COMMANDS:raise LinkError("Unknown terminal command")
    if link.info and link.info.get("scope")=="awaiting_official_authorization" and command not in {"home","auth"}:
        raise LinkError("Official Mi Home authorization pending; no device tools")
    return link.decode_tool(link.remote_tool(READ_COMMANDS[command],args))

class ManualControlLink(ReadLink):
    """Only for foreground terminal confirmation. Never available to stdio bridge."""
    def check_manual(self):
        init=self.rpc("initialize",{"protocolVersion":VERSIONS[0],"capabilities":{},"clientInfo":{"name":"MHomeBento-terminal","version":VERSION}})
        if init.get("protocolVersion") not in VERSIONS or init.get("serverInfo",{}).get("name")!="MHomeBento":
            raise LinkError("Endpoint is not MHomeBento")
        self.protocol=init["protocolVersion"]
        self.send({"jsonrpc":"2.0","method":"notifications/initialized"})
        info=self.decode_tool(self.remote_tool("get_gateway_info"))
        local_experimental=(info.get("scope")=="experimental_mi_home" and info.get("backend")=="miot_lan")
        if info.get("mode")!="control" or not (info.get("scope") in {"xiaomi_home_only","simulation"} or local_experimental):
            raise LinkError("Manual control requires the separately authorized control token and a supported owner-approved backend")
        tools=self.rpc("tools/list").get("tools",[])
        if not any(isinstance(x,dict) and x.get("name")=="set_device" for x in tools):
            raise LinkError("Gateway has no authorized set_device")
        return info
    def control_once(self,device,operation,value,confirm):
        self.check_manual()
        report=self.decode_tool(self.remote_tool("get_device_compatibility",{"device_id":device}))
        target=report.get("device",{})
        cap=report.get("currently_verified_operations",{}).get(operation)
        if target.get("id")!=device or report.get("read_status")!="reported" or not isinstance(cap,dict):
            raise LinkError("Exact device/operation not currently verified; no action")
        if cap.get("type")=="boolean":
            valid=type(value) is bool and ("const" not in cap or value is cap["const"])
        elif cap.get("type")=="integer":
            valid=type(value) is int and cap["minimum"]<=value<=cap["maximum"] and not (value-cap["minimum"])%cap.get("step",1)
        else:valid=False
        if not valid:raise LinkError("Value outside verified device constraints; no action")
        prompt=f"⚠️ {safe(target.get('room'))} / {safe(target.get('name'))} [{safe(device)}] · {safe(operation)} = {safe(value)}"
        if not confirm(prompt):return {"status":"cancelled","message":"No command sent"}
        # Do not retry, even on transport error. Gateway revalidates identity and current capability.
        return self.decode_tool(self.rpc("tools/call",{"name":"set_device","arguments":{"device_id":device,"operation":operation,"value":value}}))

    def batch_once(self,actions,confirm):
        self.check_manual()
        if not isinstance(actions,list) or not 1<=len(actions)<=5:raise LinkError("Batch needs 1–5 exact actions")
        # The gateway performs full target/capability checks; the response is compared
        # to the requested values before presenting a human confirmation.
        preview=self.decode_tool(self.rpc("tools/call",{"name":"preview_batch","arguments":{"actions":actions}}))
        rows=preview.get("actions")
        ticket=preview.get("preview_id")
        if not isinstance(rows,list) or len(rows)!=len(actions) or not isinstance(ticket,str):
            raise LinkError("Invalid batch preview")
        requested=[{k:a[k] for k in ("device_id","operation","value")} for a in actions]
        actual=[{k:a[k] for k in ("device_id","operation","value")} for a in rows]
        if json.dumps(actual,sort_keys=True)!=json.dumps(requested,sort_keys=True):raise LinkError("Batch preview differs from the request")
        lines=["⚠️ 批量操作预览，仅普通灯具/风扇："]
        for a in actual:lines.append("  "+safe(a["device_id"])+" · "+safe(a["operation"])+" = "+safe(a["value"]))
        if not confirm("\n".join(lines)):return {"status":"cancelled","message":"No command sent"}
        return self.decode_tool(self.rpc("tools/call",{"name":"run_batch","arguments":{"preview_id":ticket}}))

def menu(link, control_link=None):
    if not sys.stdin.isatty():raise LinkError("Interactive menu requires a terminal; use a read subcommand instead")
    print(pretty("home",read_command(link,"home",{})))
    if link.info and link.info.get("scope")=="awaiting_official_authorization":
        print(pretty("auth",read_command(link,"auth",{})))
        return
    while True:
        print("\n🏠 米家终端｜1 房间  2 设备  3 状态  4 能力  5 场景  6 型号  7 房间概览  8 历史  9 认证  10 全屋状态"+("  11 手动控制" if control_link else "")+"  0 退出")
        choice=input("选择：").strip()
        if choice=="0":return
        if choice=="11" and control_link:
            try:
                device=input("精确设备 ID：").strip()
                report=control_link.decode_tool(control_link.remote_tool("get_device_compatibility",{"device_id":device}))
                caps=report.get("currently_verified_operations",{})
                if not isinstance(caps,dict) or not caps:
                    print("🛑 当前无可验证控制能力。");continue
                print("可选操作："+safe(", ".join(caps)))
                operation=input("精确操作：").strip()
                if operation not in caps:raise LinkError("Unknown or unauthorized operation")
                value=json.loads(input("值（JSON true/false 或整数）："))
                result=control_link.control_once(device,operation,value,lambda prompt:(print(prompt),input("确认执行请输入 YES：").strip()=="YES")[1])
                print("🔎 "+safe(result.get("status","uncertain")))
            except (LinkError,ValueError,KeyError,TypeError):
                print("⚠️ 请求失败或结果不确定；请检查实际状态，不自动重试。")
            continue
        cmd={"1":"rooms","2":"devices","3":"state","4":"compat","5":"scenes","6":"profile","7":"room","8":"history","9":"auth","10":"overview"}.get(choice)
        if not cmd:print("请选择有效菜单项");continue
        args={}
        if cmd=="devices":
            room=input("房间（回车全部）：").strip()
            if room:args["room"]=room
        if cmd in {"state","compat","profile","history"}:args["device_id"]=input("精确设备 ID：").strip()
        if cmd=="room":args["room"]=input("精确房间名：").strip()
        if cmd=="overview":
            room=input("房间（回车全部）：").strip()
            if room:args["room"]=room
            off=input("分页偏移（回车为0）：").strip()
            if off:
                if not off.isdigit():print("无效偏移");continue
                args["offset"]=int(off)
        try:print(pretty(cmd,read_command(link,cmd,args)))
        except LinkError:print("⚠️ 读取失败，请检查设备或网关；没有发送控制命令。")

def main():
    p=argparse.ArgumentParser(description="🏠 MHomeBento · 米家终端（默认只读）")
    p.add_argument("--url",default="http://127.0.0.1:9271/mcp")
    p.add_argument("--token-file",type=Path,default=Path("./config/read.token"))
    p.add_argument("--json",action="store_true",help="机器可读输出；菜单除外")
    sub=p.add_subparsers(dest="command",required=True)
    for name in ("home","rooms","scenes","auth"):sub.add_parser(name)
    menu_parser=sub.add_parser("menu")
    menu_parser.add_argument("--control-token-file",type=Path,help="Optional, owner-approved foreground manual control")
    overview=sub.add_parser("overview")
    overview.add_argument("--room");overview.add_argument("--offset",type=int,default=0);overview.add_argument("--limit",type=int,default=5)
    d=sub.add_parser("devices");d.add_argument("--room");d.add_argument("--name");d.add_argument("--kind",choices=sorted(ICON))
    for name in ("state","compat","profile"):sub.add_parser(name).add_argument("device")
    room=sub.add_parser("room");room.add_argument("room");room.add_argument("--offset",type=int,default=0);room.add_argument("--limit",type=int,default=5)
    hist=sub.add_parser("history");hist.add_argument("device");hist.add_argument("--limit",type=int,default=20)
    s=sub.add_parser("set",help="仅现场用户手动控制；单独控制凭证、终端确认")
    s.add_argument("device");s.add_argument("operation",choices=OPERATIONS);s.add_argument("value",help="JSON boolean or integer")
    s.add_argument("--control-token-file",type=Path,required=True)
    b=sub.add_parser("batch",help="Foreground-only exact action list with preview and confirmation")
    b.add_argument("--actions-file",required=True,type=Path);b.add_argument("--control-token-file",type=Path,required=True)
    a=p.parse_args()
    try:
        if a.command in {"set","batch"}:
            if not sys.stdin.isatty() or not sys.stdout.isatty():raise LinkError("Manual control requires an interactive terminal; no automatic confirmation")
            link=ManualControlLink(a.url,a.control_token_file)
            def confirm(prompt):
                print(prompt);return input("确认执行请输入 YES：").strip()=="YES"
            if a.command=="batch":
                if a.actions_file.stat().st_size>16384:raise LinkError("Action file too large")
                actions=json.loads(a.actions_file.read_text(encoding="utf-8"))
                result=link.batch_once(actions,confirm)
            else:
                value=json.loads(a.value)
                if type(value) not in {bool,int}:raise LinkError("Use JSON true/false or an integer")
                result=link.control_once(a.device,a.operation,value,confirm)
            print(json.dumps(result,ensure_ascii=False,allow_nan=False))
            return 0 if result.get("status") in {"state_matches","all_reported_states_match","cancelled"} else 1
        link=ReadLink(a.url,a.token_file);link.check()
        if a.command=="menu":
            control=None
            if a.control_token_file:
                if not sys.stdin.isatty() or not sys.stdout.isatty():raise LinkError("Manual menu requires an interactive terminal")
                control=ManualControlLink(a.url,a.control_token_file)
                control.check_manual()
            menu(link,control);return 0
        args={}
        if a.command=="devices":args={k:v for k,v in (("room",a.room),("name",a.name),("kind",a.kind)) if v}
        if a.command in {"state","compat","profile","history"}:args["device_id"]=a.device
        if a.command=="history":args["limit"]=a.limit
        if a.command=="room":args={"room":a.room,"offset":a.offset,"limit":a.limit}
        if a.command=="overview":args={"offset":a.offset,"limit":a.limit,**({"room":a.room} if a.room else {})}
        result=read_command(link,a.command,args)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2) if a.json else pretty(a.command,result))
        return 0
    except (LinkError,ValueError,KeyError,TypeError,AttributeError,OSError,EOFError):
        # A failure after dispatch can be uncertain; never retry automatically.
        print("❌ 请求失败或结果不确定。检查网关、授权及设备实际状态；不要自动重试。",file=sys.stderr)
        return 1

if __name__=="__main__":sys.exit(main())
