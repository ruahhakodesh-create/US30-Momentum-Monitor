import base64
import unittest
from unittest.mock import Mock,patch
from datetime import datetime,timezone,timedelta
from monitor import sources,hourly_monitor as h,api_monitor as m,impulse
from monitor.market import lead_contracts

class FreeSourceRecovery(unittest.TestCase):
    def setUp(self):
        self.at=datetime(2026,12,24,9,tzinfo=timezone.utc)
        self.symbol=lead_contracts(self.at)["YM=F"]
        self.target="https://www.cnbc.com/2026/12/24/example.html"
        self.google="https://news.google.com/rss/articles/CBMiTest"

    def test_embedded_public_google_link(self):
        raw=self.target.encode()
        token=base64.urlsafe_b64encode(b"\x08\x13\x22"+bytes([len(raw)])+raw).decode().rstrip("=")
        self.assertEqual(sources.embedded_article_url("https://news.google.com/rss/articles/"+token),self.target)
        self.assertIsNone(sources.embedded_article_url(self.google))
        self.assertFalse(sources.allowed_article_url("https://www.cnbc.com@localhost/private"))
        self.assertFalse(sources.google_wrapper("https://news.google.com.evil.example/rss/articles/CBMi"))
        self.assertFalse(sources.allowed_article_url("https://www.cnbc.com:8443/path"))

    def test_public_google_redirect_does_not_follow_arbitrary_hosts(self):
        for url,expected in [(self.target,self.target),("https://127.0.0.1/secret",None),("http://www.cnbc.com/article",None)]:
            response=Mock(status_code=302,headers={"Location":url})
            with patch.object(sources.requests,"get") as get:
                get.return_value.__enter__.return_value=response
                self.assertEqual(sources.resolve_google_article(self.google),expected)
                self.assertFalse(get.call_args.kwargs["allow_redirects"])
                get.assert_called_once()

    def test_google_wrapper_is_eligible_for_attempt(self):
        row={"payload":{"url":self.google,"title":"Current material information","publisher":"CNBC"}}
        self.assertTrue(h.eligible_original(row))
        with patch.object(sources,"resolve_google_article",return_value=None):
            self.assertEqual(h.collect_docs(row,{},self.at),[])

if __name__=="__main__":unittest.main()
