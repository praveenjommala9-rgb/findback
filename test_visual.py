import os
import unittest
from unittest.mock import patch
import visual_review as vr

class VisualTests(unittest.TestCase):
    def test_missing_key(self):
        with patch.dict(os.environ,{},clear=True),self.assertRaisesRegex(ValueError,"GEMINI_API_KEY"):
            vr.compare(["a","b"])
    def test_response_validation(self):
        with patch.dict(os.environ,{"GEMINI_API_KEY":"test","GEMINI_MODEL":"test"}),patch.object(vr,"call") as call:
            def result(value):
                return {"candidates":[{"content":{"parts":[{"text":value}]}}]}
            call.return_value=result('["different","likely"]')
            self.assertEqual(vr.compare(["a","b","c"])[1],["different","likely"])
            call.return_value=result('[]')
            with self.assertRaises(ValueError):
                vr.compare(["a","b"])

    def test_generation_404_selects_another_listed_model(self):
        listing={"models":[{"name":"models/gemini-3-flash-lite","supportedGenerationMethods":["generateContent"]}]}
        response={"candidates":[{"content":{"parts":[{"text":'["uncertain"]'}]}}]}
        with patch.dict(os.environ,{"GEMINI_API_KEY":"test","GEMINI_MODEL":"old"}),patch.object(vr,"call",side_effect=[vr.ApiFailure(404,"comparison"),listing,response]):
            self.assertEqual(vr.compare(["a","b"]),("gemini-3-flash-lite",["uncertain"]))

    def test_listing_404_switches_version(self):
        with patch.object(vr,"call",side_effect=[vr.ApiFailure(404,"listing"),{"models":[{"name":"models/gemini-x","supportedGenerationMethods":["generateContent"]}]}]):
            self.assertEqual(list(vr.listed_models("test")),[(vr.BASE.replace("v1beta","v1"),"gemini-x")])
