"""Exercise Zenpy serialization with synthetic tickets and no network access."""
import json
import os
import unittest
from unittest.mock import patch

from requests import Response

with patch.dict(os.environ, ZENDESK_SUBDOMAIN="example", ZENDESK_EMAIL="test@example.invalid",
                ZENDESK_API_KEY="fixture"):
    from zendesk_mcp_server.zendesk_client import ZendeskClient


class ReleaseWatch(unittest.TestCase):
    def setUp(self):
        self.ticket = dict(id=123, status="open", tags=["release-watch-pilot"],
                           updated_at="2026-12-01T09:45:10Z",
                           custom_fields=[dict(id=360015511059, value="TT-1, TT-20")])
        self.history = []
        self.updates = []
        self.conflict = False
        # Intercept at the transport so we check the actual outgoing JSON.
        transport = patch("requests.Session.send", side_effect=self.send)
        transport.start()
        self.addCleanup(transport.stop)
        self.client = ZendeskClient("example", "test@example.invalid", "fixture")

    def send(self, req, **kwargs):
        resp = Response()
        resp.request = req
        resp.status_code = 200
        resp.headers["Content-Type"] = "application/json"
        result = dict(ticket=self.ticket)
        if req.method == "PUT":
            self.assertEqual(req.path_url, "/api/v2/tickets/123.json")
            update = json.loads(req.body)["ticket"]
            self.updates.append(update)
            if self.conflict:
                resp.status_code = 409
                result = dict(error="UpdateConflict", description="Ticket changed")
            else:
                self.history.append(dict(id=101, **update["comment"]))
        elif "/comments.json" in req.path_url:
            result = dict(comments=self.history, next_page=None, count=len(self.history))
        else:
            self.assertEqual((req.method, req.path_url), ("GET", "/api/v2/tickets/123.json"))
        resp._content = json.dumps(result).encode()
        return resp

    def note(self, version="5.16.3", keys=("TT-1",), text=None):
        if text is None:
            text = "Fixed " + " and ".join(keys)
        return self.client.add_internal_note(123, text, version)

    def test_private_minimal_update_only_hold_reopens(self):
        for status in ("new", "open", "pending", "hold"):
            with self.subTest(status=status):
                self.history.clear()
                self.ticket["status"] = status
                self.assertIn("Internal note posted", self.note())
                expected = dict(id=123, safe_update=True, updated_stamp=self.ticket["updated_at"],
                                comment=dict(public=False, body="[release-watch 5.16.3: TT-1] "
                                             "Draft reply, review before sending:\n\nFixed TT-1"))
                if status == "hold":
                    expected["status"] = "open"
                self.assertEqual(self.updates[-1], expected)

    def test_refuses_ineligible_or_untagged(self):
        for status in ("solved", "closed", "unknown", None):
            self.ticket["status"] = status
            self.assertTrue(self.note().startswith("Refused"))
        self.ticket.update(status="hold", tags=["release-watch-test"])
        self.assertTrue(self.note().startswith("Refused"))
        self.assertFalse(self.updates)

    def test_refuses_invalid_or_unlinked_drafts(self):
        for kwargs in (dict(keys=()), dict(keys=("TT-2",)), dict(keys=("OTHER-1",)),
                       dict(text="TT-1 and TT-2"), dict(text=" "), dict(version="5.x")):
            with self.subTest(kwargs=kwargs):
                self.assertTrue(self.note(**kwargs).startswith("Refused"))
        self.ticket["custom_fields"] = []
        self.assertTrue(self.note().startswith("Refused"))
        self.assertFalse(self.updates)

    def test_header_lists_each_key_once_in_note_order(self):
        self.assertIn("Internal note posted", self.note(text="TT-20 and TT-1. TT-20: details"))
        body = self.updates[-1]["comment"]["body"]
        self.assertTrue(body.startswith("[release-watch 5.16.3: TT-20, TT-1] "))

    def test_backport_and_partial_overlap(self):
        self.note()
        for version in ("5.16.3", "5.13.8"):
            self.assertTrue(self.note(version).startswith("Refused"))
        self.assertTrue(self.note("5.13.8", ("TT-1", "TT-20")).startswith("Refused"))
        self.assertEqual(len(self.updates), 1)
        self.assertIn("Internal note posted", self.note("5.13.8", ("TT-20",)))

    def test_legacy_and_public_notes(self):
        self.history.append(dict(id=91, public=False, body="[release-watch 5.16.3] Old format"))
        self.assertTrue(self.note().startswith("Refused"))
        self.history.append(dict(id=92, public=True, body="[release-watch 5.13.8: TT-1]"))
        self.assertIn("Internal note posted", self.note("5.13.8"))

    def test_changed_ticket_no_retry(self):
        self.ticket["status"] = "hold"
        self.conflict = True
        self.assertTrue(self.note().startswith("Refused"))
        self.assertEqual(len(self.updates), 1)
        self.assertFalse(self.history)

    def test_no_timestamp_no_write(self):
        del self.ticket["updated_at"]
        self.assertTrue(self.note().startswith("Refused"))
        self.assertFalse(self.updates)
