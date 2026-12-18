import os, unittest, json
from unittest.mock import patch, MagicMock
import data, sync
from data import database, report, demo, ingest, WINDOW

class TestStudio(unittest.TestCase):
    def setUp(self):
        self.db=database(True)
        self.addCleanup(self.db.close)
        demo(self.db)
        self.link=json.loads(self.db.execute("select payload from events where id='backend:d'").fetchone()[0])

    def summary(self):
        return report(self.db,['ready','won'])

    def test_repeat_and_period(self):
        a=self.summary()
        self.assertEqual(a['direct']['101']['drr_percent'],12)
        self.assertEqual(a['unknown'],1)
        self.assertEqual(a['unlinked'],2)
        b=report(self.db,['won'],'2026-02-01','2026-02-28')
        self.assertEqual(b['deals'][0]['reason'],'original_customer')
        self.assertIsNone(b['direct']['101']['drr_percent'])

    def test_conflict(self):
        ingest(self.db,[dict(self.link,eventId='other',visitor='someone')])
        self.assertEqual(self.summary()['deals'][0]['reason'],'conflict')
        self.assertEqual(self.summary()['unknown'],3)

    def test_replay(self):
        ingest(self.db,[self.link]*2)
        self.assertEqual(self.db.execute('select count(*) from events').fetchone()[0],2)
        with self.assertRaises(ValueError):ingest(self.db,[dict(self.link,visitor='changed')])

    def test_boundary(self):
        for delta,expected in [(WINDOW,0),(WINDOW+1,2)]:
            v=dict(self.link,at=self.link['at']-delta,producer='browser',kind='visit',
                   eventId=str(delta),props={'utm_source':'vk'})
            self.db.execute("delete from events where id like 'browser:%'")
            ingest(self.db,[v])
            self.assertEqual(self.summary()['unknown'],expected+1)

    def test_external(self):
        event=dict(project='studio',producer='external',kind='inquiry',channel='avito',
                   eventId='avito:3',dealId='3',at=self.link['at'],props={'utm_source':'avito'})
        ingest(self.db,[event])
        self.assertEqual(self.summary()['unknown'],0)

    @patch.dict(os.environ,dict(FROM='2026-01-01',TO='2026-01-01',CAMPAIGNS='101',DIRECT_TOKEN='mock'))
    @patch('sync.post')
    def test_cost(self,post):
        post.return_value=(200,'Date\tCampaignId\tCost\tClicks\n2026-01-01\t101\t300.25\t5\n',{})
        for _ in range(2):sync.sync(self.db,'direct')
        self.assertEqual(post.call_args.args[1]['params']['IncludeVAT'],'YES')
        self.assertEqual(self.summary()['direct']['101']['cost'],30025)

    @patch.dict(os.environ,dict(CATEGORY_ID='52',B24_HOOK='https://example.invalid',STUDIO_EVENT_FIELD='UF_CRM_TEST'))
    @patch('sync.post')
    def test_stages(self,post):
        for stage in ['ready','won','won']:
            deal=dict(ID='1',DATE_CREATE='2026-01-01T10:00:00+03:00',CURRENCY_ID='RUB',STAGE_ID=stage,
                      OPPORTUNITY='5000',DATE_MODIFY='2026-01-01T11:00:00+03:00',UF_CRM_TEST='abc')
            post.return_value=(200,json.dumps(dict(result=[deal])),{})
            sync.sync(self.db,'bitrix')
        self.assertEqual(self.summary()['paid'],1)
        self.assertEqual(self.db.execute('select count(*) from history').fetchone()[0],2)

    @patch.dict(os.environ,dict(LOG_ID='5',COUNTER='1',FROM='2026-01-01',TO='2026-01-01',METRIKA_TOKEN='mock'))
    @patch('sync.urlopen')
    def test_visits(self,url):
        url.return_value.__enter__.return_value.read.side_effect=[
            b'{"log_request":{"status":"processed","parts":[{"part_number":0}]}}',
            b'ym:s:visitID\tym:s:clientID\tym:s:dateTime\n9\t7\t2026-01-01 11:00:00\n']
        sync.sync(self.db,'metrika')
        self.assertEqual(self.summary()['metrika_visits'],1)

    def test_write_guard(self):
        from publish import plan
        fields=list('abcde')
        remote=dict.fromkeys(fields,'')
        a=self.summary()['deals']
        self.assertEqual(plan(a[0],remote,fields)['a'],'yandex')
        self.assertFalse(plan(a[-1],remote,fields))
        self.assertFalse(plan(a[0],dict(remote,a='vk'),fields))
