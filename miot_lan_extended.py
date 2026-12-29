"""Safe opt-in read-only MIoT metrics; no account login or discovery.

Ordinary light/fan remain governed by the existing MiotLan implementation.
"""
import ipaddress
import math
import re

from mhomebento import MiotLan, Rejected, integer, secret_file
from miot_spec import URN

SENSOR_TYPES = frozenset({"temperature-humidity-sensor","temperature-sensor","humidity-sensor",
                          "environment-sensor","air-monitor","air-quality-monitor","sensor"})
READ_TYPES = SENSOR_TYPES | {"air-purifier", "humidifier"}
FORMAT_TYPES = frozenset({"int8","int16","int32","uint8","uint16","uint32","float","double"})
LAN = tuple(ipaddress.ip_network(s) for s in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
# Exact names and units; unknown ones are unsupported rather than converted.
METRICS = {
    "temperature": ({"environment","temperature-sensor","temperature-humidity-sensor"},{"temperature"},{"celsius"},-50,100,"°C"),
    "humidity": ({"environment","humidity-sensor","temperature-humidity-sensor"},{"relative-humidity"},{"percentage"},0,100,"%"),
    "battery_level": ({"battery"},{"battery-level"},{"percentage"},0,100,"%"),
    "pm25": ({"environment","air-quality","air-monitor"},{"pm2.5-density","pm2-5-density"},{"ug/m3","µg/m3","μg/m3","µg/m³","μg/m³","microgram-per-cubic-meter"},0,5000,"µg/m³"),
    "pm10": ({"environment","air-quality","air-monitor"},{"pm10-density"},{"ug/m3","µg/m3","μg/m3","µg/m³","μg/m³","microgram-per-cubic-meter"},0,5000,"µg/m³"),
    "filter_life_remaining": ({"filter"},{"filter-life-level"},{"percentage"},0,100,"%"),
}
SENSOR_METRICS = ("temperature","humidity","pm25","pm10","battery_level")


def model_urn_matches(model, urn):
    if not isinstance(model,str) or not re.fullmatch("[A-Za-z0-9_.-]{1,100}",model) or not isinstance(urn,str) or not URN.fullmatch(urn):
        return False
    category, slug = urn.split(":")[3], urn.split(":")[5]
    parts=model.split(".")
    slugs={model.replace(".","-")}
    # Common canonical model identifiers omit the middle device segment.
    middle={category}
    if category in SENSOR_TYPES:middle.update({"sensor","sensor_ht","sensor_humidity","sensor_temp","airmonitor","airm"})
    if category=="air-purifier":middle.update({"airpurifier","airp"})
    if category=="humidifier":middle.update({"hum","humid"})
    if len(parts)==3 and parts[1] in middle:
        slugs.add(parts[0]+"-"+parts[2])
    return slug in slugs


def runtime_kind(category):
    return "sensor" if category in SENSOR_TYPES else category.replace("-","_") if category=="air-purifier" else category


def valid_pair(pair):
    return isinstance(pair,list) and len(pair)==2 and all(integer(i,1,65535) for i in pair)


def metric_mapping(metric,map_):
    if metric not in METRICS or not isinstance(map_,dict) or set(map_)!={"siid","piid","service","property","format","unit"}:
        return False
    services, properties, units, _, _, _ = METRICS[metric]
    return (valid_pair([map_["siid"],map_["piid"]]) and
            isinstance(map_["service"],str) and map_["service"] in services and
            isinstance(map_["property"],str) and map_["property"] in properties and
            isinstance(map_["unit"],str) and map_["unit"] in units and
            isinstance(map_["format"],str) and map_["format"] in FORMAT_TYPES)


def read_mapping_candidates(rows,category):
    if category not in READ_TYPES:return {}
    allowed = SENSOR_METRICS if category in SENSOR_TYPES else tuple(METRICS)
    result={}
    for metric in allowed:
        matches=[]
        services,properties,_,_,_,_ = METRICS[metric]
        for row in rows:
            if row.get("service") not in services or row.get("property") not in properties:continue
            matches.append({k:row.get(k) for k in ("siid","piid","service","property","format","unit")})
        if len(matches)>1:raise Rejected("Ambiguous read-only metric in model specification")
        if len(matches)==1 and metric_mapping(metric,matches[0]):result[metric]=matches[0]
    return result


def validate_extended(d):
    urn=d.get("spec_urn")
    if not model_urn_matches(d.get("model"),urn):
        raise Rejected("Exact model and public specification ID required")
    category=urn.split(":")[3]
    if category not in READ_TYPES or runtime_kind(category)!=d.get("kind"):
        raise Rejected("Unsupported read-only MIoT device category")
    if d.get("allowed_ops",[])!=[] or d.get("miot_properties",{})!={}:
        raise Rejected("Extended MIoT enrollments are strictly read-only")
    props=d.get("miot_read_properties")
    if not isinstance(props,dict) or set(props)-set(METRICS):
        raise Rejected("Invalid extended metric mapping")
    power=d.get("power_property")
    if category in SENSOR_TYPES:
        if power is not None or not props or set(props)-set(SENSOR_METRICS):
            raise Rejected("Sensors require at least one supported numeric read metric")
    elif not valid_pair(power):
        raise Rejected("Read-only appliance requires unique power mapping")
    used={tuple(power)} if power is not None else set()
    for metric,p in props.items():
        if not metric_mapping(metric,p):
            raise Rejected("Invalid or unsupported read-only metric")
        pair=p["siid"],p["piid"]
        if pair in used:raise Rejected("Aliased extended metric mapping")
        used.add(pair)


def result_value(result,mapping):
    if not isinstance(result,list) or len(result)!=1 or not isinstance(result[0],dict) or result[0].get("code")!=0:
        raise Rejected("MIoT property unavailable")
    item=result[0]
    if any(k in item and item[k]!=mapping[k] for k in ("siid","piid")):
        raise Rejected("MIoT property response mismatch")
    return item.get("value")


class MiotLanExtended:
    """A mixed device set preserving the existing ordinary light/fan backend."""
    def __init__(self,devices,*,ordinary_cls=MiotLan,rejected_cls=Rejected,token_reader=secret_file):
        self.reject=rejected_cls
        devs=list(devices)
        ordinary=[d for d in devs if "miot_read_properties" not in d]
        extended=[d for d in devs if "miot_read_properties" in d]
        self.ordinary=ordinary_cls(ordinary) if ordinary else None
        self.devices={}
        if not extended:return
        try:
            from miio.miot_device import MiotDevice
        except ImportError:
            raise self.reject("MIoT LAN backend needs optional python-miio installed") from None
        for d in extended:
            try:validate_extended(d)
            except Rejected as exc:raise self.reject(str(exc)) from None
            try:
                if not isinstance(d["ip"],str):raise ValueError()
                addr=ipaddress.IPv4Address(d["ip"])
            except (ValueError,KeyError):raise self.reject("MIoT IP must be RFC1918 LAN") from None
            if not any(addr in n for n in LAN):raise self.reject("MIoT IP must be RFC1918 LAN")
            token=token_reader(d["device_token_file"])
            if not re.fullmatch("[0-9a-fA-F]{32}",token):raise self.reject("Invalid device token format")
            obj=MiotDevice(ip=str(addr),token=token,timeout=3)
            obj.retry_count=0
            self.devices[d["id"]]=obj

    def read(self,d):
        if d["id"] not in self.devices:
            if self.ordinary is None:raise self.reject("Unknown MIoT device")
            return self.ordinary.read(d)
        try:
            obj=self.devices[d["id"]]
            if obj.info(skip_cache=True).model!=d["model"]:raise self.reject("Device model mismatch; refuse read/write")
            power=d["power_property"]
            state=None;attrs={}
            if power is not None:
                value=result_value(obj.get_property_by(*power),{"siid":power[0],"piid":power[1]})
                if type(value) is not bool:raise self.reject("MIoT power state unavailable")
                state="on" if value else "off"
            for metric,p in d["miot_read_properties"].items():
                # A failed optional metric must not turn the entire appliance off.
                try:
                    v=result_value(obj.get_property_by(p["siid"],p["piid"]),p)
                    _,_,_,lo,hi,_=METRICS[metric]
                    if type(v) not in (int,float) or not math.isfinite(v) or not lo<=v<=hi:continue
                    if p["format"] not in {"float","double"} and type(v) is not int:continue
                    attrs[metric]=v
                except Exception:continue
            if power is None:
                primary=next((m for m in SENSOR_METRICS if m in attrs),None)
                if primary is None:raise self.reject("No verified read-only sensor metric available")
                state=str(attrs[primary])
                attrs["unit_of_measurement"]=METRICS[primary][-1]
            return {"state":state,"attributes":attrs,"verified_miot_ranges":{}}
        except self.reject:raise
        except Rejected as exc:raise self.reject(str(exc)) from None
        except Exception:raise self.reject("MIoT read-only device state unavailable") from None

    def set(self,d,op,value):
        if d["id"] in self.devices or "miot_read_properties" in d:
            raise self.reject("Extended MIoT device operation is strictly read-only")
        if self.ordinary is None:raise self.reject("Unknown MIoT device")
        return self.ordinary.set(d,op,value)
