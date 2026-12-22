import datetime as dt
import unittest
from tools import update_gacha_official as g

def banner(game='hsr',name='星神★アッハ',id='official-hsr-a',start='2026-11-11',end='2026-12-22',kind='ガチャ',**kwargs):
    src={'hsr':'https://www.hoyolab.com/article/123','zzz':'https://zenless.hoyoverse.com/ja-jp/news/123',
         'wuwa':'https://wutheringwaves.kurogames.com/jp/main/news/detail/123'}[game]
    return dict(id=id,game=game,kind=kind,name=name,start=start,end=end,official_url=src,source_status='公式日本語告知',**kwargs)


class OfficialGachaIntegrationTests(unittest.TestCase):
    def test_reconciles_matching_old_wiki_banner_only(self):
        stale=banner(name='星神アッハ',id='wiki-old',start='2026-12-02')
        stale['official_url']='https://wiki.example/';stale['source_status']='日本語Wiki'
        unrelated=banner(name='星神アッハの関連イベント',id='unrelated',kind='イベント')
        old=banner(name='星神アッハ',id='older',start='2026-09-01',end='2026-09-15')
        current=banner()
        self.assertEqual(g.reconcile([stale,unrelated,old],[current]),g.reconcile(g.reconcile([stale,unrelated,old],[current]),[current]))
        ids={x['id'] for x in g.reconcile([stale,unrelated,old],[current])}
        self.assertEqual(ids,{'official-hsr-a','unrelated','older'})

    def test_different_equipment_and_character_not_merged(self):
        old=banner(kind='武器・装備ガチャ',id='other',name='X')
        fresh=banner(kind='新キャラ',id='new',name='X')
        self.assertEqual(2,len(g.reconcile([old],[fresh])))

    def test_official_conflict_fails_closed(self):
        old=banner(id='other',start='2026-12-02')
        with self.assertRaisesRegex(ValueError,'conflicting official'):
            g.reconcile([old],[banner()])

    def test_marker_refinement_and_no_downgrade(self):
        marker=banner('zzz','カフカ','marker',start='2027-01-01',end=None)
        full=banner('zzz','カフカ','detailed',start='2027-01-01',end='2027-01-21')
        self.assertEqual(g.reconcile([marker],[full]),[full])
        self.assertEqual(g.reconcile([full],[marker]),[full])
    def test_independent_failure_preserves_previous_and_updates_other_game(self):
        old=banner()
        new=banner('zzz','ロビン','zzz-1')
        def collect(game,now):
            if game=='hsr':raise RuntimeError('fetch failed')
            return [new]
        current,report=g.plan([old],dt.datetime.now(g.JST),('hsr','zzz'),collect)
        self.assertEqual({r['id'] for r in current},{old['id'],new['id']})
        self.assertEqual(report['hsr']['status'],'held')
        self.assertEqual(report['zzz']['status'],'ready')

    def test_invalid_row_never_published(self):
        row=banner(); row['official_url']='https://example.com/test'
        with self.assertRaises(ValueError):g.validate('hsr',[row])
        row=banner(start='2026-12-23')
        with self.assertRaises(ValueError):g.validate('hsr',[row])
        with self.assertRaises(ValueError):g.validate('hsr',[banner(),banner()])

    def test_empty_preserves_data_and_order(self):
        old=[banner()]
        rows,report=g.plan(old,dt.datetime.now(g.JST),('hsr',),lambda *args:[])
        self.assertEqual(rows,old)
        self.assertEqual(report['hsr']['status'],'no_confirmed_current_or_upcoming')


if __name__=='__main__':unittest.main()
