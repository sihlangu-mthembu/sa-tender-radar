"""A stand-in for the eTenders OCDS API for the n8n CI test: synthetic tenders (invented buyers, marked TEST), dated
relative to today, served on the same path and query the real API uses.  python n8n/mock_etenders.py 8099
"""
import json
import sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

NOW = datetime.now(timezone.utc)


def release(i, desc, buyer, province, days, value=None):
    return {"ocid": f"ocds-test-{i:04d}", "date": NOW.isoformat(), "buyer": {"name": buyer},
            "tender": {"id": f"TEST-{i:04d}", "title": f"TEST/{i:04d}", "description": desc, "province": province,
                       "status": "active", "tenderPeriod": {"startDate": NOW.isoformat(),
                                                            "endDate": (NOW + timedelta(days=days)).isoformat()},
                       **({"value": {"amount": value, "currency": "ZAR"}} if value else {}),
                       "documents": [{"title": "Bid document", "url": f"https://example.invalid/test-{i:04d}.pdf"}]}}


RELEASES = [
    release(1, "TEST: Supply and maintenance of ERP software licences and cloud hosting", "Testville Metropolitan Municipality", "Gauteng", 20),
    release(2, "TEST: Appointment of consultants for an IT strategy and advisory review", "Department of Testing (Western Cape)", "Western Cape", 15),
    release(3, "TEST: Construction of a community hall, CIDB 7GB or higher", "Testville Local Municipality", "Gauteng", 25),
    release(4, "TEST: Supply of cleaning chemicals", "Test Hospital", "Limpopo", 10),
    release(5, "TEST: Network infrastructure and cybersecurity services", "Test University", "Gauteng", 2),
    release(6, "TEST: Software development of a case management system", "Test Water Board", "KwaZulu-Natal", 30),
    release(7, "TEST: Catering services for a conference", "Test Agency", "Gauteng", -3),
]


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        today = NOW.date().isoformat()
        body = {"releases": RELEASES if u.path == "/api/OCDSReleases" and q.get("dateFrom") == [today]
                and q.get("PageNumber") == ["1"] else [], "links": {}}
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8099), Handler).serve_forever()
