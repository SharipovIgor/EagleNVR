import unittest
from unittest.mock import patch
from eagle import semantic,state
class SmartSearch(unittest.TestCase):
    def test_disabled_no_network(self):
        with patch.object(semantic,'config',return_value={'enabled':False,'model':''}),patch.object(semantic,'request') as request:
            self.assertEqual(semantic.smart_search_plan({'query':'find cars'}),{'available':False})
            request.assert_not_called()
    def test_enabled_requires_consent(self):
        with patch.object(semantic,'config',return_value={'enabled':True,'model':'test'}),patch.object(semantic,'request') as request:
            with self.assertRaises(state.Error):semantic.smart_search_plan({'query':'find cars'})
            request.assert_not_called()
    def test_model_plan_validated_and_query_only(self):
        with patch.object(semantic,'config',return_value={'enabled':True,'model':'test'}),patch.object(semantic,'request',return_value='{"labels":["car"],"terms":["red"],"camera":"cam2","after":"12:00","before":""}') as request:
            p=semantic.smart_search_plan({'query':'red cars on camera 2 after noon','consent':True})
            self.assertTrue(p['available']);self.assertEqual(p['labels'],['car'])
            self.assertIn('red cars on camera 2',request.call_args.kwargs['text'])
            self.assertNotIn('images',request.call_args.kwargs)
    def test_invalid_model_response_rejected(self):
        with patch.object(semantic,'config',return_value={'enabled':True,'model':'test'}),patch.object(semantic,'request',return_value='{"labels":["invented"],"terms":[]}'):
            with self.assertRaises(state.Error):semantic.smart_search_plan({'query':'query','consent':True})
