import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import credentials as db
from eagle import api,identities,recognition,state


class LibraryTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=patch.object(db,'ROOT',Path(temp.name));root.start();self.addCleanup(root.stop)

    def test_plate_name_and_history_variable_menu(self):
        identities.change(dict(action='plate',plate='8 egl-123',name='Our car',note='Family car'))
        e=api.event_value(dict(at=100,label='license_plate',score=90,description='8EGL123'),'test',identities.public_index())
        self.assertEqual((e['plate'],e['display_name'],e['detail']),('8EGL123','Our car','Family car'))
        identities.change(dict(action='remove-plate',plate='8EGL123'))
        self.assertFalse(identities.library()['plates'])

    def test_face_consent_vector_and_portrait(self):
        vector=[1.]+[0.]*127
        key=identities.snapshot('face',{},b'SyntheticJPEG',vector,time.time())
        with self.assertRaises(state.Error):identities.change(dict(action='face',id=key,name='Taylor'))
        identities.change(dict(action='face',id=key,name='Taylor',consent=True,note='Household'))
        self.assertEqual(identities.photos('', 'Taylor'),b'SyntheticJPEG')
        self.assertEqual(recognition.read_gallery()['Taylor'],[vector])
        self.assertFalse(identities.public_index()[2][key][0])
        with self.assertRaises(state.Error):identities.change(dict(action='face',id=key,name='Other',consent=True))
        identities.change(dict(action='rename-face',old='Taylor',name='Taylor S',note='Known'))
        self.assertEqual(identities.public_index()[1][key],'Taylor S')
        self.assertEqual(identities.photos('', 'Taylor S'),b'SyntheticJPEG')
        identities.change(dict(action='remove-face',name='Taylor S'))
        self.assertFalse(recognition.read_gallery())
        self.assertFalse(identities.photos('', 'Taylor S'))

    def test_person_and_vehicle_correlation_is_deliberately_conservative(self):
        p=dict(label='person',at=100,box=[0,0,.9,.55])
        f=dict(label='face',at=102,box=[.15,.18,.25,.3],display_name='Known')
        other=dict(label='face',at=100,box=[.15,.65,.25,.8],display_name='Other')
        api.correlate_events([p,f,other])
        self.assertEqual(p['nearby']['display_name'],'Known')
        api.correlate_events([p,f,{**f,'at':103,'display_name':'Ambiguous'}])
        self.assertNotIn('nearby',p)
        api.correlate_events([p,{**f,'at':106}])
        self.assertNotIn('nearby',p)

    def test_expired_encounter_cannot_be_enrolled(self):
        eid=identities.snapshot('face',{},b'a',[1.]+[0.]*127,time.time()-identities.WINDOW-600)
        self.assertFalse(identities.photos(eid))
        with self.assertRaises(state.Error):identities.change(dict(action='face',id=eid,name='Unused',consent=True))

    def test_pet_species_shown_for_older_events(self):
        r=api.event_value(dict(at=100,label='pet',score=97,species='dog'),'test',identities.public_index())
        self.assertEqual(r['description'],'dog')

if __name__=='__main__':unittest.main()
