import unittest,copy
from miot_spec import inspect_spec,fetch
URN="urn:miot-spec-v2:device:light:0000A001:example-lamp:1"
SPEC={"type":URN,"services":[{"iid":2,"type":"urn:miot-spec-v2:service:light:00007802:example-lamp:1","properties":[
 {"iid":1,"type":"urn:miot-spec-v2:property:on:00000006:example-lamp:1","format":"bool","access":["read","write"]},
 {"iid":2,"type":"urn:miot-spec-v2:property:brightness:0000000D:example-lamp:1","format":"uint8","unit":"percentage","value-range":[1,100,1],"access":["read","write"]},
 {"iid":3,"type":"urn:miot-spec-v2:property:color-temperature:0000000F:example-lamp:1","format":"uint16","unit":"kelvin","value-range":[2700,6500,50],"access":["read","write"]}]}]}
class SpecTests(unittest.TestCase):
 def test_suggestions(self):
  r=inspect_spec(SPEC);self.assertEqual(r["power_mapping_candidate"]["power_property"],[2,1]);self.assertEqual(r["miot_properties_candidates"]["brightness"]["maximum"],100);self.assertEqual(r["miot_properties_candidates"]["color_temperature"]["step"],50);self.assertEqual(r["allowed_ops"],[])
 def test_ambiguous_no_power_mapping(self):
  x=copy.deepcopy(SPEC);x["services"].append(dict(x["services"][0],iid=3));self.assertIsNone(inspect_spec(x)["power_mapping_candidate"])
 def test_non_percentage_or_invalid_range(self):
  x=copy.deepcopy(SPEC);x["services"][0]["properties"][1]["unit"]="level";self.assertNotIn("brightness",inspect_spec(x)["miot_properties_candidates"])
 def test_unsafe_urn(self):
  with self.assertRaises(ValueError):fetch("https://127.0.0.1/private")
if __name__=="__main__":unittest.main()
