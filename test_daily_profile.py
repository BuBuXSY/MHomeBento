"""Local daily profile workflows, synthetic snapshots and actual demo CLI."""
from copy import deepcopy
import hashlib
from http.server import HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import daily_profile as daily
import event_history
import mhomebento as h
from private_files import private_directory, verify_private, write_private_new

ENTRY = Path(daily.__file__).resolve()
MHOME = ENTRY.with_name("mhome.py")


class DailyProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "owner"
        private_directory(self.root)
        self.config_path = self.root / "config.json"
        self.devices = [
            {"id":"lamp", "kind":"light", "name":"PRIVATE LAMP", "room":"PRIVATE ROOM A",
             "community_did":"PRIVATE_DID_1"},
            {"id":"dispenser", "kind":"sensor", "name":"PRIVATE WATER", "room":"PRIVATE ROOM A",
             "community_did":"PRIVATE_DID_2", "category":"water-dispenser"},
            {"id":"fountain", "kind":"sensor", "name":"PRIVATE PET", "room":"PRIVATE ROOM B",
             "community_did":"PRIVATE_DID_3", "category":"pet-drinking-fountain"},
            {"id":"switch", "kind":"switch", "name":"PRIVATE SWITCH", "room":"PRIVATE ROOM B",
             "community_did":"PRIVATE_DID_4"},
        ]
        self.config = {"backend":"community_cloud", "allow_writes":False,
                       "experimental_mi_home":True, "devices":self.devices,
                       "read_token_file":"PRIVATE_MISSING_TOKEN", "community_home_id":"PRIVATE_HOME"}
        self.write(self.config_path, self.config)
        self.cfg = daily.load_config(self.config_path)
        self.profile_path = self.root / "prefs.profile.json"
        self.profile = daily.edit_profile(self.cfg, daily.empty_profile(self.cfg),
                                          additions=[("灯具", "lamp"), ("净饮水", "dispenser")],
                                          favorite=["dispenser"])
        self.rows = [
            {"id":"lamp", "kind":"light", "status":"unavailable", "read_reason":"directory_reported_offline"},
            self.filter_row("dispenser", "filter_life_percent", 20),
            self.filter_row("fountain", "filter_remaining_days", 7),
            {"id":"switch", "kind":"switch", "status":"unknown", "read_reason":"no_valid_value"},
        ]

    @staticmethod
    def filter_row(ident, field, value):
        return {"id":ident, "kind":"sensor", "status":"reported", "read_reason":"reported",
                "read_observation":{"state":"measurement", "attributes":{field:value}},
                "read_diagnostic_counts":{"valid_property_value":1},
                "field_diagnostics":{field:{"status":"valid_property_value"}}}

    def write(self, path, obj):
        write_private_new(path, json.dumps(obj, ensure_ascii=False))
        return path

    def page(self, off, rows, limit=2):
        return {"status":"page_checked", "backend":"community_cloud", "scope":"experimental_mi_home",
                "simulation":False, "physical_verification":False, "control_commands_sent":0,
                "version":"0.11.0", "enrolled_total":4, "matching_total":4, "offset":off, "limit":limit,
                "next_offset":off+len(rows) if off+len(rows)<4 else None, "devices":rows}

    def save_page(self, filename, page):
        return self.write(self.root / filename, page)

    def call(self, *args, ok=True):
        proc = subprocess.run([sys.executable, str(ENTRY), "--json", *map(str,args)],
                              capture_output=True, encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1"),
                              timeout=100)
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("PRIVATE", proc.stderr)
        return proc

    def test_cli_preview_new_profile_resolve_and_config_unchanged(self):
        before = self.config_path.read_bytes()
        args = ("profile", "--config", self.config_path, "--alias", "灯具", "lamp",
                "--favorite", "lamp")
        preview = self.call(*args)
        self.assertEqual(preview["status"], "profile_preview")
        self.assertNotIn("灯具", json.dumps(preview, ensure_ascii=False))
        self.assertFalse(self.profile_path.exists())
        saved = self.call(*args, "--output", self.profile_path)
        self.assertEqual(saved["status"], "new_private_profile_created")
        verify_private(self.profile_path)
        self.assertEqual(self.call("resolve", "--config", self.config_path, "--profile", self.profile_path,
                                   "--alias", "灯具")["device_id"], "lamp")
        self.assertEqual(before, self.config_path.read_bytes())
        self.assertFalse((self.root/"PRIVATE_MISSING_TOKEN").exists())
        self.assertEqual(saved["control_commands_sent"], 0)
        self.assertFalse(saved["authorization_changed"])
        self.assertEqual(saved["network_calls"], 0)

    def test_alias_conflicts_normalized_ids_names_rooms_removed_and_unknown(self):
        old = daily.empty_profile(self.cfg)
        for invalid in ("ＬＡＭＰ", "PRIVATE LAMP", "private   lamp", "private room a",
                        "", "  灯", "灯\x1b", "a/b", "\u200b", "-\n"):
            with self.subTest(alias=invalid), self.assertRaises(daily.DailyError):
                daily.edit_profile(self.cfg, old, additions=[(invalid,"lamp")])
        with self.assertRaises(daily.DailyError):
            daily.edit_profile(self.cfg, old, additions=[("书房灯","lamp"),("书房灯","switch")])
        with self.assertRaises(daily.DailyError):
            daily.edit_profile(self.cfg, old, additions=[("Ａ灯","lamp"),("a灯","switch")])
        with self.assertRaises(daily.DailyError):
            daily.edit_profile(self.cfg, old, additions=[("书房灯","unknown")])
        with self.assertRaises(daily.DailyError):
            daily.edit_profile(self.cfg, old, favorite=["lamp","lamp"])
        with self.assertRaises(daily.DailyError):
            daily.resolve_alias(self.cfg, self.profile, "灯")
        changed = daily.edit_profile(self.cfg, self.profile, removals=["灯具"], unfavorite=["dispenser"])
        self.assertEqual(len(changed["aliases"]), 1)
        self.assertFalse(changed["favorites"])
        self.assertEqual(len(self.profile["aliases"]), 2)

    def test_profile_exclusive_same_private_sibling_and_exact_config_binding(self):
        daily.save_profile(self.profile_path, self.cfg, self.profile)
        original = self.profile_path.read_bytes()
        with self.assertRaises(daily.DailyError):
            daily.save_profile(self.profile_path, self.cfg, self.profile)
        self.assertEqual(original, self.profile_path.read_bytes())
        with self.assertRaises(daily.DailyError):
            daily.save_profile(self.root/"profile.json", self.cfg, self.profile)
        # The unrelated parent may have a broad ACL (e.g. Windows CI temp).
        # Same-household rejection must happen before any metadata inspection.
        with patch.object(daily, "verify_private", side_effect=AssertionError("outside ACL must not be inspected")) as acl, \
             patch.object(daily, "no_links", side_effect=AssertionError("outside path must not be inspected")) as links:
            with self.assertRaisesRegex(daily.DailyError, "same private config directory"):
                daily.save_profile(self.root.parent/"prefs.profile.json", self.cfg, self.profile)
            acl.assert_not_called()
            links.assert_not_called()
        with self.assertRaises(daily.DailyError):
            daily.save_profile(self.root/"other.profile.json",
                               dict(self.cfg, digest="0"*64), self.profile)
        self.config_path.write_bytes(self.config_path.read_bytes()+b" ")
        stale = daily.load_config(self.config_path)
        self.assertNotEqual(stale["digest"],self.cfg["digest"])
        with self.assertRaises(daily.DailyError):
            daily.load_profile(self.profile_path, stale)

    def test_config_requires_exact_enrollment_and_rejects_bad_json(self):
        bad = deepcopy(self.config)
        bad["devices"][1]["community_did"] = bad["devices"][0]["community_did"]
        path = self.write(self.root/"bad.json", bad)
        with self.assertRaises(daily.DailyError):
            daily.load_config(path)
        unsafe = self.root/"duplicate.json"
        write_private_new(unsafe, '{"backend":"demo","backend":"community_cloud","devices":[],"allow_writes":false}')
        with self.assertRaises(daily.DailyError):
            daily.load_config(unsafe)
        with self.assertRaises(daily.DailyError):
            daily.read_json(b'{"a":NaN}')

    @unittest.skipIf(os.name=="nt", "POSIX private-mode/link metadata regression")
    def test_private_file_mode_symlink_and_hardlink_refused(self):
        self.config_path.chmod(0o644)
        with self.assertRaises(Exception):
            daily.load_config(self.config_path)
        self.config_path.chmod(0o600)
        link=self.root/"symbolic.json"
        link.symlink_to(self.config_path)
        with self.assertRaises(Exception):
            daily.load_config(link)
        link.unlink()
        hard=self.root/"hard.json"; os.link(self.config_path,hard)
        with self.assertRaises(Exception):
            daily.load_config(hard)

    def test_partial_room_summary_and_misleading_offline_not_inferred(self):
        p = self.save_page("page1.json", self.page(0,self.rows[:2]))
        rows, v = daily.audit_pages(self.cfg,[p])
        report = daily.summarize(self.cfg,self.profile,rows,v)
        self.assertEqual(report["selected_counts"], {"reported":1, "directory_reported_offline":1,
                         "other_unavailable":0, "unknown":0, "query_failed":0, "unsampled":2})
        self.assertFalse(report["full_enrollment_sampled"])
        self.assertFalse(report["freshness_verified"])
        self.assertFalse(report["current_state_inferred"])
        self.assertEqual(report["historical_review_flags"], {"directory_reported_offline":1,"low_reported_filter_percentage":1})
        self.assertEqual(report["filter_evidence"], {"typed_filter_value_reported":1,
                                                    "filter_value_not_verified_in_snapshot":1})
        exported = json.dumps(report, ensure_ascii=False)
        for secret in ("PRIVATE", "净饮水", "dispenser", self.cfg["digest"], "filter_life_percent"):
            self.assertNotIn(secret, exported)
        selected = daily.summarize(self.cfg,self.profile,rows,v,favorites_only=True,show=True)
        self.assertEqual(selected["selected_total"],1)
        self.assertEqual(selected["rooms"][0]["private_devices"][0]["id"],"dispenser")
        self.assertTrue(selected["rooms"][0]["private_devices"][0]["favorite"])

    def test_cli_summary_requires_attestation_and_only_returns_history(self):
        page1 = self.save_page("first.json",self.page(0,self.rows[:2]))
        page2 = self.save_page("second.json",self.page(2,self.rows[2:]))
        daily.save_profile(self.profile_path,self.cfg,self.profile)
        args = ("summary","--config",self.config_path,"--profile",self.profile_path,
                "--audit",page1,"--audit",page2)
        self.call(*args,ok=False)
        report=self.call(*args,"--confirm-same-enrollment","--captured-at","2020-01-01T00:00:00Z")
        self.assertTrue(report["full_enrollment_sampled"])
        self.assertEqual(report["historical_review_flags"],
                         {"directory_reported_offline":1,"low_reported_filter_percentage":1,"low_reported_filter_days":1})
        self.assertFalse(report["freshness_verified"])
        self.assertEqual(report["selected_counts"]["unknown"],1)
        self.assertNotIn("PRIVATE",json.dumps(report))
        self.assertEqual(self.call(*args,"--confirm-same-enrollment","--room","PRIVATE ROOM B")["selected_total"],2)

    def test_bad_pages_cannot_be_mixed_or_count_as_complete(self):
        p = self.page(0,self.rows[:2])
        base = self.save_page("base.json",p)
        with self.assertRaises(daily.DailyError):
            daily.audit_pages(self.cfg,[base,base])
        variants = [
            dict(p, matching_total=2), dict(p, backend="demo"), dict(p, simulation=True),
            dict(p, physical_verification=True), dict(p, control_commands_sent=False),
            dict(p, control_commands_sent=1), dict(p, next_offset=3), dict(p, limit=True),
            dict(p, devices=list(reversed(self.rows[:2]))),
            dict(p,devices=[dict(self.rows[0],kind="sensor"),self.rows[1]]),
            dict(p,devices=[dict(self.rows[0],status="reported"),self.rows[1]]),
            dict(p,devices=[dict(self.rows[0],id="not_enrolled"),self.rows[1]]),
        ]
        for i, obj in enumerate(variants):
            with self.subTest(i=i):
                path = self.save_page(f"bad-{i}.json",obj)
                with self.assertRaises(daily.DailyError):
                    daily.audit_pages(self.cfg,[path])
        second=self.page(2,self.rows[2:])
        different=self.save_page("different-version.json",dict(second,version="0.0.0"))
        with self.assertRaises(daily.DailyError):
            daily.audit_pages(self.cfg,[base,different])

    def test_filter_alert_needs_unit_field_and_valid_typed_receipt(self):
        d=self.cfg["devices"]["dispenser"]
        correct=self.rows[1]
        self.assertEqual(daily.filter_review(d,correct,"community_cloud"),
                         ("typed_filter_value_reported","low_reported_filter_percentage"))
        high=self.filter_row("dispenser","filter_life_percent",81)
        self.assertEqual(daily.filter_review(d,high,"community_cloud"),("typed_filter_value_reported",None))
        for value in (True,-1,101,"0",float("inf"),10**1000):
            with self.subTest(value=type(value)):
                bad=self.filter_row("dispenser","filter_life_percent",value)
                self.assertEqual(daily.filter_review(d,bad,"community_cloud"),
                                 ("filter_value_not_verified_in_snapshot",None))
        for row in (dict(correct,field_diagnostics={}), dict(correct,status="unavailable"),
                    dict(correct,read_diagnostic_counts={}),
                    dict(correct,read_reason="no_valid_value"),
                    self.filter_row("dispenser","filter_remaining_days",1),
                    self.filter_row("dispenser","filter_life",1)):
            self.assertEqual(daily.filter_review(d,row,"community_cloud"),("filter_value_not_verified_in_snapshot",None))
        self.assertEqual(daily.filter_review(d,correct,"ha"),("not_a_supported_filter_candidate",None))

    def test_purifier_filter_review_requires_typed_receipt(self):
        d={"category":"air-purifier","kind":"fan"}
        row=self.filter_row("purifier","filter_life_percent",19)
        for state in ("on","off","measurement"):
            row["read_observation"]["state"]=state
            self.assertEqual(daily.filter_review(d,row,"community_cloud"),
                             ("typed_filter_value_reported","low_reported_filter_percentage"))
        row["field_diagnostics"]={}
        self.assertEqual(daily.filter_review(d,row,"community_cloud"),("filter_value_not_verified_in_snapshot",None))

    def test_watcher_archive_only_aggregates_events_no_identity_or_join(self):
        events = [
            {"event":"state_change","time":"2020-01-01T00:00:01+00:00","simulated":False,
             "physical_verification":False,"previous":"on","state":"offline"},
            {"event":"state_change","time":"2020-01-01T00:00:02+00:00","simulated":True,
             "physical_verification":False,"previous":"on","state":"unavailable"},
        ]
        path = self.write(self.root/"watch.json",{"schema":event_history.SCHEMA,
                          "source":"owner_supplied_watcher_output","events":events})
        out = daily.watch_summary(path)
        self.assertEqual(out["groups"]["simulation"]["into_unavailable_events"],1)
        self.assertEqual(out["groups"]["non_simulated_report"]["into_reported_offline_events"],1)
        self.assertFalse(out["same_device_correspondence_inferred"])
        malformed=self.write(self.root/"bad-watch.json",{"schema":event_history.SCHEMA,
                             "source":"owner_supplied_watcher_output","events":[dict(events[0],device_id="PRIVATE_ID")]})
        self.assertRaises(daily.DailyError,daily.watch_summary,malformed)

    def test_offline_cli_refuses_existing_output_and_unknown_alias_without_partial_stdout(self):
        daily.save_profile(self.profile_path,self.cfg,self.profile)
        self.call("profile","--config",self.config_path,"--profile",self.profile_path,
                  "--output",self.profile_path,ok=False)
        self.call("resolve","--config",self.config_path,"--profile",self.profile_path,
                  "--alias","不存在",ok=False)


