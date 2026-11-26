import tempfile,unittest
from pathlib import Path
from unittest.mock import patch,AsyncMock,MagicMock
from storage import db
from agent import form_dialog

class FormDialogTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.patch=patch.object(db,'DB_PATH',str(Path(self.tmp.name)/'test.db'))
  self.patch.start();self.addCleanup(self.patch.stop)
  db.init_db();form_dialog.init()
  self.fid=db.add_form('https://test/form','google','','','Job','Company','','')
  db.update_form(self.fid,status='needs_input',answers=[{'key':'0|text|Telegram','label':'Telegram','type':'text','value':None,'required':True,'options':[]}])
  with db._connect() as c:c.execute('INSERT INTO form_questions(message_id,form_id,field_key) VALUES (10,?,?)',(self.fid,'0|text|Telegram'))
  self.t=MagicMock(chat='42');self.t.call=AsyncMock()
 def message(self,owner=42):return {'message':{'chat':{'id':42,'type':'private'},'from':{'id':owner},'text':'@example','reply_to_message':{'message_id':10}}}
 async def test_owner_reply_survives_restart_and_queues_once(self):
  self.assertTrue(await form_dialog.handle_reply(self.t,self.message()))
  f=db.get_form(self.fid);self.assertEqual(f['status'],'ready');self.assertEqual(f['answers'][0]['value'],'@example')
  self.assertTrue(await form_dialog.handle_reply(self.t,self.message()))
  self.assertEqual(self.t.call.await_count,1)
 async def test_wrong_sender_cannot_fill(self):
  self.assertFalse(await form_dialog.handle_reply(self.t,self.message(99)))
  self.assertEqual(db.get_form(self.fid)['status'],'needs_input')
