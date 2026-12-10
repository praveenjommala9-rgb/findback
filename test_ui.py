"""Static UI contract tests. Browser and Firebase smoke tests are separate."""
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

HTML=Path(__file__).with_name("index.html").read_text(encoding="utf-8")

class Markup(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=[]
        self.panes=[]
        self.controls=[]
    def handle_starttag(self,tag,attrs):
        attr=dict(attrs)
        if "id" in attr:
            self.ids.append(attr["id"])
        if "dashboard-pane" in attr.get("class","").split():
            self.panes.append(attr.get("id"))
        if "data-pane" in attr:
            self.controls.append(attr["data-pane"])

class UIContractTests(unittest.TestCase):
    def setUp(self):
        self.markup=Markup()
        self.markup.feed(HTML)
    def test_unique_ids(self):
        self.assertEqual(len(self.markup.ids),len(set(self.markup.ids)))
    def test_tabs_have_corresponding_panels(self):
        self.assertEqual(set(self.markup.controls),set(self.markup.panes))
    def test_javascript_static_selectors(self):
        script=HTML.split('<script type="module">')[1].split("</script>")[0]
        for identifier in re.findall(r"\$\('#([a-zA-Z][a-zA-Z0-9]*)'\)",script):
            self.assertIn(identifier,self.markup.ids)
    def test_private_dashboard_hidden_initially(self):
        self.assertRegex(HTML,r'<div id="private" hidden>')
        self.assertRegex(HTML,r'id="adminTab" hidden')
        self.assertRegex(HTML,r'id="pickupPanel" class="pickup" hidden')
    def test_login_and_photo_requirements(self):
        self.assertIn('name="email" type="email"',HTML)
        self.assertIn('name="password" type="password"',HTML)
        self.assertIn('required name="photo" type="file"',HTML)
        self.assertIn('name="ai_consent"',HTML)
        self.assertIn('Authorization:',HTML)

if __name__=="__main__":
    unittest.main()