class ActualDemoSnapshotTests(unittest.TestCase):
    def test_actual_loopback_demo_audit_then_offline_cli(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()/"private"
            h.init(root)
            p = root/"config.json"
            cfg = json.loads(p.read_text(encoding="utf-8"))
            with HTTPServer(("127.0.0.1",0),h.Handler) as server:
                cfg["allowed_hosts"] = [f"127.0.0.1:{server.server_port}"]
                p.write_text(json.dumps(cfg),encoding="utf-8")
                server.gateway = h.Gateway(cfg,root)
                thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                try:
                    audit=subprocess.run([sys.executable,str(MHOME),"--json","--url",
                                         f"http://127.0.0.1:{server.server_port}/mcp",
                                         "--token-file",str(root/"read.token"),"audit",
                                         "--limit","5"],capture_output=True,encoding="utf-8",
                                         env=dict(os.environ,PYTHONUTF8="1"),timeout=90)
                finally:
                    server.shutdown();thread.join(timeout=5)
            self.assertEqual(audit.returncode,0,audit.stderr)
            page=root/"demo-audit.json"
            write_private_new(page,audit.stdout.rstrip("\n"))
            # Disconnect before review; real CLI must not contact the gateway.
            review=subprocess.run([sys.executable,str(ENTRY),"--json","summary","--config",str(p),
                                   "--audit",str(page),"--confirm-same-enrollment"],
                                  capture_output=True,encoding="utf-8",env=dict(os.environ,PYTHONUTF8="1"),
                                  timeout=90)
            self.assertEqual(review.returncode,0,review.stderr)
            out=json.loads(review.stdout)
            self.assertTrue(out["simulation"])
            self.assertEqual(out["audited_total"],2)
            self.assertTrue(out["full_enrollment_sampled"])
            self.assertFalse(out["gateway_access_verified"])
            self.assertFalse(out["current_state_inferred"])
            self.assertEqual(out["control_commands_sent"],0)
            self.assertEqual(out["network_calls"],0)
            self.assertNotIn("living_room_light",review.stdout)


    def test_actual_community_values_audit_then_daily_filter_review(self):
        # The demo backend deliberately refuses --values, which belongs to the
        # independent community backend. Drive its real provider state-machine
        # with synthetic directory and public spec data, then exercise the real
        # loopback MCP + CLI path. No provider subprocess, login or upstream call.
        import community_backend as c
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()/"private"
            h.init(root)
            home = "synthetic-home"
            directory = [
                {"home_id":home,"did":"synthetic-water","model":"example.water.example",
                 "spec_type":"urn:miot-spec-v2:device:water-dispenser:0000A001:example-example:1",
                 "name":"Private water","room":"Private room","isOnline":True},
                {"home_id":home,"did":"synthetic-pet","model":"example.fountain.example",
                 "spec_type":"urn:miot-spec-v2:device:pet-drinking-fountain:0000A001:example-example:1",
                 "name":"Private pet","room":"Private room","isOnline":True},
                {"home_id":home,"did":"synthetic-purifier","model":"zhimi.airpurifier.v6",
                 "spec_type":"urn:miot-spec-v2:device:air-purifier:0000A007:zhimi-v6:1",
                 "name":"Private purifier","room":"Private room","isOnline":True},
            ]
            rows=[{k:v for k,v in row.items() if k!="_online"} for row in c.candidate_rows(directory,home)]
            self.assertEqual(len(rows),3)
            self.assertEqual([x["category"] for x in rows],["water-dispenser","pet-drinking-fountain","air-purifier"])
            provider=object.__new__(c.MijiaProvider);provider.home=home
            states=[]
            for device,(field,raw_value,unit,hi) in zip(rows,(("filter-life-level",13,"percentage",100),
                                                               ("filter-left-time",5,"days",365),
                                                               ("filter-life-level",19,"percentage",100))):
                purifier=device["category"]=="air-purifier"
                sid=4 if purifier else 2
                item={"name":field,"method":{"siid":sid,"piid":1},"rw":"r","type":"uint","range":[0,hi,1]}
                public={"service":"filter","property":field,"siid":sid,"piid":1,"format":"uint8" if purifier else "uint16",
                        "unit":unit,"range":[0,hi,1]}
                pub=[public];items=[item];expected=[field];values={field:raw_value}
                if purifier:
                    pub.append({"service":"air-purifier","property":"on","siid":2,"piid":1,"format":"bool"})
                    pub.append({"service":"indicator-light","property":"on","siid":5,"piid":1,"format":"bool"})
                    items.extend([{"name":"on-2","method":{"siid":2,"piid":1},"rw":"r","type":"bool"},
                                  {"name":"on-5","method":{"siid":5,"piid":1},"rw":"r","type":"bool"}])
                    expected=["on-2",field];values["on-2"]=False
                with patch.object(c,"public_spec_metadata",return_value=pub):
                    steps=provider._read_steps(device)
                    self.assertEqual(next(steps),("list_devices",{"home_id":home}))
                    self.assertEqual(steps.send(directory),("get_device_spec",{"spec_type":device["spec_type"]}))
                    self.assertEqual(steps.send({"spec_type":device["spec_type"],"properties":items}),
                                     ("get_device_properties",{"did":device["community_did"],"prop_names":expected}))
                    with self.assertRaises(StopIteration) as done:
                        steps.send(values)
                    states.append(done.exception.value)
            cfg={"backend":"community_cloud","experimental_mi_home":True,"allow_writes":False,
                 "read_token_file":"read.token","devices":rows,"clients":[],
                 "community_home_id":home}
            p=root/"config.json"
            with HTTPServer(("127.0.0.1",0),h.Handler) as server:
                cfg["allowed_hosts"]=[f"127.0.0.1:{server.server_port}"]
                p.write_text(json.dumps(cfg),encoding="utf-8")
                with patch.object(c,"MijiaProvider") as constructor:
                    mock_provider=constructor.return_value
                    mock_provider.discover.return_value=rows
                    mock_provider.read_many.return_value={"batch_states":states[:2]}
                    mock_provider.read.return_value=states[2]
                    server.gateway=h.Gateway(cfg,root)
                    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                    try:
                        audit=subprocess.run([sys.executable,str(MHOME),"--json","--url",
                                             f"http://127.0.0.1:{server.server_port}/mcp",
                                             "--token-file",str(root/"read.token"),"audit",
                                             "--batch","--values","--limit","3"],
                                             capture_output=True,encoding="utf-8",
                                             env=dict(os.environ,PYTHONUTF8="1"),timeout=90)
                        mock_provider.set.assert_not_called()
                    finally:
                        server.shutdown();thread.join(timeout=5)
            self.assertEqual(audit.returncode,0,audit.stderr)
            page=root/"community-audit.json"
            write_private_new(page,audit.stdout.rstrip("\n"))
            # Real gateway/fixture already stopped.
            review=subprocess.run([sys.executable,str(ENTRY),"--json","summary","--config",str(p),
                                   "--audit",str(page),"--confirm-same-enrollment"],
                                  capture_output=True,encoding="utf-8",env=dict(os.environ,PYTHONUTF8="1"),
                                  timeout=90)
            self.assertEqual(review.returncode,0,review.stderr)
            out=json.loads(review.stdout)
            self.assertEqual(out["audited_total"],3)
            self.assertTrue(out["full_enrollment_sampled"])
            self.assertFalse(out["simulation"])
            self.assertEqual(out["historical_review_flags"],
                             {"low_reported_filter_percentage":2,"low_reported_filter_days":1})
            self.assertEqual(out["filter_evidence"],{"typed_filter_value_reported":3})
            self.assertFalse(out["freshness_verified"])
            self.assertFalse(out["physical_verification"])
            self.assertEqual(out["control_commands_sent"],0)
            self.assertNotIn("synthetic-water",review.stdout)
            self.assertNotIn("Private room",review.stdout)
            matrix=subprocess.run([sys.executable,str(ENTRY.parent/"capability_matrix.py"),
                "--audit",str(page),"--community-config",str(p)],capture_output=True,encoding="utf-8",
                env=dict(os.environ,PYTHONUTF8="1"),timeout=90)
            self.assertEqual(matrix.returncode,0,matrix.stderr)
            report=json.loads(matrix.stdout)
            self.assertEqual(report["audited_devices"],3)
            self.assertEqual(report["coverage_review"]["audited_rows"],3)
            self.assertEqual(sum(report["coverage_review"]["prioritized_row_counts"].values()),3)
            self.assertNotIn("synthetic-purifier",matrix.stdout)
            purifier=next(g for g in report["groups"] if g["category"]=="air-purifier")
            self.assertEqual(purifier["properties"]["power_state"]["reported_typed_observation"],1)
            self.assertEqual(purifier["properties"]["filter_life_percent"]["reported_typed_observation"],1)


if __name__ == "__main__":
    unittest.main()
